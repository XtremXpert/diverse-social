"""Déclencheurs de notifications mobiles hors messagerie : publication, commentaire, réaction, groupe, rencontre."""
import datetime

from odoo import fields
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestPushTriggers(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.c = (cls._make_member(f'{n}.pushtrig@example.com') for n in 'abc')
        cls.Queue = cls.env['social_mobile.push_queue'].sudo()
        # b est dans le cercle de a ; a et c sont connexions acceptées.
        cls.env['social_circles.circle'].sudo().create({
            'profile_id': cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(cls.a).id,
            'type_id': (cls.env['social_circles.circle_type'].sudo().search([], limit=1)
                        or cls.env['social_circles.circle_type'].sudo().create({'name': 'Amis'})).id,
            'member_ids': [(6, 0, cls.b.ids)],
        })
        cls.env['club_social_profile.connection'].sudo().create({
            'user_id': cls.c.id, 'connected_user_id': cls.a.id, 'state': 'accepted'})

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

    def _queued(self, user, kind=None):
        domain = [('user_id', '=', user.id)]
        if kind:
            domain.append(('kind', '=', kind))
        return self.Queue.search(domain)

    def _post(self, author):
        return self.env['social_base.post'].sudo().create({
            'content': '<p>Une publication</p>', 'author_id': author.id, 'state': 'published'})

    # ── Publication, commentaire, réaction ───────────────────────────────────

    def test_publication_push_is_neutral(self):
        self._post(self.b)
        row = self._queued(self.a, 'publication')
        self.assertEqual(len(row), 1, "publication de b dans le cercle de a : poussée pour a")
        self.assertEqual(row.author_id, self.b)
        self.assertEqual(row._body(False), 'Nouvelle publication', "texte neutre : ni nom ni contenu")
        payload = row._payload({'show_sender': False})
        self.assertEqual(payload['aps']['alert']['body'], 'Nouvelle publication')

    def test_comment_and_reaction_push(self):
        post = self._post(self.a)
        self.env['social_base.comment'].sudo().create({
            'content': "Joli", 'post_id': post.id, 'author_id': self.b.id})
        self.env['social_base.reaction'].sudo().create({
            'post_id': post.id, 'user_id': self.b.id, 'type': 'like'})
        comment = self._queued(self.a, 'comment')
        self.assertEqual(len(comment), 1)
        self.assertEqual(comment._body(False), 'Nouveau commentaire')
        reaction = self._queued(self.a, 'reaction')
        self.assertEqual(len(reaction), 1)
        self.assertEqual(reaction._body(False), 'Nouvelle réaction')

    # ── Invitation à un groupe ───────────────────────────────────────────────

    def test_group_invite_push(self):
        group = self.env['social_group.group'].sudo().create({
            'name': "Randonnée", 'member_ids': [(6, 0, self.a.ids)], 'admin_ids': [(6, 0, self.a.ids)]})
        self.env['social_group.invitation'].sudo().create({
            'group_id': group.id, 'invitee_user_id': self.c.id, 'inviter_user_id': self.a.id})
        row = self._queued(self.c, 'group_invite')
        self.assertEqual(len(row), 1, "l'invitation du site passe aussi par la poussée mobile")
        self.assertEqual(row.author_id, self.a)
        self.assertEqual(row._body(False), 'Nouvelle invitation')

    # ── Rencontre ────────────────────────────────────────────────────────────

    def test_meet_push(self):
        if 'social_meet.meet' not in self.env:
            self.skipTest("social_meet n'est pas installé sur cette base")
        now = fields.Datetime.now()
        self.env['social_meet.meet'].sudo().create({
            'kind': 'now', 'host_user_id': self.c.id,
            'date_start': now, 'date_end': now + datetime.timedelta(hours=2),
            'audience': 'connections',
        })
        row = self._queued(self.a, 'meet')
        self.assertEqual(len(row), 1, "a est connexion de l'hôte")
        self.assertEqual(row.author_id, self.c)
        self.assertEqual(row._body(False), 'Nouvelle rencontre')

    # ── Pas de doublon pour la messagerie ────────────────────────────────────

    def test_message_notification_is_not_doubled(self):
        """Le type new_message garde son déclencheur de messagerie : pas de seconde poussée ici."""
        self.env['club_social_profile.notification'].sudo()._notify(
            user_id=self.a.id, actor_id=self.b.id, notif_type='new_message', body='x')
        self.assertFalse(self._queued(self.a, 'message'))
