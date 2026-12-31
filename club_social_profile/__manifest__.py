{
    'name': 'Club Social Profile',
    'version': '20.0.2.0.0',
    'category': 'Social',
    'summary': 'Member profiles, connections, and notifications for private clubs',
    'author': 'XtremXpert',
    'license': 'LGPL-3',
    'depends': [
        'social_base',
        'portal',
        'website',
    ],
    'data': [
        'security/ir.access.csv',
        'data/profile_data.xml',
        'data/website_menu.xml',
        'views/profile_views.xml',
        'views/portal_profile_public.xml',
        'views/portal_profile_edit.xml',
        'views/portal_dashboard.xml',
        'views/portal_discover.xml',
        'views/portal_connections.xml',
        'data/portal_entry_data.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'club_social_profile/static/src/js/profile_image_preview.js',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
