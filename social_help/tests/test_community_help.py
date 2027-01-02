from odoo.tests import HttpCase, tagged


import re


def _page_title(html):
    """Le contenu de la balise <title> de la page rendue."""
    match = re.search(r'<title>(.*?)</title>', html, re.S)
    return match.group(1).strip() if match else ''


@tagged('post_install', '-at_install', 'social_help')
class TestCommunityHelp(HttpCase):

    def setUp(self):
        super().setUp()
        self.Param = self.env['ir.config_parameter'].sudo()

    def test_route_is_public(self):
        # Le portail sert le français par défaut (diverse_club_social) : la
        # charte s'affiche en français pour un visiteur sans choix de langue.
        response = self.url_open('/community/help')
        self.assertEqual(response.status_code, 200)
        body = response.text
        self.assertIn('Comment publier?', body)
        self.assertIn('Comment signaler une publication problématique?', body)
        self.assertIn('Charte communautaire', body)

    def test_default_charter_placeholder_renders_when_unset(self):
        self.Param.set_str('social_help.charter_html', '')
        response = self.url_open('/community/help')
        self.assertEqual(response.status_code, 200)
        self.assertIn('No community charter has been configured', response.text)

    def test_charter_override_is_rendered_as_html(self):
        self.Param.set_str(
            'social_help.charter_html',
            '<p class="custom-charter">Welcome neighbours.</p>',
        )
        response = self.url_open('/community/help')
        self.assertEqual(response.status_code, 200)
        self.assertIn('class="custom-charter"', response.text)
        self.assertIn('Welcome neighbours.', response.text)

    def test_community_name_appears_in_heading(self):
        self.Param.set_str('social_help.community_name', 'TestCommunity-XYZ')
        response = self.url_open('/community/help')
        self.assertIn('TestCommunity-XYZ', response.text)

    def test_page_title_is_rendered(self):
        """Le titre de l'onglet vient d'`additional_title` (Odoo 20 : le corps
        d'un t-call a sa propre portée, un t-set n'y remonte pas)."""
        response = self.url_open('/community/help')
        self.assertEqual(response.status_code, 200)
        title = _page_title(response.text)
        self.assertTrue(title.startswith('Aide &amp; charte | '), title)

    def test_page_has_no_breadcrumb(self):
        """`no_breadcrumbs` doit être passé en attribut du t-call de
        portal_layout pour que le fil d'Ariane disparaisse."""
        response = self.url_open('/community/help')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('o_portal_submenu', response.text)
