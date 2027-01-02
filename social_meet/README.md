# Social Meet

Rencontres de l'application mobile : **spontanées** (`kind = now`) et **planifiées**
(`kind = planned`), avec plusieurs participants dans les deux cas.

- Modèle `social_meet.meet` : hôte (éventuellement au nom d'une relation), fenêtre,
  lieu approché (case ≈ 550 m ou Safe Zone), audience (`nearby`, `connections`,
  `circles`, `invited`), places, participants, fil (`channel_id`) et événement enrobé
  (`event_id`, réservé au mode planifié).
- Modèle `social_meet.participant` : hôte et invités, un seul enregistrement par
  membre et par rencontre.
- Cron horaire : les rencontres dont la fenêtre est passée passent à `expired`.

Spécification : `docs/spec-rencontres.md` du dépôt diverse-odoo.

## API (`/api/social/v1`, clé de portée `social_mobile`)

- `GET /meets` (visibles, en cours et à venir), `GET /meets/<id>`, `POST /meets`
  (`kind`, `hours` 1–12, `start` ISO pour `planned`, `latitude`/`longitude` ou
  `safe_zone_id`, `audience`, `seats_max`), `POST /meets/<id>/join|leave|cancel|publish`.
- **Lieu facultatif pour « partant·e ce soir »** : pour `kind=now`, `POST /meets` accepte
  aucun lieu (`location: null` ou clés absentes) — la rencontre est enregistrée sans case ni
  Safe Zone et la réponse n'invente aucun lieu (`cell: null`, `safe_zone: null`). La
  planifiée garde un lieu requis.
- **Demande de rejoindre** : pour `kind=planned` (sauf l'hôte), `POST /meets/<id>/join`
  crée une demande (participant `state=pending`) et répond `201 {"request": true}` ;
  l'hôte accepte `POST /meets/<id>/requests/<user_id>/accept` (inscription, places
  vérifiées) ou refuse `.../decline` (`state=refused`) — `200` avec la rencontre, `403`
  hors de son rôle, `404` demande inconnue. Pour `kind=now`, l'inscription reste directe
  (`200` avec la rencontre).
- **Historique** : `GET /meets/history` → `200 {"items": [{"id", "kind", "title", "when",
  "place", "participants", "i_attended"}]}` — mes rencontres passées (hôte ou participant,
  même parti depuis ; `i_attended` dit si j'y étais inscrit). `title` = nom de l'événement
  (Safe Zone, relation, sinon « Rencontre »), `place` = lieu nommé, sinon ville de l'hôte,
  sinon la case de grille (`lat, lon`), `participants` = pseudonymes des inscrits.
- Les dates ISO 8601 des applications (`2027-01-02T20:00:00Z`) sont acceptées et ramenées
  en UTC naïf.
