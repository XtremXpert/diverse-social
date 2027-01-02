"""Disponibilités « Disponible maintenant » dans l'API mobile (/api/social/v1/right-now)."""
import datetime
import json

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestMobileRightNow(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.me, cls.ami, cls.cerclier, cls.inconnu, cls.bloque = (
            cls._make_member(f'{n}.dispo@example.com') for n in ('moi', 'ami', 'cercle', 'inconnu', 'bloque'))
        # Connexion acceptée (dans les deux sens, comme le site).
        Connection = cls.env['club_social_profile.connection'].sudo()
        for x, y in ((cls.me, cls.ami), (cls.ami, cls.me)):
            Connection.create({'user_id': x.id, 'connected_user_id': y.id, 'state': 'accepted'})
        # Un cercle que je possède contient « cerclier ».
        Circle = cls.env['social_circles.circle'].sudo()
        circle_type = cls.env['social_circles.circle_type'].sudo().search([], limit=1) or \
            cls.env['social_circles.circle_type'].sudo().create({'name': 'Amis'})
        Circle.create({
            'profile_id': cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(cls.me).id,
            'type_id': circle_type.id,
            'member_ids': [(6, 0, cls.cerclier.ids)],
        })
        cls.env['social_safety.block'].sudo().create({'blocker_id': cls.me.id, 'blocked_id': cls.bloque.id})

    @classmethod
    def _make_member(cls, login):
        user = new_test_user(cls.env, login=login, groups='base.group_portal')
        cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(user)
        cls.env['social_reputation.vouching'].with_user(cls.admin).sudo().vouch_for(user)
        membership = cls.env['club_membership.membership'].sudo().create({
            'partner_id': user.partner_id.id,
            'membership_type_id': cls.env.ref('club_membership.membership_type_regular').id,
        })
        membership.action_activate()
        return user

    def call(self, method, path, user=None, body=None):
        key, _exp = self.env['res.users.apikeys'].with_user(user or self.me)._social_mobile_generate('test')
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
        return self.url_open(API + path, data=json.dumps(body) if body is not None else None,
                             headers=headers, method=method)

    def _activate(self, user, note=None, hours=None, duration='1h'):
        self.env['social_right_now.session'].with_user(user).activate(
            duration=duration, note=note, hours=hours)

    # ── GET ──────────────────────────────────────────────────────────────────

    def test_only_my_visible_members(self):
        self._activate(self.me, note='Moi aussi')
        self._activate(self.ami, note='Un verre ?')
        self._activate(self.cerclier, note='Dans mon cercle')
        self._activate(self.inconnu, note='Pas visible')
        self._activate(self.bloque, note='Bloqué')
        res = self.call('GET', '/right-now')
        self.assertEqual(res.status_code, 200, res.text)
        items = res.json()['items']
        self.assertEqual({i['user_id'] for i in items},
                         {self.me.id, self.ami.id, self.cerclier.id},
                         "moi, ma connexion, mon cercle — jamais l'inconnu ni le bloqué")
        self.assertEqual(set(items[0]), {'user_id', 'nickname', 'message', 'since', 'until'})
        ami = next(i for i in items if i['user_id'] == self.ami.id)
        self.assertEqual(ami['message'], 'Un verre ?')
        self.assertTrue(ami['since'] and ami['until'])

    def test_sees_owner_of_a_circle_i_am_in(self):
        Circle = self.env['social_circles.circle'].sudo()
        circle_type = self.env['social_circles.circle_type'].sudo().search([], limit=1)
        Circle.create({
            'profile_id': self.env['club_social_profile.profile'].sudo().get_or_create_for_user(self.inconnu).id,
            'type_id': circle_type.id,
            'member_ids': [(6, 0, self.me.ids)],
        })
        self._activate(self.inconnu, note='Il m’a rangé dans son cercle')
        items = self.call('GET', '/right-now').json()['items']
        self.assertIn(self.inconnu.id, {i['user_id'] for i in items})

    def test_expired_sessions_are_not_listed(self):
        session = self.env['social_right_now.session'].with_user(self.ami).activate(note='Vieux')
        session.sudo().write({'started_at': fields.Datetime.now() - datetime.timedelta(hours=3)})
        self.assertEqual(self.call('GET', '/right-now').json()['items'], [])

    def test_invisible_member_is_not_listed(self):
        """Un membre invisible (discrétion) ne figure pas dans les disponibilités."""
        self._activate(self.ami, note='Secret')
        profile = self.env['club_social_profile.profile'].sudo().search([('user_id', '=', self.ami.id)], limit=1)
        profile.invisible_until = fields.Datetime.now() + datetime.timedelta(hours=2)
        ids = {i['user_id'] for i in self.call('GET', '/right-now').json()['items']}
        self.assertNotIn(self.ami.id, ids)
        profile.invisible_until = False
        ids = {i['user_id'] for i in self.call('GET', '/right-now').json()['items']}
        self.assertIn(self.ami.id, ids)

    def test_personal_circle_does_not_expose_owner_right_now(self):
        """Cercle personnel (privé) : y être rangé ne montre pas les disponibilités de son propriétaire."""
        self._activate(self.inconnu, note='Privé')
        profile = self.env['club_social_profile.profile'].sudo().search([('user_id', '=', self.inconnu.id)], limit=1)
        profile.create_personal_circle("Ses proches").add_member(self.me)
        ids = {i['user_id'] for i in self.call('GET', '/right-now').json()['items']}
        self.assertNotIn(self.inconnu.id, ids)

    def test_reserved_to_social_members(self):
        outsider = new_test_user(self.env, login='hors.dispo@example.com', groups='base.group_portal')
        self.assertEqual(self.call('GET', '/right-now', user=outsider).status_code, 403)

    # ── POST ─────────────────────────────────────────────────────────────────

    def test_post_creates_a_session_of_1_to_48_hours(self):
        res = self.call('POST', '/right-now', body={'message': 'Dispo ce soir', 'hours': 6})
        self.assertEqual(res.status_code, 201, res.text)
        payload = res.json()
        self.assertEqual(payload['user_id'], self.me.id)
        self.assertEqual(payload['message'], 'Dispo ce soir')
        session = self.env['social_right_now.session'].sudo()._get_active_for(self.me)
        self.assertTrue(session, "session active créée par la route")
        self.assertEqual(session.note, 'Dispo ce soir')
        delta = session.expires_at - session.started_at
        self.assertAlmostEqual(delta.total_seconds() / 3600, 6, places=2)
        self.assertEqual(payload['until'], session.expires_at.replace(tzinfo=datetime.UTC).isoformat())
        # La session est aussitôt visible par une connexion.
        self.assertEqual(self.call('GET', '/right-now', user=self.ami).json()['items'][0]['message'], 'Dispo ce soir')

    def test_post_again_replaces_my_session(self):
        self.call('POST', '/right-now', body={'message': 'Un', 'hours': 1})
        self.call('POST', '/right-now', body={'message': 'Deux', 'hours': 48})
        active = self.env['social_right_now.session'].sudo().search([
            ('user_id', '=', self.me.id), ('expires_at', '>', fields.Datetime.now())])
        self.assertEqual(len(active), 1, "une seule session active par personne")
        self.assertEqual(active.note, 'Deux')
        self.assertEqual((active.expires_at - active.started_at).total_seconds() / 3600, 48)

    def test_post_validates_input(self):
        for body in ({'message': 'x', 'hours': 0}, {'message': 'x', 'hours': 49}, {'message': 'x', 'hours': '6'},
                     {'message': 'x', 'hours': True}, {'message': 12, 'hours': 2}):
            res = self.call('POST', '/right-now', body=body)
            self.assertEqual(res.status_code, 400, body)
        self.assertFalse(self.env['social_right_now.session'].sudo()._get_active_for(self.me))

    def test_portal_durations_still_work(self):
        session = self.env['social_right_now.session'].with_user(self.me).activate(duration='2h')
        self.assertEqual((session.expires_at - session.started_at).total_seconds() / 3600, 2)

    # ── DELETE ───────────────────────────────────────────────────────────────

    def test_delete_ends_my_session(self):
        self.call('POST', '/right-now', body={'message': 'Dispo', 'hours': 4})
        res = self.call('DELETE', '/right-now')
        self.assertEqual(res.status_code, 204)
        self.assertEqual(res.text, '', "204 : aucun corps")
        self.assertFalse(self.env['social_right_now.session'].sudo()._get_active_for(self.me))
        self.assertEqual(self.call('GET', '/right-now').json()['items'], [])
        # Sans session : toujours 204.
        self.assertEqual(self.call('DELETE', '/right-now').status_code, 204)
