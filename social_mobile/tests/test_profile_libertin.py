"""Profil libertin dans l'API mobile : statut, rôle, expérience, ce que je cherche,
« je ne joue pas sans mon partenaire » — GET/POST /profile et fiche /members/<id>."""
import datetime
import json

from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestProfileLibertin(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.user = new_test_user(cls.env, login='libertin.mobile@example.com', groups='base.group_portal')
        cls.profile = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(cls.user)
        cls.profile.write({'stealth_name': 'Libertin', 'birth_year': 1980, 'onboarding_done': True})
        cls.env['social_reputation.vouching'].with_user(cls.admin).sudo().vouch_for(cls.user)
        membership = cls.env['club_membership.membership'].sudo().create({
            'partner_id': cls.user.partner_id.id,
            'membership_type_id': cls.env.ref('club_membership.membership_type_regular').id,
        })
        membership.action_activate()
        cls.key, _exp = cls.env['res.users.apikeys'].with_user(cls.user)._social_mobile_generate('test')

    def call(self, method, path, body=None, user=None):
        if user is None:
            key = self.key
        else:
            key, _exp = self.env['res.users.apikeys'].with_user(user)._social_mobile_generate('test')
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
        return self.url_open(API + path, data=json.dumps(body) if body is not None else None,
                             headers=headers, method=method)

    def test_defaults(self):
        res = self.call('GET', '/profile')
        self.assertEqual(res.status_code, 200, res.text)
        payload = res.json()
        profile = payload['profile']
        self.assertIsNone(profile['statut'])
        self.assertIsNone(profile['looking_for'])
        self.assertFalse(profile['partner_required'])
        self.assertIn('role', profile)
        self.assertIn('experience', profile)
        # Choix proposés à l'application (libellés pour les listes déroulantes).
        for name in ('statut', 'looking_for', 'role', 'experience'):
            self.assertIn(name, payload['options'], name)
        self.assertEqual([o['value'] for o in payload['options']['statut']],
                         ['single', 'couple', 'couple_ouvert', 'poly'])
        self.assertEqual([o['value'] for o in payload['options']['looking_for']],
                         ['maintenant', 'planifie', 'discuter'])
        self.assertEqual([o['value'] for o in payload['options']['role']],
                         ['switch', 'dominant', 'soumis', 'autre'])
        self.assertEqual([o['value'] for o in payload['options']['experience']],
                         ['debutant', 'intermediaire', 'experimente'])
        self.assertTrue(all(o['label'] for o in payload['options']['role']))

    def test_write_and_read_back(self):
        res = self.call('POST', '/profile', {
            'statut': 'couple_ouvert', 'partner_required': True, 'looking_for': 'maintenant'})
        self.assertEqual(res.status_code, 200, res.text)
        profile = res.json()['profile']
        self.assertEqual((profile['statut'], profile['partner_required'], profile['looking_for']),
                         ('couple_ouvert', True, 'maintenant'))
        self.assertEqual(self.profile.statut, 'couple_ouvert')
        self.assertTrue(self.profile.partner_required)
        # Les autres champs ne bougent pas.
        self.call('POST', '/profile', {'statut': 'poly'})
        self.assertEqual((self.profile.statut, self.profile.partner_required), ('poly', True))

        if 'bdsm_role' in self.profile._fields:
            res = self.call('POST', '/profile', {'role': 'soumis', 'experience': 'intermediaire'})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json()['profile']['role'], 'soumis')
            self.assertEqual(res.json()['profile']['experience'], 'intermediaire')
            self.assertEqual(self.profile.bdsm_role, 'soumis')
            self.assertEqual(self.profile.experience, 'intermediate', "vocabulaire existant conservé en base")
            # Valeurs stockées hors du contrat (maître, sadique…) : exposées comme « autre ».
            self.profile.bdsm_role = 'maitre'
            self.assertEqual(self.call('GET', '/profile').json()['profile']['role'], 'autre')
            self.profile.bdsm_role = False
            self.assertEqual(self.call('GET', '/profile').json()['profile']['experience'], 'intermediaire')

    def test_refuses_unknown_values(self):
        for body in ({'statut': 'marié'}, {'looking_for': 'demain'}, {'role': 'chef'},
                     {'experience': 'expert'}, {'partner_required': 'peut-être'}):
            res = self.call('POST', '/profile', body)
            self.assertEqual(res.status_code, 422, body)
        self.assertFalse(self.profile.statut)
        self.assertFalse(self.profile.partner_required)

    def test_member_card_exposes_libertine_fields(self):
        if not self.env['ir.module.module'].sudo().search_count(
                [('name', '=', 'social_mobile_members'), ('state', '=', 'installed')]):
            self.skipTest("social_mobile_members n'est pas installé sur cette base")
        self.call('POST', '/profile', {'statut': 'couple', 'looking_for': 'discuter', 'partner_required': True})
        if 'bdsm_role' in self.profile._fields:
            self.call('POST', '/profile', {'role': 'dominant', 'experience': 'experimente'})
        viewer = new_test_user(self.env, login='visiteur.libertin@example.com', groups='base.group_portal')
        self.env['social_reputation.vouching'].with_user(self.admin).sudo().vouch_for(viewer)
        membership = self.env['club_membership.membership'].sudo().create({
            'partner_id': viewer.partner_id.id,
            'membership_type_id': self.env.ref('club_membership.membership_type_regular').id,
        })
        membership.action_activate()
        card = self.call('GET', f'/members/{self.user.id}', user=viewer).json()
        self.assertEqual(card['statut'], 'couple')
        self.assertEqual(card['looking_for'], 'discuter')
        self.assertTrue(card['partner_required'])
        if 'bdsm_role' in self.profile._fields:
            self.assertEqual(card['role'], 'dominant')
            self.assertEqual(card['experience'], 'experimente')
        else:
            self.assertIsNone(card['role'])
            self.assertIsNone(card['experience'])
