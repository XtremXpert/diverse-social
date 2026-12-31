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
- Les conversations d'un groupe restent des conversations ordinaires de l'API chat : `/chats`,
  `/chats/<id>/messages`, etc. fonctionnent dessus, et leur résumé porte `group_id` et
  `group_kind` (`lobby` | `admin` | `other`, `null` hors d'un groupe).

## API (`/api/social/v1`, clé de portée `social_mobile`, membres du réseau)

| Méthode | Chemin | Corps | Réponse |
|---|---|---|---|
| `GET` | `/groups` | | `{"groups": [...]}` — du plus actif au moins actif, puis par nom |
| `GET` | `/groups/<id>/chats` | | `{"chats": [...]}` — lobby, admin, puis les autres par activité récente |
| `POST` | `/groups/<id>/chats` | `{"name"}` | `{"chat"}` ; `403 refused` si le membre n'est pas administrateur, `400 invalid` sans nom |

Groupe : `{"id", "name", "description", "member_count", "is_admin", "conversation_count", "unread",
"last_activity"}`. Conversation : le résumé de `social_mobile_chat` plus `group_id` et
`group_kind`. `last_activity` : la plus récente des conversations que le membre voit.
