"""Discrétion (API mobile) : /privacy, membre invisible, photo voilée sur demande.

Contrats du lot serveur 2 (page 84, « Lot serveur 2 »). La photo nette et la grille sont
testées aussi dans social_nearby (route de la photo) ; ici : les réglages et leurs effets
sur la recherche de personnes et la fiche d'un membre.
"""
import datetime
import json

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestPrivacy(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.me = cls._make_member('discretion.moi@example.com', nickname='Moi')
        cls.other = cls._make_member('discretion.autre@example.com', nickname='Autre')

    @classmethod
    def _make_member(cls, login, nickname=None):
        user = new_test_user(cls.env, login=login, groups='base.group_portal')
        profile = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(user)
        profile.write({'onboarding_done': True, 'birth_year': 1985})
        if nickname:
            profile.stealth_name = nickname
        cls.env['social_reputation.vouching'].with_user(cls.admin).sudo().vouch_for(user)
        membership = cls.env['club_membership.membership'].sudo().create({
            'partner_id': user.partner_id.id,
            'membership_type_id': cls.env.ref('club_membership.membership_type_regular').id,
        })
        membership.action_activate()
        return user

    def call(self, method, path, user, body=None):
        key, _exp = self.env['res.users.apikeys'].with_user(user)._social_mobile_generate('test')
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
        return self.url_open(API + path, data=json.dumps(body) if body is not None else None,
                             headers=headers, method=method)

    def profile_of(self, user):
        return self.env['club_social_profile.profile'].sudo().search([('user_id', '=', user.id)], limit=1)

    # ── GET/POST /privacy ────────────────────────────────────────────────────

    def test_defaults_and_update(self):
        res = self.call('GET', '/privacy', self.me)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json(), {'grid_visibility': 'all', 'invisible_until': None,
                                      'photo_visibility': 'veiled'})

        until = (fields.Datetime.now() + datetime.timedelta(hours=3)).replace(
            tzinfo=datetime.UTC).isoformat()
        res = self.call('POST', '/privacy', self.me, {
            'grid_visibility': 'verified', 'invisible_until': until, 'photo_visibility': 'veiled'})
        self.assertEqual(res.status_code, 200, res.text)
        payload = res.json()
        self.assertEqual(payload['grid_visibility'], 'verified')
        self.assertEqual(payload['photo_visibility'], 'veiled')
        self.assertEqual(datetime.datetime.fromisoformat(payload['invisible_until']),
                         datetime.datetime.fromisoformat(until))
        profile = self.profile_of(self.me)
        self.assertEqual(profile.grid_visibility, 'verified')
        self.assertTrue(profile.invisible_until)

        # On remet tout par défaut : invisible_until à null efface l'échéance.
        res = self.call('POST', '/privacy', self.me, {'grid_visibility': 'all', 'invisible_until': None})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json(), {'grid_visibility': 'all', 'invisible_until': None,
                                      'photo_visibility': 'veiled'})
        self.assertFalse(profile.invisible_until)

        # Valeurs inconnues refusées, rien n'est écrit.
        for body in ({'grid_visibility': 'personne'}, {'photo_visibility': 'claire'},
                     {'invisible_until': 'demain'}):
            res = self.call('POST', '/privacy', self.me, body)
            self.assertEqual(res.status_code, 400, body)
            self.assertEqual(res.json()['error']['code'], 'invalid')
        self.assertEqual(profile.grid_visibility, 'all')
        self.assertEqual(self.call('GET', '/privacy', self.me).json()['grid_visibility'], 'all')

        # Le réglage est propre à chaque membre.
        self.assertEqual(self.call('GET', '/privacy', self.other).json()['grid_visibility'], 'all')

    def test_reserved_to_members(self):
        outsider = new_test_user(self.env, login='hors.discretion@example.com', groups='base.group_portal')
        self.assertEqual(self.call('GET', '/privacy', outsider).status_code, 403)
        self.assertEqual(self.call('POST', '/privacy', outsider, {'grid_visibility': 'all'}).status_code, 403)

    # ── Invisible : absent de la recherche et de la fiche ────────────────────

    def test_invisible_member_is_hidden(self):
        if not self.env['ir.module.module'].sudo().search_count(
                [('name', '=', 'social_mobile_members'), ('state', '=', 'installed')]):
            self.skipTest("social_mobile_members n'est pas installé sur cette base")
        until = (fields.Datetime.now() + datetime.timedelta(hours=2)).replace(
            tzinfo=datetime.UTC).isoformat()
        self.assertEqual(self.call('POST', '/privacy', self.other, {'invisible_until': until}).status_code, 200)

        names = {m['nickname'] for m in self.call('GET', '/members?q=autre', self.me).json()['members']}
        self.assertNotIn('Autre', names, "invisible : absent de la recherche")
        self.assertEqual(self.call('GET', f'/members/{self.other.id}', self.me).status_code, 404)
        # Sa propre fiche reste lisible par lui-même : il n'est pas invisible pour lui.
        self.assertEqual(self.call('GET', f'/members/{self.other.id}', self.other).status_code, 200)

        # Échéance dépassée : il réapparaît sans rien faire.
        self.profile_of(self.other).invisible_until = fields.Datetime.now() - datetime.timedelta(minutes=1)
        names = {m['nickname'] for m in self.call('GET', '/members?q=autre', self.me).json()['members']}
        self.assertIn('Autre', names)
        self.assertEqual(self.call('GET', f'/members/{self.other.id}', self.me).status_code, 200)

    def test_search_service_excludes_invisible(self):
        """La source unique (social_search.member_profiles) écarte les membres invisibles."""
        if 'social_search.service' not in self.env:
            self.skipTest("social_search n'est pas installé sur cette base")
        Service = self.env['social_search.service'].with_user(self.me)
        self.profile_of(self.other).invisible_until = fields.Datetime.now() + datetime.timedelta(hours=1)
        ids = Service.member_profiles('autre').mapped('user_id').ids
        self.assertNotIn(self.other.id, ids, "invisible : absent de la recherche du portail aussi")
        self.profile_of(self.other).invisible_until = False
        ids = Service.member_profiles('autre').mapped('user_id').ids
        self.assertIn(self.other.id, ids)
