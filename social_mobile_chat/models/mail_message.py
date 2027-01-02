from odoo import fields, models


class MailMessage(models.Model):
    """Message retiré dans la messagerie mobile (lot serveur 2).

    L'auteur retire son message, ou un administrateur de groupe retire n'importe quel message
    de la conversation du groupe : le corps est vidé et les pièces jointes supprimées pour les
    deux côtés ; l'application affiche le marqueur « Message supprimé ».
    """

    _inherit = 'mail.message'

    mobile_deleted = fields.Boolean(
        "Supprimé (application mobile)", default=False, copy=False, readonly=True,
        help="Message retiré par son auteur ou un administrateur du groupe.")
