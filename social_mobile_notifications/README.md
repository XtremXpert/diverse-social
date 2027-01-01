# Social Mobile — Notifications

Écran de notifications de l'application mobile, hors conversation. Réutilise
`club_social_profile.notification` et les hooks de `social_notifications` : il n'y a pas de second
système de notifications, et les mêmes lignes déclenchent la poussée (`social_mobile_push`).

## API (`/api/social/v1`, clé de portée `social_mobile`, membres du réseau)

| Méthode | Chemin | Réponse |
|---|---|---|
| `GET` | `/notifications?before=<id>&limit=30` | `{"items": [{"id", "kind", "text", "author", "created_at", "read"}], "unread": <entier>}` ; `400 invalid` si `before` ou `limit` n'est pas un nombre |
| `POST` | `/notifications/<id>/read` | `204` sans corps ; `404 not_found` si la notification n'est pas la mienne ou n'existe pas |
| `POST` | `/notifications/read_all` | `204` sans corps, idempotent |

- De la plus récente à la plus ancienne (identifiant décroissant) ; `before=<id>` : page suivante
  (notifications d'identifiant plus petit). `limit` : 30 par défaut, 100 au plus. `unread` : total
  des non-lues du membre, indépendant de la pagination.
- `kind` : nature de la notification — `publication` (publication dans mon cercle ou une
  relation), `comment` (commentaire sur ma publication), `reaction` (réaction à ma publication),
  `group_invite` (invitation à un groupe), `meet` (nouvelle rencontre), `message`. Les autres
  types du site (`connection_request`, `vouching_received`…) gardent leur nom.
- `text` : le texte de la notification (`body`), `author` : pseudonyme de l'auteur (jamais son
  vrai nom), `created_at` : ISO 8601, `read` : lue ou non.

Tests : `tests/test_notifications_api.py` (bac à sable Odoo 20, base `ds20_*`).
