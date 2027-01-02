# Social Mobile — Membres

Recherche de personnes et fiche d'un membre pour l'application mobile. S'appuie sur
`social_search.search_service.member_profiles` (visibilité et blocage), sur la politique de
contact de `social_messaging_discuss` (`can_message`) et sur `social_meet` s'il est installé
(`meets_honored`).

## API (`/api/social/v1`, clé de portée `social_mobile`, membres du réseau)

| Méthode | Chemin | Réponse |
|---|---|---|
| `GET` | `/members?q=<texte>&limit=20` | `{"members": [{"user_id", "nickname", "avatar_url", "verified", "member_since", "statut", "is_relation"}]}` ; `400 invalid` si `limit` n'est pas un nombre |
| `GET` | `/members/<user_id>` | fiche ci-dessous ; `404 not_found` si bloqué, invisible ou inconnu |

### Recherche (`GET /members`)

- Cherche sur le **pseudonyme** (`stealth_name`, ou le nom du compte quand il n'y a pas de
  pseudonyme) — jamais sur la biographie, la ville ni le courriel.
- Ne montre que les profils visibles par l'appelant : `visibility = members`, ou connexion
  acceptée. Un membre bloqué (dans un sens ou l'autre) est exclu.
- **Jamais de position.** `limit` : 20 par défaut, 50 au plus. `q` vide : tous les profils visibles.
- `is_relation` : vrai si le membre fait partie d'une de mes relations acceptées (`social_relation`).
- `verified` : année de naissance d'adulte confirmée (`club_social_profile.profile.age_verified`).
- `avatar_url` : `GET /api/social/v1/users/<user_id>/photo` (absolue) s'il y a une photo, `null` sinon.
- `statut` : champ du profil libertin s'il existe (lot « profil libertin »), `null` pour l'instant.

### Fiche (`GET /members/<user_id>`)

```json
{"user_id": 12, "nickname": "Loup", "member_since": "2026-11-01T14:02:11+00:00",
 "invited_by": "Admin", "verified": true, "meets_honored": 2,
 "statut": null, "role": null, "experience": null, "looking_for": null,
 "bio": "…", "avatar_url": null, "can_message": false, "blocked": false}
```

- `invited_by` : pseudonyme du parrain actif (premier parrainage), `null` sinon.
- `verified` : année de naissance d'adulte confirmée.
- `meets_honored` : rencontres terminées, non annulées, auxquelles le membre a participé (hôte ou
  invité) — zéro si `social_meet` n'est pas installé.
- `statut`, `role`, `experience`, `looking_for`, `partner_required` : profil libertin (lot serveur 2 —
  voir `social_mobile/README.md`) ; `null` quand le champ n'existe pas ou n'est pas renseigné.
- `avatar_url` : photo voilée (`…/photo?veiled=1`) dans la recherche ; sur la fiche, photo nette
  seulement pour le demandeur dont la demande de photo a été acceptée (ou pour soi-même), voilée sinon.
- `can_message` : la politique de contact de la messagerie autorise une conversation
  (connexion, groupe ou cercle commun, disponibilité, ou conversation déjà existante).
- `404` si le membre est bloqué (dans un sens ou l'autre), banni, invisible (discrétion), ou si son
  profil n'est pas visible de l'appelant (`visibility = connections` sans connexion acceptée).

Tests : `tests/test_members.py` (bac à sable Odoo 20, base `ds20_*`).
