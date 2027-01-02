"""Fil par intention et publication d'un groupe seulement (/api/social/v1/posts)."""
import json

from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestMobilePostsIntent(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.c = (cls._make_member(f'{n}.intent.mobile@example.com') for n in 'abc')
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

    def _group(self, members, name='Groupe intention'):
        return self.env['social_group.group'].sudo().create({
            'name': name,
            'creator_id': members[:1].id,
            'member_ids': [(6, 0, members.ids)],
        })

    def call(self, method, path, user, body=None):
        key, _exp = self.env['res.users.apikeys'].with_user(user)._social_mobile_generate('test')
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
        return self.url_open(API + path, data=json.dumps(body) if body is not None else None,
                             headers=headers, method=method)

    def publish(self, user, body='Bonjour le club', **extra):
        res = self.call('POST', '/posts', user, {'body': body, **extra})
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()['post']

    def feed(self, user, **params):
        query = '&'.join(f'{k}={v}' for k, v in params.items())
        res = self.call('GET', '/posts' + (f'?{query}' if query else ''), user)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()['posts']

    # ── Intention ────────────────────────────────────────────────────────────

    def test_publish_with_intent(self):
        post = self.publish(self.a, 'Soirée samedi chez nous', intent='party')
        self.assertEqual(post['intent'], 'party')
        self.assertIsNone(post['group_id'])
        self.assertEqual(post['author'], 'A', "pseudonyme, jamais le vrai nom")
        self.assertTrue(post['created_at'])
        for key in ('id', 'author', 'created_at', 'intent', 'group_id'):
            self.assertIn(key, post)

        # Les quatre intentions convenues existent.
        for code in ('seeking', 'share', 'question'):
            self.assertEqual(self.publish(self.a, f'post {code}', intent=code)['intent'], code)

        # Sans intention : null.
        self.assertIsNone(self.publish(self.a, 'sans intention')['intent'])

        # Une intention inconnue est refusée.
        res = self.call('POST', '/posts', self.a, {'body': 'x', 'intent': 'inconnue'})
        self.assertEqual(res.status_code, 400, res.text)
        self.assertEqual(res.json()['error']['code'], 'invalid')

    def test_filter_by_intent(self):
        ids = {code: self.publish(self.a, f'post {code}', intent=code)['id']
               for code in ('party', 'seeking', 'share', 'question')}
        plain = self.publish(self.a, 'sans intention')['id']
        self.assertEqual([p['id'] for p in self.feed(self.b, intent='party')], [ids['party']])
        self.assertEqual([p['id'] for p in self.feed(self.b, intent='question')], [ids['question']])
        everything = [p['id'] for p in self.feed(self.b)]
        for post_id in list(ids.values()) + [plain]:
            self.assertIn(post_id, everything)
        # Intention inconnue : refus, pas un fil vide silencieux.
        res = self.call('GET', '/posts?intent=inconnue', self.b)
        self.assertEqual(res.status_code, 400, res.text)

    # ── Publication d'un groupe seulement ────────────────────────────────────

    def test_group_post_visible_only_to_members(self):
        group = self._group(self.a | self.b)
        post = self.publish(self.a, 'Dans le groupe', group_id=group.id, intent='share')
        self.assertEqual(post['group_id'], group.id)
        self.assertEqual(post['intent'], 'share')

        # Membre du groupe : visible ; hors du groupe : invisible.
        self.assertIn(post['id'], [p['id'] for p in self.feed(self.b)])
        self.assertNotIn(post['id'], [p['id'] for p in self.feed(self.c)])

        # Filtre par groupe.
        self.assertIn(post['id'], [p['id'] for p in self.feed(self.b, group=group.id)])
        self.assertNotIn(post['id'], [p['id'] for p in self.feed(self.c, group=group.id)])
        other = self._group(self.a | self.c, name='Autre groupe')
        self.assertNotIn(post['id'], [p['id'] for p in self.feed(self.b, group=other.id)])

        # Intention et groupe se combinent.
        self.assertIn(post['id'], [p['id'] for p in self.feed(self.b, group=group.id, intent='share')])
        self.assertNotIn(post['id'], [p['id'] for p in self.feed(self.b, group=group.id, intent='party')])

        # Un groupe inconnu ne rend rien (et ne fuit rien).
        self.assertEqual(self.feed(self.b, group=999999999), [])

    def test_publish_in_group_requires_membership(self):
        group = self._group(self.a | self.b)
        res = self.call('POST', '/posts', self.c, {'body': 'intrus', 'group_id': group.id})
        self.assertEqual(res.status_code, 403, res.text)
        self.assertEqual(res.json()['error']['code'], 'refused')
        res = self.call('POST', '/posts', self.a, {'body': 'x', 'group_id': 999999999})
        self.assertEqual(res.status_code, 404, res.text)
        res = self.call('POST', '/posts', self.a, {'body': 'x', 'group_id': 'pas un entier'})
        self.assertEqual(res.status_code, 400, res.text)
