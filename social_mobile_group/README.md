# Social Mobile — Groupes

Le niveau « groupe » de la messagerie mobile : un groupe du réseau social (`social_group`), puis
ses conversations (`social_group_discuss`). S'appuie sur `social_mobile_chat` (mêmes clés d'API de
portée `social_mobile`, mêmes enveloppes de conversation) et sur `social_group_discuss` (lobby,
admin, autres).

## Règles

- **Groupes listés** : ceux dont le membre fait partie (`member_ids`). Un groupe dont on n'est pas
  membre répond `404`, sans dire s'il existe.
- **Conversations d'un groupe** : le lobby, la conversation des administrateurs (pour un
  administrateur seulement), puis les autres conversations du groupe, ouvertes aux membres.
- **Créer une conversation dans un groupe** : **les administrateurs du groupe seulement** (`403
  refused` sinon). Le nom est obligatoire (`400`), unique dans le groupe (`403 refused`). La
  conversation naît avec tous les membres actifs du groupe — même audience que le lobby. Il n'y a
  pas de route pour créer une conversation `admin` : chaque groupe en a une.
- **Compteurs** : `conversation_count` et `unread` d'un groupe ne comptent que les conversations
  que le membre voit (la conversation des administrateurs n'apparaît que pour eux).
- **Membres d'un groupe** : visibles par **tout membre du groupe** (`403 refused` sinon, `404` si le
  groupe n'existe pas). Administrateurs d'abord, puis par pseudonyme ; `verified` = année de
  naissance d'adulte confirmée (`age_verified`). Jamais de courriel ni de position.
- **Inviter dans un groupe** : `POST /groups/<id>/members` avec `{"user_id": <id>}` ou
  `{"nickname": "…"}` (pseudonyme exact, sans tenir compte de la casse ; plusieurs homonymes :
  `409 ambiguous`). Crée une **invitation** `social_group.invitation` — le mécanisme du site, que
  l'invitée accepte elle-même — et répond `201 {"invitation_id"}`. Le droit d'inviter suit
  `who_can_invite` du groupe : administrateurs, ou tout membre si le groupe l'autorise (`403
  refused` sinon). Refus : `409 already_member` (déjà membre), `409 already_invited` (invitation en
  attente), `409 refused` (soi-même), `404 not_found` (membre inconnu ou bloqué), `400 invalid`.
- Les conversations d'un groupe restent des conversations ordinaires de l'API chat : `/chats`,
  `/chats/<id>/messages`, etc. fonctionnent dessus, et leur résumé porte `group_id` et
  `group_kind` (`lobby` | `admin` | `other`, `null` hors d'un groupe).
- **Conversation active** : par groupe et par membre, la dernière conversation qu'il a ouverte
  (`social_group.active_chat`, voir `social_group_discuss`) ; par défaut le lobby du groupe.
  C'est celle qu'ouvre l'application quand on touche le groupe : `GET /groups/<id>/chats` la
  marque `"active": true` et `GET /groups` en donne l'identifiant (`active_chat_id`). L'application
  la change avec `PATCH /groups/<id>/active-chat`. Le choix de l'un ne change pas celui des autres.

## API (`/api/social/v1`, clé de portée `social_mobile`, membres du réseau)

| Méthode | Chemin | Corps | Réponse |
|---|---|---|---|
| `GET` | `/groups` | | `{"groups": [...]}` — du plus actif au moins actif, puis par nom |
| `GET` | `/groups/<id>/chats` | | `{"chats": [...]}` — lobby, admin, puis les autres par activité récente ; la conversation active porte `"active": true` |
| `PATCH` | `/groups/<id>/active-chat` | `{"chat_id"}` | `{"active_chat_id"}` ; `404 not_found` si la conversation n'est pas une de celles que le membre voit dans ce groupe, `400 invalid` sans identifiant |
| `POST` | `/groups/<id>/chats` | `{"name"}` | `{"chat"}` ; `403 refused` si le membre n'est pas administrateur, `400 invalid` sans nom |
| `GET` | `/groups/<id>/members` | | `{"members": [{"user_id", "nickname", "role": "admin"\|"member", "is_me", "verified"}]}` ; `403 refused` hors du groupe, `404 not_found` groupe inconnu |
| `POST` | `/groups/<id>/members` | `{"user_id": <id>}` ou `{"nickname": "…"}` | `201 {"invitation_id"}` ; `403 refused` (who_can_invite), `404 not_found` (membre inconnu ou bloqué), `409 already_member` / `already_invited` / `ambiguous` / `refused`, `400 invalid` |

Groupe : `{"id", "name", "description", "member_count", "is_admin", "conversation_count", "unread",
"last_activity", "active_chat_id"}`. Conversation : le résumé de `social_mobile_chat` plus
`group_id` et `group_kind` ; dans `GET /groups/<id>/chats`, plus `active` (vrai pour une seule :
la conversation active du membre). `last_activity` : la plus récente des conversations que le
membre voit. `active_chat_id` : la conversation active du membre dans le groupe (`null` si le
groupe n'a aucune conversation visible pour lui).

## Modération (lot serveur 2)

| Méthode | Chemin | Corps | Réponse |
|---|---|---|---|
| `POST` | `/groups/<id>/chats/<channel_id>/close` | `{"closed": true\|false}` | `200 {"closed"}` : un administrateur du groupe ferme (archive) ou rouvre une conversation du groupe ; `403 refused` pour un simple membre ; `404 not_found` si la conversation n'est pas celle de ce groupe (ou groupe dont on n'est pas membre) ; `400 invalid` si `closed` n'est pas un booléen |
| `DELETE` | `/groups/<id>/members/me` | | `204` : quitte le groupe — le membre sort du groupe, de son administration et de toutes ses conversations (lobby, admin, autres) ; `404 not_found` si on n'en est pas membre |

Une conversation fermée est archivée (`discuss.channel.active = false`) : elle sort de
`GET /groups/<id>/chats`, de `GET /chats` et ne se lit ni ne s'écrit plus (`404`) tant qu'elle
n'est pas rouverte. Le lobby d'un groupe ne se quitte pas par `DELETE /chats/<id>/members/me`
(`400`, voir `social_mobile_chat`) : la porte de sortie est le départ du groupe.
