from odoo import _, api, fields, models


class SocialMobilePhotoRequest(models.Model):
    """Demande de voir la photo nette d'un membre (photo voilée par défaut).

    Une ligne par paire (demandeur, membre visé) : acceptée, elle ouvre la photo nette au seul
    demandeur (``club_social_profile.profile._mobile_photo_visible_to``). Le membre visé décide.
    """

    _name = 'social_mobile.photo_request'
    _description = "Demande de photo (application mobile)"
    _order = 'create_date desc'

    requester_id = fields.Many2one('res.users', "Demandeur", required=True, index=True, ondelete='cascade')
    target_id = fields.Many2one('res.users', "Membre visé", required=True, index=True, ondelete='cascade')
    state = fields.Selection([
        ('pending', 'En attente'),
        ('accepted', 'Acceptée'),
        ('declined', 'Refusée'),
    ], default='pending', required=True, index=True)
    decided_at = fields.Datetime("Décidée le", readonly=True)

    _unique_request = models.Constraint(
        'UNIQUE(requester_id, target_id)', "Une seule demande de photo par paire de membres.")

    @api.model
    def _request(self, requester, target):
        """Crée (ou retrouve) la demande de ``requester`` pour la photo de ``target``.

        Retourne ``(demande, créée)`` : une demande en attente ou déjà acceptée est renvoyée
        telle quelle ; une demande refusée est rouverte et notifiée de nouveau.
        """
        existing = self.sudo().search([
            ('requester_id', '=', requester.id), ('target_id', '=', target.id)], limit=1)
        if existing and existing.state in ('pending', 'accepted'):
            return existing, False
        if existing:
            existing.sudo().write({'state': 'pending', 'decided_at': False})
            request = existing
        else:
            request = self.sudo().create({'requester_id': requester.id, 'target_id': target.id})
        self.env['club_social_profile.notification'].sudo()._notify(
            target.id, requester.id, 'photo_request', _("Demande de voir votre photo"),
            url='/api/social/v1/photo-requests/%s' % request.id,
            ref_model='social_mobile.photo_request', ref_id=request.id)
        return request, True

    def _decide(self, state):
        """Le membre visé accepte ou refuse : la photo nette s'ouvre (ou non) au seul demandeur."""
        self.ensure_one()
        if state not in ('accepted', 'declined'):
            raise ValueError(state)
        self.sudo().write({'state': state, 'decided_at': fields.Datetime.now()})
        return self.sudo()
