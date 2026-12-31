"""Routes portail de l'appel vidéo : /my/messages/<id>/call/*.

Elles réutilisent la négociation de l'API mobile (``_mobile_call_*``) ; le SFU est simulé
(aucun appel réseau réel vers sfu.diverse-cite.com). La sonnerie du portail part sur le bus
``social_calling/incoming_call``, celle des téléphones vers APNs/FCM : les deux sont
observées sans rien envoyer.

CSRF : le jeton s'envoie dans la requête (``?csrf_token=``) ou en formulaire, comme l'exige
le dispatcheur Odoo ; un corps JSON n'est pas lu pour le jeton.
"""
import json
from unittest.mock import patch
from urllib.parse import urlencode

import requests

from odoo.exceptions import UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

PASSWORD = 'Appel-Portail-Test-2026'
SFU_URL = 'https://sfu.example.com'
REQUESTS_GET = 'odoo.addons.mail.models.discuss.discuss_channel_member.requests.get'


class FakeSfuResponse:
    """Réponse de /v1/channel du SFU : un nouveau canal à chaque appel."""

    count = 0

    def __init__(self):
        FakeSfuResponse.count += 1
        self.uuid = f'sfu-portal-{FakeSfuResponse.count}'

    def raise_for_status(self):
        pass

    def json(self):
        return {'uuid': self.uuid, 'url': SFU_URL}


def fake_sfu(*_args, **_kwargs):
    return FakeSfuResponse()


