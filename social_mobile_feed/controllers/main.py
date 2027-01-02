"""Publications dans l'API mobile (/api/social/v1/posts). Contrat : README.md du module."""
import base64
import binascii

from odoo import http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from odoo.addons.social_mobile.controllers.main import API, ROUTE, error, json_body, json_response


class SocialMobileFeedApi(http.Controller):

    def _member_or_error(self):
        if not request.env.user.has_group('social_base.group_social_user'):
            return error(403, 'not_member', "Réservé aux membres.")
        return None

    def _run(self, fn):
        try:
            return fn()
        except AccessError:
            return error(404, 'not_found', "Publication introuvable.")
        except (UserError, ValidationError) as e:
            return error(403, 'refused', str(e))

    def _visible_post(self, post_id):
        """La publication si le membre y a droit ; sinon None (la route répond 404)."""
        post = request.env['social_base.post']._mobile_visible_post(request.env.user, post_id)
        return post or None

    # ── Fil et publication ──────────────────────────────────────────────────

    @http.route(f'{API}/posts', methods=['GET'], **ROUTE)
    def list_posts(self, limit=None, offset=None, intent=None, group=None, **_kw):
        """Fil paginé ; ``?intent=<code>`` (party, seeking, share, question) et ``?group=<id>`` filtrent."""
        if err := self._member_or_error():
            return err
        try:
            limit = int(limit) if limit else None
            offset = int(offset) if offset else None
            group_id = int(group) if group not in (None, '') else None
        except (TypeError, ValueError):
            return error(400, 'invalid', "Paramètre invalide.")
        intent = (intent or '').strip() or None
        if intent and not self._intent_category(intent):
            return error(400, 'invalid', "Intention inconnue.")
        user = request.env.user
        return json_response({'posts': request.env['social_base.post']._mobile_posts(
            user, limit=limit, offset=offset, intent=intent, group_id=group_id)})

    def _intent_category(self, code):
        return request.env['social_post_categories.category'].sudo().search(
            [('code', '=', code), ('active', '=', True)], limit=1)

    def _group_or_error(self, user, group_id):
        """Le groupe ``group_id`` si le membre y publie et en fait partie ; sinon une réponse d'erreur."""
        if group_id is None:
            return True, None
        if isinstance(group_id, bool) or not isinstance(group_id, int):
            return False, error(400, 'invalid', "Groupe invalide.")
        group = request.env['social_group.group'].sudo().browse(group_id).exists()
        if not group:
            return False, error(404, 'not_found', "Groupe introuvable.")
        if user not in group.member_ids:
            return False, error(403, 'refused', "Vous devez être membre du groupe pour y publier.")
        return True, None

    @http.route(f'{API}/posts', methods=['POST'], **ROUTE)
    def create_post(self):
        """Écrit une publication : ``{"body": "...", "visibility"?: "members", "data"?: base64, "name"?: "photo.jpg"}``."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        data = None
        if body.get('data') is not None:
            if not isinstance(body.get('data'), str):
                return error(400, 'invalid', "Photo en base64 attendue.")
            try:
                data = base64.b64decode(body['data'], validate=True)
            except (binascii.Error, ValueError):
                return error(400, 'invalid', "Photo illisible (base64 attendu).")
        name = body.get('name') if isinstance(body.get('name'), str) else None
        visibility = body.get('visibility') if isinstance(body.get('visibility'), str) else None
        text = body.get('body') if isinstance(body.get('body'), str) else ''
        intent = body.get('intent')
        if intent in (None, ''):
            intent = None
        elif not isinstance(intent, str):
            return error(400, 'invalid', "Intention invalide.")
        group_id = body.get('group_id')
        user = request.env.user

        def run():
            if intent and not self._intent_category(intent):
                return error(400, 'invalid', "Intention inconnue.")
            ok, refusal = self._group_or_error(user, group_id)
            if not ok:
                return refusal
            post = request.env['social_base.post']._mobile_create_post(
                user, text, visibility=visibility, name=name, data=data,
                intent=intent, group_id=group_id)
            return json_response({'post': post._mobile_payload(user)}, status=201)
        return self._run(run)

    @http.route(f'{API}/posts/<int:post_id>', methods=['DELETE'], **ROUTE)
    def delete_post(self, post_id):
        if err := self._member_or_error():
            return err
        post = self._visible_post(post_id)
        if not post:
            return error(404, 'not_found', "Publication introuvable.")
        return self._run(lambda: (post._mobile_delete(request.env.user), json_response({'deleted': True}))[1])

    # ── Réactions ───────────────────────────────────────────────────────────

    @http.route(f'{API}/posts/<int:post_id>/react', methods=['POST'], **ROUTE)
    def react(self, post_id):
        """``{"type": "like"}`` : réagit, ou retire la réaction si c'est la même."""
        if err := self._member_or_error():
            return err
        post = self._visible_post(post_id)
        if not post:
            return error(404, 'not_found', "Publication introuvable.")
        body = json_body() or {}
        reaction_type = body.get('type')
        if not isinstance(reaction_type, str):
            return error(400, 'invalid', "Type de réaction attendu.")
        return self._run(lambda: json_response({
            'post': post._mobile_react(request.env.user, reaction_type)}))

    # ── Commentaires ────────────────────────────────────────────────────────

    @http.route(f'{API}/posts/<int:post_id>/comments', methods=['GET'], **ROUTE)
    def list_comments(self, post_id):
        if err := self._member_or_error():
            return err
        post = self._visible_post(post_id)
        if not post:
            return error(404, 'not_found', "Publication introuvable.")
        return self._run(lambda: json_response({'comments': post._mobile_comments(request.env.user)}))

    @http.route(f'{API}/posts/<int:post_id>/comments', methods=['POST'], **ROUTE)
    def add_comment(self, post_id):
        """``{"body": "..."}``."""
        if err := self._member_or_error():
            return err
        post = self._visible_post(post_id)
        if not post:
            return error(404, 'not_found', "Publication introuvable.")
        body = json_body() or {}
        text = body.get('body') if isinstance(body.get('body'), str) else ''
        return self._run(lambda: json_response(
            {'comment': post._mobile_add_comment(request.env.user, text)}, status=201))

    @http.route(f'{API}/posts/<int:post_id>/comments/<int:comment_id>', methods=['DELETE'], **ROUTE)
    def delete_comment(self, post_id, comment_id):
        if err := self._member_or_error():
            return err
        post = self._visible_post(post_id)
        if not post:
            return error(404, 'not_found', "Publication introuvable.")
        comment = post.sudo().comment_ids.filtered(lambda c: c.id == comment_id)[:1]
        if not comment:
            return error(404, 'not_found', "Commentaire introuvable.")
        return self._run(lambda: (comment._mobile_delete_comment(request.env.user),
                                  json_response({'deleted': True}))[1])

    # ── Photos ──────────────────────────────────────────────────────────────

    @http.route(f'{API}/posts/<int:post_id>/attachments/<int:attachment_id>', methods=['GET'], **ROUTE)
    def attachment(self, post_id, attachment_id, thumb=None):
        """Photo de la publication ; ``?thumb=1`` : miniature JPEG de 512 px au plus."""
        post = self._visible_post(post_id)
        if not post:
            return error(404, 'not_found', "Publication introuvable.")

        def run():
            data, mimetype = post._mobile_attachment(
                request.env.user, attachment_id, thumb=thumb in ('1', 'true'))
            return request.make_response(data, headers=[
                ('Content-Type', mimetype), ('Content-Length', str(len(data))),
                ('Cache-Control', 'private, max-age=86400'), ('X-Content-Type-Options', 'nosniff')])
        return self._run(run)
