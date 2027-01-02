"""Discrétion dans l'API mobile (/privacy) et demandes de photo (/photo-requests).

Contrat : README.md du module, « Discrétion » et « Photo voilée ».
"""
import datetime

from odoo import http
from odoo.http import request

from .main import API, ROUTE, error, iso, json_body, json_response


def _parse_iso(value):
    """Date ISO 8601 → datetime naïf UTC (``False`` si vide) ; ``ValueError`` si illisible."""
    if value in (None, ''):
        return False
    if not isinstance(value, str):
        raise ValueError(value)
    parsed = datetime.datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(datetime.UTC).replace(tzinfo=None)
    return parsed


class SocialMobilePrivacyApi(http.Controller):

    def _member_or_error(self):
        if not request.env.user.has_group('social_base.group_social_user'):
            return error(403, 'not_member', "Réservé aux membres.")
        return None

    def _my_profile(self):
        return request.env['club_social_profile.profile'].sudo().get_or_create_for_user(request.env.user)

    def _privacy_payload(self, profile):
        return {
            'grid_visibility': profile.grid_visibility,
            'invisible_until': iso(profile.invisible_until),
            'photo_visibility': profile.photo_visibility,
        }

    # ── GET/POST /privacy ────────────────────────────────────────────────────

    @http.route(f'{API}/privacy', methods=['GET'], **ROUTE)
    def get_privacy(self):
        """Mes réglages de discrétion : qui me voit dans la grille, jusqu'à quand je suis
        invisible, ma photo (voilée)."""
        if err := self._member_or_error():
            return err
        return json_response(self._privacy_payload(self._my_profile()))

    @http.route(f'{API}/privacy', methods=['POST'], **ROUTE)
    def set_privacy(self):
        """Modifie les réglages reçus (les autres restent tels quels) : ``grid_visibility``
        (all / verified / circle), ``invisible_until`` (ISO ou null), ``photo_visibility``."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        profile = self._my_profile()
        vals = {}
        if 'grid_visibility' in body:
            allowed = {v for v, _label in profile._fields['grid_visibility'].selection}
            if body['grid_visibility'] not in allowed:
                return error(400, 'invalid', "Valeur inconnue pour « grid_visibility ».")
            vals['grid_visibility'] = body['grid_visibility']
        if 'photo_visibility' in body:
            allowed = {v for v, _label in profile._fields['photo_visibility'].selection}
            if body['photo_visibility'] not in allowed:
                return error(400, 'invalid', "Valeur inconnue pour « photo_visibility ».")
            vals['photo_visibility'] = body['photo_visibility']
        if 'invisible_until' in body:
            try:
                until = _parse_iso(body['invisible_until'])
            except (ValueError, TypeError):
                return error(400, 'invalid', "Date « invisible_until » illisible (format ISO attendu).")
            vals['invisible_until'] = until
        if vals:
            profile.sudo().write(vals)
        return json_response(self._privacy_payload(profile))

    # ── Demandes de photo ────────────────────────────────────────────────────

    @http.route(f'{API}/members/<int:user_id>/photo-request', methods=['POST'], **ROUTE)
    def photo_request(self, user_id):
        """Demande la photo nette d'un membre : ``201 {"id"}`` ; ``200`` si une demande est déjà
        en attente ou acceptée. L'autre reçoit une notification et décide."""
        if err := self._member_or_error():
            return err
        me = request.env.user
        if user_id == me.id:
            return error(400, 'invalid', "C'est votre propre photo.")
        target = request.env['res.users'].sudo().browse(user_id).exists()
        Profile = request.env['club_social_profile.profile'].sudo()
        profile = Profile.search([('user_id', '=', user_id)], limit=1) if target else Profile
        if (not target.active or not profile or not profile._mobile_is_visible_to(me)
                or request.env['social_safety.block'].sudo().is_blocked(me, target)):
            return error(404, 'not_found', "Membre introuvable.")
        photo_request, created = request.env['social_mobile.photo_request'].sudo()._request(me, target)
        return json_response({'id': photo_request.id, 'state': photo_request.state},
                             status=201 if created else 200)

    @http.route(f'{API}/photo-requests', methods=['GET'], **ROUTE)
    def incoming_photo_requests(self):
        """Demandes de photo reçues, en attente de ma décision."""
        if err := self._member_or_error():
            return err
        me = request.env.user
        Profile = request.env['club_social_profile.profile'].sudo()
        requests = request.env['social_mobile.photo_request'].sudo().search([
            ('target_id', '=', me.id), ('state', '=', 'pending')], order='id desc')
        return json_response({'items': [{
            'id': item.id,
            'user_id': item.requester_id.id,
            'nickname': Profile._display_name_for_user(item.requester_id),
            'created_at': iso(item.create_date),
        } for item in requests]})

    def _decidable_request(self, request_id, state):
        me = request.env.user
        item = request.env['social_mobile.photo_request'].sudo().browse(request_id).exists()
        if not item or item.target_id != me:
            return error(404, 'not_found', "Demande introuvable.")
        if item.state != 'pending':
            return error(409, 'not_pending', "Cette demande a déjà été décidée.")
        item._decide(state)
        return json_response({'id': item.id, 'state': item.state})

    @http.route(f'{API}/photo-requests/<int:request_id>/accept', methods=['POST'], **ROUTE)
    def accept_photo_request(self, request_id):
        """Accepte la demande : le demandeur (et lui seul) reçoit alors ma photo nette."""
        if err := self._member_or_error():
            return err
        return self._decidable_request(request_id, 'accepted')

    @http.route(f'{API}/photo-requests/<int:request_id>/decline', methods=['POST'], **ROUTE)
    def decline_photo_request(self, request_id):
        """Refuse la demande : ma photo reste voilée pour ce demandeur."""
        if err := self._member_or_error():
            return err
        return self._decidable_request(request_id, 'declined')
