{
    'name': 'Social Calling — Discuss',
    'version': '20.0.1.3.0',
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
        # call_end_alone.js importe `@mail/discuss/call/common/rtc_service` et le Store
        # Discuss : il va dans `mail.assets_public` (la page Discuss des membres,
        # /discuss/channel/<id>) et non dans `web.assets_frontend`, qui ne porte ni le
        # service d'appel ni le store — chargé là, il échouait (« unmet dependencies »)
        # sur toutes les pages publiques du site (visites de portail, tests dms).
        'mail.assets_public': [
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
