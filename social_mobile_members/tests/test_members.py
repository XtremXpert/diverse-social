"""Recherche de personnes et fiche profil (/api/social/v1/members)."""
import datetime
import json

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestMembers(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.me = cls._make_member('chercheur.membres@example.com', nickname='Moi')
        cls.loup = cls._make_member('loup.membres@example.com', nickname='Loup', birth_year=1990)
        cls.discret = cls._make_member('discret.membres@example.com', nickname='Discret')
        cls.bloque = cls._make_member('bloque.membres@example.com', nickname='Bloque')
        cls.env['club_social_profile.profile'].sudo().search([('user_id', '=', cls.discret.id)])[0].visibility = 'connections'
        cls.env['club_social_profile.profile'].sudo().search([('user_id', '=', cls.loup.id)])[0].bio = "J'aime les randonnées"
        cls.env['social_safety.block'].sudo().create({'blocker_id': cls.me.id, 'blocked_id': cls.bloque.id})

    @classmethod
    def _make_member(cls, login, nickname=None, birth_year=None):
        user = new_test_user(cls.env, login=login, groups='base.group_portal')
        profile = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(user)
        if nickname:
            profile.stealth_name = nickname
        if birth_year:
            profile.birth_year = birth_year
        cls.env['social_reputation.vouching'].with_user(cls.admin).sudo().vouch_for(user)
        membership = cls.env['club_membership.membership'].sudo().create({
            'partner_id': user.partner_id.id,
            'membership_type_id': cls.env.ref('club_membership.membership_type_regular').id,
        })
        membership.action_activate()
        return user

    def call(self, path, user=None):
        key, _exp = self.env['res.users.apikeys'].with_user(user or self.me)._social_mobile_generate('test')
        return self.url_open(API + path, headers={'Authorization': f'Bearer {key}'})

    # ── GET /members ─────────────────────────────────────────────────────────

    def test_search_by_nickname(self):
        res = self.call('/members?q=lou')
        self.assertEqual(res.status_code, 200, res.text)
        members = res.json()['members']
        self.assertEqual([m['nickname'] for m in members], ['Loup'])
        entry = members[0]
        self.assertEqual(entry['user_id'], self.loup.id)
        self.assertTrue(entry['verified'], "année de naissance d'adulte : vérifié")
        self.assertIsNone(entry['avatar_url'], "aucune photo")
        self.assertTrue(entry['member_since'])
        self.assertIn('statut', entry)
        self.assertFalse(entry['is_relation'])
        self.assertEqual(set(entry), {'user_id', 'nickname', 'avatar_url', 'verified',
                                      'member_since', 'statut', 'is_relation'},
                         "jamais de position ni de courriel")

    def test_search_never_matches_bio_or_email(self):
        self.assertEqual(self.call('/members?q=randonnées').json()['members'], [], "le pseudonyme seul fait foi")
        self.assertEqual(self.call('/members?q=loup.membres@example.com').json()['members'], [], "jamais le courriel")

    def test_search_hides_blocked_and_private(self):
        names = {m['nickname'] for m in self.call('/members').json()['members']}
        self.assertIn('Loup', names)
        self.assertNotIn('Bloque', names, "bloqué : absent de la recherche")
        self.assertNotIn('Discret', names, "profil « connexions » : absent tant qu'on n'est pas connecté")

    def test_connection_opens_private_profile(self):
        Connection = self.env['club_social_profile.connection'].sudo()
        Connection.create({'user_id': self.me.id, 'connected_user_id': self.discret.id, 'state': 'accepted'})
        names = {m['nickname'] for m in self.call('/members?q=disc').json()['members']}
        self.assertEqual(names, {'Discret'})

    def test_limit_is_clamped_and_validated(self):
        self.assertEqual(len(self.call('/members?limit=1').json()['members']), 1)
        self.assertEqual(self.call('/members?limit=abc').status_code, 400)

    def test_relation_flag(self):
        Relation = self.env['social_relation.relation'].sudo()
        relation = Relation.create({'name': "Couple", 'member_ids': [
            (0, 0, {'user_id': self.me.id, 'state': 'accepted'}),
            (0, 0, {'user_id': self.loup.id, 'state': 'accepted'}),
        ]})
        relation._sync()
        entry = self.call('/members?q=loup').json()['members'][0]
        self.assertTrue(entry['is_relation'], "co-membre d'une relation acceptée")
        entry = self.call('/members?q=discret').json()['members']
        self.assertEqual(entry, [], "aucun autre flag modifié")

    def test_reserved_to_social_members(self):
        outsider = new_test_user(self.env, login='hors.membres@example.com', groups='base.group_portal')
        self.assertEqual(self.call('/members', user=outsider).status_code, 403)

    # ── GET /members/<user_id> ───────────────────────────────────────────────

    def test_profile_card(self):
        res = self.call(f'/members/{self.loup.id}')
        self.assertEqual(res.status_code, 200, res.text)
        card = res.json()
        self.assertEqual(card['user_id'], self.loup.id)
        self.assertEqual(card['nickname'], 'Loup')
        self.assertTrue(card['member_since'])
        self.assertTrue(card['invited_by'], "pseudonyme du parrain (administrateur)")
        self.assertTrue(card['verified'])
        self.assertEqual(card['meets_honored'], 0)
        for key in ('statut', 'role', 'experience', 'looking_for'):
            self.assertIn(key, card)
            self.assertIsNone(card[key], "champs du profil libertin absents pour l'instant")
        self.assertEqual(card['bio'], "J'aime les randonnées")
        self.assertIsNone(card['avatar_url'])
        self.assertFalse(card['can_message'], "pas de connexion, de groupe ni de cercle commun : écrire d'abord")
        self.assertFalse(card['blocked'])

    def test_profile_card_can_message_after_connection(self):
        self.env['club_social_profile.connection'].sudo().create({
            'user_id': self.me.id, 'connected_user_id': self.loup.id, 'state': 'accepted'})
        self.assertTrue(self.call(f'/members/{self.loup.id}').json()['can_message'])

    def test_profile_card_404_when_blocked_or_invisible(self):
        self.assertEqual(self.call(f'/members/{self.bloque.id}').status_code, 404, "bloqué")
        self.assertEqual(self.call(f'/members/{self.discret.id}').status_code, 404, "profil « connexions »")
        self.assertEqual(self.call('/members/999999').status_code, 404)
        # Soi-même : toujours lisible.
        self.assertEqual(self.call(f'/members/{self.me.id}').status_code, 200)

    def test_profile_card_meets_honored(self):
        if 'social_meet.meet' not in self.env:
            self.skipTest("social_meet n'est pas installé sur cette base")
        now = fields.Datetime.now()
        Meet = self.env['social_meet.meet'].sudo()
        done = Meet.create({
            'kind': 'now', 'host_user_id': self.loup.id,
            'date_start': now - datetime.timedelta(hours=3), 'date_end': now - datetime.timedelta(hours=2),
            'state': 'expired',
        })
        self.env['social_meet.participant'].sudo().create({'meet_id': done.id, 'user_id': self.loup.id, 'role': 'host'})
        cancelled = Meet.create({
            'kind': 'now', 'host_user_id': self.loup.id,
            'date_start': now - datetime.timedelta(hours=3), 'date_end': now - datetime.timedelta(hours=2),
            'state': 'cancelled',
        })
        self.env['social_meet.participant'].sudo().create({'meet_id': cancelled.id, 'user_id': self.loup.id, 'role': 'host'})
        self.assertEqual(self.call(f'/members/{self.loup.id}').json()['meets_honored'], 1)

    def test_profile_card_avatar_url(self):
        import base64
        import io

        from PIL import Image
        buffer = io.BytesIO()
        Image.new('RGB', (120, 120), (10, 20, 30)).save(buffer, format='PNG')
        profile = self.env['club_social_profile.profile'].sudo().search([('user_id', '=', self.loup.id)])
        profile._mobile_set_photo(buffer.getvalue())
        card = self.call(f'/members/{self.loup.id}').json()
        self.assertTrue(card['avatar_url'].endswith(f'/api/social/v1/users/{self.loup.id}/photo?veiled=1'),
                        "photo voilée par défaut (lot serveur 2)")
        entry = self.call('/members?q=loup').json()['members'][0]
        self.assertEqual(entry['avatar_url'], card['avatar_url'])
        # Demande acceptée : la fiche donne la photo nette à ce demandeur seulement.
        photo_request = self.env['social_mobile.photo_request'].sudo().create({
            'requester_id': self.me.id, 'target_id': self.loup.id, 'state': 'accepted'})
        self.assertTrue(photo_request.exists())
        card = self.call(f'/members/{self.loup.id}').json()
        self.assertTrue(card['avatar_url'].endswith(f'/api/social/v1/users/{self.loup.id}/photo'),
                        "photo nette pour le demandeur dont la demande est acceptée")
        self.assertTrue(self.call('/members?q=loup').json()['members'][0]['avatar_url'].endswith('?veiled=1'),
                        "la grille ne montre jamais la photo nette")
