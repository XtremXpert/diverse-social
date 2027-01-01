from odoo import models


class ClubSocialProfileMemberCard(models.Model):
    _inherit = 'club_social_profile.profile'

    def _mobile_is_visible_to(self, viewer):
        """La fiche de ce profil est-elle visible par ``viewer`` dans l'application ?

        Visible : soi-même, un profil « membres » ou une connexion acceptée. Jamais un profil
        banni. Point d'extension : le mode invisible (discrétion) et le profil libertin
        surchargent ce test, qui vaut aussi pour la recherche (``social_search``).
        """
        self.ensure_one()
        if self.user_id == viewer:
            return True
        if getattr(self, 'is_banned', False):
            return False
        if self.visibility == 'members':
            return True
        Connection = self.env['club_social_profile.connection'].sudo()
        return bool(Connection.is_connected(viewer, self.user_id)
                    or Connection.is_connected(self.user_id, viewer))
