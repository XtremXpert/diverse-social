# Social Mobile — Cercles personnels

« Mes relations » : cercles personnels nommés du membre, dans l'API mobile (`/api/social/v1`).
Même objet que `social_circles.circle` (aucun nouvel objet) : chaque cercle personnel porte un
type de cercle privé (`social_circles.circle_type.owner_user_id` = le membre), invisible des
autres. La personne rangée n'est ni avertie ni consultée, et le cercle reste visible de son
propriétaire seul (portail `/my/circles` compris).

Un cercle personnel ne donne aucun droit de visibilité à la personne rangée : il ne compte ni
pour `detailed_visibility` (`circles` / `specific`), ni pour les disponibilités des autres, ni
dans les cercles des autres sur le portail. Il compte pour le réglage de discrétion
`grid_visibility = circle` (les membres de mes cercles me voient dans la grille) et pour la
politique de contact de la messagerie (règle du cercle partagé, inchangée).

## API

| Méthode | Chemin | Corps | Réponse |
|---|---|---|---|
| `GET` | `/relation-types` | | `200 {"items": [{"id", "name", "description", "member_count"}]}` : mes cercles (du plus ancien au plus récent) |
| `POST` | `/relation-types` | `{"name", "description"?}` | `201 {"id"}` ; `400` nom vide ou trop long (60 caractères), description de plus de 500 ; `409 already_exists` si un de mes cercles porte déjà ce nom |
| `DELETE` | `/relation-types/<id>` | | `204` (le type personnel s'en va avec le cercle) ; `404` si ce n'est pas mon cercle |
| `POST` | `/relation-types/<id>/members` | `{"user_id": <id>}` | `201 {"id", "member_count"}` : rangement direct, sans consentement ; idempotent ; `400` soi-même ou identifiant invalide ; `404` membre inconnu ou bloqué, ou cercle d'un autre |
| `DELETE` | `/relation-types/<id>/members/<user_id>` | | `204` ; `404` si la personne n'est pas dans ce cercle (ou cercle d'un autre) |

Les libellés de type de cercle restent ceux du catalogue du club sur le portail `/my/circles` :
les types personnels des autres membres ne sont jamais proposés et ne peuvent pas servir à créer
un cercle. Le portail garde ses règles (invitation pour ajouter une connexion à un cercle du
catalogue, administration réservée aux rôles du club).
