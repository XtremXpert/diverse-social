{
    'name': 'Social Calling — Discuss',
    'version': '20.0.1.2.1',
    'category': 'Social / Communication',
    'summary': "Appels entre membres par Discuss natif (WebRTC)",
    'author': 'XtremXpert',
    'license': 'LGPL-3',
    'depends': [
        'social_calling',        # plomberie partagée : incoming_call.js, bus
        'mail',
        'club_social_profile',   # vue profil portail (point d'injection bouton)
    ],
    'data': [
        'data/ice_servers.xml',
        'views/call_button.xml',
    ],
    'assets': {
        # Les deux scripts touchent au service d'appel `@mail/discuss/call/common/rtc_service`
        # et au Store Discuss : ils vont dans `mail.assets_public` (la page Discuss des membres,
        # /discuss/channel/<id>) et non dans `web.assets_frontend`, qui ne porte ni le service
        # d'appel ni le store — chargés là, ils échouaient (« unmet dependencies ») sur toutes
        # les pages publiques du site (visites de portail, tests dms).
        'mail.assets_public': [
            'social_calling_discuss/static/src/js/rtc_frontend_patch.js',
            'social_calling_discuss/static/src/js/call_end_alone.js',
        ],
        'web.assets_backend': [
            'social_calling_discuss/static/src/js/call_end_alone.js',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
