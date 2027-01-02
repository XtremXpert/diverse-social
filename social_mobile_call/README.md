# Social Mobile Call

Appels audio de l'application mobile, par-dessus les appels Discuss et le SFU d'Odoo. Les mêmes routes de
négociation servent l'appel vidéo depuis la messagerie du portail (`/my/messages`).

## Règles

- **Mêmes appels que Discuss :** l'application rejoint l'appel de la conversation (`discuss.channel.rtc.session`).
  Le site voit les participants mobiles, et peut rejoindre le même appel.
- **Toujours par le SFU :** l'application reçoit l'adresse du SFU et un jeton signé par Odoo, puis échange l'audio
  avec le SFU. Sans SFU configuré (*Paramètres → Discuss → Custom SFU Server*) ou s'il ne répond pas, rejoindre
  répond `503` et rien ne sonne.
- **Un appel passé par le SFU y reste :** Odoo repasse normalement en pair-à-pair sous trois participants. Ce module
  l'en empêche quand un canal SFU existe déjà, sinon un membre arrivé par le site n'entendrait pas l'application. Odoo
  libère le canal SFU quand le dernier participant raccroche.
- **Sonnerie :** lancer un appel fait sonner les autres membres, comme Discuss (`call.ringing` dans la conversation).
- **Sonnerie, application fermée :** chaque invitation part aussitôt en notification VoIP (`kind: voip` de
  `social_mobile_push`, sujet `<bundle>.voip`) : `{"type": "call", "event": "ring", "call_id", "chat_id", "caller"}`.
  L'iPhone affiche l'appel entrant (CallKit). Quand l'invitation tombe (appel rejoint ou refusé ailleurs, appelant
  qui raccroche), `"event": "end"` avec le même `call_id` arrête la sonnerie. iOS exige qu'une notification VoIP
  affiche un appel : rien ne part vers l'iPhone qui vient lui-même de répondre ou de refuser. `caller` vaut
  « Diverse-Cité », ou le pseudonyme avec « Nommer l'expéditeur ». Pas de sonnerie dans une conversation en
  sourdine. Apple abandonne la notification au bout de 30 s plutôt que de la remettre en retard.
  Rejoindre ou refuser arrête la sonnerie ; refuser ne coupe pas l'appel des autres.
