"""Disponibilités dans l'API mobile (/api/social/v1/right-now). Contrat : README.md du module.

Réutilise les sessions « Disponible maintenant » (``social_right_now.session``) : la même
table, le même tableau /right-now du site et la même exception à la politique de contact.
"""
from odoo import http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request

from odoo.addons.social_mobile.controllers.main import API, ROUTE, error, iso, json_body, json_response

MIN_HOURS, MAX_HOURS = 1, 48


class SocialRightNowApi(http.Controller):

    def _member_or_error(self):
        if not request.env.user.has_group('social_base.group_social_user'):
            return error(403, 'not_member', "Réservé aux membres.")
        return None

    def _item(self, session):
        Profile = request.env['club_social_profile.profile'].sudo()
        return {
            'user_id': session.user_id.id,
            'nickname': Profile._display_name_for_user(session.user_id),
            'message': session.note or '',
            'since': iso(session.started_at),
            'until': iso(session.expires_at),
        }

    def _visible_user_ids(self, viewer):
        """Membres dont les disponibilités me sont montrées : moi, mes connexions acceptées,
        les membres de mes cercles et les personnes dont je suis dans le cercle, les membres
        de mes relations acceptées — jamais un membre bloqué (dans un sens ou l'autre)."""
        env = request.env
        ids = {viewer.id}
        for conn in env['club_social_profile.connection'].sudo().search([
                ('state', '=', 'accepted'),
                '|', ('user_id', '=', viewer.id), ('connected_user_id', '=', viewer.id)]):
            ids.update((conn.user_id.id, conn.connected_user_id.id))
        if 'social_circles.circle' in env:
            Circle = env['social_circles.circle'].sudo()
            ids.update(Circle.search([('profile_id.user_id', '=', viewer.id)]).member_ids.ids)
            # Les cercles personnels d'un autre membre sont privés (lot serveur 2) : y être rangé
            # ne montre pas ses disponibilités.
            ids.update(Circle.search([
                ('member_ids', 'in', [viewer.id]), ('type_id.owner_user_id', '=', False),
            ]).profile_id.user_id.ids)
        if 'social_relation.relation' in env:
            relations = env['social_relation.relation'].sudo().search([
                ('state', '=', 'active'),
                ('member_ids', 'any', [('user_id', '=', viewer.id), ('state', '=', 'accepted')]),
            ])
            ids.update(relations.accepted_user_ids.ids)
        ids -= env['social_safety.block'].sudo().get_blocked_ids_for(viewer)
        return ids

    @http.route(f'{API}/right-now', methods=['GET'], **ROUTE)
    def list_right_now(self):
        """Sessions actives des membres que je peux voir (moi compris)."""
        if err := self._member_or_error():
            return err
        viewer = request.env.user
        visible = self._visible_user_ids(viewer)
        Session = request.env['social_right_now.session'].sudo()
        sessions = Session.search(Session._active_domain() + [('user_id', 'in', list(visible))],
                                  order='started_at desc')
        Profile = request.env['club_social_profile.profile'].sudo()
        items = []
        for session in sessions:
            profile = Profile.search([('user_id', '=', session.user_id.id)], limit=1)
            if profile and (getattr(profile, 'panic_mode', False) or getattr(profile, 'is_banned', False)
                            or profile._mobile_is_invisible()):
                continue  # mode discret, invisible temporaire ou compte suspendu : rien ne s'affiche
            items.append(self._item(session))
        return json_response({'items': items})

    @http.route(f'{API}/right-now', methods=['POST'], **ROUTE)
    def set_right_now(self):
        """Se déclarer disponible : ``{"message": "...", "hours": 1..48}`` (heures par défaut : 1)."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        message = body.get('message', '')
        if message is not None and not isinstance(message, str):
            return error(400, 'invalid', "« message » doit être un texte.")
        hours = body.get('hours', 1)
        if isinstance(hours, bool) or not isinstance(hours, int) or not MIN_HOURS <= hours <= MAX_HOURS:
            return error(400, 'invalid', "« hours » doit être un nombre entier de 1 à 48.")
        try:
            session = request.env['social_right_now.session'].activate(
                hours=hours, note=(message or '').strip()[:120] or None)
        except (UserError, ValidationError) as e:
            return error(400, 'invalid', str(e))
        return json_response(self._item(session), status=201)

    @http.route(f'{API}/right-now', methods=['DELETE'], **ROUTE)
    def stop_right_now(self):
        """Retirer ma disponibilité (204, même s'il n'y avait pas de session active)."""
        if err := self._member_or_error():
            return err
        session = request.env['social_right_now.session'].sudo()._get_active_for(request.env.user)
        if session:
            session.deactivate()
        return request.make_response('', status=204)
