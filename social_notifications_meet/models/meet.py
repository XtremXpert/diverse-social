"""Notification in-app d'une nouvelle rencontre et visibilité « connections » (social_meet)."""
from odoo import _, api, models


class SocialMeetNotification(models.Model):
    _inherit = 'social_meet.meet'

    @api.model_create_multi
    def create(self, vals_list):
        meets = super().create(vals_list)
        for meet in meets.sudo():
            meet._notify_new_meet()
        return meets

    def _check_social_access(self, user=None):
        """Corrige l'audience « connections » : ``club_social_profile.connection`` porte
        ``user_id`` et ``connected_user_id``, pas ``requester_id`` / ``addressee_id``.
        Le reste (état, blocage, invités, cercles, membres, proximité) suit ``social_meet``.
        """
        self.ensure_one()
        user = user or self.env.user
        if self.audience == 'connections' and user != self.host_user_id:
            if self.state not in ('open', 'full'):
                return False
            if self.env['social_safety.block'].sudo().is_blocked(self.host_user_id, user):
                return False
            return bool(self.env['club_social_profile.connection'].sudo().search_count([
                ('state', '=', 'accepted'),
                '|',
                '&', ('user_id', '=', self.host_user_id.id), ('connected_user_id', '=', user.id),
                '&', ('user_id', '=', user.id), ('connected_user_id', '=', self.host_user_id.id),
            ]))
        return super()._check_social_access(user)

    def _notify_new_meet(self):
        """Notification ``meet_new`` aux membres qui peuvent voir la rencontre, jamais l'hôte.

        Audience : ``invited`` → les participants existants ; ``connections`` → connexions
        acceptées de l'hôte ; ``circles`` → membres des cercles de l'hôte ; ``nearby`` →
        membres partageant leur zone ; ``members`` → tout le réseau social.
        """
        self.ensure_one()
        host = self.host_user_id
        if not host:
            return
        env = self.env
        candidates = env['res.users']
        if self.audience == 'invited':
            candidates |= self.participant_ids.user_id
        elif self.audience == 'connections':
            connections = env['club_social_profile.connection'].sudo().search([
                ('state', '=', 'accepted'),
                '|', ('user_id', '=', host.id), ('connected_user_id', '=', host.id),
            ])
            candidates |= connections.user_id | connections.connected_user_id
        elif self.audience == 'circles':
            circles = env['social_circles.circle'].sudo().search([('member_ids', 'in', [host.id])])
            candidates |= circles.member_ids
        elif self.audience == 'members':
            candidates |= env['res.users'].sudo().search([]).filtered(
                lambda u: u.active and u.has_group('social_base.group_social_user'))
        else:  # nearby : ceux qui partagent leur zone, comme la grille
            if 'social_nearby.position' in env:
                candidates |= env['social_nearby.position'].sudo().search([]).user_id
        recipients = (candidates - host).filtered(
            lambda u: u.active and u.has_group('social_base.group_social_user')
            and self._check_social_access(u))
        Notification = env['club_social_profile.notification']
        for user in recipients:
            Notification._notify(
                user_id=user.id, actor_id=host.id, notif_type='meet_new',
                body=_("Une nouvelle rencontre est proposée."),
                ref_model='social_meet.meet', ref_id=self.id)
