# Social Notifications — Rencontres

Pont entre `social_meet` et `social_notifications`, installé automatiquement quand les deux le
sont (`auto_install`).

- Une rencontre créée (spontanée ou planifiée) déclenche une **notification in-app** de type
  `meet_new` aux membres de son audience qui peuvent la voir — connexions acceptées (`connections`),
  membres des cercles de l'hôte (`circles`), participants (`invited`), membres qui partagent leur
  zone (`nearby`), tout le réseau (`members`) — jamais l'hôte. Texte : « Une nouvelle rencontre est
  proposée. ». `social_mobile_push` en tire la poussée neutre « Nouvelle rencontre » (`kind: meet`).
- Corrige `social_meet.meet._check_social_access` pour l'audience `connections` :
  `club_social_profile.connection` porte `user_id` / `connected_user_id`, pas `requester_id` /
  `addressee_id`.

Le type `meet_new` et la nature mobile `meet` sont définis dans `social_notifications`
(`MOBILE_KINDS`). Tests : `tests/test_meet_notifications.py`.
