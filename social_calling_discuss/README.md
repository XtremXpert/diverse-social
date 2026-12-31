# Appels Discuss

Bouton « Appeler » du portail qui lance un appel vidéo par le Discuss natif d'Odoo (WebRTC) entre deux membres. C'est le seul chemin d'appel du portail depuis le retrait de Jitsi.

## Fonctionnement

- Sur la page publique d'un profil (`/profile/<id>`), le bouton « Appeler » s'insère juste avant le bouton « Bloquer ». Il n'apparaît pas sur son propre profil.
- Le bouton est actif seulement si la personne est en ligne (`im_status` à `online`). Sinon, il est grisé.
- La route `/discuss-call/<user_id>` crée ou retrouve la conversation privée Discuss entre les deux membres, puis redirige vers `/discuss/channel/<id>`, où l'appel se lance.
- L'appelé reçoit une notification d'appel entrant par le bus (`social_calling/incoming_call`), avec le fournisseur `discuss`. Le service d'appel entrant de `social_calling` affiche la sonnerie; « Répondre » ouvre le canal.
- Sur toutes les pages du site, l'invitation native de Discuss (appel lancé depuis l'application mobile, par exemple) permet aussi de répondre. Aucun pansement JS n'est nécessaire : sur `/discuss/channel/<id>`, Odoo 20.0.0 branche lui-même les services d'appel (voir « Pourquoi il n'y a pas de pansement JS »).
- Le micro doit être autorisé dans le navigateur avant de répondre, sinon Discuss rejoint l'appel micro coupé.

## Pourquoi il n'y a pas de pansement JS

Le module a porté un `static/src/js/rtc_frontend_patch.js` (retiré en 20.0.1.3.0). Il patchait `rtcService.start` pour rebrancher `rtc.pttExtService`, `rtc.soundEffectsService`, `rtc.notification` et `rtc.dialog` depuis le registre de services, en partant de l'idée que sur le site ces services seraient encore vides quand l'objet `Rtc` démarre, et que `joinCall` planterait sur `this.pttExtService.subscribe()`. Vérifié au navigateur (Playwright, compte portail, Odoo 20.0.0) : faux aujourd'hui, et le fichier ne pouvait de toute façon pas se charger — il était déclaré dans `web.assets_frontend`, où `@mail/discuss/call/common/rtc_service` n'existe pas, la page Discuss publique étant servie par le paquet `mail.assets_public`.

Ce qui garantit le branchement, dans Odoo 20.0.0 (chemins sous `addons/`) :

- `mail/static/src/discuss/call/common/rtc_service.js` : `rtcService` (l. 2965) déclare en `dependencies` `discuss.ptt_extension`, `mail.sound_effects`, `notification`, `mail.store` (l. 2966-2976) ; `Rtc.start()` (l. 560) relit `this.store.env.services` et assigne `notification` (l. 562), `dialog` (l. 563), `soundEffectsService` (l. 564) et `pttExtService` (l. 565). C'est `joinCall` (l. 1997) qui plante l. 2002 si `pttExtService` est vide.
- `web/static/src/core/legacy_service_starter.js` : `_startServices` / `findNext()` (l. 62 et 124) ne démarre un service que lorsque toutes ses `dependencies` figurent déjà dans `env.services`.
- `mail/static/src/discuss/call/common/store_service_patch.js` (l. 103-106) : `Store.initialize()` appelle `this.rtc.start()`.
- `mail/static/src/core/public_web/mail_core_public_web_service.js` (l. 3-13) : le service `mail.core.public.web`, dépendant de `mail.store`, appelle `ensureInitialized()`, donc `Rtc.start()`. Or `mail.store` dépend lui-même de `bus_service`, `im_status`, `ui`, `popover` et `discuss.upgrade` : `Rtc.start()` s'exécute forcément après le démarrage des services sans dépendance (`discuss.ptt_extension`, `mail.sound_effects`, `notification`, `dialog`).

**Version à surveiller : Odoo 20.0.** À chaque montée de version d'Odoo, revérifier au navigateur (compte portail, `/discuss/channel/<id>`, « Répondre ») ces quatre points avant de conclure : `rtcService.dependencies` (`rtc_service.js` l. 2966), `Rtc.start()` (l. 560-565), le service `mail.core.public.web` (`mail_core_public_web_service.js`), et `legacy_service_starter.js` — ce dernier est explicitement temporaire dans Odoo 20 (migration OWL 3) et son remplacement changera l'ordre de démarrage des services.

`static/src/js/call_end_alone.js` importe lui aussi `@mail/discuss/call/common/rtc_service` : il vit donc dans les paquets qui portent le client Discuss, `mail.assets_public` (page d'appel du portail, `/discuss/channel/<id>`) et `web.assets_backend` (webclient interne) — jamais dans `web.assets_frontend`, où son import ne se résout pas (déplacement en 20.0.1.2.1). Vérifié au navigateur (Odoo 20.0.0, comptes portail) : la page d'appel charge le service `social_calling_discuss.call_end_alone`, et `/my/chats` ne produit plus d'erreur « modules … have not been defined: [@mail/discuss/call/common/rtc_service] ». `tests/test_assets.py` garde les trois déclarations et l'absence de `rtc_frontend_patch.js`.

## Fin de l'appel quand il ne reste qu'une personne

Odoo laisse la dernière personne seule dans l'appel jusqu'à ce qu'elle raccroche. Le module termine l'appel à sa place quand il n'a jamais impliqué plus de deux personnes :

- L'historique d'appel (`discuss.call.history`) retient les membres impliqués : ceux qui ont rejoint l'appel et ceux qui y ont été invités.
- Au départ de quelqu'un (raccrocher, session expirée au bout de 75 s sans nouvelles, invitation refusée ou annulée), s'il ne reste qu'une session et plus aucune invitation, le serveur ferme cette session. Ça vaut pour le site, le portail et l'application mobile.
- Rien n'est vérifié pendant qu'un membre rejoint l'appel : répondre, ou reprendre l'appel sur un autre appareil, ferme un instant une invitation ou une session sans que personne soit parti.
- La page d'appel (`/discuss/channel/<id>`, portail comme webclient) affiche « Appel terminé : il ne restait que vous. » au lieu de l'avertissement d'Odoo (« Disconnected from the call by the server »), grâce au message `social_calling_discuss/ended_alone` envoyé juste avant. Odoo 20 retire la session du store (`mail.record/insert`) avant de livrer ce message, dans un autre lot de bus (10 à 30 ms d'écart mesuré) : `notifyServerDisconnect` attend `ENDED_ALONE_GRACE_MS` (1 s) avant de choisir entre les deux messages.
- Au-delà de deux personnes impliquées (appel de groupe), le serveur ne raccroche pas : il demande à la dernière personne si elle reste (`social_calling_discuss/alone`, avec un délai de 30 s). La page d'appel affiche « Vous êtes seul dans l'appel » avec **Raccrocher** et **Rester**, et raccroche sans réponse au bout du délai, sauf si quelqu'un est revenu. L'application mobile reçoit la même question par l'état de l'appel (`alone_prompt`, `alone_timeout`, `involved_count`, ajoutés par `social_mobile_call`).

## Configuration

Le module ne configure aucun serveur ICE. Les anciens serveurs STUN et TURN vers coturn (`66.70.177.199:3478`) sont supprimés à la mise à jour : coturn est retiré au profit du SFU d'Odoo (*Paramètres → Discuss → RTC Server URL*), qui a sa propre IP publique. Sans serveur ICE, Discuss utilise ses serveurs STUN par défaut.

## Accès et limites

- Route réservée aux utilisateurs connectés.
- Un blocage dans un sens ou dans l'autre (`social_safety.block`) refuse l'appel.
- Un appel vers soi-même, ou vers un utilisateur inexistant ou sans contact, renvoie à `/my/messages`.
- La conversation est créée en `sudo`, car les membres sont des utilisateurs portail. L'utilisateur courant reste membre du canal.
- « Refuser » refuse l'invitation Discuss (`/mail/rtc/channel/leave_call`, grâce au `channel_id` de la notification), comme le bouton de Discuss : l'appelant sait qu'on ne viendra pas.

## Dépendances et tests

Dépend de `social_calling` (service d'appel entrant, bus), `mail` et `club_social_profile`. `tests/test_call_end_alone.py` couvre la fin de l'appel à deux (raccrocher, refuser, session expirée), la réponse et le changement d'appareil qui ne coupent rien, et l'appel de groupe (question posée à la dernière personne). `tests/test_assets.py` vérifie que `call_end_alone.js` est dans `mail.assets_public` et `web.assets_backend` (avec `rtc_service.js`), et hors de `web.assets_frontend`.
