{
    'name': 'Social Mobile — Notifications',
    'version': '20.0.1.0.0',
    'category': 'Social / Communication',
    'summary': "Écran de notifications de l'application mobile (liste, non-lues, marquage lu)",
    'description': """Notifications hors conversation dans l'application mobile :

* ``GET /api/social/v1/notifications?before=<id>&limit=30`` — les notifications in-app du membre
  (publication, commentaire, réaction, invitation à un groupe, rencontre, message, parrainage…)
  de la plus récente à la plus ancienne, avec le nombre de non-lues ;
* ``POST /api/social/v1/notifications/<id>/read`` et ``POST /api/social/v1/notifications/read_all``
  — marquage lu (204).

Réutilise ``club_social_profile.notification`` et les hooks de ``social_notifications`` : il n'y
a pas de second système de notifications. Les mêmes lignes déclenchent la poussée
(``social_mobile_push``). Contrat : README.md.
""",
    'author': 'XtremXpert',
    'license': 'LGPL-3',
    'depends': [
        'social_mobile',
        'social_notifications',
    ],
    'data': [],
    'installable': True,
}
