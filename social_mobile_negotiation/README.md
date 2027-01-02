# Social Mobile — Negotiation

Fiche « désirs et limites » du membre dans l'API mobile (`/api/social/v1`, clé de portée
`social_mobile`, membres du réseau), par-dessus `social_negotiation`.

## Règles

- **Une fiche par membre**, créée à la demande : un `social_negotiation.negotiation` personnel
  (initiateur = le membre, sans partenaire). Elle n'apparaît pas dans la liste du portail
  `/my/negotiations`, qui garde les documents à deux.
- **Quatre listes** portées par les catégories d'éléments du document : limites dures
  (`hard_limit`), limites douces (`soft_limit`), hors de la table (`off_table`), désirs
  (`desire`). Le champ `relationship_status` porte la situation décrite par le membre.
- **Chaque enregistrement est une nouvelle version datée** : `version` augmente et `updated_at`
  (le `write_date` de la fiche) change. Un `POST` sans une clé laisse cette clé telle quelle.
- **Partage dans une conversation** : `POST /negotiation/share` poste un message dans le canal
  (résumé de la fiche, « visible sur accord mutuel ») et pose le partage (`pending`). La fiche
  n'est lisible dans la conversation qu'après que l'autre membre a accepté la réception
  (`/negotiation/shared/<id>/accept`). Le partageur ne s'accepte pas lui-même ; un tiers ne lit
  rien (404).
- **Noms** : toujours le pseudonyme (`_display_name_for_user`).

## API (`/api/social/v1`)

| Méthode | Chemin | Corps / paramètres | Réponse |
|---|---|---|---|
| `GET` | `/negotiation` | | `200` la fiche du membre (créée à la demande) |
| `POST` | `/negotiation` | `{"relationship_status"?, "boundaries"?: {"hard"?, "soft"?, "off_table"?}, "desires"?}` | `200` la fiche enregistrée ; `400 invalid` (liste de textes attendue, clé de limite inconnue) |
| `POST` | `/negotiation/share` | `{"channel_id"}` | `201 {"id", "negotiation_id", "channel_id", "state", "message_id"}` ; `404` hors de la conversation |
| `POST` | `/negotiation/shared/<negotiation_id>/accept` | | `200` le partage (`state: "accepted"`) ; `404` aucune demande en attente |
| `GET` | `/negotiation/shared?channel_id=` | | `200` la fiche partagée + `shared_by` ; `403 pending` avant l'accord ; `404` aucun partage ou hors de la conversation |

Fiche : `{"id", "relationship_status", "boundaries": {"hard": [...], "soft": [...],
"off_table": [...]}, "desires": [...], "updated_at", "shared_with": [{"user_id", "nickname",
"accepted"}]}` — `shared_with` liste les membres des conversations où la fiche a été partagée,
avec `accepted: true` pour celui qui a accepté la réception.

La fiche partagée (`GET /negotiation/shared`) a la même forme, plus `shared_by` =
`{"user_id", "nickname"}` et `share_id`.
