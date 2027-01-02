"""Barre de titre des pages portail de club_membership_website (Odoo 20).

En Odoo 20 le corps d'un t-call a sa propre portée : un `t-set` dans le corps
ne remonte pas au gabarit appelé, donc `portal.portal_layout` ne voit pas
`breadcrumbs_searchbar` et rend son propre fil d'Ariane, pendant que le
`portal_searchbar` du corps, lui, le voit et affiche le fil d'Ariane à la place
du titre. La variable se passe en attribut du t-call, comme le cœur
(`addons/account/views/account_portal_templates.xml`).
"""
import re

from odoo.tests import HttpCase, new_test_user, tagged


def _searchbar_titles(html):
    """Les titres rendus par portal.portal_searchbar (branche t-else)."""
    return re.findall(r'<span class="navbar-brand[^"]*">([^<]*)</span>', html)


@tagged('post_install', '-at_install', 'club_membership_website')
class TestPortalBreadcrumbsSearchbar(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.member = new_test_user(
            cls.env, login='cmw_pb_member', password='cmw_pb_member_pw',
            groups='base.group_portal,social_base.group_social_user',
        )

    def test_my_memberships_searchbar_renders_title(self):
        self.authenticate('cmw_pb_member', 'cmw_pb_member_pw')
        resp = self.url_open('/my/membership')
        self.assertEqual(resp.status_code, 200)
        html = resp.text
        self.assertEqual(_searchbar_titles(html), ['Mes adhésions'])
        self.assertNotIn('o_portal_submenu', html)

    def test_no_breadcrumbs_searchbar_set_in_body(self):
        """`breadcrumbs_searchbar` ne se pose pas par un t-set dans le corps."""
        views = self.env['ir.ui.view'].sudo().search([
            ('key', '=like', 'club_membership_website.%'),
        ])
        offenders = [
            view.key for view in views
            if 't-set="breadcrumbs_searchbar"' in (view.arch or '')
        ]
        self.assertEqual(offenders, [])
