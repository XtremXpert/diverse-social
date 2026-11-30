{
    'name': 'Website Blog — Accès restreint',
    'summary': 'Limite la visibilité d\'un blog à des utilisateurs Odoo spécifiques',
    'version': '20.0.2.1.0',
    'category': 'Website',
    'depends': ['website_blog', 'club_social_profile'],
    'data': [
        'views/blog_blog_views.xml',
        'views/website_blog_templates.xml',
    ],
    'installable': True,
    'author': 'XtremXpert',
    'license': 'LGPL-3',
}
