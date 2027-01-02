"""Blocage symétrique et signalement dans l'API mobile (/api/social/v1/block, /blocks, /report)."""
import datetime
import json

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestBlockReport(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.me = cls._make_member('blocage.moi@example.com', nickname='Moi')
        cls.other = cls._make_member('blocage.autre@example.com', nickname='Autre')
        cls.third = cls._make_member('blocage.tiers@example.com', nickname='Tiers')

    @classmethod
    def _make_member(cls, login, nickname=None):
        user = new_test_user(cls.env, login=login, groups='base.group_portal')
        profile = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(user)
        profile.write({'onboarding_done': True, 'birth_year': 1985})
        if nickname:
            profile.stealth_name = nickname
        cls.env['social_reputation.vouching'].with_user(cls.admin).sudo().vouch_for(user)
        membership = cls.env['club_membership.membership'].sudo().create({
            'partner_id': user.partner_id.id,
            'membership_type_id': cls.env.ref('club_membership.membership_type_regular').id,
        })
        membership.action_activate()
        return user

    def installed(self, module):
        return bool(self.env['ir.module.module'].sudo().search_count(
            [('name', '=', module), ('state', '=', 'installed')]))

    def call(self, method, path, user, body=None):
        key, _exp = self.env['res.users.apikeys'].with_user(user)._social_mobile_generate('test')
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
        return self.url_open(API + path, data=json.dumps(body) if body is not None else None,
                             headers=headers, method=method)

    # ── /block, /blocks ──────────────────────────────────────────────────────

    def test_block_and_unblock_lists(self):
        self.assertEqual(self.call('GET', '/blocks', self.me).json(), {'blocks': []})
        res = self.call('POST', '/block', self.me, {'user_id': self.other.id})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()['blocked'])
        blocks = self.call('GET', '/blocks', self.me).json()['blocks']
        self.assertEqual([(b['user_id'], b['nickname']) for b in blocks], [(self.other.id, 'Autre')])
        self.assertTrue(blocks[0]['created_at'])
        # Idempotent : bloquer deux fois ne change rien.
        self.assertEqual(self.call('POST', '/block', self.me, {'user_id': self.other.id}).status_code, 200)
        self.assertEqual(len(self.call('GET', '/blocks', self.me).json()['blocks']), 1)
        # La liste de l'autre ne montre rien (le blocage est invisible pour lui).
        self.assertEqual(self.call('GET', '/blocks', self.other).json()['blocks'], [])

        res = self.call('DELETE', '/block', self.me, {'user_id': self.other.id})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertFalse(res.json()['blocked'])
        self.assertEqual(self.call('GET', '/blocks', self.me).json()['blocks'], [])
        # Débloquer qui ne l'était pas : sans erreur.
        self.assertEqual(self.call('DELETE', '/block', self.me, {'user_id': self.other.id}).status_code, 200)

    def test_block_validation(self):
        self.assertEqual(self.call('POST', '/block', self.me, {'user_id': self.me.id}).status_code, 400,
                         "on ne se bloque pas soi-même")
        self.assertEqual(self.call('POST', '/block', self.me, {'user_id': 999999}).status_code, 404)
        self.assertEqual(self.call('POST', '/block', self.me, {'user_id': 'autre'}).status_code, 400)
        self.assertEqual(self.call('POST', '/block', self.me).status_code, 400)
        self.assertEqual(self.call('DELETE', '/block', self.me, {'user_id': True}).status_code, 400)

    def test_block_is_symmetric_and_immediate(self):
        # Moi je bloque Autre : aucun des deux ne voit l'autre, où que ce soit.
        self.call('POST', '/block', self.me, {'user_id': self.other.id})
        for viewer in (self.me, self.other):
            target = self.other if viewer == self.me else self.me
            names = {m['nickname'] for m in self.call('GET', '/members', viewer).json()['members']}
            self.assertNotIn('Autre' if viewer == self.me else 'Moi', names)
            self.assertEqual(self.call('GET', f'/members/{target.id}', viewer).status_code, 404)
            # Le tiers reste visible.
            self.assertEqual(self.call('GET', f'/members/{self.third.id}', viewer).status_code, 200)

        if self.installed('social_right_now'):
            # Le tiers est connecté aux deux : il voit les deux sessions ; eux ne se voient plus.
            Connection = self.env['club_social_profile.connection'].sudo()
            for x, y in ((self.third, self.me), (self.me, self.third),
                         (self.third, self.other), (self.other, self.third)):
                Connection.create({'user_id': x.id, 'connected_user_id': y.id, 'state': 'accepted'})
            for user in (self.me, self.other):
                self.call('POST', '/right-now', user, {'message': 'dispo', 'hours': 2})
            ids = {i['user_id'] for i in self.call('GET', '/right-now', self.third).json()['items']}
            self.assertIn(self.me.id, ids)
            self.assertIn(self.other.id, ids)
            self.assertNotIn(self.other.id, {i['user_id'] for i in self.call('GET', '/right-now', self.me).json()['items']})
            self.assertNotIn(self.me.id, {i['user_id'] for i in self.call('GET', '/right-now', self.other).json()['items']})

        if self.installed('social_mobile_chat'):
            Connection = self.env['club_social_profile.connection'].sudo()
            Connection.create({'user_id': self.me.id, 'connected_user_id': self.other.id, 'state': 'accepted'})
            Connection.create({'user_id': self.other.id, 'connected_user_id': self.me.id, 'state': 'accepted'})
            # Même connectés, la conversation à deux est refusée dans les deux sens.
            self.assertEqual(self.call('POST', '/chats', self.me, {'user_id': self.other.id}).status_code, 403)
            self.assertEqual(self.call('POST', '/chats', self.other, {'user_id': self.me.id}).status_code, 403)

        if self.installed('social_meet'):
            Position = self.env['social_nearby.position']
            Position.with_user(self.me)._api_report(45.5, -73.56)
            Position.with_user(self.other)._api_report(45.5, -73.56)
            now = fields.Datetime.now()
            meet = self.env['social_meet.meet'].sudo().create({
                'kind': 'now', 'host_user_id': self.me.id,
                'date_start': now, 'date_end': now + datetime.timedelta(hours=2),
                'audience': 'members',
            })
            self.env['social_meet.participant'].sudo().create(
                {'meet_id': meet.id, 'user_id': self.me.id, 'role': 'host'})
            self.assertNotIn(meet.id, [m['id'] for m in self.call('GET', '/meets', self.other).json()['meets']],
                             "le bloqué ne voit plus la rencontre de l'autre")
            self.assertEqual(self.call('POST', f'/meets/{meet.id}/join', self.other).status_code, 404,
                             "et ne peut plus la rejoindre")

        # Déblocage : tout revient immédiatement.
        self.call('DELETE', '/block', self.me, {'user_id': self.other.id})
        self.assertEqual(self.call('GET', f'/members/{self.other.id}', self.me).status_code, 200)
        self.assertEqual(self.call('GET', f'/members/{self.me.id}', self.other).status_code, 200)

    # ── /report ──────────────────────────────────────────────────────────────

    def test_report_profile_is_recorded_and_anonymous(self):
        notifications_before = self.env['club_social_profile.notification'].sudo().search_count([])
        res = self.call('POST', '/report', self.me, {
            'user_id': self.other.id, 'context': 'profile', 'reason': 'harcelement',
            'message': 'Messages insistants'})
        self.assertEqual(res.status_code, 201, res.text)
        report_id = res.json()['id']
        report = self.env['club_social_moderation.report'].sudo().browse(report_id)
        self.assertTrue(report.exists())
        self.assertEqual(report.reporter_id, self.me)
        self.assertEqual(report.reported_user_id, self.other)
        self.assertEqual(report.context, 'profile')
        self.assertEqual(report.ref_model, 'club_social_profile.profile')
        other_profile = self.env['club_social_profile.profile'].sudo().search(
            [('user_id', '=', self.other.id)], limit=1)
        self.assertEqual(report.ref_id, other_profile.id)
        self.assertEqual(report.reason, 'harcelement')
        self.assertIn('Messages insistants', report.description or '')
        self.assertEqual(report.state, 'pending')
        # Anonyme pour le signalé : aucune notification, aucune trace chez lui.
        self.assertEqual(self.env['club_social_profile.notification'].sudo().search_count([]),
                         notifications_before)
        self.assertEqual(self.env['club_social_moderation.report'].sudo().search_count(
            [('reported_user_id', '=', self.other.id)]), 1)
        # Le signalé ne voit aucun signalement (chacun ne lit que les siens).
        self.assertFalse(self.env['club_social_moderation.report'].with_user(self.other).search([]))

    def test_report_other_contexts(self):
        # Publication : le modèle existant, l'identifiant de la publication.
        if self.installed('social_feed'):
            res = self.call('POST', '/report', self.me, {
                'user_id': self.other.id, 'context': 'post', 'reason': 'spam',
                'message': 'Publicité', 'res_id': 4242})
            self.assertEqual(res.status_code, 201, res.text)
            report = self.env['club_social_moderation.report'].sudo().browse(res.json()['id'])
            self.assertEqual((report.ref_model, report.ref_id), ('social_base.post', 4242))
        # Messagerie : sans conversation précise, 400.
        self.assertEqual(self.call('POST', '/report', self.me, {
            'user_id': self.other.id, 'context': 'chat', 'reason': 'spam'}).status_code, 400)
        res = self.call('POST', '/report', self.me, {
            'user_id': self.third.id, 'context': 'chat', 'reason': 'spam',
            'message': 'Propos déplacés', 'res_id': 77})
        self.assertEqual(res.status_code, 201, res.text)
        report = self.env['club_social_moderation.report'].sudo().browse(res.json()['id'])
        self.assertEqual((report.ref_model, report.ref_id), ('discuss.channel', 77))
        self.assertEqual(report.context, 'chat')

        # Motivation libre : rangée en « autre », le texte reste dans le détail.
        res = self.call('POST', '/report', self.me, {
            'user_id': self.third.id, 'context': 'nearby', 'reason': 'comportement douteux',
            'message': 'Me suit partout'})
        self.assertEqual(res.status_code, 201, res.text)
        report = self.env['club_social_moderation.report'].sudo().browse(res.json()['id'])
        self.assertEqual(report.reason, 'autre')
        self.assertEqual(report.context, 'nearby')
        self.assertIn('comportement douteux', report.description)

    def test_report_validation(self):
        self.assertEqual(self.call('POST', '/report', self.me, {
            'user_id': self.other.id, 'context': 'inconnu', 'reason': 'spam'}).status_code, 400)
        self.assertEqual(self.call('POST', '/report', self.me, {
            'user_id': 999999, 'context': 'profile', 'reason': 'spam'}).status_code, 404)
        self.assertEqual(self.call('POST', '/report', self.me, {
            'user_id': self.me.id, 'context': 'profile', 'reason': 'spam'}).status_code, 400)
        self.assertEqual(self.call('POST', '/report', self.me, {'context': 'profile'}).status_code, 400)
        # Un même membre ne signale pas deux fois le même objet.
        first = self.call('POST', '/report', self.me, {
            'user_id': self.other.id, 'context': 'profile', 'reason': 'spam'})
        self.assertEqual(first.status_code, 201, first.text)
        again = self.call('POST', '/report', self.me, {
            'user_id': self.other.id, 'context': 'profile', 'reason': 'spam'})
        self.assertEqual(again.status_code, 409, again.text)
        self.assertEqual(again.json()['error']['code'], 'already_reported')
        # Un autre membre peut signaler la même personne.
        self.assertEqual(self.call('POST', '/report', self.third, {
            'user_id': self.other.id, 'context': 'profile', 'reason': 'spam'}).status_code, 201)
        outsider = new_test_user(self.env, login='hors.signal@example.com', groups='base.group_portal')
        self.assertEqual(self.call('POST', '/report', outsider, {
            'user_id': self.other.id, 'context': 'profile', 'reason': 'spam'}).status_code, 403)

    def test_profile_card_never_claims_blocked(self):
        """Une fiche lisible (200) porte « blocked » faux : un bloqué répond 404."""
        card = self.call('GET', f'/members/{self.other.id}', self.me).json()
        self.assertFalse(card['blocked'])
        self.call('POST', '/block', self.me, {'user_id': self.other.id})
        self.assertEqual(self.call('GET', f'/members/{self.other.id}', self.me).status_code, 404)
