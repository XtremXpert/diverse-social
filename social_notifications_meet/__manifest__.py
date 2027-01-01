{
    'name': 'Social Notifications — Rencontres',
    'version': '20.0.1.0.0',
    'category': 'Social',
    'summary': "Notification in-app d'une nouvelle rencontre (social_meet + social_notifications)",
    'description': """Pont entre ``social_meet`` et ``social_notifications`` : installé seulement quand les
deux le sont (``auto_install``).

* une rencontre créée (spontanée ou planifiée) déclenche une notification in-app de type
  ``meet_new`` aux membres de son audience qui peuvent la voir (connexions acceptées, cercles,
  relations acceptées, participants ; audience « members » : tout le réseau), jamais l'hôte ;
* corrige la visibilité d'une rencontre d'audience « connections » (``_check_social_access``
  cherchait ``requester_id`` / ``addressee_id``, champs inexistants sur
  ``club_social_profile.connection`` : ce sont ``user_id`` et ``connected_user_id``).

Le type ``meet_new`` et sa nature mobile ``meet`` sont définis dans ``social_notifications`` ;
``social_mobile_push`` en fait une notification « Nouvelle rencontre ».
""",
    'author': 'XtremXpert',
    'license': 'LGPL-3',
    'depends': [
        'social_notifications',
        'social_meet',
    ],
    'data': [],
    'installable': True,
    'auto_install': True,
}
