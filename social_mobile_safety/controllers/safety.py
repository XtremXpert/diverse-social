"""Blocage symétrique et signalement dans l'API mobile (/block, /blocks, /report).

Contrat : README.md du module. Le blocage réutilise ``social_safety.block`` (le même que le
site) ; le signalement est enregistré dans ``club_social_moderation.report``, anonyme pour le
membre signalé (il ne reçoit aucune notification et ne voit aucun signalement).
"""
from odoo import http
from odoo.http import request

from odoo.addons.social_mobile.controllers.main import API, ROUTE, error, iso, json_body, json_response

CONTEXTS = ('profile', 'chat', 'nearby', 'meet', 'post')
# Contextes qui portent sur un objet précis (identifiant attendu dans « res_id »).
OBJECT_CONTEXTS = {
    'post': 'social_base.post',
    'chat': 'discuss.channel',
    'meet': 'social_meet.meet',
}
MAX_MESSAGE = 2000


class SocialMobileSafetyApi(http.Controller):

    def _member_or_error(self):
        if not request.env.user.has_group('social_base.group_social_user'):
            return error(403, 'not_member', "Réservé aux membres.")
        return None

    def _target(self, value, allow_self=False):
        """Le membre désigné par ``user_id`` : ``(membre, erreur)``."""
        if not isinstance(value, int) or isinstance(value, bool):
            return None, error(400, 'invalid', "« user_id » doit être un identifiant.")
        me = request.env.user
        if value == me.id and not allow_self:
            return None, error(400, 'invalid', "Vous ne pouvez pas vous viser vous-même.")
        target = request.env['res.users'].sudo().browse(value).exists()
        if not target or not target.active:
            return None, error(404, 'not_found', "Membre introuvable.")
        return target, None

    # ── Blocage ──────────────────────────────────────────────────────────────

    @http.route(f'{API}/block', methods=['POST'], **ROUTE)
    def block(self):
        """Bloque un membre : ``{"user_id": <id>}`` → ``200 {"blocked": true}``. Idempotent.

        Le blocage est symétrique et immédiat : aucun des deux ne voit l'autre (grille,
        recherche, fiche, disponibilités), et ni l'un ni l'autre ne peut ouvrir de conversation.
        """
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        target, err = self._target(body.get('user_id'))
        if err:
            return err
        request.env['social_safety.block'].sudo().block_user(target)
        return json_response({'blocked': True, 'user_id': target.id})

    @http.route(f'{API}/block', methods=['DELETE'], **ROUTE)
    def unblock(self):
        """Débloque un membre : ``{"user_id": <id>}`` → ``200 {"blocked": false}``. Idempotent."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        target, err = self._target(body.get('user_id'))
        if err:
            return err
        request.env['social_safety.block'].sudo().unblock_user(target)
        return json_response({'blocked': False, 'user_id': target.id})

    @http.route(f'{API}/blocks', methods=['GET'], **ROUTE)
    def list_blocks(self):
        """Membres que j'ai bloqués (jamais ceux qui m'ont bloqué : invisible pour moi)."""
        if err := self._member_or_error():
            return err
        me = request.env.user
        blocks = request.env['social_safety.block'].sudo().search([('blocker_id', '=', me.id)])
        Profile = request.env['club_social_profile.profile'].sudo()
        return json_response({'blocks': [{
            'user_id': block.blocked_id.id,
            'nickname': Profile._display_name_for_user(block.blocked_id),
            'created_at': iso(block.create_date),
        } for block in blocks]})

    # ── Signalement ──────────────────────────────────────────────────────────

    @http.route(f'{API}/report', methods=['POST'], **ROUTE)
    def report(self):
        """Signale un membre ou un contenu : ``{"user_id", "context", "reason", "message",
        "res_id"}`` → ``201 {"id"}``. Enregistré dans ``club_social_moderation.report``,
        anonyme pour le signalé ; 409 si ce membre a déjà signalé le même objet."""
        if err := self._member_or_error():
            return err
        body = json_body()
        if body is None:
            return error(400, 'invalid_json', "Corps JSON attendu.")
        me = request.env.user
        target, err = self._target(body.get('user_id'))
        if err:
            return err
        context = body.get('context')
        if context not in CONTEXTS:
            return error(400, 'invalid', "« context » doit être : %s." % ', '.join(CONTEXTS))
        reason = body.get('reason')
        if reason is not None and not isinstance(reason, str):
            return error(400, 'invalid', "« reason » doit être un texte.")
        message = body.get('message')
        if message is not None and not isinstance(message, str):
            return error(400, 'invalid', "« message » doit être un texte.")
        message = (message or '').strip()[:MAX_MESSAGE]
        res_id = body.get('res_id')
        if res_id is not None and (not isinstance(res_id, int) or isinstance(res_id, bool)):
            return error(400, 'invalid', "« res_id » doit être un identifiant.")

        Report = request.env['club_social_moderation.report'].sudo()
        if context in OBJECT_CONTEXTS:
            if not res_id:
                return error(400, 'invalid', "« res_id » est requis pour le contexte « %s »." % context)
            ref_model, ref_id = OBJECT_CONTEXTS[context], res_id
        else:
            # Profil ou grille : le signalement porte sur le profil du membre visé.
            profile = request.env['club_social_profile.profile'].sudo().search(
                [('user_id', '=', target.id)], limit=1)
            if not profile:
                return error(404, 'not_found', "Membre introuvable.")
            ref_model, ref_id = 'club_social_profile.profile', profile.id

        reasons = {value for value, _label in Report._fields['reason'].selection}
        raw_reason = (reason or '').strip()
        selection_reason = raw_reason if raw_reason in reasons else 'autre'
        details = []
        if context != 'profile':
            details.append("[%s]" % context)
        if raw_reason and raw_reason not in reasons:
            details.append(raw_reason)
        if message:
            details.append(message)
        if Report.search_count([('reporter_id', '=', me.id), ('ref_model', '=', ref_model),
                                ('ref_id', '=', ref_id)]):
            return error(409, 'already_reported', "Vous avez déjà signalé ce contenu.")
        report = Report.create({
            'reporter_id': me.id,
            'reported_user_id': target.id,
            'context': context,
            'ref_model': ref_model,
            'ref_id': ref_id,
            'reason': selection_reason,
            'description': ' — '.join(details) or False,
        })
        return json_response({'id': report.id}, status=201)
