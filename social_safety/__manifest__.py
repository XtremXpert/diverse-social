{
    'name': 'Social Safety',
    'version': '20.0.2.1.0',
    'category': 'Social',
    'summary': 'Block, mute, panic mode + share-lockdown on sensitive paths '
               '(quick-exit/camouflage extrait dans social_safety_quick_exit)',
    'author': 'XtremXpert',
    'license': 'LGPL-3',
    'depends': [
        'club_social_profile',
        'social_discovery',
        'portal',
    ],
    'data': [
        'security/ir.access.csv',
        'data/cron.xml',
        'data/website_menu.xml',
        'views/block_views.xml',
        'views/mute_views.xml',
        'views/menus.xml',
        'views/portal_safety.xml',
        'views/portal_share_lockdown.xml',
        'data/portal_entry_data.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
