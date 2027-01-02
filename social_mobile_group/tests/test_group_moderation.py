"""Modération des conversations de groupe (API mobile) : retrait d'un message par un
administrateur, fermeture (archivage) d'une conversation, départ du groupe."""
import json

from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestGroupModeration(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.c = (cls._make_member(f'{n}.gmod@example.com') for n in 'abc')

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

    def _users(self, value):
        if isinstance(value, (tuple, list)):
            return self.env['res.users'].concat(*value) if value else self.env['res.users']
        return value

    def group(self, name="Randonnée", members=None, admins=None):
        members = self._users(members if members is not None else self.a | self.b | self.c)
        admins = self._users(admins if admins is not None else self.a)
        return self.env['social_group.group'].sudo().create({
            'name': name,
            'member_ids': [(6, 0, members.ids)],
            'admin_ids': [(6, 0, admins.ids)],
        })

    # ── Retrait d'un message par un administrateur du groupe ────────────────

    def test_group_admin_removes_any_message(self):
        group = self.group()
        lobby = group.lobby_channel_id
        sent = self.call('POST', f'/chats/{lobby.id}/messages', self.b, {'body': 'Message de B'})
        self.assertEqual(sent.status_code, 200, sent.text)
        mid = sent.json()['message']['id']

        # Un simple membre ne retire pas le message d'un autre dans le lobby.
        self.assertEqual(self.call('DELETE', f'/chats/{lobby.id}/messages/{mid}', self.c).status_code, 403)
        # L'administrateur du groupe le retire : effacé pour tout le monde.
        res = self.call('DELETE', f'/chats/{lobby.id}/messages/{mid}', self.a)
        self.assertEqual(res.status_code, 200, res.text)
        for user in (self.a, self.b, self.c):
            message = next(m for m in self.call('GET', f'/chats/{lobby.id}/messages', user).json()['messages']
                           if m['id'] == mid)
            self.assertEqual(message['body'], "Message supprimé")
            self.assertTrue(message['deleted'])
        # B peut toujours retirer son propre message.
        mine = self.call('POST', f'/chats/{lobby.id}/messages', self.b, {'body': 'À moi'}).json()['message']
        self.assertEqual(self.call('DELETE', f'/chats/{lobby.id}/messages/{mine["id"]}', self.b).status_code, 200)

        # Dans une conversation où il n'est pas administrateur, l'admin du groupe ne peut rien :
        # la conversation d'administration d'un autre groupe n'est pas la sienne.
        other = self.group("Ailleurs", members=(self.b | self.c,), admins=(self.b,))
        other_admin_chat = other.admin_channel_id
        self.assertEqual(self.call('GET', f'/chats/{other_admin_chat.id}/messages', self.a).status_code, 404)

    # ── Fermer (archiver) une conversation de groupe ─────────────────────────

    def test_admin_closes_and_reopens_a_group_conversation(self):
        group = self.group()
        created = self.call('POST', f'/groups/{group.id}/chats', self.a, {'name': 'Transport'})
        self.assertEqual(created.status_code, 200, created.text)
        chat_id = created.json()['chat']['id']
        self.call('POST', f'/chats/{chat_id}/messages', self.b, {'body': 'On part à 19 h'})

        # Un membre qui n'est pas administrateur : 403.
        self.assertEqual(self.call('POST', f'/groups/{group.id}/chats/{chat_id}/close', self.b,
                                   {'closed': True}).status_code, 403)
        self.assertEqual(self.call('POST', f'/groups/{group.id}/chats/{chat_id}/close', self.a,
                                   {'closed': 'oui'}).status_code, 400)

        res = self.call('POST', f'/groups/{group.id}/chats/{chat_id}/close', self.a, {'closed': True})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()['closed'])
        self.assertFalse(self.env['discuss.channel'].sudo().browse(chat_id).active, "archivée")
        # Elle sort de la liste du groupe et on n'y écrit plus.
        for user in (self.a, self.b):
            chats = self.call('GET', f'/groups/{group.id}/chats', user).json()['chats']
            self.assertNotIn(chat_id, [c['id'] for c in chats])
        self.assertEqual(self.call('POST', f'/chats/{chat_id}/messages', self.b, {'body': 'encore ?'}).status_code, 404)
        self.assertEqual(self.call('GET', f'/chats/{chat_id}/messages', self.b).status_code, 404)

        # Réouverture par l'administrateur : la conversation revient avec son historique.
        res = self.call('POST', f'/groups/{group.id}/chats/{chat_id}/close', self.a, {'closed': False})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertFalse(res.json()['closed'])
        chats = self.call('GET', f'/groups/{group.id}/chats', self.b).json()['chats']
        self.assertIn(chat_id, [c['id'] for c in chats])
        self.assertEqual(self.call('POST', f'/chats/{chat_id}/messages', self.b, {'body': 'De retour'}).status_code, 200)

        # Conversation d'un autre groupe : 404. Groupe dont on n'est pas membre : 404.
        other = self.group("Ailleurs", members=(self.c,), admins=(self.c,))
        self.assertEqual(self.call('POST', f'/groups/{group.id}/chats/{other.lobby_channel_id.id}/close',
                                   self.a, {'closed': True}).status_code, 404)
        self.assertEqual(self.call('POST', f'/groups/{other.id}/chats/{other.lobby_channel_id.id}/close',
                                   self.a, {'closed': True}).status_code, 404)

    # ── Quitter une conversation / le groupe ─────────────────────────────────

    def test_cannot_leave_the_group_lobby(self):
        group = self.group()
        lobby = group.lobby_channel_id
        res = self.call('DELETE', f'/chats/{lobby.id}/members/me', self.b)
        self.assertEqual(res.status_code, 400, res.text)
        self.assertIn(self.b.id, lobby.channel_member_ids.partner_id.user_ids.ids,
                      "le lobby du groupe garde ses membres")
        # Une autre conversation du groupe se quitte, elle.
        chat_id = self.call('POST', f'/groups/{group.id}/chats', self.a, {'name': 'Transport'}).json()['chat']['id']
        self.assertEqual(self.call('DELETE', f'/chats/{chat_id}/members/me', self.b).status_code, 204)
        self.assertNotIn(chat_id, [c['id'] for c in self.call('GET', f'/groups/{group.id}/chats', self.b).json()['chats']])
        self.assertIn(chat_id, [c['id'] for c in self.call('GET', f'/groups/{group.id}/chats', self.a).json()['chats']])

    def test_leave_group(self):
        group = self.group(members=(self.a | self.b,), admins=(self.a,))
        lobby = group.lobby_channel_id
        admin_chat = group.admin_channel_id
        self.assertIn(self.b, group.member_ids)
        res = self.call('DELETE', f'/groups/{group.id}/members/me', self.b)
        self.assertEqual(res.status_code, 204, res.text)
        self.assertNotIn(self.b, group.member_ids)
        self.assertNotIn(self.b, lobby.channel_member_ids.partner_id.user_ids)
        self.assertEqual(self.call('GET', f'/groups/{group.id}/chats', self.b).status_code, 404)
        self.assertNotIn(group.id, [g['id'] for g in self.call('GET', '/groups', self.b).json()['groups']])
        # Un administrateur qui quitte le groupe perd aussi son administration.
        self.call('DELETE', f'/groups/{group.id}/members/me', self.a)
        self.assertNotIn(self.a, group.member_ids)
        self.assertNotIn(self.a, group.admin_ids)
        self.assertNotIn(self.a, admin_chat.channel_member_ids.partner_id.user_ids)
        # Quitter un groupe dont on n'est pas membre : 404.
        self.assertEqual(self.call('DELETE', f'/groups/{group.id}/members/me', self.c).status_code, 404)
