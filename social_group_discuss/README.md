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

## Conversation active d'un membre dans un groupe

Chaque membre a, **par groupe**, une conversation active (`social_group.active_chat` : une ligne
par groupe et par membre, `channel_id` sur la conversation) — celle où l'application arrive quand
on touche le groupe. Elle se lit et s'écrit par `group._active_conversation(user)` et
`group._set_active_conversation(user, channel)` :

- **Défaut** : le lobby du groupe (aucune ligne tant que le membre n'a rien choisi). À défaut de
  lobby, la première conversation qu'il voit. Un groupe sans conversation visible n'a rien.
- **`_set_active_conversation`** refuse (`AccessError`) une conversation que le membre ne voit pas
  dans ce groupe — conversation d'un autre groupe, conversation `admin` pour qui n'est pas
  administrateur. Choisir deux fois met la même ligne à jour, sans en créer une seconde.
- **Repli à la lecture** : une conversation mémorisée qui n'est plus visible du membre (il l'a
  quittée, il n'est plus administrateur) est ignorée et la conversation active redevient le lobby.
  La ligne n'est pas supprimée pour autant : elle sert de nouveau si le membre y revient.
- **Suppression du groupe** (ou de la conversation) : la ligne part avec (`ondelete cascade`).
- Une ligne ne peut pointer que sur une conversation du groupe (`@api.constrains`).

## Montée de version 20.0.2.0.0 (groupes existants)

`social_group.group.channel_id` (many2one, un seul canal par groupe) n'est plus stocké. La
migration (`migrations/20.0.2.0.0/post-migrate.py`) relit la colonne encore présente, en fait le
lobby du groupe — même canal, mêmes membres, aucun message déplacé — puis crée la conversation des
administrateurs des groupes qui en ont. Un groupe sans aucun membre ni administrateur n'a aucune
conversation jusqu'à ce qu'il en reçoive.
