"""Fiche « désirs et limites » du membre dans l'API mobile (/api/social/v1/negotiation).

Contrat : README.md du module. La fiche est un ``social_negotiation.negotiation`` personnel
(initiateur = le membre, sans partenaire) : une catégorie par liste (limites dures, limites douces,
hors de la table, désirs). Chaque enregistrement est une nouvelle version datée (``version`` et
``write_date``).
"""
import datetime

from odoo import _, api, models
from odoo.exceptions import UserError

# Clé de l'API -> catégorie du document de négociation.
BOUNDARY_CATEGORIES = {
    'hard': 'hard_limit',
    'soft': 'soft_limit',
    'off_table': 'off_table',
}
DESIRE_CATEGORY = 'desire'
FICHE_CATEGORIES = tuple(BOUNDARY_CATEGORIES.values()) + (DESIRE_CATEGORY,)
MAX_ITEMS = 100
MAX_TEXT = 200
SUMMARY_MAX = 2000


def iso(value):
    return value.replace(tzinfo=datetime.UTC).isoformat() if value else None


def clean_list(value):
    """Liste de textes (chaînes non vides), sinon ValueError (400 côté API)."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError('list expected')
    texts = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError('string expected')
        item = item.strip()
        if item:
            texts.append(item[:MAX_TEXT])
    if len(texts) > MAX_ITEMS:
        raise ValueError('too many items')
    return texts


class SocialNegotiation(models.Model):
    _inherit = 'social_negotiation.negotiation'

    @api.model
    def _mobile_fiche(self, user):
        """La fiche du membre courant (initiateur, sans partenaire), créée à la demande."""
        Fiche = self.sudo()
        fiche = Fiche.search([('initiator_id', '=', user.id), ('partner_id', '=', False)],
                             order='id desc', limit=1)
        if not fiche:
            fiche = Fiche.create({'initiator_id': user.id, 'partner_id': False})
        return fiche

    def _mobile_fiche_payload(self, user):
        """Réponse de GET /negotiation : la fiche telle que l'application la montre."""
        self.ensure_one()
        fiche = self.sudo()
        items = fiche.item_ids.sorted(lambda item: (item.sequence, item.id))

        def texts(category):
            return [item.text for item in items if item.category == category]

        return {
            'id': fiche.id,
            'relationship_status': fiche.relationship_status or None,
            'boundaries': {key: texts(category) for key, category in BOUNDARY_CATEGORIES.items()},
            'desires': texts(DESIRE_CATEGORY),
            'updated_at': iso(fiche.write_date),
            'shared_with': fiche._mobile_shared_with(),
        }

    def _mobile_shared_with(self):
        """Avec qui la fiche est partagée : un membre par destinataire, accepté ou non."""
        self.ensure_one()
        Profile = self.env['club_social_profile.profile'].sudo()
        Share = self.env['social_mobile_negotiation.share'].sudo()
        entries = {}
        for share in Share.search([('negotiation_id', '=', self.id)]):
            partners = share.channel_id.channel_member_ids.partner_id
            for partner in partners:
                recipient = (partner.user_ids - share.shared_by)[:1]
                if not recipient:
                    continue
                entry = entries.setdefault(recipient.id, {
                    'user_id': recipient.id,
                    'nickname': Profile._display_name_for_user(recipient),
                    'accepted': False,
                })
                if share.state == 'accepted' and share.accepted_by == recipient:
                    entry['accepted'] = True
        return sorted(entries.values(), key=lambda entry: entry['user_id'])

    def _mobile_update(self, body):
        """Enregistre les clés présentes dans ``body`` et crée une nouvelle version datée.

        Les clés absentes restent telles quelles. Un contenu illisible lève ValueError (400).
        """
        self.ensure_one()
        fiche = self.sudo()
        vals = {'version': fiche.version + 1}
        if 'relationship_status' in body:
            value = body.get('relationship_status')
            if value is not None and not isinstance(value, str):
                raise ValueError('string expected')
            vals['relationship_status'] = (value or '').strip()[:MAX_TEXT] or False

        lists = {}
        if 'boundaries' in body:
            boundaries = body.get('boundaries')
            if boundaries is None:
                boundaries = {}
            if not isinstance(boundaries, dict):
                raise ValueError('boundaries must be an object')
            unknown = set(boundaries) - set(BOUNDARY_CATEGORIES)
            if unknown:
                raise ValueError('unknown boundary key')
            for key, category in BOUNDARY_CATEGORIES.items():
                if key in boundaries:
                    lists[category] = clean_list(boundaries[key])
        if 'desires' in body:
            lists[DESIRE_CATEGORY] = clean_list(body.get('desires'))

        fiche.write(vals)
        if lists:
            fiche.item_ids.filtered(lambda item: item.category in lists).sudo().unlink()
            Item = self.env['social_negotiation.item'].sudo()
            for category, texts in lists.items():
                for rank, text in enumerate(texts, start=1):
                    Item.create({
                        'negotiation_id': fiche.id,
                        'category': category,
                        'text': text,
                        'sequence': rank * 10,
                    })
        return fiche

    def _mobile_summary(self, user):
        """Résumé texte de la fiche, posté dans la conversation au moment du partage."""
        self.ensure_one()
        data = self._mobile_fiche_payload(user)
        Profile = self.env['club_social_profile.profile'].sudo()

        def listed(values):
            return ", ".join(values) if values else _("—")

        lines = [_("Désirs et limites — %(name)s", name=Profile._display_name_for_user(user))]
        if data['relationship_status']:
            lines.append(_("Situation : %s", data['relationship_status']))
        lines.append(_("Limites dures : %s", listed(data['boundaries']['hard'])))
        lines.append(_("Limites douces : %s", listed(data['boundaries']['soft'])))
        lines.append(_("Hors de la table : %s", listed(data['boundaries']['off_table'])))
        lines.append(_("Désirs : %s", listed(data['desires'])))
        lines.append(_("Visible sur accord mutuel : l'autre membre accepte la réception pour lire la fiche."))
        return "\n".join(lines)[:SUMMARY_MAX]