- **Seulement si l'autre est dans la conversation :** pour lancer un appel (aucune session en cours dans la
  conversation), il faut qu'au moins un autre membre ait relevé la conversation dans les 15 s — l'application relève
  les messages toutes les 4 s tant que la conversation est à l'écran (`social_mobile_chat`). Sinon `403`, rien ne
  sonne : pas d'appel qui dérange quelqu'un qui n'y est pas. Rejoindre un appel déjà lancé (répondre à une sonnerie)
  reste permis. `call.others_present` (état de l'appel) dit si un autre membre y est en ce moment ; absent d'un
  serveur plus ancien (l'application laisse alors appeler).
- **Blocage :** pas d'appel entre deux personnes dont l'une a bloqué l'autre (`403`). Hors de la conversation : `404`.
- **Maintien :** Odoo efface une session restée 75 s sans nouvelles. L'application la maintient (`ping`) toutes les
  20 à 30 s. Une session disparue (raccrochée, expirée, ou remplacée parce que le membre a rejoint un appel ailleurs)
  répond `410 call_ended` : l'application termine l'appel.
- **Noms :** toujours le pseudonyme.

## API (`/api/social/v1`, clé de portée `social_mobile`)

| Méthode | Chemin | Corps | Réponse |
|---|---|---|---|
| `GET` | `/chats/<id>/call` | | lobby + `{"call"}` (ci-dessous) |
| `POST` | `/chats/<id>/call/join` | | `{"session_id", "server": {"url", "channel_uuid", "token"}, "ice_servers", "call"}` ; `403`, `503 call_unavailable` |
| `POST` | `/chats/<id>/call/ping` | `{"session_id"}` | `{"call"}` ; `410 call_ended` |
| `POST` | `/chats/<id>/call/mute` | `{"session_id", "muted"}` | `{"call"}` ; `410 call_ended` |
| `POST` | `/chats/<id>/call/leave` | `{"session_id"}` | `{"call"}` |
| `POST` | `/chats/<id>/call/decline` | | `{"call"}` |

**Lobby d'appel** (clés de premier niveau de `GET /chats/<id>/call`) : `{"state": "idle"|"ringing"|"active", "channel_id", "waiting": [{"user_id", "nickname"}], "participants": [{"user_id", "nickname", "camera": bool}], "count"}`.

- `state` : `ringing` quand l'appel sonne pour ce membre, `active` si un appel est en cours,
  `idle` sinon.
- `waiting` : les **autres** membres qui regardent la conversation en ce moment sans être dans
  l'appel (présence relevée par `social_mobile_chat`, 15 s).
- `participants` : les sessions d'appel (`discuss.channel.rtc.session`), avec l'état de leur
  caméra (`camera` = `is_camera_on`) ; `count` = nombre de participants dans l'appel.
- L'entrée n'est jamais automatique : l'application montre ce lobby avant d'entrer.
  La clé `call` (ancienne forme, ci-dessous) reste dans la réponse pour les versions installées.

Appel : `{"active", "participant_count", "ringing", "participants": [{"session_id", "name", "is_self", "is_muted"}], "involved_count", "alone_prompt", "alone_timeout"}`.
`alone_prompt` est vrai quand l'application est seule dans un appel de groupe (plus de deux personnes impliquées, voir
`social_calling_discuss`) : elle demande si l'on reste et raccroche sans réponse après `alone_timeout` secondes. À deux,
le serveur termine lui-même l'appel de la dernière personne (le maintien répond alors 410).
La conversation (`/chats`, `/chats/<id>`) porte aussi `"call": {"active", "participant_count", "ringing"}`.

Avec `server`, l'application ouvre un WebSocket vers le SFU (`url` en `wss://`), envoie
`{"channelUUID": channel_uuid, "jwt": token}`, puis suit le protocole du client du SFU d'Odoo
([odoo/sfu](https://github.com/odoo/sfu), `src/client.ts`).

## Route portail (`/my/messages/<id>/call/*`)

La messagerie du portail n'ouvre pas le client Discuss : le même appel s'y tient par des routes JSON qui
réutilisent telles quelles les méthodes `_mobile_call_*` — même appartenance au canal, même blocage, même SFU,
mêmes codes et enveloppes d'erreur. Session portail (`auth='user'`, `website=True`), **CSRF activé** :

| Méthode | Chemin | Corps | Réponse |
|---|---|---|---|
| `GET` | `/my/messages/<id>/call` | | `{"call"}` |
| `POST` | `/my/messages/<id>/call/join` | | `{"session_id", "server": {"url", "channel_uuid", "token"}, "ice_servers", "call"}` |
| `POST` | `/my/messages/<id>/call/ping` | `{"session_id"}` | `{"call"}` ; `410 call_ended` |
| `POST` | `/my/messages/<id>/call/mute` | `{"session_id", "muted"}` | `{"call"}` ; `410 call_ended` |
| `POST` | `/my/messages/<id>/call/leave` | `{"session_id"}` | `{"call"}` |
| `POST` | `/my/messages/<id>/call/decline` | | `{"call"}` |

Ces routes sont servies par `controllers/portal_call.py` (`SocialPortalCall`). Le jeton CSRF s'envoie dans la
requête (`?csrf_token=…`) ou dans un corps de formulaire : le dispatcheur d'Odoo ne lit pas de jeton dans un corps
JSON. Sans jeton, `400`.

```js
fetch(`/my/messages/${id}/call/mute?csrf_token=${encodeURIComponent(token)}`, {
  method: 'POST', credentials: 'same-origin',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify({session_id: sid, muted: true}),
});
```

Erreurs, identiques à l'API mobile : `404 {"error": {"code": "not_found", "message": …}}` pour un canal inconnu
**ou** dont on n'est pas membre (jamais distingué, aucune donnée du canal) ; `403 refused` (blocage, conversation
en lecture seule) ; `410 call_ended` ; `503 call_unavailable`.

Un `join` qui démarre réellement l'appel (aucune session avant) publie sur le partenaire de chaque **autre** membre
le bus `social_calling/incoming_call` : `{"session_id": "discuss-<id>", "caller_name": <pseudonyme>, "call_type":
"video", "room_url": "/my/messages?call=<id>", "provider": "portal", "channel_id": <id>}` — même forme que
`/discuss-call`, lue par `social_calling/static/src/js/incoming_call.js`. Rejoindre un appel déjà en cours ne renvoie
rien sur le bus. Le contexte `mobile_call_actor_uid` de `_mobile_call_join` vaut aussi pour ces routes : l'iPhone
qui vient de répondre ne reçoit pas de notification VoIP « end ».

Le blocage est gardé au modèle par `discuss.channel.member._rtc_join_call` (module `social_messaging_discuss`) :
il vaut pour ces routes, pour l'API mobile, pour `/mail/rtc/channel/join_call` et pour l'écran Discuss.

## Tests

Le SFU est simulé (`/v1/channel`). Les tests couvrent le jeton, la sonnerie, l'arrivée d'un participant par le site
(qui reste sur le SFU), le maintien, le micro coupé, la fin d'appel (`410`), le refus, le blocage et le SFU absent ou
injoignable. `tests/test_portal_call.py` couvre les routes portail (négociation, non-membre indistinguable du canal
absent, blocage dans les deux sens, SFU absent ou injoignable sans session orpheline, CSRF, sonnerie du portail vers
l'autre membre seulement, et absence de « end » vers l'iPhone qui répond).
