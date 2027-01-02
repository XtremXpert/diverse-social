"""Titres des pages portail de event_portal_create (additional_title, Odoo 20).

Le corps d'un t-call a sa propre portée : un t-set dans le corps ne remonte pas
au gabarit appelé. Le titre se passe en attribut du t-call de portal_layout
(status.translate), ou par un t-set avant le t-call pour un titre dynamique.
"""
import re

from odoo.tests import HttpCase, new_test_user, tagged


def _page_title(html):
    match = re.search(r'<title>(.*?)</title>', html, re.S)
    return match.group(1).strip() if match else ''


@tagged('event_portal_create', 'post_install', '-at_install')
class TestEventPortalTitles(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.member = new_test_user(
            cls.env, login='ep_member', password='ep_member_pw',
            groups='base.group_portal,social_base.group_social_user',
        )
        cls.organiser = new_test_user(
            cls.env, login='ep_organiser', password='ep_organiser_pw',
            groups='base.group_portal,social_base.group_social_user,'
                   'event_portal_create.group_event_portal_organiser',
        )

    def test_become_organiser_title(self):
        self.authenticate('ep_member', 'ep_member_pw')
        resp = self.url_open('/my/become-organiser')
        self.assertEqual(resp.status_code, 200)
        title = _page_title(resp.text)
        self.assertTrue(title.startswith('Devenir organisateur | '), title)

    def test_my_events_title(self):
        self.authenticate('ep_organiser', 'ep_organiser_pw')
        resp = self.url_open('/my/events')
        self.assertEqual(resp.status_code, 200)
        title = _page_title(resp.text)
        self.assertTrue(title.startswith('Mes événements | '), title)

    def test_new_event_title(self):
        """Titre dynamique : t-set avant le t-call (nouveau ou édition)."""
        self.authenticate('ep_organiser', 'ep_organiser_pw')
        resp = self.url_open('/my/events/new')
        self.assertEqual(resp.status_code, 200)
        title = _page_title(resp.text)
        self.assertTrue(title.startswith('Nouvel événement | '), title)
