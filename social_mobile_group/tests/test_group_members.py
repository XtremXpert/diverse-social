"""Membres d'un groupe et invitation depuis l'application mobile (/api/social/v1/groups/<id>/members)."""
import json

from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestGroupMembers(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.c = (cls._make_member(f'{n}.membres@example.com') for n in 'abc')
        cls.env['club_social_profile.profile'].sudo().search([('user_id', '=', cls.b.id)])[0].birth_year = 1990
        cls.group = cls.env['social_group.group'].sudo().create({
            'name': "Randonnée",
            'member_ids': [(6, 0, (cls.a | cls.b).ids)],
            'admin_ids': [(6, 0, cls.a.ids)],
        })

    @classmethod
    def _make_member(cls, login):
        user = new_test_user(cls.env, login=login, groups='base.group_portal')
        profile = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(user)
        profile.stealth_name = login.split('.')[0].upper()
        cls.env['social_reputation.vouching'].with_user(cls.admin).sudo().vouch_for(user)
        membership = cls.env['club_membership.membership'].sudo().create({
            'partner_id': user.partner_id.id,
            'membership_type_id': cls.env.ref('club_membership.membership_type_regular').id,
        })
        membership.action_activate()
        return user

    def call(self, method, path, user, body=None):
        key, _exp = self.env['res.users.apikeys'].with_user(user)._social_mobile_generate('test')
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
        return self.url_open(API + path, data=json.dumps(body) if body is not None else None,
                             headers=headers, method=method)

    # ── GET /groups/<id>/members ─────────────────────────────────────────────

    def test_members_list(self):
        res = self.call('GET', f'/groups/{self.group.id}/members', self.b)
        self.assertEqual(res.status_code, 200, res.text)
        members = res.json()['members']
        self.assertEqual(members, [
            {'user_id': self.a.id, 'nickname': 'A', 'role': 'admin', 'is_me': False, 'verified': False},
            {'user_id': self.b.id, 'nickname': 'B', 'role': 'member', 'is_me': True, 'verified': True},
        ], "administrateur d'abord, puis par pseudonyme ; « vérifié » = année de naissance d'adulte")

        res = self.call('GET', f'/groups/{self.group.id}/members', self.a)
        self.assertTrue(res.json()['members'][0]['is_me'])
        self.assertEqual(len(res.json()['members']), 2, "aucune donnée de position ni de courriel")

    def test_members_list_reserved_to_members(self):
        self.assertEqual(self.call('GET', f'/groups/{self.group.id}/members', self.c).status_code, 403)
        self.assertEqual(self.call('GET', '/groups/999999/members', self.a).status_code, 404)

    # ── POST /groups/<id>/members ────────────────────────────────────────────

    def test_admin_invites_by_user_id(self):
        res = self.call('POST', f'/groups/{self.group.id}/members', self.a, {'user_id': self.c.id})
        self.assertEqual(res.status_code, 201, res.text)
        invitation = self.env['social_group.invitation'].sudo().browse(res.json()['invitation_id'])
        self.assertTrue(invitation.exists())
        self.assertEqual(invitation.group_id, self.group)
        self.assertEqual(invitation.invitee_user_id, self.c)
        self.assertEqual(invitation.inviter_user_id, self.a)
        self.assertEqual(invitation.state, 'pending')
        self.assertNotIn(self.c, self.group.member_ids, "une invitation n'ajoute pas d'office au groupe")
        # L'invitation suit le mécanisme du site : notification in-app pour l'invité.
        notif = self.env['club_social_profile.notification'].sudo().search([
            ('user_id', '=', self.c.id), ('type', '=', 'group_invitation')], limit=1)
        self.assertTrue(notif, "notification group_invitation créée")

    def test_admin_invites_by_nickname(self):
        self.env['club_social_profile.profile'].sudo().search([('user_id', '=', self.c.id)])[0].stealth_name = 'Loup'
        res = self.call('POST', f'/groups/{self.group.id}/members', self.a, {'nickname': 'loup'})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(self.env['social_group.invitation'].sudo().browse(res.json()['invitation_id']).invitee_user_id, self.c)
        # Pseudonyme inconnu : 404, sans dire qui existe.
        self.assertEqual(self.call('POST', f'/groups/{self.group.id}/members', self.a, {'nickname': 'Inconnu'}).status_code, 404)

    def test_member_can_invite_only_when_group_allows(self):
        # Par défaut (who_can_invite = admins), un membre simple ne peut pas inviter.
        res = self.call('POST', f'/groups/{self.group.id}/members', self.b, {'user_id': self.c.id})
        self.assertEqual(res.status_code, 403, res.text)
        # Hors du groupe : refusé aussi.
        res = self.call('POST', f'/groups/{self.group.id}/members', self.c, {'user_id': self.b.id})
        self.assertEqual(res.status_code, 403)
        # who_can_invite = members : le membre peut inviter.
        self.group.who_can_invite = 'members'
        res = self.call('POST', f'/groups/{self.group.id}/members', self.b, {'user_id': self.c.id})
        self.assertEqual(res.status_code, 201, res.text)

    def test_invitation_refusals(self):
        path = f'/groups/{self.group.id}/members'
        self.assertEqual(self.call('POST', path, self.a, {'user_id': self.b.id}).status_code, 409, "déjà membre")
        self.assertEqual(self.call('POST', path, self.a, {'user_id': self.a.id}).status_code, 409, "soi-même")
        self.assertEqual(self.call('POST', path, self.a, {'user_id': 999999}).status_code, 404)
        self.assertEqual(self.call('POST', path, self.a, {}).status_code, 400)
        self.assertEqual(self.call('POST', path, self.a, {'user_id': 'x'}).status_code, 400)
        self.assertEqual(self.call('POST', '/groups/999999/members', self.a, {'user_id': self.c.id}).status_code, 404)
        # Deux invitations en attente pour la même personne : refus explicite, pas de doublon.
        self.assertEqual(self.call('POST', path, self.a, {'user_id': self.c.id}).status_code, 201)
        res = self.call('POST', path, self.a, {'user_id': self.c.id})
        self.assertEqual(res.status_code, 409, res.text)
        self.assertEqual(res.json()['error']['code'], 'already_invited')
        self.assertEqual(self.env['social_group.invitation'].sudo().search_count([
            ('group_id', '=', self.group.id), ('invitee_user_id', '=', self.c.id), ('state', '=', 'pending')]), 1)

    def test_inviting_a_blocked_member_is_refused(self):
        self.env['social_safety.block'].sudo().create({'blocker_id': self.c.id, 'blocked_id': self.a.id})
        res = self.call('POST', f'/groups/{self.group.id}/members', self.a, {'user_id': self.c.id})
        self.assertEqual(res.status_code, 404, "bloqué : introuvable")
