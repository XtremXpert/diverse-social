"""Rencontres : notification meet_new et visibilité « connections » (pont social_meet + social_notifications)."""
import datetime

from odoo import fields
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestMeetNotifications(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.d = (cls._make_member(f'{n}.meetnotif@example.com') for n in 'abd')
        cls.Notif = cls.env['club_social_profile.notification'].sudo()
        # b et a : connexions acceptées ; d : aucun lien.
        cls.env['club_social_profile.connection'].sudo().create({
            'user_id': cls.a.id, 'connected_user_id': cls.b.id, 'state': 'accepted'})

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

    def _meet(self, host, audience='connections', **vals):
        now = fields.Datetime.now()
        values = {
            'kind': 'now', 'host_user_id': host.id,
            'date_start': now, 'date_end': now + datetime.timedelta(hours=2),
            'audience': audience,
        }
        values.update(vals)
        return self.env['social_meet.meet'].sudo().create(values)

    def _notifs(self, user, notif_type='meet_new'):
        return self.Notif.search([('user_id', '=', user.id), ('type', '=', notif_type)])

    def test_connections_audience_notifies_the_connection_only(self):
        meet = self._meet(self.b, 'connections')
        notif = self._notifs(self.a)
        self.assertEqual(len(notif), 1, "a est connexion acceptée de l'hôte b")
        self.assertEqual(notif.actor_id, self.b)
        self.assertEqual(notif.ref_model, 'social_meet.meet')
        self.assertEqual(notif.ref_id, meet.id)
        self.assertEqual(notif._mobile_kind(), 'meet')
        self.assertFalse(self._notifs(self.b), "l'hôte n'est pas prévenu")
        self.assertFalse(self._notifs(self.d), "d n'a aucun lien avec l'hôte")

    def test_connections_audience_is_visible_to_the_connection(self):
        """La visibilité « connections » lit user_id / connected_user_id (pas requester_id)."""
        meet = self._meet(self.b, 'connections')
        self.assertTrue(meet._check_social_access(self.a))
        self.assertFalse(meet._check_social_access(self.d))
        self.assertTrue(meet._check_social_access(self.b), "l'hôte voit toujours sa rencontre")
        # Une fois annulée, plus personne (hors hôte) ne la voit.
        meet.action_cancel()
        self.assertFalse(meet._check_social_access(self.a))

    def test_circles_and_invited_audiences(self):
        circle_type = (self.env['social_circles.circle_type'].sudo().search([], limit=1)
                       or self.env['social_circles.circle_type'].sudo().create({'name': 'Amis'}))
        # Cercle partagé : l'hôte et « a » y figurent (même règle que social_meet, audience circles).
        self.env['social_circles.circle'].sudo().create({
            'profile_id': self.env['club_social_profile.profile'].sudo().get_or_create_for_user(self.a).id,
            'type_id': circle_type.id,
            'member_ids': [(6, 0, (self.a | self.b).ids)],
        })
        self._meet(self.b, 'circles')
        self.assertEqual(len(self._notifs(self.a)), 1, "a partage un cercle avec l'hôte")
        self.assertFalse(self._notifs(self.d))

    def test_push_carries_the_meet_notification(self):
        if 'social_mobile.push_queue' not in self.env:
            self.skipTest("social_mobile_push n'est pas installé sur cette base")
        self._meet(self.b, 'connections')
        row = self.env['social_mobile.push_queue'].sudo().search([('user_id', '=', self.a.id), ('kind', '=', 'meet')])
        self.assertEqual(len(row), 1)
        self.assertEqual(row._body(False), 'Nouvelle rencontre')
