from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('social_messaging_discuss', 'post_install', '-at_install')
class TestContactPolicy(TransactionCase):
    """Politique de contact : un membre n'ouvre pas de conversation avec un inconnu,
    mais peut écrire aux comptes hors du monde social (agents Hermes, comptes
    techniques : utilisateurs internes sans le groupe social)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        group_user = cls.env.ref('base.group_user')
        group_social = cls.env.ref('social_base.group_social_user')

        def mk(name, login, social):
            groups = [(4, group_user.id)] + ([(4, group_social.id)] if social else [])
            return cls.env['res.users'].create({
                'name': name, 'login': login, 'email': '%s@test.test' % login,
                'group_ids': groups,
            })

        cls.alice = mk('SMD Policy Alice', 'smd_policy_alice', True)
        cls.stranger = mk('SMD Policy Stranger', 'smd_policy_stranger', True)
        cls.agent = mk('Hermes Agent', 'smd_policy_agent', False)
        cls.Channel = cls.env['discuss.channel']

    def test_member_cannot_open_chat_with_stranger(self):
        with self.assertRaises(UserError):
            self.Channel.with_user(self.alice)._get_or_create_chat(
                [self.stranger.partner_id.id])

    def test_member_can_open_chat_with_an_agent(self):
        channel = self.Channel.with_user(self.alice)._get_or_create_chat(
            [self.agent.partner_id.id])
        self.assertEqual(channel.channel_type, 'chat')
        self.assertIn(self.agent.partner_id, channel.channel_member_ids.partner_id)
