from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class SocialGroupActiveChat(models.Model):
    """Conversation active d'un groupe pour un membre : la dernière qu'il a ouverte.

    Une ligne par groupe et par membre ; sans ligne, la conversation active est le lobby du
    groupe. La ligne peut survivre à un départ (conversation quittée, administrateur redevenu
    simple membre) : la lecture la vérifie et retombe alors sur le lobby.
    """
    _name = 'social_group.active_chat'
    _description = "Conversation active d'un groupe pour un membre"

    group_id = fields.Many2one(
        'social_group.group', "Groupe", required=True, ondelete='cascade', index=True)
    user_id = fields.Many2one(
        'res.users', "Membre", required=True, ondelete='cascade', index=True)
    channel_id = fields.Many2one(
        'discuss.channel', "Conversation", required=True, ondelete='cascade', index=True)

    _sql_constraints = [
        ('group_user_unique', 'unique(group_id, user_id)',
         "Une seule conversation active par groupe et par membre."),
    ]

    @api.constrains('channel_id', 'group_id')
    def _check_channel_of_group(self):
        for row in self:
            if row.channel_id.social_group_id != row.group_id:
                raise ValidationError(_("Cette conversation n'est pas celle de ce groupe."))
