"""Rencontres — « partant·e ce soir » sans lieu, historique, demande de rejoindre."""
import datetime
import json

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestMobileMeetLot3(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.c = (cls._make_member(f'{n}.meet3.mobile@example.com') for n in 'abc')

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

    # ── « Partant·e ce soir » sans lieu ──────────────────────────────────────

    def test_now_without_location(self):
        res = self.call('POST', '/meets', self.a, {'kind': 'now', 'hours': 3, 'audience': 'members'})
        self.assertEqual(res.status_code, 201, res.text)
        data = res.json()
        self.assertEqual(data['kind'], 'now')
        self.assertIsNone(data['safe_zone'], "aucun lieu inventé")
        self.assertIsNone(data['cell'], "aucune case de grille inventée")

        # `location: null` explicitement accepté, sans lieu.
        res = self.call('POST', '/meets', self.a,
                        {'kind': 'now', 'hours': 1, 'audience': 'members', 'location': None})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertIsNone(res.json()['cell'])

        # La rencontre reste visible et rejoignable sans lieu.
        join = self.call('POST', f'/meets/{data["id"]}/join', self.b, {})
        self.assertEqual(join.status_code, 200, join.text)
        self.assertTrue(join.json()['joined'])

    # ── Historique ───────────────────────────────────────────────────────────

    def _past_meet(self, host, **values):
        now = fields.Datetime.now()
        base = {
            'kind': 'now', 'host_user_id': host.id,
            'date_start': now - datetime.timedelta(hours=5),
            'date_end': now - datetime.timedelta(hours=2),
            'audience': 'members', 'state': 'expired',
        }
        base.update(values)
        return self.env['social_meet.meet'].sudo().create(base)

    def test_history(self):
        zone = self.env['social_nearby.safe_zone'].sudo().create({
            'name': 'Sauna Le Spot', 'cell_lat': 45.5017, 'cell_lon': -73.5673,
        })
        meet = self._past_meet(self.a)
        P = self.env['social_meet.participant'].sudo()
        P.create({'meet_id': meet.id, 'user_id': self.a.id, 'role': 'host'})
        P.create({'meet_id': meet.id, 'user_id': self.b.id, 'state': 'joined'})
        P.create({'meet_id': meet.id, 'user_id': self.c.id, 'state': 'left'})
        named = self._past_meet(self.a, safe_zone_id=zone.id)
        P.create({'meet_id': named.id, 'user_id': self.a.id, 'role': 'host'})
        P.create({'meet_id': named.id, 'user_id': self.b.id, 'state': 'joined'})

        res = self.call('GET', '/meets/history', self.b)
        self.assertEqual(res.status_code, 200, res.text)
        items = {item['id']: item for item in res.json()['items']}
        item = items[meet.id]
        for key in ('id', 'kind', 'title', 'when', 'place', 'participants', 'i_attended'):
            self.assertIn(key, item)
        self.assertEqual(item['kind'], 'now')
        self.assertEqual(sorted(item['participants']), ['A', 'B'])
        self.assertTrue(item['i_attended'])
        self.assertTrue(item['when'], "date de la rencontre")
        self.assertTrue(item['title'])
        self.assertEqual(items[named.id]['place'], 'Sauna Le Spot', "le lieu nommé quand il y en a un")

        # C a quitté : la rencontre figure à son historique, sans qu'il y ait assisté.
        items_c = {i['id']: i for i in self.call('GET', '/meets/history', self.c).json()['items']}
        self.assertIn(meet.id, items_c)
        self.assertFalse(items_c[meet.id]['i_attended'])

        # Une rencontre à venir n'est pas de l'historique.
        upcoming = self.env['social_meet.meet'].sudo().create({
            'kind': 'planned', 'host_user_id': self.a.id,
            'date_start': fields.Datetime.now() + datetime.timedelta(days=2),
            'date_end': fields.Datetime.now() + datetime.timedelta(days=2, hours=2),
            'audience': 'members',
        })
        P.create({'meet_id': upcoming.id, 'user_id': self.a.id, 'role': 'host'})
        ids_b = {i['id'] for i in self.call('GET', '/meets/history', self.b).json()['items']}
        self.assertNotIn(upcoming.id, ids_b)
        # Un membre sans lien avec la rencontre ne la voit pas dans son historique.
        stranger = self._make_member('d.meet3.mobile@example.com')
        self.assertEqual(self.call('GET', '/meets/history', stranger).json()['items'], [])

    # ── Se présenter sans invitation dans un planifié ────────────────────────

    def test_planned_join_creates_request(self):
        # Une rencontre planifiée nomme un lieu : l'hôte partage sa case de grille.
        self.env['social_nearby.position'].sudo().create({
            'user_id': self.a.id, 'cell_lat': 45.5017, 'cell_lon': -73.5673,
            'seen_at': fields.Datetime.now(),
        })
        start = (fields.Datetime.now() + datetime.timedelta(days=2)).replace(microsecond=0)
        res = self.call('POST', '/meets', self.a, {
            'kind': 'planned', 'start': start.isoformat() + 'Z', 'hours': 2, 'audience': 'members',
        })
        self.assertEqual(res.status_code, 201, res.text)
        meet_id = res.json()['id']

        join = self.call('POST', f'/meets/{meet_id}/join', self.b, {})
        self.assertEqual(join.status_code, 201, join.text)
        self.assertEqual(join.json(), {'request': True})
        detail = self.call('GET', f'/meets/{meet_id}', self.b).json()
        self.assertFalse(detail['joined'], "une demande n'est pas une inscription")
        self.assertEqual(detail['participant_count'], 1, "l'hôte seul pour l'instant")

        # Un autre que l'hôte n'accepte ni ne refuse.
        self.assertEqual(
            self.call('POST', f'/meets/{meet_id}/requests/{self.b.id}/accept', self.c, {}).status_code, 403)

        # L'hôte accepte : l'invité est inscrit.
        acc = self.call('POST', f'/meets/{meet_id}/requests/{self.b.id}/accept', self.a, {})
        self.assertEqual(acc.status_code, 200, acc.text)
        self.assertTrue(self.call('GET', f'/meets/{meet_id}', self.b).json()['joined'])

        # L'hôte refuse C : pas inscrit, mais sa demande peut être rouverte.
        self.assertEqual(self.call('POST', f'/meets/{meet_id}/join', self.c, {}).status_code, 201)
        dec = self.call('POST', f'/meets/{meet_id}/requests/{self.c.id}/decline', self.a, {})
        self.assertEqual(dec.status_code, 200, dec.text)
        self.assertFalse(self.call('GET', f'/meets/{meet_id}', self.c).json()['joined'])
        self.assertEqual(self.call('POST', f'/meets/{meet_id}/join', self.c, {}).status_code, 201)
        # Demande inconnue (jamais demandé) : 404.
        self.assertEqual(
            self.call('POST', f'/meets/{meet_id}/requests/{self.b.id}/accept', self.a, {}).status_code, 404)

        # Sur une rencontre spontanée, se présenter est une inscription directe (200).
        now_meet = self.call('POST', '/meets', self.a,
                             {'kind': 'now', 'hours': 3, 'audience': 'members'}).json()
        direct = self.call('POST', f'/meets/{now_meet["id"]}/join', self.b, {})
        self.assertEqual(direct.status_code, 200, direct.text)
        self.assertTrue(direct.json()['joined'])
