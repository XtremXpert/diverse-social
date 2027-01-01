{
    'name': 'Social Mobile — Groupes',
    'version': '20.0.1.1.0',
    'category': 'Social / Communication',
    'summary': "Groupes et leurs conversations dans l'application mobile : lobby, admin, autres",
    'description': """
Niveau « groupe » de la messagerie mobile :

* chaque groupe du réseau social a deux conversations créées avec lui : le **lobby**
  (tous les membres du groupe) et la conversation **admin** (les administrateurs) ;
* ses administrateurs peuvent y créer d'autres conversations, rattachées au même groupe
  et ouvertes aux mêmes membres que le lobby ;
* l'API mobile expose les groupes du membre, les conversations d'un groupe et la création
  d'une conversation dans un groupe ;
* chaque membre a une **conversation active** par groupe (la dernière qu'il a ouverte, à
  défaut le lobby) : l'application y arrive directement quand on touche le groupe, et la
  change par `PATCH /groups/<id>/active-chat`.

Contrat de l'API : README.md.
""",
    'author': 'XtremXpert',
    'license': 'LGPL-3',
    'depends': [
        'social_group_discuss',
        'social_mobile_chat',
    ],
    'data': [],
    'installable': True,
}
