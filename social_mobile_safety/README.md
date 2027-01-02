# Social Mobile — Sécurité

Blocage symétrique et signalement dans l'API mobile (`/api/social/v1`). Préfixe et clé de portée
`social_mobile` comme les autres routes mobiles ; membres du réseau seulement (`403 not_member`).
Le blocage réutilise `social_safety.block` (le mécanisme du site, `is_blocked` dans les deux sens) ;
le signalement est enregistré dans `club_social_moderation.report`.

## API

| Méthode | Chemin | Corps | Réponse |
|---|---|---|---|
| `POST` | `/block` | `{"user_id": <id>}` | `200 {"blocked": true, "user_id"}` ; `400` identifiant invalide ou soi-même ; `404` membre inconnu. Idempotent |
| `DELETE` | `/block` | `{"user_id": <id>}` | `200 {"blocked": false, "user_id"}`. Idempotent |
| `GET` | `/blocks` | | `200 {"blocks": [{"user_id", "nickname", "created_at"}]}` : les membres **que j'ai bloqués** (jamais ceux qui m'ont bloqué) |
| `POST` | `/report` | `{"user_id", "context", "reason", "message", "res_id"}` | `201 {"id"}` ; `409 already_reported` si ce membre a déjà signalé le même objet ; `400` contexte ou champ invalide ; `404` membre inconnu |

### Blocage symétrique et immédiat

Bloquer un membre retire aussitôt les deux membres l'un de la vue de l'autre, sans rien dire à
l'autre (le bloqué ne voit aucun changement, sauf qu'il ne trouve plus l'autre) :

- `/nearby` (grille), `/members?q`, `/members/<id>` (`404`), `/right-now` ;
- `POST /chats` à deux : `403` dans les deux sens ; un message dans une conversation à deux
  existante est refusé (`403`) ;
- `/meets` : la rencontre de l'autre n'apparaît plus et ne peut plus être rejointe (`404`).

Débloquer rétablit tout immédiatement. Les conversations à deux portent `"blocked": true` dans
la liste `/chats` et la fiche de conversation (voir `social_mobile_chat`) pour que l'application
propose « Débloquer ».

### Signalement

Contexte (`context`) : `profile`, `chat`, `nearby`, `meet`, `post`.

- `profile`, `nearby` : le signalement porte sur le profil du membre visé
  (`club_social_profile.profile`).
- `post` : `res_id` = identifiant de la publication (`social_base.post`).
- `chat` : `res_id` = identifiant de la conversation (`discuss.channel`).
- `meet` : `res_id` = identifiant de la rencontre (`social_meet.meet`).

`reason` : une des valeurs de `club_social_moderation.report.reason` (`spam`, `harcelement`,
`contenu_inapproprie`, `mineurs`, `autre`) ; un texte libre est classé `autre` et conservé, avec
`message`, dans le détail (`description`). Le membre visé est enregistré dans
`reported_user_id` et le contexte dans `context` (colonnes de la liste des signalements au
backoffice). Le signalement est **anonyme pour le signalé** : aucune notification, et chacun ne
lit que ses propres signalements.
