"""Commentaires d'une publication dans l'API mobile."""
import datetime

from odoo import _, models
from odoo.exceptions import UserError


def iso(value):
    return value.replace(tzinfo=datetime.UTC).isoformat() if value else None


class SocialComment(models.Model):
    _inherit = 'social_base.comment'

    def _mobile_payload(self, user):
        self.ensure_one()
        Profile = self.env['club_social_profile.profile'].sudo()
        comment = self.sudo()
        author = comment.author_id
        reaction = comment.reaction_ids.filtered(lambda r: r.user_id.id == user.id)[:1]
        return {
            'id': comment.id,
            'body': (comment.content or '').strip(),
            'author_user_id': author.id,
            'author_name': Profile._display_name_for_user(author) if author else '',
            'is_mine': author.id == user.id,
            'date': iso(comment.create_date),
            'parent_id': comment.parent_id.id or None,
            'like_count': comment.like_count,
            'my_reaction': reaction.type if reaction else None,
        }

    def _mobile_delete_comment(self, user):
        """L'auteur du commentaire, celui de la publication ou un administrateur le retire."""
        self.ensure_one()
        comment = self.sudo()
        allowed = (
            comment.author_id.id == user.id
            or comment.post_id.author_id.id == user.id
            or user.has_group('social_base.group_social_admin')
        )
        if not allowed:
            raise UserError(_("Vous ne pouvez retirer que vos commentaires."))
        comment.unlink()
