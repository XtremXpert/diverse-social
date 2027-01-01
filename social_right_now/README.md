# Disponible maintenant

Un membre se déclare « disponible » pour une durée bornée. Pendant ce temps, n'importe quel membre peut lui écrire, même sans connexion.

## Fonctionnement

- La page `/right-now` (menu **My Network → Disponible maintenant**) affiche les sessions actives des autres membres.
- On active sa session pour 1 h, 2 h ou 4 h, avec une intention courte (120 caractères au plus). Réactiver relance la session existante : une seule session active par personne.
- On peut couper sa session à tout moment.
- Le tableau exclut soi-même, les personnes bloquées, les profils en mode panique et les profils shadow-bannis.
- « Écrire » ouvre une conversation Discuss. Une conversation nouvelle est liée à la session; une conversation préexistante ne l'est pas.
- Une session active est une exception à la politique de contact de `social_messaging_discuss`.
- À l'expiration, on ne peut plus écrire dans une conversation liée à la session, sauf si une connexion acceptée existe entre les deux membres. Les messages restent en place.
- La page décompte les minutes restantes et se recharge toutes les 60 secondes, sauf pendant une saisie.

## Configuration

Le cron **Right Now: expirer les sessions** tourne toutes les 15 minutes. Il diffuse un événement bus pour les sessions tout juste expirées. La fermeture des conversations ne dépend pas du cron.

## Accès et limites

- Pages réservées au groupe `social_base.group_social_user`. Un membre ne lit que sa propre session.
- Les modérateurs ont tous les droits et le menu back-office **Disponible maintenant**.

## API mobile (`/api/social/v1`, clé de portée `social_mobile`, membres du réseau)

Même table, mêmes sessions que la page du site (`social_right_now.session`).

| Méthode | Chemin | Corps | Réponse |
|---|---|---|---|
| `GET` | `/right-now` | | `{"items": [{"user_id", "nickname", "message", "since", "until"}]}` — sessions actives des membres que je peux voir : moi, mes connexions acceptées, mes cercles (les miens et ceux où je suis rangé), mes relations acceptées ; jamais un membre bloqué, en mode panique ou suspendu |
| `POST` | `/right-now` | `{"message": "…", "hours": 1..48}` | `201` l'élément créé ; `400 invalid` hors bornes ou types faux ; une seule session active par personne (relancer remplace la précédente) |
| `DELETE` | `/right-now` | | `204` sans corps — retire ma session (idempotent) |

La durée libre (`hours`, de 1 à 48) s'ajoute aux durées du site (1 h, 2 h, 4 h). Une session mobile
porte l'intention dans `note` (`message`) et rend `since`/`until` en ISO 8601.

## Dépendances et tests

Dépend de `social_messaging_discuss`, `club_social_profile`, `social_safety`, `social_notifications`
et `social_mobile` (routes `/api/social/v1`). Tests : `social_right_now` (dont `/right-now` de
l'API mobile). Le scénario E2E `tests/e2e/test_30_right_now.py` s'exécute avec `make test-e2e`.