@tagged('social_mobile_call', 'post_install', '-at_install')
class TestPortalCall(HttpCase):
    """Deux membres reliés (A, B) dans un chat, un troisième (C) hors du chat, SFU simulé."""

    REQUESTS_GET = REQUESTS_GET

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.a, cls.b, cls.c = (cls._make_member(f'{n}.appel@example.com') for n in 'abc')
        cls.channel = cls.env['discuss.channel'].with_user(cls.a).sudo()._get_or_create_chat(
            [cls.b.partner_id.id])

    @classmethod
    def _make_member(cls, login):
        user = new_test_user(cls.env, login=login, password=PASSWORD,
                             groups='base.group_portal,social_base.group_social_user')
        profile = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(user)
        profile.stealth_name = login.split('.')[0].upper()
        return user

    def setUp(self):
        super().setUp()
        self._configure_sfu()
        # L'appel ne sonne que chez un membre qui est dans la conversation en ce moment
        # (présence relevée par l'application mobile, _mobile_others_present, 15 s) : A
        # et B regardent la conversation, comme le ferait leur téléphone. Sans cela, join
        # répond 403 « On n'appelle que quelqu'un qui est dans la conversation en ce moment. ».
        for member in (self.a, self.b):
            self.channel._mobile_mark_present(member)
        self.bus = []
        Bus = self.registry['bus.bus']

        def record_bus(model, target, notification_type, message):
            self.bus.append({
                'target': (getattr(target, '_name', None), getattr(target, 'id', target)),
                'type': notification_type,
                'message': message,
            })

        self.startPatcher(patch.object(Bus, '_sendone', record_bus))

    # ── Outils ──────────────────────────────────────────────────────────────

    def _configure_sfu(self, enabled=True):
        Param = self.env['ir.config_parameter'].sudo()
        for key, value in (
            ('mail.use_call_server', 'True' if enabled else 'False'),
            ('mail.use_sfu_server', 'True' if enabled else 'False'),
            ('mail.sfu_server_url', SFU_URL),
            ('mail.sfu_server_key', 'dGVzdC1zZnUta2V5LXRlc3Qtc2Z1LWtleS10ZXN0LXNmdQ=='),
        ):
            Param.search([('key', '=', key)]).unlink()
            Param.create({'key': key, 'value': value})

    def _login(self, user):
        self.authenticate(user.login, PASSWORD)
        return self.csrf_token()

    def get_state(self, user, channel_id=None):
        self._login(user)
        channel_id = self.channel.id if channel_id is None else channel_id
        return self.url_open(f'/my/messages/{channel_id}/call', method='GET')

    def post(self, action, user, body=None, channel_id=None, csrf=True):
        token = self._login(user)
        channel_id = self.channel.id if channel_id is None else channel_id
        url = f'/my/messages/{channel_id}/call/{action}'
        if csrf:
            url += '?' + urlencode({'csrf_token': token})
        return self.url_open(
            url, data=json.dumps(body if body is not None else {}),
            headers={'Content-Type': 'application/json'}, method='POST')

    def join(self, user, channel_id=None):
        with patch(self.REQUESTS_GET, side_effect=fake_sfu):
            return self.post('join', user, {}, channel_id=channel_id)

    def member(self, user):
        return self.channel.channel_member_ids.filtered(lambda m: m.partner_id == user.partner_id)

    def sessions(self):
        self.env.invalidate_all()
        return self.channel.sudo().rtc_session_ids

    def portal_rings(self):
        return [m for m in self.bus if m['type'] == 'social_calling/incoming_call']

    # ── Négociation ──────────────────────────────────────────────────────────

    def test_join_through_portal(self):
        res = self.join(self.a)
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertEqual(data['server']['url'], SFU_URL)
        self.assertTrue(data['server']['channel_uuid'], "l'appel passe par le SFU")
        self.assertTrue(data['server']['token'])
        self.assertTrue(data['session_id'])
        self.assertEqual(data['call']['participant_count'], 1)
        self.assertEqual([p['name'] for p in data['call']['participants']], ['A'],
                         "pseudonyme seulement")
        session = self.sessions()
        self.assertEqual(len(session), 1)
        self.assertEqual(session.partner_id, self.a.partner_id,
                         "une session Discuss existe pour le membre")

    def test_state_route(self):
        res = self.get_state(self.a)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertFalse(res.json()['call']['active'])
        self.join(self.a)
        state = self.get_state(self.b).json()['call']
        self.assertTrue(state['active'])
        self.assertTrue(state['ringing'], "l'appel sonne chez l'autre membre")
        self.assertEqual([p['name'] for p in state['participants']], ['A'])

    def test_outsider_and_missing_channel_are_indistinguishable(self):
        outsider = self.join(self.c)
        missing = self.join(self.a, channel_id=999999999)
        for res in (outsider, missing):
            self.assertEqual(res.status_code, 404, res.text)
            body = res.json()
            self.assertEqual(set(body), {'error'})
            self.assertEqual(body['error']['code'], 'not_found')
        self.assertEqual(outsider.json(), missing.json(),
                         "même réponse : on ne révèle pas l'existence du canal")
        self.assertFalse(self.sessions(), "aucune session créée pour un non-membre")
        self.assertNotIn(self.channel.name, outsider.text)
        self.assertEqual(self.get_state(self.c).status_code, 404)

    def test_blocked_pair_cannot_call_from_portal_either_way(self):
        Block = self.env['social_safety.block'].sudo()
        for blocker, caller in ((self.b, self.a), (self.a, self.b)):
            with self.subTest(blocker=blocker.login):
                block = Block.create({'blocker_id': blocker.id, 'blocked_id': caller.id})
                res = self.join(caller)
                self.assertEqual(res.status_code, 403, res.text)
                self.assertEqual(res.json()['error']['code'], 'refused')
                self.assertTrue(res.json()['error']['message'])
                self.assertFalse(self.sessions(), "le blocage laisse zéro session")
                self.assertEqual(self.portal_rings(), [], "et aucune sonnerie")
                block.unlink()

    def test_blocked_pair_cannot_call_directly(self):
        self.env['social_safety.block'].sudo().create(
            {'blocker_id': self.b.id, 'blocked_id': self.a.id})
        member = self.member(self.a)
        with self.assertRaises(UserError):
            member.with_user(self.a).sudo()._rtc_join_call()
        self.assertFalse(self.sessions())
        self.assertEqual(self.portal_rings(), [])

    def test_sfu_not_configured(self):
        self._configure_sfu(enabled=False)
        res = self.join(self.a)
        self.assertEqual(res.status_code, 503, res.text)
        self.assertEqual(res.json()['error']['code'], 'call_unavailable')
        self.assertFalse(self.sessions())
        self.assertEqual(self.portal_rings(), [], "aucune sonnerie sans serveur pour tenir l'appel")

    def test_sfu_unreachable(self):
        with patch(self.REQUESTS_GET, side_effect=requests.exceptions.ConnectionError()):
            res = self.post('join', self.a, {})
        self.assertEqual(res.status_code, 503, res.text)
        self.assertEqual(res.json()['error']['code'], 'call_unavailable')
        self.assertFalse(self.sessions(), "pas de session orpheline")
        self.assertEqual(self.portal_rings(), [], "pas d'appel fantôme qui sonne")

    # ── Session en cours ─────────────────────────────────────────────────────

    def test_ping_mute_leave(self):
        sid = self.join(self.a).json()['session_id']
        ping = self.post('ping', self.a, {'session_id': sid})
        self.assertEqual(ping.status_code, 200, ping.text)
        self.assertEqual(ping.json()['call']['participant_count'], 1)
        muted = self.post('mute', self.a, {'session_id': sid, 'muted': True})
        self.assertEqual(muted.status_code, 200, muted.text)
        self.assertTrue(muted.json()['call']['participants'][0]['is_muted'])
        self.assertTrue(self.sessions().is_muted, "mute écrit is_muted sur la session")
        other = self.post('ping', self.b, {'session_id': sid})
        self.assertEqual(other.status_code, 410, "la session d'un autre membre ne se maintient pas")
        self.assertEqual(other.json()['error']['code'], 'call_ended')
        left = self.post('leave', self.a, {'session_id': sid})
        self.assertEqual(left.status_code, 200, left.text)
        self.assertFalse(left.json()['call']['active'])
        self.assertFalse(self.sessions(), "le départ ferme la session")
        self.assertEqual(self.post('ping', self.a, {'session_id': sid}).status_code, 410)

    def test_two_person_call_ends_when_one_leaves(self):
        sid_a = self.join(self.a).json()['session_id']
        sid_b = self.join(self.b).json()['session_id']
        self.assertEqual(len(self.sessions()), 2)
        left = self.post('leave', self.b, {'session_id': sid_b})
        self.assertEqual(left.status_code, 200, left.text)
        self.assertFalse(left.json()['call']['active'], "à deux, le départ de l'un ferme l'appel")
        self.assertFalse(self.sessions(),
                         "le dernier participant est raccroché (social_calling_discuss)")
        self.assertEqual(self.post('ping', self.a, {'session_id': sid_a}).status_code, 410)

    def test_decline(self):
        self.join(self.a)
        res = self.post('decline', self.b, {})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertFalse(res.json()['call']['ringing'])
        self.assertFalse(res.json()['call']['active'], "à deux, l'appelant n'attend plus personne")

    # ── Sonnerie du portail ──────────────────────────────────────────────────

    def test_incoming_call_rings_the_portal_of_the_other_member_only(self):
        self.join(self.a)
        rings = self.portal_rings()
        self.assertEqual(len(rings), 1, "un seul message de sonnerie au début de l'appel")
        ring = rings[0]
        self.assertEqual(ring['target'], ('res.partner', self.b.partner_id.id),
                         "destinataire : l'autre membre, jamais l'appelant")
        self.assertEqual(ring['message'], {
            'session_id': 'discuss-%s' % self.channel.id,
            'caller_name': 'A',
            'call_type': 'video',
            'room_url': '/my/messages?call=%s' % self.channel.id,
            'provider': 'portal',
            'channel_id': self.channel.id,
        })
        self.bus.clear()
        self.join(self.b)
        self.assertEqual(self.portal_rings(), [], "rejoindre un appel en cours ne sonne pas")

    # ── Sonnerie du téléphone : l'appelant qui répond ne reçoit pas « end » ──

    def test_answer_on_portal_does_not_send_end_to_answering_phone(self):
        self.pushes = []
        Channel = self.registry['discuss.channel']

        def record_push(model, event, members, session):
            self.pushes.append({
                'event': event,
                'partners': set(members.mapped('partner_id').ids),
                'session_id': session.id,
            })

        self.startPatcher(patch.object(Channel, '_mobile_call_push', record_push))
        self.join(self.b)  # B appelle du portail : A est invité, son iPhone sonne
        self.assertTrue(
            [p for p in self.pushes if p['event'] == 'ring' and self.a.partner_id.id in p['partners']],
            "l'invitation d'un appel qui commence")
        self.pushes = []
        self.join(self.a)  # A répond du portail
        self.assertEqual(
            [p for p in self.pushes if p['event'] == 'end' and self.a.partner_id.id in p['partners']], [],
            "pas de fin de sonnerie vers l'iPhone qui vient de répondre")

    # ── CSRF ─────────────────────────────────────────────────────────────────

    def test_post_without_csrf_token_is_refused(self):
        with mute_logger('odoo.http'):
            res = self.post('join', self.a, {}, csrf=False)
        self.assertEqual(res.status_code, 400, res.text)
        self.assertFalse(self.sessions())
        self.assertEqual(self.portal_rings(), [])
