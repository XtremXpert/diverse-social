"""Cercles personnels nommés dans l'API mobile (/relation-types). Contrat : README.md.

« Mes relations » : le membre crée ses propres cercles (nom libre, ``social_circles.circle``
avec un type de cercle personnel dont il est propriétaire) et y range directement une personne,
sans consentement ni invitation. Visible de lui seul.
"""
from odoo import http
from odoo.exceptions import ValidationError
from odoo.http import request

from odoo.addons.social_mobile.controllers.main import API, ROUTE, error, json_body, json_response

MAX_NAME = 60
MAX_DESCRIPTION = 500


class SocialMobileCirclesApi(http.Controller):

    def _member_or_error(self):
        if not request.env.user.has_group('social_base.group_social_user'):
            return error(403, 'not_member', "Réservé aux membres.")
        return None

    def _my_profile(self):
        return request.env['club_social_profile.profile'].sudo().get_or_create_for_user(request.env.user)

    def _my_circle(self, circle_id):
        """Mon cercle (celui de mon profil), ou ``None`` (404 : sans dire s'il existe)."""
        circle = request.env['social_circles.circle'].sudo().browse(circle_id).exists()
        if not circle or circle.profile_id.user_id != request.env.user:
            return None
        return circle

    def _item(self, circle):
        return {
            'id': circle.id,
            'name': circle.display_name,
            'description': circle.description or '',
            'member_count': circle.member_count,
        }

    @http.route(f'{API}/relation-types', methods=['GET'], **ROUTE)
    def list_relation_types(self):
        """Mes cercles personnels nommés : ``{"items": [{"id", "name", "description",
        "member_count"}]}``."""
        if err := self._member_or_error():
            return err
        profile = self._my_profile()
        circles = request.env['social_circles.circle'].sudo().search(
            [('profile_id', '=', profile.id)], order='sequence asc, id asc')
        return json_response({'items': [self._item(circle) for circle in circles]})

    @http.route(f'{API}/relation-types', methods=['POST'], **ROUTE)
    def create_relation_type(self):
        """Crée un cercle personnel nommé : ``{"name", "description"?}`` → ``201 {"id"}``."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        name = body.get('name')
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_NAME:
            return error(400, 'invalid', "« name » est requis (texte, %s caractères au plus)." % MAX_NAME)
        description = body.get('description')
        if description is not None and not isinstance(description, str):
            return error(400, 'invalid', "« description » doit être un texte.")
        if len((description or '').strip()) > MAX_DESCRIPTION:
            return error(400, 'invalid', "« description » : %s caractères au plus." % MAX_DESCRIPTION)
        try:
            circle = self._my_profile().create_personal_circle(name, description or '')
        except ValidationError as e:
            return error(409, 'already_exists', str(e))
        return json_response({'id': circle.id}, status=201)

    @http.route(f'{API}/relation-types/<int:circle_id>', methods=['DELETE'], **ROUTE)
    def delete_relation_type(self, circle_id):
        """Supprime un de mes cercles personnels (204) ; celui d'un autre : 404."""
        if err := self._member_or_error():
            return err
        circle = self._my_circle(circle_id)
        if not circle:
            return error(404, 'not_found', "Cercle introuvable.")
        circle.unlink()
        return request.make_response('', status=204)

    @http.route(f'{API}/relation-types/<int:circle_id>/members', methods=['POST'], **ROUTE)
    def add_member(self, circle_id):
        """Range une personne dans un de mes cercles : ``{"user_id": <id>}`` → ``201``.

        Rangement direct, sans consentement ni invitation ; la personne n'apprend rien et le
        cercle reste privé (visible de moi seul).
        """
        if err := self._member_or_error():
            return err
        circle = self._my_circle(circle_id)
        if not circle:
            return error(404, 'not_found', "Cercle introuvable.")
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        user_id = body.get('user_id')
        if not isinstance(user_id, int) or isinstance(user_id, bool):
            return error(400, 'invalid', "« user_id » doit être un identifiant.")
        me = request.env.user
        if user_id == me.id:
            return error(400, 'invalid', "Vous n'avez pas à vous ranger dans votre propre cercle.")
        target = request.env['res.users'].sudo().browse(user_id).exists()
        if (not target or not target.active
                or request.env['social_safety.block'].sudo().is_blocked(me, target)):
            return error(404, 'not_found', "Membre introuvable.")
        circle.add_member(target)
        return json_response({'id': circle.id, 'member_count': circle.member_count}, status=201)

    @http.route(f'{API}/relation-types/<int:circle_id>/members/<int:user_id>', methods=['DELETE'], **ROUTE)
    def remove_member(self, circle_id, user_id):
        """Sort une personne d'un de mes cercles (204) ; absente du cercle : 404."""
        if err := self._member_or_error():
            return err
        circle = self._my_circle(circle_id)
        if not circle:
            return error(404, 'not_found', "Cercle introuvable.")
        member = request.env['res.users'].sudo().browse(user_id).exists()
        if not member or member not in circle.member_ids:
            return error(404, 'not_found', "Membre introuvable dans ce cercle.")
        circle.remove_member(member)
        return request.make_response('', status=204)
