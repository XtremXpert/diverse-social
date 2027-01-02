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


    @http.route(f'{API}/groups/<int:group_id>/members', methods=['GET'], **ROUTE)
    def group_members(self, group_id):
        """Membres du groupe : administrateurs d'abord, puis par pseudonyme. Réservé aux membres."""
        if err := self._member_or_error():
            return err
        group = request.env['social_group.group'].sudo().browse(group_id).exists()
        if not group:
            return error(404, 'not_found', "Groupe introuvable.")
        user = request.env.user
        if user not in group.member_ids:
            return error(403, 'refused', "Réservé aux membres du groupe.")
        Profile = request.env['club_social_profile.profile'].sudo()
        members = group.member_ids.sorted(
            lambda u: (u not in group.admin_ids, Profile._display_name_for_user(u).lower()))
        payloads = []
        for member in members:
            profile = Profile.search([('user_id', '=', member.id)], limit=1)
            payloads.append({
                'user_id': member.id,
                'nickname': Profile._display_name_for_user(member),
                'role': 'admin' if member in group.admin_ids else 'member',
                'is_me': member == user,
                'verified': profile._mobile_verified() if profile else False,
            })
        return json_response({'members': payloads})

    def _invite_target(self, body):
        """Le membre à inviter, par ``user_id`` ou par pseudonyme exact."""
        Users = request.env['res.users'].sudo()
        if body.get('user_id') is not None:
            user_id = body['user_id']
            if not isinstance(user_id, int) or isinstance(user_id, bool):
                return None, error(400, 'invalid', "« user_id » doit être un identifiant.")
            target = Users.browse(user_id).exists()
            if not target.active:
                return None, error(404, 'not_found', "Membre introuvable.")
            return target, None
        nickname = body.get('nickname')
        if isinstance(nickname, str) and nickname.strip():
            Profile = request.env['club_social_profile.profile'].sudo()
            matches = Profile.search([
                '|', ('stealth_name', '=ilike', nickname.strip()),
                '&', ('stealth_name', '=', False), ('user_id.name', '=ilike', nickname.strip()),
            ], limit=2)
            if not matches:
                return None, error(404, 'not_found', "Membre introuvable.")
            if len(matches) > 1:
                return None, error(409, 'ambiguous', "Plusieurs membres portent ce pseudonyme : utilisez « user_id ».")
            if not matches[0].user_id.active:
                return None, error(404, 'not_found', "Membre introuvable.")
            return matches[0].user_id, None
        return None, error(400, 'invalid', "Corps attendu : {\"user_id\": <id>} ou {\"nickname\": \"...\"}.")

    @http.route(f'{API}/groups/<int:group_id>/members', methods=['POST'], **ROUTE)
    def invite_group_member(self, group_id):
        """Invite une personne dans le groupe : ``{"user_id": <id>}`` ou ``{"nickname": "..."}``.

        Crée une invitation ``social_group.invitation`` (même mécanisme que le site : l'invitée
        l'accepte elle-même) ; réponse 201 ``{"invitation_id": <id>}``. Le droit d'inviter suit
        ``who_can_invite`` du groupe : administrateurs, ou tout membre si le groupe l'autorise.
        """
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        group = request.env['social_group.group'].sudo().browse(group_id).exists()
        if not group:
            return error(404, 'not_found', "Groupe introuvable.")
        user = request.env.user
        if not group.can_invite(user):
            return error(403, 'refused', "Vous ne pouvez pas inviter de membres dans ce groupe.")
        target, err = self._invite_target(body)
        if err:
            return err
        if target == user:
            return error(409, 'refused', "Vous ne pouvez pas vous inviter vous-même.")
        if target in group.member_ids:
            return error(409, 'already_member', "Cette personne est déjà membre du groupe.")
        if request.env['social_safety.block'].sudo().is_blocked(user, target):
            return error(404, 'not_found', "Membre introuvable.")
        Invitation = request.env['social_group.invitation'].sudo()
        if Invitation.search_count([('group_id', '=', group.id), ('invitee_user_id', '=', target.id),
                                    ('state', '=', 'pending')], limit=1):
            return error(409, 'already_invited', "Une invitation est déjà en attente pour cette personne.")
        try:
            invitation = Invitation.create({
                'group_id': group.id, 'invitee_user_id': target.id, 'inviter_user_id': user.id,
            })
        except (UserError, ValidationError) as e:
            return error(409, 'refused', str(e))
        return json_response({'invitation_id': invitation.id}, status=201)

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

    @http.route(f'{API}/groups/<int:group_id>/chats/<int:channel_id>/close', methods=['POST'], **ROUTE)
    def close_chat(self, group_id, channel_id):
        """Ferme (archive) ou rouvre une conversation du groupe : ``{"closed": true|false}``.

        Réservé aux administrateurs du groupe (403 sinon) ; la conversation archivée sort de la
        liste du groupe et ne se lit plus. 404 si la conversation n'est pas celle de ce groupe.
        """
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        closed = body.get('closed', True)
        if not isinstance(closed, bool):
            return error(400, 'invalid', "« closed » doit être un booléen.")
        group = self._my_group(group_id)
        if not group:
            return error(404, 'not_found', "Groupe introuvable.")
        channel = request.env['discuss.channel'].sudo().browse(channel_id).exists()
        if not channel or channel.social_group_id != group:
            return error(404, 'not_found', "Conversation introuvable.")
        if not group.is_admin(request.env.user):
            return error(403, 'refused', "Seuls les administrateurs du groupe ferment une conversation.")
        channel.sudo().write({'active': not closed})
        return json_response({'closed': closed})

    @http.route(f'{API}/groups/<int:group_id>/members/me', methods=['DELETE'], **ROUTE)
    def leave_group(self, group_id):
        """Quitte le groupe (204) : le membre sort du groupe et de toutes ses conversations."""
        if err := self._member_or_error():
            return err
        group = self._my_group(group_id)
        if not group:
            return error(404, 'not_found', "Groupe introuvable.")
        user = request.env.user
        group.sudo().write({'member_ids': [(3, user.id)], 'admin_ids': [(3, user.id)]})
        return request.make_response('', status=204)
