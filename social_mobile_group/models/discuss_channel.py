from odoo import models

from odoo.addons.social_mobile_chat.models.discuss_channel import iso


class DiscussChannel(models.Model):
    _inherit = 'discuss.channel'

    def _mobile_payload(self, user):
        """Résumé d'une conversation pour l'application : la liste plate porte aussi le groupe
        du réseau social dont la conversation est le lobby, l'administration ou une autre."""
        payload = super()._mobile_payload(user)
        payload.update({
            'group_id': self.social_group_id.id or None,
            'group_kind': self.social_group_kind if self.social_group_id else None,
        })
        return payload


class SocialGroup(models.Model):
    _inherit = 'social_group.group'

    def _mobile_group_payload(self, user):
        """Un groupe vu de l'application mobile : son nom, combien il a de conversations **pour ce
        membre** (la conversation des administrateurs n'est comptée que pour eux), ses non-lus, et
        la conversation active où l'application arrive quand on touche le groupe."""
        self.ensure_one()
        channels = self._visible_conversations(user)
        mine = channels.channel_member_ids.filtered(lambda m: m.partner_id == user.partner_id)
        dates = [c.last_interest_dt or c.create_date for c in channels]
        return {
            'id': self.id,
            'name': self.name,
            'description': self.description or '',
            'member_count': self.member_count,
            'is_admin': self.is_admin(user),
            'conversation_count': len(channels),
            'unread': sum(mine.mapped('message_unread_counter')),
            'last_activity': iso(max(dates)) if dates else None,
            'active_chat_id': self._active_conversation(user).id or None,
        }

    def _visible_conversations(self, user):
        """Conversations du groupe où ``user`` est membre, dans l'ordre d'affichage (lobby, admin,
        puis les autres par activité récente)."""
        self.ensure_one()
        return self._member_conversations(user)
