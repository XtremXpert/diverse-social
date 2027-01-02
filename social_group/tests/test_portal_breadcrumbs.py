"""Barre de titre des pages portail de social_group (Odoo 20).

En Odoo 20 le corps d'un t-call a sa propre portée : un `t-set` dans le corps
ne remonte pas au gabarit appelé, donc `portal.portal_layout` ne voit pas
`breadcrumbs_searchbar` et rend son propre fil d'Ariane, pendant que le
`portal_searchbar` du corps, lui, le voit et affiche le fil d'Ariane à la place
du titre. La variable se passe en attribut du t-call, comme le cœur
(`addons/account/views/account_portal_templates.xml`).
"""
import re

from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged


def _searchbar_titles(html):
    """Les titres rendus par portal.portal_searchbar (branche t-else)."""
    return re.findall(r'<span class="navbar-brand[^"]*">([^<]*)</span>', html)


@tagged('post_install', '-at_install', 'social_group')
class TestPortalBreadcrumbsSearchbar(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.member = new_test_user(
            cls.env, login='sg_pb_member', password='sg_pb_member_pw',
            groups='base.group_portal,social_base.group_social_user',
        )

    def test_group_list_searchbar_renders_title(self):
        self.authenticate('sg_pb_member', 'sg_pb_member_pw')
        resp = self.url_open('/groups')
        self.assertEqual(resp.status_code, 200)
        html = resp.text
        self.assertEqual(_searchbar_titles(html), ['Groupes de la communauté'])
        self.assertNotIn('o_portal_submenu', html)

    def test_no_breadcrumbs_searchbar_set_in_body(self):
        """`breadcrumbs_searchbar` ne se pose pas par un t-set dans le corps."""
        views = self.env['ir.ui.view'].sudo().search([
            ('key', '=like', 'social_group.%'),
        ])
        offenders = [
            view.key for view in views
            if 't-set="breadcrumbs_searchbar"' in (view.arch or '')
        ]
        self.assertEqual(offenders, [])
