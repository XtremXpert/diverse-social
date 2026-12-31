# Groupes — conversations Discuss

Chaque groupe (`social_group`) a **plusieurs conversations** Discuss, rattachées au même groupe
(`discuss.channel.social_group_id` + `social_group_kind`) :

| Type (`social_group_kind`) | Nom | Membres |
|---|---|---|
| `lobby` | le nom du groupe | tous les membres actifs du groupe |
| `admin` | « Admin — &lt;nom du groupe&gt; » | les administrateurs du groupe |
| `other` | le nom choisi à la création | tous les membres actifs du groupe (comme le lobby) |

Règles :

- **À la création d'un groupe**, deux conversations sont créées tout de suite : le lobby et la
  conversation des administrateurs (les deux si le groupe a des membres et des administrateurs ;
  chacune arrive dès qu'elle a quelqu'un à mettre dedans).
- **Les membres suivent le groupe** : qui rejoint ou quitte le groupe entre ou sort du lobby et des
  autres conversations ; qui devient ou cesse d'être administrateur entre ou sort de l'admin.
- **Renommer le groupe** renomme le lobby et l'admin ; une conversation créée par un administrateur
  garde son nom à elle.
- **Créer une autre conversation** : `group._create_conversation(name)`, réservée aux
  administrateurs du groupe qui en sont membres (`AccessError` sinon), nom obligatoire, unique
  dans le groupe (comparaison sans égard à la casse), 80 caractères au plus. Elle naît avec tous
  les membres actifs du groupe. Aucune API ne crée de conversation `admin` : il y en a une par
  groupe.
- **Ordre d'affichage** : `group._ordered_conversations()` — le lobby, puis l'admin, puis les
  autres, de la plus active à la moins active (`last_interest_dt`, à défaut la date de création).
- **Suppression du groupe** : ses conversations restent (historique) mais perdent tous leurs
  membres.
- La page du groupe sur le portail garde « Conversation du groupe » : `group.channel_id` est
  maintenant calculé et désigne le lobby (`lobby_channel_id`).
- L'application mobile les liste avec les autres conversations (`social_mobile_chat`, `kind:
  "group"`) et par groupe dans `social_mobile_group`.

## Montée de version 20.0.2.0.0 (groupes existants)

`social_group.group.channel_id` (many2one, un seul canal par groupe) n'est plus stocké. La
migration (`migrations/20.0.2.0.0/post-migrate.py`) relit la colonne encore présente, en fait le
lobby du groupe — même canal, mêmes membres, aucun message déplacé — puis crée la conversation des
administrateurs des groupes qui en ont. Un groupe sans aucun membre ni administrateur n'a aucune
conversation jusqu'à ce qu'il en reçoive.
