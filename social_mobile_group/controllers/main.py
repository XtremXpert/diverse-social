"""Groupes du réseau social dans l'API mobile (/api/social/v1/groups). Contrat : README.md."""
from odoo import http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from odoo.addons.social_mobile.controllers.main import API, ROUTE, error, json_body, json_response


class SocialMobileGroupApi(http.Controller):

    def _member_or_error(self):
        if not request.env.user.has_group('social_base.group_social_user'):
            return error(403, 'not_member', "Réservé aux membres.")
        return None

    def _my_group(self, group_id):
        """Groupe dont le membre fait partie ; ``None`` sinon (404, sans dire s'il existe)."""
        group = request.env['social_group.group'].sudo().browse(group_id).exists()
        if not group or request.env.user not in group.member_ids:
            return None
        return group

    @http.route(f'{API}/groups', methods=['GET'], **ROUTE)
    def list_groups(self):
        """Groupes du membre, du plus actif au moins actif (à égalité, par nom)."""
        if err := self._member_or_error():
            return err
        user = request.env.user
        groups = request.env['social_group.group'].sudo().search([('member_ids', 'in', user.id)], order='name asc')
        payloads = [group._mobile_group_payload(user) for group in groups]
        payloads.sort(key=lambda g: g['last_activity'] or '', reverse=True)
        return json_response({'groups': payloads})

    @http.route(f'{API}/groups/<int:group_id>/chats', methods=['GET'], **ROUTE)
    def group_chats(self, group_id):
        """Conversations du groupe que le membre voit : lobby, admin (s'il est administrateur),
        puis les autres, de la plus active à la moins active. Celle qui est la conversation active
        du membre porte ``"active": true``."""
        if err := self._member_or_error():
            return err
        group = self._my_group(group_id)
        if not group:
            return error(404, 'not_found', "Groupe introuvable.")
        user = request.env.user
        active = group._active_conversation(user)
        return json_response({
            'chats': [dict(c._mobile_payload(user), active=(c == active))
                      for c in group._visible_conversations(user)]})

    @http.route(f'{API}/groups/<int:group_id>/active-chat', methods=['PATCH'], **ROUTE)
    def set_active_chat(self, group_id):
        """Mémorise la conversation active du membre dans ce groupe : ``{"chat_id": <id>}``.

        C'est la conversation qu'ouvre l'application quand on touche le groupe. Une conversation
        que le membre ne voit pas dans ce groupe répond 404 (sans dire laquelle existe)."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        group = self._my_group(group_id)
        if not group:
            return error(404, 'not_found', "Groupe introuvable.")
        chat_id = body.get('chat_id')
        if not isinstance(chat_id, int) or isinstance(chat_id, bool):
            return error(400, 'invalid', "Identifiant de conversation attendu.")
        channel = request.env['discuss.channel'].sudo().browse(chat_id).exists()
        try:
            if not channel:
                raise AccessError("Conversation introuvable.")
            group.sudo()._set_active_conversation(request.env.user, channel)
        except AccessError as e:
            return error(404, 'not_found', str(e))
        return json_response({'active_chat_id': channel.id})


    @http.route(f'{API}/groups/<int:group_id>/chats', methods=['POST'], **ROUTE)
    def create_chat(self, group_id):
        """Nouvelle conversation dans le groupe : ``{"name"}``, réservée à ses administrateurs."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        group = self._my_group(group_id)
        if not group:
            return error(404, 'not_found', "Groupe introuvable.")
        name = body.get('name')
        if not isinstance(name, str) or not name.strip():
            return error(400, 'invalid', "Nom de la conversation attendu.")
        try:
            channel = group.with_user(request.env.user)._create_conversation(name)
        except AccessError as e:
            return error(403, 'refused', str(e))
        except (UserError, ValidationError) as e:
            return error(403, 'refused', str(e))
        return json_response({'chat': channel._mobile_payload(request.env.user)})
