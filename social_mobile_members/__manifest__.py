{
    'name': 'Social Mobile — Membres',
    'version': '20.0.1.0.0',
    'category': 'Social / Communication',
    'summary': "Recherche de membres et fiche profil dans l'application mobile",
    'description': """Recherche de personnes et fiche d'un membre pour l'application mobile :

* ``GET /api/social/v1/members?q=...&limit=20`` — recherche par pseudonyme, sans position,
  sans les membres bloqués ni les profils invisibles ; dit si la personne est une relation ;
* ``GET /api/social/v1/members/<user_id>`` — fiche : pseudonyme, membre depuis, invité·e par
  (parrain), vérifié (âge adulte confirmé), rencontres honorées, profil libertin (statut, rôle,
  expérience, ce que je cherche) et biographie, photo, possibilité d'écrire, blocage.

Réutilise ``social_search.search_service.member_profiles`` pour la recherche, la politique de
contact de ``social_messaging_discuss`` pour ``can_message`` et ``social_meet`` (s'il est
installé) pour ``meets_honored``. Contrat : README.md.
""",
    'author': 'XtremXpert',
    'license': 'LGPL-3',
    'depends': [
        'social_mobile',
        'social_search',
        'social_relation',
        'social_reputation',
        'social_safety',
        'social_circles',
        'social_messaging_discuss',
    ],
    'data': [],
    'installable': True,
}
