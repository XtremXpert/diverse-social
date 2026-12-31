# Messagerie Discuss

Messagerie privée entre membres par le Discuss natif d'Odoo, avec le blocage, une politique de contact et des pseudonymes. Le même canal sert aux messages et aux appels de `social_calling_discuss`.

## Fonctionnement

- `/my/messages` (alias `/my/chats`) liste les conversations privées du membre : correspondant, aperçu du dernier message, date et nombre de non-lus. Une carte « Messages » est ajoutée au portail `/my` et une entrée « Messages » au menu de site **My Network**.
- Sur la fiche d'un membre, le bouton « Message » natif est remplacé par un lien vers `/discuss-message/<user_id>`. Cette route crée ou retrouve la conversation, puis redirige vers `/discuss/channel/<id>`.
- La page Discuss publique reçoit une barre de navigation vers les messages, le réseau et la découverte.
- Pour un utilisateur non interne, Discuss affiche le pseudonyme du profil à la place du vrai nom des autres membres. Les utilisateurs internes voient les vrais noms.

## Politique de contact

Un membre ne peut ouvrir une nouvelle conversation qu'avec une connexion acceptée, un membre d'un groupe commun, ou une personne d'un cercle partagé dans un sens ou l'autre. `social_right_now` ajoute l'exception « Disponible maintenant » par le point d'extension `_smd_message_exception`. Une conversation déjà ouverte n'est jamais fermée. Sinon, le membre est renvoyé au profil avec une invitation à demander une connexion.

## Configuration

Dans **Paramètres → Discuss**, l'option « Utilisateurs internes : écrire à tout membre » (`social_messaging_discuss.internal_bypass`) permet aux employés d'écrire à tout membre. Le blocage reste appliqué.

## Photos et fichiers

Une conversation porte des photos et des fichiers, envoyés par l'application (`social_mobile_chat`) comme par
le composeur de Discuss sur le site. Ils s'affichent dans le fil : **vignette cliquable** pour une image
(ouverture en grand dans le lecteur de Discuss, ou dans un nouvel onglet depuis la liste du portail), **carte**
avec le nom, la taille et un lien de téléchargement pour les autres fichiers.

Tout passe par la route `/my/messages/attachment/<id>` (paramètres `?thumb=1` — miniature JPEG de 512 px au plus —
et `?download=1`), qui vérifie que le membre connecté appartient au canal de la pièce jointe : **404** pour un
autre membre, pour une pièce jointe orpheline et pour un autre modèle. Jamais `/web/image` : un canal privé
n'ouvre pas son dossier à un membre du portail. Un SVG, un HTML, un XML ou un JavaScript déposé par le site part
en `application/octet-stream` avec `Content-Disposition: attachment` — jamais affiché dans la page. Le client
Discuss (OWL) reçoit l'URL du portail dans les champs `smd_url` / `smd_thumb_url` de la pièce jointe.

