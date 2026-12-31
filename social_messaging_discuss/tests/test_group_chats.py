import unittest

from odoo import Command
from odoo.tests import HttpCase, tagged


def _make_user(env, name, login):
    """Membre du réseau : utilisateur portail + groupe social (la vraie population)."""
    return env['res.users'].create({
        'name': name, 'login': login, 'email': '%s@groups.test' % login,
        'password': 'Test1234!',
        'group_ids': [
            (4, env.ref('base.group_portal').id),
            (4, env.ref('social_base.group_social_user').id),
        ],
    })


def _group_channel(env, name, users):
    """Conversation de groupe telle que la créent les groupes (social_group_discuss)
    et les relations (social_relation) : un discuss.channel de type « group » avec
    ses membres. Les tests du portail ne dépendent donc pas de ces modules."""
    return env['discuss.channel'].sudo().create({
        'name': name,
        'channel_type': 'group',
        'channel_member_ids': [Command.create({'partner_id': u.partner_id.id}) for u in users],
    })


@tagged('social_messaging_discuss', 'group_chats', 'post_install', '-at_install')
class TestPortalGroupChats(HttpCase):
    """Le portail /my/messages montre la conversation des groupes dont on est membre —
    et rien d'autre : un non-membre ne voit pas la ligne et reçoit un 404 qui ne dit
    pas si le canal existe."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.alice = _make_user(cls.env, 'Grp Alice', 'grp_alice')
        cls.bob = _make_user(cls.env, 'Grp Bob', 'grp_bob')
        cls.outsider = _make_user(cls.env, 'Grp Outsider', 'grp_outsider')
        cls.channel = _group_channel(cls.env, 'Sorties du samedi', cls.alice | cls.bob)

    def _my_messages(self, user):
        self.authenticate(user.login, 'Test1234!')
        resp = self.url_open('/my/messages')
        self.assertEqual(resp.status_code, 200, "l'écran des messages doit s'ouvrir")
        return resp.text

    def _member(self, user):
        return self.channel.channel_member_ids.filtered(
            lambda m: m.partner_id == user.partner_id)

    def test_member_sees_the_group_conversation(self):
        html = self._my_messages(self.alice)
        self.assertIn('Sorties du samedi', html)
        # Une conversation de groupe n'a pas de correspondant : la ligne porte la
        # mention « groupe » et mène au fil Discuss du canal.
        self.assertIn('· groupe', html)
        self.assertIn('/discuss/channel/%s' % self.channel.id, html)

    def test_outsider_does_not_see_the_group_conversation(self):
        html = self._my_messages(self.outsider)
        self.assertNotIn('Sorties du samedi', html)
        self.assertNotIn('/discuss/channel/%s' % self.channel.id, html)

    def test_member_opens_the_group_thread(self):
        self.authenticate(self.alice.login, 'Test1234!')
        resp = self.url_open('/discuss/channel/%s' % self.channel.id)
        self.assertEqual(resp.status_code, 200)

    def test_outsider_gets_404_on_the_group_thread(self):
        self.authenticate(self.outsider.login, 'Test1234!')
        resp = self.url_open('/discuss/channel/%s' % self.channel.id)
        self.assertEqual(resp.status_code, 404,
                         "un non-membre ne doit pas savoir que le canal existe")

    def test_anonymous_gets_404_on_the_group_thread(self):
        resp = self.url_open('/discuss/channel/%s' % self.channel.id)
        self.assertEqual(resp.status_code, 404)

    def test_member_posts_and_marks_read_in_the_group(self):
        msg = self.channel.with_user(self.bob).message_post(
            body='<p>Qui vient rouler ?</p>', message_type='comment',
            subtype_xmlid='mail.mt_comment')
        self.assertTrue(msg.id)
        self.assertIn(msg, self.channel.message_ids)
        alice_member = self._member(self.alice)
        self.assertGreaterEqual(alice_member.message_unread_counter, 1,
                                "le message du groupe compte comme non lu")
        alice_member._mark_as_read(msg.id)
        self.assertEqual(alice_member.message_unread_counter, 0,
                         "le marquage lu fonctionne sur une conversation de groupe")


@tagged('social_messaging_discuss', 'group_chats', 'post_install', '-at_install')
class TestPortalRelationChats(HttpCase):
    """Conversation d'une relation (social_relation) : listée pour ses membres, cachée
    aux autres, et retirée à qui quitte la relation — même règle que l'API mobile."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'social_relation.relation' not in cls.env:
            raise unittest.SkipTest("social_relation n'est pas installé")
        cls.alice = _make_user(cls.env, 'Rel Alice', 'rel_alice')
        cls.bob = _make_user(cls.env, 'Rel Bob', 'rel_bob')
        cls.carol = _make_user(cls.env, 'Rel Carol', 'rel_carol')
        cls.outsider = _make_user(cls.env, 'Rel Outsider', 'rel_outsider')
        cls.relation = cls.env['social_relation.relation'].with_user(cls.alice).action_create_relation(
            "Les trois du parc")
        cls.relation.with_user(cls.alice).action_invite(cls.bob)
        cls.relation.with_user(cls.bob).action_accept()
        cls.relation.with_user(cls.alice).action_invite(cls.carol)
        # L'arrivée d'une troisième personne attend l'accord des membres déjà là.
        cls.relation.member_ids.filtered(
            lambda m: m.user_id == cls.carol).with_user(cls.bob).action_approve()
        cls.relation.with_user(cls.carol).action_accept()
        cls.channel = cls.relation.channel_id

    def _my_messages(self, user):
        self.authenticate(user.login, 'Test1234!')
        resp = self.url_open('/my/messages')
        self.assertEqual(resp.status_code, 200, "l'écran des messages doit s'ouvrir")
        return resp.text

    def test_relation_has_a_group_conversation(self):
        self.assertTrue(self.channel, "une relation active a sa conversation")
        self.assertEqual(self.channel.channel_type, 'group')
        self.assertEqual(self.channel.name, "Les trois du parc")
        self.assertEqual(
            set(self.channel.channel_member_ids.partner_id.ids),
            set((self.alice | self.bob | self.carol).partner_id.ids))

    def test_relation_conversation_is_listed_for_its_members(self):
        html = self._my_messages(self.carol)
        self.assertIn("Les trois du parc", html)
        self.assertIn('/discuss/channel/%s' % self.channel.id, html)

    def test_relation_conversation_is_hidden_from_outsiders(self):
        html = self._my_messages(self.outsider)
        self.assertNotIn("Les trois du parc", html)

    def test_outsider_gets_404_on_the_relation_thread(self):
        self.authenticate(self.outsider.login, 'Test1234!')
        resp = self.url_open('/discuss/channel/%s' % self.channel.id)
        self.assertEqual(resp.status_code, 404)

    def test_member_who_leaves_loses_the_conversation(self):
        """Même règle que l'API mobile : quitter la relation retire de sa conversation."""
        self.relation.with_user(self.carol).action_leave()
        html = self._my_messages(self.carol)
        self.assertNotIn("Les trois du parc", html)
        # La session est encore celle de Carol : le fil doit être introuvable.
        resp = self.url_open('/discuss/channel/%s' % self.channel.id)
        self.assertEqual(resp.status_code, 404)
        # Les autres membres gardent la conversation, avec le même canal.
        html_alice = self._my_messages(self.alice)
        self.assertIn("Les trois du parc", html_alice)
        self.assertIn('/discuss/channel/%s' % self.channel.id, html_alice)
        self.assertEqual(
            set(self.channel.channel_member_ids.partner_id.ids),
            set((self.alice | self.bob).partner_id.ids),
            "seul le partant sort de la conversation")

    def test_dissolved_relation_has_no_conversation(self):
        """À deux membres, le départ de l'un dissout la relation : la conversation
        n'a plus de membre, personne ne la voit plus (l'historique reste aux
        administrateurs)."""
        relation = self.env['social_relation.relation'].with_user(
            self.alice).action_create_relation("Disons-nous adieu")
        relation.with_user(self.alice).action_invite(self.outsider)
        relation.with_user(self.outsider).action_accept()
        channel = relation.channel_id
        self.assertTrue(channel, "la relation à deux a sa conversation")
        relation.with_user(self.outsider).action_leave()
        self.assertEqual(relation.state, 'dissolved')
        self.assertFalse(channel.channel_member_ids)
        html = self._my_messages(self.alice)
        self.assertNotIn("Disons-nous adieu", html)
