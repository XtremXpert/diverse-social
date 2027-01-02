"""Partage d'une fiche « désirs et limites » dans une conversation, sur accord mutuel."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class NegotiationShare(models.Model):
    """Un partage : la fiche d'un membre, posée dans une conversation.

    Tant que l'autre membre n'a pas accepté la réception (``state = pending``), la fiche n'est
    lisible par personne dans la conversation — « visible sur accord mutuel ».
    """
    _name = 'social_mobile_negotiation.share'
    _description = "Partage d'une fiche désirs et limites"
    _order = 'id desc'

    negotiation_id = fields.Many2one(
        'social_negotiation.negotiation', "Fiche", required=True,
        ondelete='cascade', index=True)
    channel_id = fields.Many2one(
        'discuss.channel', "Conversation", required=True,
        ondelete='cascade', index=True)
    shared_by = fields.Many2one(
        'res.users', "Partagée par", required=True,
        ondelete='cascade', index=True)
    state = fields.Selection([
        ('pending', 'En attente de l’accord'),
        ('accepted', 'Acceptée'),
    ], default='pending', required=True, index=True)
    accepted_by = fields.Many2one('res.users', "Acceptée par", ondelete='set null')
    accepted_at = fields.Datetime("Acceptée le")
    message_id = fields.Many2one('mail.message', "Message du résumé", ondelete='set null')

    def _mobile_payload(self):
        self.ensure_one()
        return {
            'id': self.id,
            'negotiation_id': self.negotiation_id.id,
            'channel_id': self.channel_id.id,
            'state': self.state,
            'message_id': self.message_id.id or None,
        }

    # ── Actions ───────────────────────────────────────────────────────────────

    @api.model
    def _mobile_share(self, user, channel):
        """Partage la fiche de ``user`` dans ``channel`` : un message porte le résumé."""
        fiche = self.env['social_negotiation.negotiation']._mobile_fiche(user)
        share = self.sudo().search([
            ('negotiation_id', '=', fiche.id),
            ('channel_id', '=', channel.id),
            ('shared_by', '=', user.id),
            ('state', '=', 'pending'),
        ], limit=1)
        if not share:
            share = self.sudo().create({
                'negotiation_id': fiche.id,
                'channel_id': channel.id,
                'shared_by': user.id,
            })
        message = channel._mobile_post(user, fiche._mobile_summary(user))
        share.message_id = self.env['mail.message'].sudo().browse(message['id'])
        return share

    @api.model
    def _mobile_accept(self, user, negotiation_id):
        """L'autre membre d'une conversation accepte la réception de la fiche.

        Retourne le partage accepté, ou un recordset vide (404 côté API).
        """
        for share in self.sudo().search([
            ('negotiation_id', '=', int(negotiation_id)), ('state', '=', 'pending'),
        ]):
            channel = share.channel_id
            if not channel or not channel.active:
                continue
            if share.shared_by == user:
                continue
            try:
                channel._mobile_check_member(user)
            except AccessError:
                continue
            share.write({
                'state': 'accepted',
                'accepted_by': user.id,
                'accepted_at': fields.Datetime.now(),
            })
            return share
        return self.sudo().browse()

    @api.model
    def _mobile_shared_in_channel(self, user, channel):
        """``(partage, état)`` de la fiche partagée dans ``channel`` pour ``user``.

        état : ``'ok'`` (accord donné, la fiche se lit), ``'pending'`` (partage posé, accord
        attendu) ou ``None`` (aucun partage dans cette conversation).
        """
        shares = self.sudo().search([('channel_id', '=', channel.id)])
        if not shares:
            return self.sudo().browse(), None
        for share in shares:
            if share.state == 'accepted' and user in (share.shared_by, share.accepted_by):
                return share, 'ok'
        return shares[:1], 'pending'
