# Social Mobile Feed

Publications du club (`social_base.post`) dans l'application mobile, par-dessus `social_base` et
`social_feed`.

## Règles

- **Visibilité** : celle du site (`social_base.post._visibility_domain`) — `public` et `members`
  visibles par tous les membres, `friends` par les connexions acceptées, `private` par l'auteur seul ;
  les publications d'un groupe ne sont vues que par ses membres ; une personne bloquée est masquée.
- **Noms** : toujours le pseudonyme (`_display_name_for_user`), jamais le vrai nom.
- **Texte** : envoyé et rendu en texte brut (aucun HTML interprété), 5000 caractères au plus pour une
  publication ou un commentaire.
- **Photos** : une seule photo par publication. Le type vient du contenu (jamais du nom) ; JPEG, PNG
  ou WebP sont acceptés, réécrits sans métadonnées (orientation EXIF appliquée, 4096 px au plus) comme
  les photos des conversations. SVG, HTML, JavaScript et XML sont refusés. Ce module ne dépend pas de
  `social_messaging_discuss` : la politique de photo y est recopiée pour rester sur l'ancien pin.
- **Réactions** : mêmes types que le site (`like`, `love`, `laugh`, `wow`, `sad`, `angry`,
  `celebrate`, `support`), une seule par membre : réagir deux fois au même type la retire, un autre
  type la remplace.
- **Commentaires** : à plat sur la publication (le `parent_id` est rendu pour les versions suivantes).
  L'auteur du commentaire, l'auteur de la publication ou un administrateur peut le retirer.
- L'auteur (ou un administrateur du réseau) peut retirer sa publication.

## API (`/api/social/v1`, clé de portée `social_mobile`, membres du réseau)

| Méthode | Chemin | Corps / paramètres | Réponse |
|---|---|---|---|
| `GET` | `/posts` | `limit` (20, 50 max), `offset`, `intent` (code d'intention), `group` (id de groupe) | `{"posts": [...]}`, de la plus récente à la plus ancienne ; `400 invalid` si l'intention est inconnue |
| `POST` | `/posts` | `{"body", "intent"?, "group_id"?, "visibility"?, "data"?, "name"?}` : texte, intention (`party`, `seeking`, `share`, `question`), groupe (ses membres seulement ; `null` = publication du club), visibilité (`members` par défaut), photo en base64 | `201 {"post"}` ; `400 invalid` (intention inconnue), `403 refused` (vide, trop long, type refusé, photo illisible, pas membre du groupe), `404 not_found` (groupe inconnu) |
| `DELETE` | `/posts/<id>` | | `{"deleted": true}` ; `403` si ce n'est pas la sienne |
| `POST` | `/posts/<id>/react` | `{"type": "like"}` | `{"post"}` |
| `GET` | `/posts/<id>/comments` | | `{"comments": [...]}` du plus ancien au plus récent |
| `POST` | `/posts/<id>/comments` | `{"body"}` | `201 {"comment"}` |
| `DELETE` | `/posts/<id>/comments/<cid>` | | `{"deleted": true}` |
| `GET` | `/posts/<id>/attachments/<att_id>` | `thumb=1` : miniature JPEG de 512 px au plus | Contenu de la photo (`Content-Type` d'origine) |

Publication : `{"id", "body", "author_user_id", "author_name", "author", "created_at", "intent",
"group_id", "is_mine", "date", "visibility", "like_count", "comment_count", "my_reaction",
"attachments"}` où `author` est le pseudonyme (comme `author_name`), `created_at` l'ISO de
création (comme `date`), `intent` le code de la catégorie d'intention ou `null`, `group_id`
l'identifiant du groupe ou `null` (publication du club), et `attachments` vaut
`[{"id", "name", "mimetype", "size", "is_image"}]` (photos seulement).

Intentions : catégories prédéfinies de `social_post_categories` (`data/intent_categories.xml`,
noupdate) — `party` (« Soirée »), `seeking` (« Recherche »), `share` (« Partage »), `question`
(« Question »). Le club peut les renommer dans le back-office ; le code reste stable. Une
publication de groupe n'est visible que de ses membres (règle `_visibility_domain` de
`social_base`) ; le filtre `?group=` ne montre jamais un groupe dont on n'est pas membre.
Commentaire : `{"id", "body", "author_user_id", "author_name", "is_mine", "date", "parent_id",
"like_count", "my_reaction"}`.
Une publication invisible pour le membre (ou qui n'existe pas) répond `404`, sans dire laquelle.