La politique (formats acceptés, photo réenregistrée sans EXIF, miniature, contrôle d'appartenance) est ici et
seule : `social_mobile_chat` l'appelle, elle n'est plus dupliquée.

## Recherche dans les conversations

- Dans `/my/messages`, une barre de recherche (`?q=`) filtre les conversations par **nom affiché** de la conversation : le pseudonyme du correspondant, ou le nom du groupe. Le filtre porte sur la même chaîne que celle montrée au membre, jamais sur le vrai nom. `%` et `_` sont des caractères ordinaires.
- Sous chaque conversation, un lien « Rechercher dans cette conversation » mène à `/my/chats/<channel_id>/search` (alias `/my/messages/<channel_id>/search`) : le corps des messages de cette conversation est cherché, l'extrait est montré avec le terme mis en évidence (`<mark>`), l'auteur sous son pseudonyme. Route réservée aux membres de la conversation (404 sinon, sans dire si elle existe), uniquement pour les types `chat` et `group`, 100 résultats au plus (les plus récents).
- La recherche ignore la casse et ne se fie pas au seul `ilike` : un terme qui ne figure que dans le HTML (balise, attribut, lien) n'est pas une correspondance.

## Répondre en citation, pièces jointes, messages vocaux

Ces trois gestes du composeur sont **ceux de Discuss 20** ; le module ne les réécrit pas et des tests les fixent (`tests/test_composeur_natif.py`) pour voir la casse si Odoo change le contrat :

- **Répondre** (menu d'un message → Reply) affiche « Replying to … » au-dessus du composeur et le message envoyé porte `parent_id` sur `mail.message` : le fil montre l'original en citation et le client reçoit la réponse dans le `store_data`. Vérifié dans le portail avec un compte membre.
- **Glisser-déposer et collage** dans le composeur : `dropzoneRef` est branché sur le client Discuss public ; un fichier déposé ou une image collée passe par `/mail/attachment/upload` et se retrouve dans le composeur. (La politique de type/EXIF sur ce chemin d'envoi n'est pas encore appliquée — voir la limite ci-dessous.)
- **Messages vocaux** : un `.m4a` de l'application (`audio/mp4`) et un `.mp3` du site, marqués par `discuss.voice.metadata`, s'affichent et se lisent dans le fil du portail (lecteur vocal natif) ; le fichier est servi aux membres avec leur jeton de pièce jointe.

## Accès et limites

- Le blocage `social_safety` empêche d'ouvrir une conversation et d'envoyer un message, même par la route native de Discuss. Les messages système ne sont pas bloqués. Il garde aussi les appels : `discuss.channel.member._rtc_join_call` refuse l'entrée en appel d'une conversation bloquée, quel que soit le chemin (portail `/my/messages/<id>/call/join`, API mobile, `/mail/rtc/channel/join_call`, écran Discuss).
- Ces règles ne touchent que les conversations privées (`chat`), jamais les canaux, groupes ou le clavardage en direct.
- Le composeur du portail applique la politique d'Odoo sur l'envoi (un SVG déposé par un membre sort en `text/plain`), mais pas encore celle de `social_mobile_chat` : un SVG, un HTML ou un JS collé dans le composeur du portail est accepté tel quel, et une photo envoyée du portail n'est pas réécrite sans EXIF. À faire côté envoi (le filtrage à la lecture, lui, est assuré par la route des pièces jointes).
- D'après le manifeste, les notifications de `social_notifications` et l'export ou l'anonymisation de `social_privacy` ne couvrent pas encore les messages Discuss.

## Appel vidéo depuis la messagerie

L'appel se tient dans `/my/messages`, sans jamais ouvrir `/discuss/channel/<id>` : le lecteur
`static/src/js/portal_call.js` (bundle `web.assets_frontend`) ne fait rien hors de son bloc
`[data-o-smd-call-root]`, donc rien sur les autres pages du portail.

- **Entrée :** un bouton « 📹 Appeler » par conversation (chat à deux comme conversation de groupe),
  posé à côté du lien vers Discuss et **hors** de ce lien : un clic appelle
  `POST /my/messages/<id>/call/join` sans naviguer. L'URL `/my/messages?call=<id>` démarre l'appel
  à l'ouverture : c'est le `room_url` que la sonnerie envoie à l'appelé (`200` pour un membre,
  `404` pour tout autre, sans rien dire de la conversation).
- **Overlay :** tuile locale (`<video autoplay playsinline muted>`) et tuile distante, nom de la
  conversation et son avatar — l'URL d'image est celle que la liste des conversations a déjà
  rendue ; le lecteur ne fabrique aucun `/web/image`. Boutons micro, caméra, raccrocher ; états
  « sonne », « en appel », « terminé » (message bref, puis fermeture).
- **Caméra et micro d'abord :** `getUserMedia({video, audio})` est demandé **avant** le join. Refusé
  par le navigateur : message « Accès à la caméra ou au micro refusé par le navigateur », aucune
  session serveur n'est créée, donc personne ne sonne dans le vide.
- **Médias par le SFU d'Odoo :** identifiants rendus par la route serveur (`server.url`,
  `channel_uuid`, `token`, `ice_servers`) passés au client officiel `SfuClient` du bundle
  `mail.assets_odoo_sfu` (celui du `rtc_service` de Discuss). Pas de négociation ICE/SDP maison, pas
  de client Discuss ni de `mail.store` dans la page.
- **Tenue de session :** `ping` toutes les 25 s (Odoo efface une session sans nouvelles depuis 75 s),
  `leave` au raccrocher, `navigator.sendBeacon` vers `…/call/leave` à la fermeture de l'onglet.
  La fin venue du serveur termine l'overlay comme le clic : `410` au ping, fermeture de la
  connexion SFU, ou départ du seul autre participant (« Appel terminé » puis fermeture, pistes
  locales arrêtées).
- **Erreurs :** `403` affiche le message du portail tel quel (blocage, conversation en lecture
  seule) ; `503`, `404`, `410` un message explicite et le retour à l'état initial ; SFU injoignable
  → `leave` immédiat, aucune session laissée derrière.
- **Sonnerie :** `social_calling` (`provider: 'portal'`) ; « Répondre » mène à `room_url`,
  « Refuser » appelle `POST /my/messages/<id>/call/decline` (et non la route Discuss).
- **Serveur :** les routes `/my/messages/<id>/call[/join|/ping|/mute|/leave|/decline]` viennent de
  `social_mobile_call` (contrat dans son README). Le jeton CSRF voyage dans l'URL
  (`?csrf_token=…`) : le dispatcheur d'Odoo ne lit pas de jeton dans un corps JSON.

Ce que la page porte est fixé par `tests/test_portal_call_ui.py` (bouton par conversation, 404 hors
conversation, `?call=<id>`, markup du lecteur, aucun `/web/image` dans le nouveau code, refus
portail sur la route du portail).

## Dépendances et tests

Dépend de `mail`, `social_safety`, `club_social_profile`, `portal` et `website`. Le parcours E2E `tests/e2e/test_29_messaging_policy.py` (`make test-e2e`) couvre aussi la politique de contact. Pour lancer les tests du module :

```sh
odoo-dev test social_messaging_discuss test_db
```
