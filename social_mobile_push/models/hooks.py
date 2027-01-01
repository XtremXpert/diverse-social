from odoo import api, models

from .push_queue import NOTIFIED_KINDS


class DiscussChannel(models.Model):
    _inherit = 'discuss.channel'

    def message_post(self, *, message_type="notification", **kwargs):
        message = super().message_post(message_type=message_type, **kwargs)
        if message_type == 'comment':
            self._mobile_push_new_message(message)
        return message

    def _mobile_push_new_message(self, message):
        """Notifie les autres membres d'une conversation mobile (à deux, de relation ou de groupe).

        Les canaux Discuss (``channel``), souvent nombreux, se lisent dans l'application sans
        notification, comme sur le site."""
        Queue = self.env['social_mobile.push_queue']
        for channel in self.sudo():
            if channel.channel_type not in ('chat', 'group'):
                continue  # canaux Discuss : jamais de notification mobile
            author = message.author_id.user_ids[:1]
            recipients = channel.channel_member_ids.partner_id.filtered(
                lambda p: p != message.author_id).user_ids
            Queue._enqueue(recipients, 'message', channel=channel, author=author)


class SocialRelationMember(models.Model):
    _inherit = 'social_relation.member'

    @api.model_create_multi
    def create(self, vals_list):
        members = super().create(vals_list)
        members._mobile_push_state_change()
        return members

    def write(self, vals):
        before = {m.id: m.state for m in self}
        res = super().write(vals)
        if 'state' in vals:
            self.filtered(lambda m: before.get(m.id) != m.state)._mobile_push_state_change()
        return res

    def _mobile_push_state_change(self):
        """Invitation reçue → l'invité ; proposition à approuver → les autres membres."""
        Queue = self.env['social_mobile.push_queue']
        for member in self.sudo():
            relation = member.relation_id
            if member.state == 'invited':
                Queue._enqueue(member.user_id, 'relation_invite', relation=relation)
            elif member.state == 'proposed':
                approvers = relation.accepted_user_ids - member.approval_user_ids
                if approvers:
                    Queue._enqueue(approvers, 'relation_proposal', relation=relation)


class ClubSocialNotificationPush(models.Model):
    """Toutes les notifications in-app qui sortent de la messagerie partent aussi sur le téléphone.

    Même canal que les notifications du site (``club_social_profile.notification``) : publication
    dans mon cercle ou une relation, commentaire ou réaction sur ma publication, invitation à un
    groupe, nouvelle rencontre. Textes neutres (``BODIES``), jamais le nom ni le contenu.
    """
    _inherit = 'club_social_profile.notification'

    @api.model_create_multi
    def create(self, vals_list):
        notifications = super().create(vals_list)
        Queue = self.env['social_mobile.push_queue']
        for notif in notifications.sudo():
            kind = notif._mobile_kind()
            user = notif.user_id
            if (kind in NOTIFIED_KINDS and user.active
                    and user.has_group('social_base.group_social_user')):
                Queue._enqueue(user, kind, author=notif.actor_id)
        return notifications


class ResUsersApikeys(models.Model):
    _inherit = 'res.users.apikeys'

    @api.model
    def _social_mobile_revoke_all(self):
        """Suppression du compte : plus de notifications vers ses iPhone."""
        self.env['social_mobile.device']._api_unregister()
        return super()._social_mobile_revoke_all()
