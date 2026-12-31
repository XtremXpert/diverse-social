from odoo import fields, models

# Type de conversation d'un groupe : le lobby (tous les membres), la conversation des
# administrateurs, ou une autre conversation nommée dans le même groupe.
GROUP_KINDS = [
    ('lobby', 'Lobby'),
    ('admin', 'Administration'),
    ('other', 'Autre'),
]


class DiscussChannel(models.Model):
    """Conversation rattachée à un groupe du réseau social (``social_group_discuss``).

    Le lien est porté par le canal : un groupe a plusieurs conversations (un lobby, une
    conversation d'administration, et autant d'autres que ses administrateurs en créent).
    """
    _inherit = 'discuss.channel'

    social_group_id = fields.Many2one(
        'social_group.group', "Groupe", index=True, ondelete='set null', copy=False, readonly=True)
    social_group_kind = fields.Selection(
        GROUP_KINDS, "Type de conversation de groupe", default='other', required=True, copy=False, readonly=True)
