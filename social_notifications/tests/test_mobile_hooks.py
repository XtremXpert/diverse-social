"""Hooks de notification in-app : publication dans mon cercle/une relation, commentaire, réaction, rencontre."""
import datetime

from odoo import fields
from odoo.tests import TransactionCase, new_test_user, tagged

Notif = None


@tagged('post_install', '-at_install')
class TestMobileNotificationHooks(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.c, cls.d = (
            cls._make_member(f'{n}.notifhooks@example.com') for n in 'abcd')
        cls.Notif = cls.env['club_social_profile.notification'].sudo()
        # b est dans le cercle de a.
        cls.circle = cls.env['social_circles.circle'].sudo().create({
            'profile_id': cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(cls.a).id,
            'type_id': (cls.env['social_circles.circle_type'].sudo().search([], limit=1)
                        or cls.env['social_circles.circle_type'].sudo().create({'name': 'Amis'})).id,
            'member_ids': [(6, 0, cls.b.ids)],
        })
        # c et b sont dans une relation acceptée.
        if 'social_relation.relation' in cls.env:
            relation = cls.env['social_relation.relation'].sudo().create({
                'name': "Couple",
                'member_ids': [(0, 0, {'user_id': cls.b.id, 'state': 'accepted'}),
                               (0, 0, {'user_id': cls.c.id, 'state': 'accepted'})],
            })
            relation._sync()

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

    def _notifs(self, user, notif_type):
        return self.Notif.search([('user_id', '=', user.id), ('type', '=', notif_type)])

    def _post(self, author, body="Bonjour"):
        return self.env['social_base.post'].sudo().create({
            'content': '<p>%s</p>' % body, 'author_id': author.id, 'state': 'published'})

    # ── Publication ──────────────────────────────────────────────────────────

    def test_publication_notifies_circle_owner(self):
        post = self._post(self.b)
        notif = self._notifs(self.a, 'post_new')
        self.assertEqual(len(notif), 1, "a a b dans son cercle : il est prévenu")
        self.assertEqual(notif.actor_id, self.b)
        self.assertEqual(notif.ref_model, 'social_base.post')
        self.assertEqual(notif.ref_id, post.id)
        self.assertEqual(notif._mobile_kind(), 'publication')
        self.assertFalse(self._notifs(self.d, 'post_new'), "d n'a personne dans son cercle : rien")
        self.assertFalse(self._notifs(self.b, 'post_new'), "l'auteur n'est pas prévenu")

    def test_publication_notifies_relation_members(self):
        self._post(self.b)
        notif = self._notifs(self.c, 'post_new')
        self.assertEqual(len(notif), 1, "c est dans une relation acceptée avec b")
        self.assertEqual(notif._mobile_kind(), 'publication')

    def test_publication_publish_later(self):
        post = self.env['social_base.post'].sudo().create({
            'content': '<p>Brouillon</p>', 'author_id': self.b.id, 'state': 'draft'})
        self.assertFalse(self._notifs(self.a, 'post_new'), "un brouillon ne prévient personne")
        post.action_publish()
        self.assertEqual(len(self._notifs(self.a, 'post_new')), 1, "la publication prévient")

    # ── Commentaire ──────────────────────────────────────────────────────────

    def test_comment_notifies_post_author(self):
        post = self._post(self.a)
        self.env['social_base.comment'].sudo().create({
            'content': "Joli !", 'post_id': post.id, 'author_id': self.b.id})
        notif = self._notifs(self.a, 'post_comment')
        self.assertEqual(len(notif), 1)
        self.assertEqual(notif.actor_id, self.b)
        self.assertEqual(notif._mobile_kind(), 'comment')
        self.assertIn('B', notif.body)
        # Commenter sa propre publication ne se notifie pas soi-même.
        self.env['social_base.comment'].sudo().create({
            'content': "Merci", 'post_id': post.id, 'author_id': self.a.id})
        self.assertEqual(len(self._notifs(self.a, 'post_comment')), 1)

    # ── Réaction ─────────────────────────────────────────────────────────────

    def test_reaction_notifies_post_author_once(self):
        post = self._post(self.a)
        reaction = self.env['social_base.reaction'].sudo().create({
            'post_id': post.id, 'user_id': self.b.id, 'type': 'like'})
        notif = self._notifs(self.a, 'post_like')
        self.assertEqual(len(notif), 1)
        self.assertEqual(notif.actor_id, self.b)
        self.assertEqual(notif._mobile_kind(), 'reaction')
        # Changer de type réutilise la même réaction : pas de seconde notification.
        self.env['social_base.reaction'].sudo().create({
            'post_id': post.id, 'user_id': self.b.id, 'type': 'love'})
        self.assertEqual(reaction.type, 'love')
        self.assertEqual(len(self._notifs(self.a, 'post_like')), 1)
        # Réagir à sa propre publication : rien.
        self.env['social_base.reaction'].sudo().create({
            'post_id': post.id, 'user_id': self.a.id, 'type': 'like'})
        self.assertEqual(self._notifs(self.a, 'post_like').filtered(lambda n: n.actor_id == self.a), self.env['club_social_profile.notification'])

    # ── Rencontre ────────────────────────────────────────────────────────────

    def test_meet_notifies_connections(self):
        if 'social_meet.meet' not in self.env:
            self.skipTest("social_meet n'est pas installé sur cette base")
        self.env['club_social_profile.connection'].sudo().create({
            'user_id': self.c.id, 'connected_user_id': self.a.id, 'state': 'accepted'})
        now = fields.Datetime.now()
        meet = self.env['social_meet.meet'].sudo().create({
            'kind': 'now', 'host_user_id': self.c.id,
            'date_start': now, 'date_end': now + datetime.timedelta(hours=2),
            'audience': 'connections',
        })
        notif = self._notifs(self.a, 'meet_new')
        self.assertEqual(len(notif), 1, "connexion acceptée de l'hôte")
        self.assertEqual(notif.actor_id, self.c)
        self.assertEqual(notif.ref_model, 'social_meet.meet')
        self.assertEqual(notif.ref_id, meet.id)
        self.assertEqual(notif._mobile_kind(), 'meet')
        self.assertFalse(self._notifs(self.c, 'meet_new'), "l'hôte n'est pas prévenu")
        self.assertFalse(self._notifs(self.d, 'meet_new'), "d n'est pas connexion de l'hôte")

    # ── Nature mobile ────────────────────────────────────────────────────────

    def test_mobile_kind_mapping(self):
        cases = {'group_invitation': 'group_invite', 'post_comment': 'comment',
                 'post_like': 'reaction', 'post_new': 'publication', 'meet_new': 'meet',
                 'new_message': 'message', 'connection_request': 'connection_request'}
        for notif_type, kind in cases.items():
            notif = self.Notif.create({
                'user_id': self.a.id, 'actor_id': self.b.id, 'type': notif_type, 'body': 'x'})
            self.assertEqual(notif._mobile_kind(), kind, notif_type)
