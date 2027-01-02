"""Désirs et limites dans l'API mobile (/api/social/v1/negotiation). Contrat : README.md."""
from odoo import http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from odoo.addons.social_mobile.controllers.main import API, ROUTE, error, json_body, json_response


class SocialMobileNegotiationApi(http.Controller):

    def _member_or_error(self):
        if not request.env.user.has_group('social_base.group_social_user'):
            return error(403, 'not_member', "Réservé aux membres.")
        return None

    # ── La fiche du membre ──────────────────────────────────────────────────

    @http.route(f'{API}/negotiation', methods=['GET'], **ROUTE)
    def get_negotiation(self, **_kw):
        if err := self._member_or_error():
            return err
        user = request.env.user
        fiche = request.env['social_negotiation.negotiation']._mobile_fiche(user)
        return json_response(fiche._mobile_fiche_payload(user))

    @http.route(f'{API}/negotiation', methods=['POST'], **ROUTE)
    def save_negotiation(self):
        """``{"relationship_status"?, "boundaries"?: {"hard", "soft", "off_table"}, "desires"?}``."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        user = request.env.user
        try:
            fiche = request.env['social_negotiation.negotiation']._mobile_fiche(user)
            fiche._mobile_update(body)
        except (ValueError, TypeError):
            return error(400, 'invalid',
                         "Fiche illisible : listes de textes attendues (limites, désirs).")
        except (UserError, ValidationError) as exc:
            return error(403, 'refused', str(exc))
        return json_response(fiche._mobile_fiche_payload(user))

    # ── Partage dans une conversation ──────────────────────────────────────

    @http.route(f'{API}/negotiation/share', methods=['POST'], **ROUTE)
    def share_negotiation(self):
        """``{"channel_id"}`` : un message porte le résumé, le partage attend l'accord."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        try:
            channel_id = int(body.get('channel_id'))
        except (TypeError, ValueError):
            return error(400, 'invalid', "Conversation à préciser.")
        user = request.env.user
        channel = request.env['discuss.channel'].sudo().browse(channel_id).exists()
        try:
            if not channel:
                raise AccessError('not found')
            channel._mobile_check_member(user)
        except AccessError:
            return error(404, 'not_found', "Conversation introuvable.")
        try:
            share = request.env['social_mobile_negotiation.share']._mobile_share(user, channel)
        except (UserError, ValidationError) as exc:
            return error(403, 'refused', str(exc))
        return json_response(share._mobile_payload(), status=201)

    @http.route(f'{API}/negotiation/shared/<int:negotiation_id>/accept', methods=['POST'], **ROUTE)
    def accept_shared(self, negotiation_id, **_kw):
        """L'autre membre accepte la réception de la fiche partagée."""
        if err := self._member_or_error():
            return err
        user = request.env.user
        share = request.env['social_mobile_negotiation.share']._mobile_accept(user, negotiation_id)
        if not share:
            return error(404, 'not_found', "Aucun partage en attente pour cette fiche.")
        return json_response(share._mobile_payload())

    @http.route(f'{API}/negotiation/shared', methods=['GET'], **ROUTE)
    def shared_in_channel(self, channel_id=None, **_kw):
        """La fiche partagée dans cette conversation, lisible seulement après accord."""
        if err := self._member_or_error():
            return err
        try:
            channel_id = int(channel_id)
        except (TypeError, ValueError):
            return error(400, 'invalid', "Conversation à préciser.")
        user = request.env.user
        channel = request.env['discuss.channel'].sudo().browse(channel_id).exists()
        try:
            if not channel:
                raise AccessError('not found')
            channel._mobile_check_member(user)
        except AccessError:
            return error(404, 'not_found', "Conversation introuvable.")
        share, state = request.env['social_mobile_negotiation.share']._mobile_shared_in_channel(user, channel)
        if state is None:
            return error(404, 'not_found', "Aucune fiche partagée dans cette conversation.")
        if state == 'pending':
            return error(403, 'pending',
                         "La fiche attend encore l'accord de l'autre membre.")
        Profile = request.env['club_social_profile.profile'].sudo()
        payload = share.negotiation_id._mobile_fiche_payload(user)
        payload['shared_by'] = {
            'user_id': share.shared_by.id,
            'nickname': Profile._display_name_for_user(share.shared_by),
        }
        payload['share_id'] = share.id
        return json_response(payload)
