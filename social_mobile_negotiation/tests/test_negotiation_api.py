"""Désirs et limites dans l'API mobile (/api/social/v1/negotiation)."""
import json

from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestMobileNegotiation(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.c = (cls._make_member(f'{n}.neg.mobile@example.com') for n in 'abc')
        Connection = cls.env['club_social_profile.connection'].sudo()
        Connection.create({'user_id': cls.a.id, 'connected_user_id': cls.b.id, 'state': 'accepted'})
        Connection.create({'user_id': cls.b.id, 'connected_user_id': cls.a.id, 'state': 'accepted'})

    @classmethod
    def _make_member(cls, login):
        user = new_test_user(cls.env, login=login, groups='base.group_portal')
        profile = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(user)
        profile.stealth_name = login.split('.')[0].upper()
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

    def open_chat(self, user, other):
        res = self.call('POST', '/chats', user, {'user_id': other.id})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()['chat']['id']

    # ── Fiche ────────────────────────────────────────────────────────────────

    def test_fiche_created_on_demand(self):
        res = self.call('GET', '/negotiation', self.a)
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertTrue(data['id'])
        self.assertIsNone(data['relationship_status'])
        self.assertEqual(data['boundaries'], {'hard': [], 'soft': [], 'off_table': []})
        self.assertEqual(data['desires'], [])
        self.assertTrue(data['updated_at'])
        self.assertEqual(data['shared_with'], [])
        # Relire : la même fiche, pas une seconde.
        again = self.call('GET', '/negotiation', self.a).json()
        self.assertEqual(again['id'], data['id'])

    def test_save_and_new_dated_version(self):
        res = self.call('POST', '/negotiation', self.a, {
            'relationship_status': 'En couple',
            'boundaries': {'hard': ['Pas de photos'], 'soft': ['Lumières tamisées'],
                           'off_table': ['Certaines pratiques']},
            'desires': ['Câlins', 'Soirée à trois'],
        })
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertEqual(data['relationship_status'], 'En couple')
        self.assertEqual(data['boundaries']['hard'], ['Pas de photos'])
        self.assertEqual(data['boundaries']['soft'], ['Lumières tamisées'])
        self.assertEqual(data['boundaries']['off_table'], ['Certaines pratiques'])
        self.assertEqual(data['desires'], ['Câlins', 'Soirée à trois'])
        neg = self.env['social_negotiation.negotiation'].sudo().browse(data['id'])
        first_version = neg.version
        self.assertGreaterEqual(first_version, 1)

        # Modifier n'envoie qu'une partie des clés : les autres restent.
        res2 = self.call('POST', '/negotiation', self.a, {'desires': ['Câlins']})
        self.assertEqual(res2.status_code, 200, res2.text)
        data2 = res2.json()
        self.assertEqual(data2['desires'], ['Câlins'])
        self.assertEqual(data2['boundaries']['hard'], ['Pas de photos'], "clé absente : inchangée")
        self.assertEqual(data2['relationship_status'], 'En couple')
        neg.invalidate_recordset()
        self.assertEqual(neg.version, first_version + 1,
                         "chaque modification est une nouvelle version datée")
        self.assertGreaterEqual(data2['updated_at'], data['updated_at'])

        # Relu par GET : ce qui a été enregistré.
        got = self.call('GET', '/negotiation', self.a).json()
        self.assertEqual(got['boundaries'], data2['boundaries'])
        self.assertEqual(got['desires'], ['Câlins'])

    def test_invalid_payload_refused(self):
        res = self.call('POST', '/negotiation', self.a, {'boundaries': {'hard': 'pas une liste'}})
        self.assertEqual(res.status_code, 400, res.text)
        self.assertEqual(res.json()['error']['code'], 'invalid')
        res = self.call('POST', '/negotiation', self.a, {'desires': [12]})
        self.assertEqual(res.status_code, 400, res.text)
        res = self.call('POST', '/negotiation', self.a, {'boundaries': {'inconnue': []}})
        self.assertEqual(res.status_code, 400, res.text)

    # ── Partage dans une conversation ────────────────────────────────────────

    def test_share_in_conversation_and_mutual_accept(self):
        self.call('POST', '/negotiation', self.a, {
            'relationship_status': 'Célibataire',
            'boundaries': {'hard': ['Préservatif obligatoire'], 'soft': [], 'off_table': []},
            'desires': ['Souper'],
        })
        chat = self.open_chat(self.a, self.b)
        res = self.call('POST', '/negotiation/share', self.a, {'channel_id': chat})
        self.assertEqual(res.status_code, 201, res.text)
        share = res.json()
        self.assertTrue(share['id'])
        self.assertEqual(share['state'], 'pending')

        # Un message dans la conversation porte le résumé de la fiche.
        msgs = self.call('GET', f'/chats/{chat}/messages', self.b).json()['messages']
        bodies = [m['body'] for m in msgs]
        self.assertTrue(any('Préservatif obligatoire' in body for body in bodies), bodies)
        self.assertTrue(any('accord mutuel' in body for body in bodies), bodies)

        # Avant l'accord, la fiche n'est pas lisible par l'autre.
        pending = self.call('GET', f'/negotiation/shared?channel_id={chat}', self.b)
        self.assertEqual(pending.status_code, 403, pending.text)
        self.assertEqual(pending.json()['error']['code'], 'pending')

        # Le partageur voit avec qui elle est partagée, et si l'autre a accepté.
        fiche = self.call('GET', '/negotiation', self.a).json()
        self.assertEqual(fiche['shared_with'],
                         [{'user_id': self.b.id, 'nickname': 'B', 'accepted': False}])

        # L'autre membre accepte la réception.
        acc = self.call('POST', f'/negotiation/shared/{fiche["id"]}/accept', self.b, {})
        self.assertEqual(acc.status_code, 200, acc.text)
        self.assertEqual(acc.json()['state'], 'accepted')

        shared = self.call('GET', f'/negotiation/shared?channel_id={chat}', self.b)
        self.assertEqual(shared.status_code, 200, shared.text)
        data = shared.json()
        self.assertEqual(data['boundaries']['hard'], ['Préservatif obligatoire'])
        self.assertEqual(data['shared_by'], {'user_id': self.a.id, 'nickname': 'A'})

        fiche = self.call('GET', '/negotiation', self.a).json()
        self.assertEqual(fiche['shared_with'],
                         [{'user_id': self.b.id, 'nickname': 'B', 'accepted': True}])

    def test_share_refusals(self):
        chat = self.open_chat(self.a, self.b)
        # Hors de la conversation : introuvable.
        self.assertEqual(self.call('POST', '/negotiation/share', self.c, {'channel_id': chat}).status_code, 404)
        fiche = self.call('GET', '/negotiation', self.a).json()
        self.assertEqual(self.call('POST', '/negotiation/share', self.a, {'channel_id': 999999999}).status_code, 404)
        self.call('POST', '/negotiation/share', self.a, {'channel_id': chat})
        # Le partageur ne s'accepte pas lui-même ; un tiers ne lit rien.
        self.assertEqual(self.call('POST', f'/negotiation/shared/{fiche["id"]}/accept', self.a, {}).status_code, 404)
        self.assertEqual(self.call('GET', f'/negotiation/shared?channel_id={chat}', self.c).status_code, 404)
        # Sans partage dans la conversation : introuvable (canal de groupe entre B et C).
        other_chat = self.env['discuss.channel'].sudo().create({
            'name': 'Sans partage', 'channel_type': 'group',
            'channel_member_ids': [(0, 0, {'partner_id': self.b.partner_id.id}),
                                   (0, 0, {'partner_id': self.c.partner_id.id})],
        })
        self.assertEqual(self.call('GET', f'/negotiation/shared?channel_id={other_chat.id}', self.b).status_code, 404)
