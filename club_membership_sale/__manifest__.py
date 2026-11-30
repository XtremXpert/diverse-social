{
    'name': 'Club — Sale-driven memberships',
    'version': '20.0.1.0.0',
    'category': 'Club',
    'summary': "Automatic membership activation on order confirmation and payment",
    'author': 'XtremXpert',
    'license': 'LGPL-3',
    'depends': [
        'club_membership',
        'sale',
    ],
    'data': [
        'data/membership_product_data.xml',
        'views/product_template_views.xml',
        'views/sale_order_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
