"""Modération de la messagerie mobile : retrait d'un message (effacement des deux côtés),
quitter une conversation, drapeau « blocked » des conversations."""
import base64
import datetime
import json

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestChatModeration(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.c = (cls._make_member(f'{n}.mod@example.com') for n in 'abc')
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
        return self.call('POST', '/chats', user, {'user_id': other.id})

    def test_delete_my_message_erases_it_for_both_sides(self):
        cid = self.open_chat(self.a, self.b).json()['chat']['id']
        sent = self.call('POST', f'/chats/{cid}/messages', self.a, {'body': 'À retirer'}).json()['message']
        mid = sent['id']
        self.assertFalse(sent['deleted'])
        # Une photo attachée à un autre message du même auteur : elle part avec lui.
        import io

        from PIL import Image
        buffer = io.BytesIO()
        Image.new('RGB', (40, 40), (200, 40, 60)).save(buffer, format='PNG')
        photo = self.call('POST', f'/chats/{cid}/attachments', self.a, {
            'data': base64.b64encode(buffer.getvalue()).decode(),
            'name': 'photo.png', 'body': 'avec legende'}).json()['message']
        self.assertTrue(photo['attachments'])
        attachment_id = photo['attachments'][0]['id']

        # B ne peut pas retirer le message de A dans une conversation à deux.
        self.assertEqual(self.call('DELETE', f'/chats/{cid}/messages/{photo["id"]}', self.b).status_code, 403)
        # A retire son message et sa photo.
        res = self.call('DELETE', f'/chats/{cid}/messages/{mid}', self.a)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()['deleted'])
        res = self.call('DELETE', f'/chats/{cid}/messages/{photo["id"]}', self.a)
        self.assertEqual(res.status_code, 200, res.text)

        for user in (self.a, self.b):
            messages = {m['id']: m for m in self.call('GET', f'/chats/{cid}/messages', user).json()['messages']}
            self.assertEqual(messages[mid]['body'], "Message supprimé", "corps vidé, marqueur pour les deux")
            self.assertTrue(messages[mid]['deleted'])
            erased = messages[photo['id']]
            self.assertEqual(erased['body'], "Message supprimé")
            self.assertEqual(erased['attachments'], [], "pièce jointe retirée")
            self.assertEqual(erased['attachment_count'], 0)
            self.assertIsNone(erased['voice'])
        # La pièce jointe n'est plus servie.
        self.assertEqual(self.call('GET', f'/chats/{cid}/attachments/{attachment_id}', self.a).status_code, 404)

        # Un message déjà supprimé : idempotent ; un message inconnu ou d'une autre conversation : 404.
        self.assertEqual(self.call('DELETE', f'/chats/{cid}/messages/{mid}', self.a).status_code, 200)
        self.assertEqual(self.call('DELETE', f'/chats/{cid}/messages/999999', self.a).status_code, 404)
        self.assertEqual(self.call('DELETE', f'/chats/{cid}/messages/{mid}', self.c).status_code, 404,
                         "un tiers n'est pas membre de la conversation")

    def test_leave_conversation(self):
        cid = self.open_chat(self.a, self.b).json()['chat']['id']
        self.call('POST', f'/chats/{cid}/messages', self.a, {'body': 'Bonjour'})
        res = self.call('DELETE', f'/chats/{cid}/members/me', self.b)
        self.assertEqual(res.status_code, 204, res.text)
        self.assertEqual(self.call('GET', f'/chats/{cid}/messages', self.b).status_code, 404,
                         "la conversation quittée disparaît")
        self.assertEqual([c['id'] for c in self.call('GET', '/chats', self.b).json()['chats']], [])
        self.assertIn(cid, [c['id'] for c in self.call('GET', '/chats', self.a).json()['chats']],
                      "l'autre garde l'historique")
        # Quitter une conversation dont on n'est pas membre : 404.
        self.assertEqual(self.call('DELETE', f'/chats/{cid}/members/me', self.c).status_code, 404)

    def test_meet_conversation_kind(self):
        """Conversation d'une rencontre (si social_meet est installé) : kind « meet », titre de
        l'événement — même comportement que la version épinglée 33c5459 de la messagerie."""
        if ('social_meet.meet' not in self.env
                or 'channel_id' not in self.env['social_meet.meet']._fields):
            self.skipTest("social_meet absent de cette base de test")
        group = self.env['discuss.channel'].sudo().create({
            'name': 'Rencontre', 'channel_type': 'group',
            'channel_member_ids': [(0, 0, {'partner_id': u.partner_id.id}) for u in (self.a | self.b)],
        })
        now = fields.Datetime.now()
        meet = self.env['social_meet.meet'].sudo().create({
            'kind': 'now', 'host_user_id': self.a.id,
            'date_start': now, 'date_end': now + datetime.timedelta(hours=3),
            'audience': 'members', 'channel_id': group.id,
        })
        payload = group._mobile_payload(self.a)
        self.assertEqual(payload['kind'], 'meet')
        self.assertEqual(payload['title'], meet._event_name())
        self.assertFalse(payload['blocked'])

    def test_chat_payload_carries_blocked_flag(self):
        chat = self.open_chat(self.a, self.b).json()['chat']
        self.assertFalse(chat['blocked'])
        listed = self.call('GET', '/chats', self.b).json()['chats'][0]
        self.assertFalse(listed['blocked'])
        self.env['social_safety.block'].sudo().create({'blocker_id': self.b.id, 'blocked_id': self.a.id})
        # Les deux voient la conversation marquée « bloquée » (l'app propose alors Débloquer).
        self.assertTrue(self.call('GET', f'/chats/{chat["id"]}', self.a).json()['chat']['blocked'])
        self.assertTrue(self.call('GET', '/chats', self.b).json()['chats'][0]['blocked'])
        # Les autres types de conversation portent le drapeau, à faux.
        group = self.env['discuss.channel'].sudo().create({
            'name': 'Trois', 'channel_type': 'group',
            'channel_member_ids': [(0, 0, {'partner_id': u.partner_id.id}) for u in (self.a | self.b | self.c)],
        })
        payload = next(c for c in self.call('GET', '/chats', self.c).json()['chats'] if c['id'] == group.id)
        self.assertIn('blocked', payload)
        self.assertFalse(payload['blocked'])
