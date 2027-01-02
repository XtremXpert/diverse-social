"""Grille de proximité dans l'API mobile (/api/social/v1). Contrat : README.md du module."""
import base64

from odoo import http
from odoo.exceptions import ValidationError
from odoo.http import request

from odoo.addons.social_nearby.models.position import DEFAULT_MEET_HOURS
from odoo.addons.social_mobile.controllers.main import API, ROUTE, error, iso, json_body, json_response


class SocialNearbyApi(http.Controller):

    def _member_or_error(self):
        if not request.env.user.has_group('social_base.group_social_user'):
            return error(403, 'not_member', "Réservé aux membres.")
        return None

    @http.route(f'{API}/position', methods=['POST'], **ROUTE)
    def report_position(self):
        """Position de l'appareil ; Odoo n'en garde que la case (≈ 550 m)."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        try:
            request.env['social_nearby.position']._api_report(body.get('latitude'), body.get('longitude'))
        except ValidationError as e:
            return error(400, 'invalid', str(e))
        return json_response({'shared': True})

    @http.route(f'{API}/position', methods=['DELETE'], **ROUTE)
    def forget_position(self):
        request.env['social_nearby.position']._api_forget()
        return json_response({'shared': False})

    @http.route(f'{API}/nearby', methods=['GET'], **ROUTE)
    def nearby(self, radius_km=None, **_kw):
        if err := self._member_or_error():
            return err
        try:
            radius = float(radius_km) if radius_km else None
        except ValueError:
            return error(400, 'invalid', "Rayon invalide.")
        grid = request.env['social_nearby.position']._api_grid(request.env.user, radius_km=radius)
        if grid is None:
            return error(409, 'no_position', "Partagez votre position pour voir la grille.")
        return json_response(dict(grid, meet_until=iso(grid['meet_until'])))

    @http.route(f'{API}/meet', methods=['POST'], **ROUTE)
    def meet(self):
        """Mode « Je veux rencontrer » : ``{"active": true, "hours": 3}`` (1 à 12 heures, 3 par
        défaut), ``"start"`` (ISO) pour une date et heure de début planifiées au lieu de maintenant,
        ``"latitude"`` et ``"longitude"`` pour un lieu de rencontre choisi ailleurs ;
        ``{"active": false}`` pour l'arrêter."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None or not isinstance(body.get('active'), bool):
            return error(400, 'invalid', "Corps attendu : {\"active\": true|false, \"hours\": 1–12}.")
        try:
            start_at = None
            if body.get('start'):
                try:
                    start_at = fields.Datetime.from_string(body['start'])
                except ValueError:
                    return error(400, 'invalid', "Date de début invalide (format ISO attendu).")
            until = request.env['social_nearby.position']._api_meet(
                body['active'], body.get('hours', DEFAULT_MEET_HOURS), body.get('latitude'),
                body.get('longitude'), start_at=start_at)
        except ValidationError as e:
            return error(400, 'invalid', str(e))
        if until is None:
            return error(409, 'no_position', "Partagez votre position pour activer ce mode.")
        position = request.env['social_nearby.position'].sudo().search(
            [('user_id', '=', request.env.uid)], limit=1)
        spot = position._meet_spot() if until else None
        return json_response({'meet_until': iso(until) if until else None, 'meet_spot': spot,
                              'meet_start_at': iso(position.meet_start_at) if position.meet_start_at else None})

    @http.route(f'{API}/safe_zones', methods=['GET'], **ROUTE)
    def safe_zones(self):
        """Safe Zones actives (lieux physiques de rencontre nommés)."""
        if err := self._member_or_error():
            return err
        return json_response({'safe_zones': request.env['social_nearby.safe_zone']._api_list()})

    @http.route(f'{API}/users/<int:user_id>/photo', methods=['GET'], **ROUTE)
    def user_photo(self, user_id, veiled=None):
        """Photo de profil. Par défaut la photo nette, servie seulement à son propriétaire et
        aux demandeurs dont la demande de photo a été acceptée. ``?veiled=1`` : la vignette
        floutée (grille, recherche), servie à tout membre qui peut voir ce profil."""
        if err := self._member_or_error():
            return err
        viewer = request.env.user
        profile = request.env['club_social_profile.profile'].sudo().search([('user_id', '=', user_id)], limit=1)
        if (not profile or not profile.profile_image or profile.is_banned or profile.is_shadow_banned
                or request.env['social_safety.block'].is_blocked(viewer, profile.user_id)):
            return error(404, 'not_found', "Photo introuvable.")
        if veiled in ('1', 'true'):
            if not profile._mobile_is_visible_to(viewer):
                return error(404, 'not_found', "Photo introuvable.")
            data = profile._mobile_veiled_image()
            if data is None:
                return error(404, 'not_found', "Photo introuvable.")
            return request.make_response(data, headers=[
                ('Content-Type', 'image/jpeg'), ('Cache-Control', 'private, max-age=300')])
        if not profile._mobile_photo_visible_to(viewer):
            return error(404, 'not_found', "Photo introuvable.")
        # Odoo 20 : un champ image est un BinaryValue (octets bruts), plus du base64.
        image = profile.profile_image
        return request.make_response(image.content, headers=[
            ('Content-Type', image.mimetype or 'image/png'), ('Cache-Control', 'private, max-age=300')])
