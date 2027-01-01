"""Écran de notifications de l'application mobile (/api/social/v1/notifications)."""
import datetime
import json

from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestMobileNotificationsApi(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.me, cls.autre = (cls._make_member(f'{n}.notifsapi@example.com') for n in ('moi', 'autre'))
        cls.Profile = cls.env['club_social_profile.profile'].sudo()
        cls.Profile.search([('user_id', '=', cls.me.id)])[0].stealth_name = 'Moi'
        cls.Profile.search([('user_id', '=', cls.autre.id)])[0].stealth_name = 'Autre'
        # Le parrainage de l'installation a déjà laissé une notification : on part d'une ardoise vide.
        cls.env['club_social_profile.notification'].sudo().search(
            [('user_id', 'in', (cls.me | cls.autre).ids)]).unlink()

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

    def call(self, method, path, user=None):
        key, _exp = self.env['res.users.apikeys'].with_user(user or self.me)._social_mobile_generate('test')
        return self.url_open(API + path, headers={'Authorization': f'Bearer {key}'}, method=method)

    def _notify(self, notif_type, actor=None, body='Texte'):
        """Notification du membre ``moi`` (même table que ``_notify`` du modèle, qui ne renvoie rien)."""
        return self.env['club_social_profile.notification'].sudo().create({
            'user_id': self.me.id, 'actor_id': (actor or self.autre).id,
            'type': notif_type, 'body': body,
        })

    def _notifs_of(self):
        return self.env['club_social_profile.notification'].sudo().search([('user_id', '=', self.me.id)])

    # ── GET /notifications ───────────────────────────────────────────────────

    def test_list_notifications_with_kinds(self):
        for notif_type in ('post_new', 'post_comment', 'post_like', 'group_invitation', 'meet_new'):
            self._notify(notif_type, body=f'texte {notif_type}')
        res = self.call('GET', '/notifications')
        self.assertEqual(res.status_code, 200, res.text)
        payload = res.json()
        self.assertEqual(payload['unread'], 5)
        items = payload['items']
        self.assertEqual([i['kind'] for i in items],
                         ['meet', 'group_invite', 'reaction', 'comment', 'publication'],
                         "de la plus récente à la plus ancienne")
        first = items[0]
        self.assertEqual(set(first), {'id', 'kind', 'text', 'author', 'created_at', 'read'})
        self.assertEqual(first['text'], 'texte meet_new')
        self.assertEqual(first['author'], 'Autre', "le pseudonyme de l'auteur, jamais le vrai nom")
        self.assertTrue(first['created_at'])
        self.assertFalse(first['read'])
        self.assertEqual([i['id'] for i in items], sorted([i['id'] for i in items], reverse=True))

    def test_pagination_with_before_and_limit(self):
        for i in range(5):
            self._notify('post_comment', body=f'n{i}')
        everything = self.call('GET', '/notifications?limit=100').json()
        items = everything['items']
        self.assertEqual(len(items), 5)
        page = self.call('GET', '/notifications?limit=2').json()
        self.assertEqual([i['id'] for i in page['items']], [i['id'] for i in items[:2]])
        self.assertEqual(page['unread'], 5, "le total non lu ignore la pagination")
        rest = self.call('GET', f'/notifications?before={items[1]["id"]}&limit=2').json()
        self.assertEqual([i['id'] for i in rest['items']], [i['id'] for i in items[2:4]])
        self.assertEqual(self.call('GET', '/notifications?limit=abc').status_code, 400)
        self.assertEqual(self.call('GET', '/notifications?before=abc').status_code, 400)

    def test_only_my_notifications(self):
        self._notify('post_comment')
        self.env['club_social_profile.notification'].sudo()._notify(
            user_id=self.autre.id, actor_id=self.me.id, notif_type='post_comment', body='À Autre')
        items = self.call('GET', '/notifications').json()['items']
        self.assertEqual(len(items), 1)
        self.assertEqual(self.call('GET', '/notifications', user=self.autre).json()['items'][0]['text'], 'À Autre')
        outsider = new_test_user(self.env, login='hors.notifsapi@example.com', groups='base.group_portal')
        self.assertEqual(self.call('GET', '/notifications', user=outsider).status_code, 403)

    # ── Marquer lu ───────────────────────────────────────────────────────────

    def test_mark_one_read(self):
        first = self._notify('post_comment')
        self._notify('post_like')
        res = self.call('POST', f'/notifications/{first.id}/read')
        self.assertEqual(res.status_code, 204)
        self.assertEqual(res.text, '', "204 : aucun corps")
        self.assertTrue(first.is_read)
        payload = self.call('GET', '/notifications').json()
        self.assertEqual(payload['unread'], 1)
        self.assertEqual(payload['items'][-1]['read'], True)
        # Notification d'un autre membre ou inconnue : 404.
        other = self.env['club_social_profile.notification'].sudo().create({
            'user_id': self.autre.id, 'actor_id': self.me.id, 'type': 'post_comment', 'body': 'x'})
        self.assertEqual(self.call('POST', f'/notifications/{other.id}/read').status_code, 404)
        self.assertEqual(self.call('POST', '/notifications/999999/read').status_code, 404)

    def test_read_all(self):
        for _i in range(3):
            self._notify('post_comment')
        res = self.call('POST', '/notifications/read_all')
        self.assertEqual(res.status_code, 204)
        payload = self.call('GET', '/notifications').json()
        self.assertEqual(payload['unread'], 0)
        self.assertTrue(all(i['read'] for i in payload['items']))
        self.assertEqual(self.call('POST', '/notifications/read_all').status_code, 204, "idempotent")
