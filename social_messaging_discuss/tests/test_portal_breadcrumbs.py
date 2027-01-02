"""`breadcrumbs_searchbar` ne se pose pas par un t-set dans le corps d'un t-call.

En Odoo 20 le corps d'un t-call a sa propre portee : un t-set dans le corps
n'est pas vu par le gabarit appele (`portal.portal_layout`), qui rend alors son
propre fil d'Ariane. La variable se passe en attribut du t-call, comme le coeur
(`addons/account/views/account_portal_templates.xml`).
"""
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'social_messaging_discuss')
class TestPortalBreadcrumbsSearchbar(TransactionCase):

    def test_no_breadcrumbs_searchbar_set_in_body(self):
        views = self.env['ir.ui.view'].sudo().search([
            ('key', '=like', 'social_messaging_discuss.%'),
        ])
        offenders = [
            view.key for view in views
            if 't-set="breadcrumbs_searchbar"' in (view.arch or '')
        ]
        self.assertEqual(offenders, [])
