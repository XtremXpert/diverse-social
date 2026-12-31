from odoo import fields, models


class DiscussChannelMember(models.Model):
    """Présence dans une conversation : qui la regarde en ce moment.

    L'application relève les messages de la conversation ouverte toutes les 4 secondes ; chaque
    relevé note l'heure sur le membre. Les appels s'appuient dessus : on n'appelle que quelqu'un
    qui est déjà dans la conversation, pour ne pas sonner son téléphone sans raison.
    """
    _inherit = 'discuss.channel.member'

    mobile_present_at = fields.Datetime(
        "Présent dans la conversation (application mobile)", copy=False,
        help="Dernier relevé de la conversation par l'application mobile du membre.",
    )
