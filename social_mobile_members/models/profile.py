from odoo import models


class ClubSocialProfileMemberCard(models.Model):
    """Champs du profil libertin exposés sur la fiche d'un membre (lot serveur 2).

    La visibilité de la fiche (``_mobile_is_visible_to``) et les adresses de photo
    (``_mobile_avatar_url``, ``_mobile_avatar_url_for``) vivent dans ``social_mobile`` :
    elles servent aussi la recherche et la grille de proximité.
    """

    _inherit = 'club_social_profile.profile'

    def _mobile_libertine_fields(self):
        """statut, rôle, expérience, ce que je cherche, « je ne joue pas sans mon partenaire »."""
        self.ensure_one()
        return {
            'statut': self.statut or None,
            'role': self._mobile_role(),
            'experience': self._mobile_experience(),
            'looking_for': self.looking_for or None,
            'partner_required': bool(self.partner_required),
        }
