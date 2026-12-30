"""Routes portail de l'appel vidéo : /my/messages/<id>/call/*.

Le portail (/my/messages) n'a pas de client Discuss : l'appel s'y négocie par ces routes,
qui réutilisent telles quelles les méthodes de l'API mobile (``_mobile_call_*`` de
``social_mobile_call``) — même appartenance au canal, même blocage, même SFU, mêmes codes
et enveloppes d'erreur. Contrat : README.md du module.

Le jeton CSRF suit la règle d'Odoo : il s'envoie dans la requête (``?csrf_token=…``) ou dans
un corps de formulaire ; le dispatcheur ne lit pas de jeton dans un corps JSON.
"""
from odoo import http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from odoo.addons.social_mobile.controllers.main import error, json_body, json_response

from ..models.discuss_channel import CallEnded, CallUnavailable

#: Options communes : session portail, CSRF activé (défaut d'Odoo pour POST).
ROUTE = {'auth': 'user', 'website': True, 'type': 'http'}


class SocialPortalCall(http.Controller):

    def _run(self, channel_id, fn):
        channel = request.env['discuss.channel'].sudo().browse(channel_id).exists()
        if not channel:
            return error(404, 'not_found', "Conversation introuvable.")
        try:
            return json_response(fn(channel, request.env.user))
        except AccessError:
            return error(404, 'not_found', "Conversation introuvable.")
        except CallEnded as e:
            return error(410, 'call_ended', str(e))
        except CallUnavailable as e:
            return error(503, 'call_unavailable', str(e))
        except (UserError, ValidationError) as e:
            return error(403, 'refused', str(e))

    def _body(self):
        """Corps JSON, comme l'API mobile ; à défaut les champs du formulaire ou de l'URL."""
        body = json_body()
        return body if body is not None else request.params

    def _session_id(self, body):
        try:
            return int(body.get('session_id') or 0)
        except (TypeError, ValueError):
            return 0

    def _muted(self, body):
        value = body.get('muted')
        if isinstance(value, str):
            return value.strip().lower() in ('1', 'true', 'yes', 'on')
        return bool(value)

    def _ring_portal(self, channel, user):
        """Sonnerie du portail chez les autres membres quand l'appel démarre (jamais
        l'appelant). Même message que /discuss-call (social_calling_discuss), consommé par
        social_calling/static/src/js/incoming_call.js ; provider='portal' : « Répondre »
        mène à la messagerie du portail, où l'appel se tient."""
        Profile = request.env['club_social_profile.profile'].sudo()
        payload = {
            'session_id': 'discuss-%s' % channel.id,
            'caller_name': Profile._display_name_for_user(user),
            'call_type': 'video',
            'room_url': '/my/messages?call=%s' % channel.id,
            'provider': 'portal',
            'channel_id': channel.id,
        }
        others = channel.channel_member_ids.filtered(lambda m: m.partner_id != user.partner_id)
        for partner in others.partner_id:
            request.env['bus.bus']._sendone(partner, 'social_calling/incoming_call', payload)

    @http.route('/my/messages/<int:channel_id>/call', methods=['GET'], **ROUTE)
    def call_state(self, channel_id):
        return self._run(channel_id, lambda c, u: {'call': c._mobile_call_state(u)})

    @http.route('/my/messages/<int:channel_id>/call/join', methods=['POST'], **ROUTE)
    def call_join(self, channel_id):
        def join(channel, user):
            started = not channel.rtc_session_ids
            result = channel._mobile_call_join(user)
            if started:
                self._ring_portal(channel, user)
            return result
        return self._run(channel_id, join)

    @http.route('/my/messages/<int:channel_id>/call/ping', methods=['POST'], **ROUTE)
    def call_ping(self, channel_id):
        session_id = self._session_id(self._body())
        return self._run(channel_id, lambda c, u: {'call': c._mobile_call_ping(u, session_id)})

    @http.route('/my/messages/<int:channel_id>/call/mute', methods=['POST'], **ROUTE)
    def call_mute(self, channel_id):
        body = self._body()
        session_id = self._session_id(body)
        muted = self._muted(body)
        return self._run(channel_id, lambda c, u: {'call': c._mobile_call_mute(u, session_id, muted)})

    @http.route('/my/messages/<int:channel_id>/call/leave', methods=['POST'], **ROUTE)
    def call_leave(self, channel_id):
        session_id = self._session_id(self._body())
        return self._run(channel_id, lambda c, u: {'call': c._mobile_call_leave(u, session_id)})

    @http.route('/my/messages/<int:channel_id>/call/decline', methods=['POST'], **ROUTE)
    def call_decline(self, channel_id):
        return self._run(channel_id, lambda c, u: {'call': c._mobile_call_decline(u)})
