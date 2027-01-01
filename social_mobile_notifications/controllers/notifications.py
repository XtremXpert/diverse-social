"""Notifications dans l'API mobile (/api/social/v1/notifications). Contrat : README.md du module."""
from odoo import http
from odoo.http import request

from odoo.addons.social_mobile.controllers.main import API, ROUTE, error, iso, json_response

DEFAULT_LIMIT = 30
MAX_LIMIT = 100


class SocialMobileNotificationsApi(http.Controller):

    def _member_or_error(self):
        if not request.env.user.has_group('social_base.group_social_user'):
            return error(403, 'not_member', "Réservé aux membres.")
        return None

    @http.route(f'{API}/notifications', methods=['GET'], **ROUTE)
    def list_notifications(self, before=None, limit=None, **_kw):
        """Notifications du membre, de la plus récente à la plus ancienne ; ``before`` : page suivante."""
        if err := self._member_or_error():
            return err
        user = request.env.user
        Notification = request.env['club_social_profile.notification'].sudo()
        domain = [('user_id', '=', user.id)]
        if before not in (None, ''):
            try:
                domain.append(('id', '<', int(before)))
            except (TypeError, ValueError):
                return error(400, 'invalid', "Paramètre « before » invalide.")
        try:
            limit = int(limit) if limit not in (None, '') else DEFAULT_LIMIT
        except (TypeError, ValueError):
            return error(400, 'invalid', "Paramètre « limit » invalide.")
        limit = max(1, min(limit, MAX_LIMIT))
        notifications = Notification.search(domain, order='id desc', limit=limit)
        unread = Notification.search_count([('user_id', '=', user.id), ('is_read', '=', False)])
        return json_response({
            'items': [{
                'id': notif.id,
                'kind': notif._mobile_kind(),
                'text': notif.body or '',
                'author': notif.actor_display_name or None,
                'created_at': iso(notif.create_date),
                'read': bool(notif.is_read),
            } for notif in notifications],
            'unread': unread,
        })

    @http.route(f'{API}/notifications/<int:notif_id>/read', methods=['POST'], **ROUTE)
    def mark_read(self, notif_id):
        """Marque une de mes notifications comme lue (204) ; celle d'un autre : 404."""
        if err := self._member_or_error():
            return err
        notif = request.env['club_social_profile.notification'].sudo().browse(notif_id).exists()
        if not notif or notif.user_id != request.env.user:
            return error(404, 'not_found', "Notification introuvable.")
        notif.action_mark_read()
        return request.make_response('', status=204)

    @http.route(f'{API}/notifications/read_all', methods=['POST'], **ROUTE)
    def mark_all_read(self):
        """Marque toutes mes notifications comme lues (204)."""
        if err := self._member_or_error():
            return err
        request.env['club_social_profile.notification'].sudo().mark_all_read(request.env.user.id)
        return request.make_response('', status=204)
