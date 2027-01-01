"""Groupes du réseau social → leurs conversations (API mobile, /api/social/v1/groups)."""
import json

from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestMobileGroupChats(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.c = (cls._make_member(f'{n}.gm@example.com') for n in 'abc')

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

    def _group(self, name="Randonnée", members=None, admins=None):
        return self.env['social_group.group'].sudo().create({
            'name': name,
            'member_ids': [(6, 0, self._users(members if members is not None else self.a | self.b).ids)],
            'admin_ids': [(6, 0, self._users(admins if admins is not None else self.a).ids)],
        })

    # ── GET /groups ──────────────────────────────────────────────────────────

    def test_my_groups(self):
        mine = self._group("Randonnée")
        self._group("Ailleurs", members=(self.c,), admins=(self.c,))
        res = self.call('GET', '/groups', self.a)
        self.assertEqual(res.status_code, 200, res.text)
        groups = res.json()['groups']
        self.assertEqual([g['id'] for g in groups], [mine.id], "seulement les groupes dont on est membre")
        group = groups[0]
        self.assertEqual(group['name'], "Randonnée")
        self.assertEqual(group['member_count'], 2)
        self.assertTrue(group['is_admin'])
        self.assertEqual(group['conversation_count'], 2, "lobby et admin")
        self.assertEqual(group['unread'], 0)
        self.assertTrue(group['last_activity'])

        member = self.call('GET', '/groups', self.b).json()['groups'][0]
        self.assertFalse(member['is_admin'], "b est membre, pas administrateur")
        self.assertEqual(member['conversation_count'], 1, "il ne voit que le lobby")
        self.assertEqual(self.call('GET', '/groups', self.c).json()['groups'][0]['name'], "Ailleurs")

    def test_groups_reserved_to_members(self):
        self._group()
        outsider = new_test_user(self.env, login='hors.gm@example.com', groups='base.group_portal')
        self.assertEqual(self.call('GET', '/groups', outsider).status_code, 403)

    def test_group_unread_and_activity(self):
        group = self._group()
        lobby = group.lobby_channel_id
        sent = self.call('POST', f'/chats/{lobby.id}/messages', self.a, {'body': 'Salut le groupe'})
        self.assertEqual(sent.status_code, 200, sent.text)
        listed = self.call('GET', '/groups', self.b).json()['groups'][0]
        self.assertEqual(listed['unread'], 1, "le non-lu du lobby remonte au groupe")
        self.assertEqual(listed['last_activity'], self.call('GET', '/groups', self.a).json()['groups'][0]['last_activity'])

    # ── GET /groups/<id>/chats ───────────────────────────────────────────────

    def test_group_conversations(self):
        group = self._group()
        lobby, admin = group.lobby_channel_id, group.admin_channel_id
        res = self.call('GET', f'/groups/{group.id}/chats', self.a)
        self.assertEqual(res.status_code, 200, res.text)
        chats = res.json()['chats']
        self.assertEqual([c['id'] for c in chats], [lobby.id, admin.id], "lobby d'abord, puis admin")
        self.assertEqual([c['group_kind'] for c in chats], ['lobby', 'admin'])
        self.assertEqual([c['group_id'] for c in chats], [group.id, group.id])
        self.assertEqual([c['title'] for c in chats], ["Randonnée", "Admin — Randonnée"])

        # Un membre simple ne voit pas la conversation des administrateurs.
        member = self.call('GET', f'/groups/{group.id}/chats', self.b).json()['chats']
        self.assertEqual([c['id'] for c in member], [lobby.id])

    def test_group_conversations_reserved_to_members(self):
        group = self._group()
        self.assertEqual(self.call('GET', f'/groups/{group.id}/chats', self.c).status_code, 404)
        self.assertEqual(self.call('GET', '/groups/999999/chats', self.a).status_code, 404)

    def test_group_payload_in_chat_list(self):
        """La liste plate des conversations porte aussi le groupe et le type."""
        group = self._group()
        chats = self.call('GET', '/chats', self.a).json()['chats']
        lobby = next(c for c in chats if c['id'] == group.lobby_channel_id.id)
        self.assertEqual((lobby['kind'], lobby['group_id'], lobby['group_kind']), ('group', group.id, 'lobby'))
        self.assertEqual(lobby['title'], "Randonnée")

    # ── POST /groups/<id>/chats ──────────────────────────────────────────────

    def test_admin_creates_a_conversation_in_the_group(self):
        group = self._group()
        res = self.call('POST', f'/groups/{group.id}/chats', self.a, {'name': "Souper de samedi"})
        self.assertEqual(res.status_code, 200, res.text)
        chat = res.json()['chat']
        self.assertEqual((chat['kind'], chat['group_id'], chat['group_kind']), ('group', group.id, 'other'))
        self.assertEqual(chat['title'], "Souper de samedi")

        # Elle apparaît dans le groupe (après le lobby et l'admin), pour les membres aussi.
        self.assertEqual(
            [c['title'] for c in self.call('GET', f'/groups/{group.id}/chats', self.a).json()['chats']],
            ["Randonnée", "Admin — Randonnée", "Souper de samedi"])
        self.assertEqual(
            [c['title'] for c in self.call('GET', f'/groups/{group.id}/chats', self.b).json()['chats']],
            ["Randonnée", "Souper de samedi"])
        self.assertEqual(self.call('GET', '/groups', self.a).json()['groups'][0]['conversation_count'], 3)
        self.assertEqual(self.call('GET', '/groups', self.b).json()['groups'][0]['conversation_count'], 2,
                         "compte les conversations que le membre voit : l'admin ne le concerne pas")
        # Le membre peut y écrire tout de suite.
        sent = self.call('POST', f"/chats/{chat['id']}/messages", self.b, {'body': 'Je m’occupe du dessert'})
        self.assertEqual(sent.status_code, 200, sent.text)

    def test_only_admins_create_group_conversations(self):
        group = self._group()
        res = self.call('POST', f'/groups/{group.id}/chats', self.b, {'name': "Réservée"})
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()['error']['code'], 'refused')
        # Ni une conversation admin, ni une conversation dans un groupe dont on n'est pas membre.
        self.assertEqual(self.call('POST', f'/groups/{group.id}/chats', self.c, {'name': "Intruse"}).status_code, 404)
        self.assertEqual(self.call('POST', '/groups/999999/chats', self.a, {'name': "Fantôme"}).status_code, 404)
        self.assertEqual(self.call('POST', f'/groups/{group.id}/chats', self.a, {}).status_code, 400)
        self.assertEqual(self.call('POST', f'/groups/{group.id}/chats', self.a, {'name': "   "}).status_code, 400)
        self.assertEqual(len(group.channel_ids), 2, "aucune conversation créée par ces appels")

    # ── Conversation active d'un groupe (GET /groups, GET/PATCH …/chats) ─────

    def test_group_chats_carry_active_flag(self):
        group = self._group()
        lobby, admin = group.lobby_channel_id, group.admin_channel_id
        chats = self.call('GET', f'/groups/{group.id}/chats', self.a).json()['chats']
        self.assertEqual([(c['id'], c['active']) for c in chats], [(lobby.id, True), (admin.id, False)],
                         "par défaut, le lobby est la conversation active")
        self.assertEqual(self.call('GET', '/groups', self.a).json()['groups'][0]['active_chat_id'], lobby.id)

    def test_member_chooses_the_active_conversation(self):
        group = self._group()
        lobby, admin = group.lobby_channel_id, group.admin_channel_id
        res = self.call('PATCH', f'/groups/{group.id}/active-chat', self.a, {'chat_id': admin.id})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json(), {'active_chat_id': admin.id})

        chats = self.call('GET', f'/groups/{group.id}/chats', self.a).json()['chats']
        self.assertEqual([(c['id'], c['active']) for c in chats], [(lobby.id, False), (admin.id, True)])
        self.assertEqual(self.call('GET', '/groups', self.a).json()['groups'][0]['active_chat_id'], admin.id)
        # Le choix est propre à chacun : b reste sur le lobby, et ne voit toujours pas l'admin.
        chats_b = self.call('GET', f'/groups/{group.id}/chats', self.b).json()['chats']
        self.assertEqual([(c['id'], c['active']) for c in chats_b], [(lobby.id, True)])
        self.assertEqual(self.call('GET', '/groups', self.b).json()['groups'][0]['active_chat_id'], lobby.id)
        # Revenir au lobby se mémorise aussi.
        self.assertEqual(self.call('PATCH', f'/groups/{group.id}/active-chat', self.a,
                                   {'chat_id': lobby.id}).json(), {'active_chat_id': lobby.id})
        self.assertEqual(self.call('GET', '/groups', self.a).json()['groups'][0]['active_chat_id'], lobby.id)

    def test_active_chat_refuses_what_the_member_does_not_see(self):
        group = self._group()
        elsewhere = self._group("Ailleurs", members=(self.b,), admins=(self.b,))
        # b n'est pas administrateur : la conversation admin du groupe ne lui est pas visible.
        self.assertEqual(self.call('PATCH', f'/groups/{group.id}/active-chat', self.b,
                                   {'chat_id': group.admin_channel_id.id}).status_code, 404)
        # Une conversation d'un autre groupe.
        self.assertEqual(self.call('PATCH', f'/groups/{group.id}/active-chat', self.a,
                                   {'chat_id': elsewhere.lobby_channel_id.id}).status_code, 404)
        # Groupe inconnu, membre qui n'est pas du groupe, corps invalide.
        self.assertEqual(self.call('PATCH', '/groups/999999/active-chat', self.a,
                                   {'chat_id': group.lobby_channel_id.id}).status_code, 404)
        self.assertEqual(self.call('PATCH', f'/groups/{group.id}/active-chat', self.c,
                                   {'chat_id': group.lobby_channel_id.id}).status_code, 404)
        self.assertEqual(self.call('PATCH', f'/groups/{group.id}/active-chat', self.a, {}).status_code, 400)
        self.assertEqual(self.call('PATCH', f'/groups/{group.id}/active-chat', self.a,
                                   {'chat_id': 'lobby'}).status_code, 400)
        # Rien n'a changé : le lobby reste la conversation active de b dans ce groupe.
        groups_b = {g['id']: g for g in self.call('GET', '/groups', self.b).json()['groups']}
        self.assertEqual(groups_b[group.id]['active_chat_id'], group.lobby_channel_id.id)
        chats = self.call('GET', f'/groups/{group.id}/chats', self.b).json()['chats']
        self.assertEqual([(c['id'], c['active']) for c in chats], [(group.lobby_channel_id.id, True)])

    def test_group_conversation_names_are_unique(self):
        group = self._group()
        self.assertEqual(self.call('POST', f'/groups/{group.id}/chats', self.a, {'name': "Souper"}).status_code, 200)
        self.assertEqual(self.call('POST', f'/groups/{group.id}/chats', self.a, {'name': "souper"}).status_code, 403)
        self.assertEqual(self.call('POST', f'/groups/{group.id}/chats', self.a, {'name': "Admin — Randonnée"}).status_code, 403)
        self.assertEqual(len(group.channel_ids), 3)
