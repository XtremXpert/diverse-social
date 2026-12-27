from odoo.tests import TransactionCase, tagged


def _make_user(env, name, login, member=True):
    """Membre du club : utilisateur interne + groupe social (comme la vraie population)."""
    group_ids = [(4, env.ref('base.group_user').id)]
    if member:
        group_ids.append((4, env.ref('social_base.group_social_user').id))
    return env['res.users'].create({
        'name': name, 'login': login, 'email': '%s@groups.test' % login,
        'password': 'Test1234!', 'group_ids': group_ids,
    })


@tagged('social_messaging_discuss', 'group_chats', 'post_install', '-at_install')
class TestPortalGroupChatsData(TransactionCase):
    """La liste du portail (/my/messages) doit montrer les conversations de
    GROUPE des groupes dont on est membre, sans jamais montrer celles des
    autres : c'est l'écran que le membre ouvre avant la démonstration."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.alice = _make_user(cls.env, 'Grp Alice', 'grp_alice')
        cls.bob = _make_user(cls.env, 'Grp Bob', 'grp_bob')
        cls.outsider = _make_user(cls.env, 'Grp Outsider', 'grp_outsider')
        cls.plain = _make_user(cls.env, 'Grp Plain', 'grp_plain', member=False)
        cls.Group = cls.env['social_group.group']

    def _make_group(self, name, users):
        return self.Group.with_user(self.env.ref('base.user_admin')).create({
            'name': name,
            'member_ids': [(6, 0, [u.id for u in users])],
        })

    def _portal_channels(self, user):
        """La requête exacte du contrôleur, pour cet utilisateur.

        Le contrôleur demande les canaux dont l'utilisateur courant est membre,
        en retenant les types qui ont un sens sur le portail (conversations à
        deux et conversations de groupe).
        """
        return self.env['discuss.channel'].sudo().search([
            ('channel_type', 'in', ['chat', 'group']),
            ('channel_member_ids.partner_id', '=', user.partner_id.id),
        ], order='last_interest_dt desc')

    def _portal_rows(self, user):
        """Les lignes telles que le contrôleur les prépare pour le gabarit."""
        rows = []
        for ch in self._portal_channels(user):
            is_group = ch.channel_type == 'group'
            rows.append({
                'channel': ch,
                'is_group': is_group,
                'display_name': ch.name,
                'member_count': len(ch.channel_member_ids),
            })
        return rows

    def test_group_gets_a_channel(self):
        group = self._make_group('Les amis du parc', [self.alice, self.bob])
        self.assertTrue(group.channel_id, "un groupe doit avoir sa conversation")
        self.assertEqual(group.channel_id.channel_type, 'group')
        self.assertEqual(
            set(group.channel_id.channel_member_ids.partner_id.ids),
            {self.alice.partner_id.id, self.bob.partner_id.id})

    def test_group_conversation_is_in_the_portal_list(self):
        group = self._make_group('Sorties du samedi', [self.alice, self.bob])
        rows = self._portal_rows(self.alice)
        names = [r['display_name'] for r in rows]
        self.assertIn('Sorties du samedi', names)
        row = next(r for r in rows if r['channel'] == group.channel_id)
        self.assertTrue(row['is_group'])
        self.assertEqual(row['member_count'], 2)

    def test_outsider_has_no_group_row(self):
        self._make_group('Cercle fermé', [self.alice])
        names = [r['display_name'] for r in self._portal_rows(self.outsider)]
        self.assertNotIn('Cercle fermé', names)

    def test_group_channel_is_reachable_at_discuss_url(self):
        group = self._make_group('Cuisine collective', [self.alice])
        self.assertTrue(group.channel_id)
        # le portail renvoie vers /discuss/channel/<id> : le canal doit exister et être actif
        self.assertTrue(group.channel_id.active)

    def test_membership_change_follows_the_channel(self):
        group = self._make_group('Club de lecture', [self.alice])
        ch = group.channel_id
        group.write({'member_ids': [(4, self.bob.id)]})
        self.assertIn(self.bob.partner_id, ch.channel_member_ids.partner_id)
        # le nouvel arrivant voit la conversation, comme les autres membres
        self.assertIn('Club de lecture',
                      [r['display_name'] for r in self._portal_rows(self.bob)])
        group.write({'member_ids': [(3, self.bob.id)]})
        self.assertNotIn(self.bob.partner_id, ch.channel_member_ids.partner_id)
        self.assertNotIn('Club de lecture',
                         [r['display_name'] for r in self._portal_rows(self.bob)])

    def test_member_can_post_in_group_channel(self):
        group = self._make_group('Vélo de nuit', [self.alice, self.bob])
        msg = group.channel_id.with_user(self.alice).message_post(
            body='<p>Qui vient rouler ?</p>', message_type='comment',
            subtype_xmlid='mail.mt_comment')
        self.assertTrue(msg.id)
        self.assertIn(msg, group.channel_id.message_ids)

    def test_group_without_member_has_no_conversation(self):
        """Un groupe vide ne crée pas de conversation : la liste ne montre rien."""
        group = self.Group.with_user(self.env.ref('base.user_admin')).create({
            'name': 'Groupe sans membre',
        })
        self.assertFalse(group.channel_id)
