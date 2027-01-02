"""Cercles personnels nommés (« Mes relations ») dans l'API mobile (/relation-types)."""
import json

from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestRelationTypes(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.me = cls._make_member('cercles.moi@example.com', nickname='Moi')
        cls.other = cls._make_member('cercles.autre@example.com', nickname='Autre')
        cls.third = cls._make_member('cercles.tiers@example.com', nickname='Tiers')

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

    def call(self, method, path, user, body=None):
        key, _exp = self.env['res.users.apikeys'].with_user(user)._social_mobile_generate('test')
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
        return self.url_open(API + path, data=json.dumps(body) if body is not None else None,
                             headers=headers, method=method)

    def items(self, user=None):
        res = self.call('GET', '/relation-types', user or self.me)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()['items']

    def by_name(self, name, user=None):
        return next((i for i in self.items(user) if i['name'] == name), None)

    # ── Créer, lister, supprimer ─────────────────────────────────────────────

    def test_create_list_delete(self):
        res = self.call('POST', '/relation-types', self.me,
                        {'name': 'Mes proches', 'description': 'On se connaît depuis longtemps'})
        self.assertEqual(res.status_code, 201, res.text)
        circle_id = res.json()['id']
        item = self.by_name('Mes proches')
        self.assertEqual(item, {'id': circle_id, 'name': 'Mes proches',
                                'description': 'On se connaît depuis longtemps', 'member_count': 0})
        # Le cercle créé est un cercle de mon profil (social_circles.circle existant), avec un
        # type de cercle personnel dont je suis propriétaire.
        circle = self.env['social_circles.circle'].sudo().browse(circle_id)
        self.assertEqual(circle.profile_id.user_id, self.me)
        self.assertEqual(circle.type_id.owner_user_id, self.me)

        # Nom libre : sans description, et plusieurs cercles personnels cohabitent.
        res = self.call('POST', '/relation-types', self.me, {'name': 'À revoir'})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(self.by_name('À revoir')['description'], '')
        names = [i['name'] for i in self.items()]
        self.assertIn('Mes proches', names)
        self.assertIn('À revoir', names)

        # Doublon (même membre) : 409. Nom vide ou démesuré : 400.
        self.assertEqual(self.call('POST', '/relation-types', self.me, {'name': 'mes proches'}).status_code, 409)
        self.assertEqual(self.call('POST', '/relation-types', self.me, {'name': '  '}).status_code, 400)
        self.assertEqual(self.call('POST', '/relation-types', self.me, {'name': 'x' * 121}).status_code, 400)
        self.assertEqual(self.call('POST', '/relation-types', self.me, {}).status_code, 400)

        # Suppression : le cercle et son type personnel privé s'en vont.
        circle_type = circle.type_id
        self.assertEqual(self.call('DELETE', f'/relation-types/{circle_id}', self.me).status_code, 204)
        self.assertIsNone(self.by_name('Mes proches'))
        self.assertFalse(circle.exists())
        self.assertFalse(circle_type.exists())

    def test_only_my_circles(self):
        other_circle = self.call('POST', '/relation-types', self.other, {'name': 'Ses proches'}).json()['id']
        mine = self.call('POST', '/relation-types', self.me, {'name': 'Mes proches'}).json()['id']
        self.assertEqual([i['id'] for i in self.items(self.me) if i['name'] == 'Mes proches'], [mine])
        self.assertIsNone(self.by_name('Mes proches', self.other), "un cercle personnel ne se voit pas d'un autre")
        # Je ne supprime pas le cercle d'un autre : 404.
        self.assertEqual(self.call('DELETE', f'/relation-types/{other_circle}', self.me).status_code, 404)
        self.assertEqual(self.call('POST', f'/relation-types/{other_circle}/members', self.me,
                                   {'user_id': self.third.id}).status_code, 404)

    # ── Ranger une personne : directement, sans consentement ────────────────

    def test_add_and_remove_member_without_consent(self):
        circle_id = self.call('POST', '/relation-types', self.me, {'name': 'Mes proches'}).json()['id']
        res = self.call('POST', f'/relation-types/{circle_id}/members', self.me, {'user_id': self.other.id})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(self.by_name('Mes proches')['member_count'], 1)
        circle = self.env['social_circles.circle'].sudo().browse(circle_id)
        self.assertIn(self.other, circle.member_ids, "rangée directement, sans invitation ni consentement")
        # Visible de moi seul : l'autre ne voit ni le cercle, ni qu'il y est rangé ; aucune
        # invitation, aucune notification.
        self.assertIsNone(self.by_name('Mes proches', self.other))
        self.assertFalse(self.env['social_circles.invitation'].sudo().search_count([('circle_id', '=', circle_id)]))
        self.assertFalse(self.env['club_social_profile.notification'].sudo().search_count(
            [('user_id', '=', self.other.id), ('ref_model', '=', 'social_circles.circle')]))
        # Et le rangement ne donne pas accès à mes informations détaillées.
        my_profile = self.env['club_social_profile.profile'].sudo().search([('user_id', '=', self.me.id)], limit=1)
        my_profile.detailed_visibility = 'circles'
        self.assertFalse(my_profile.can_see_detailed_info(self.other))

        # Déjà rangée : idempotent (201). Inconnue : 404. Soi-même : 400.
        res = self.call('POST', f'/relation-types/{circle_id}/members', self.me, {'user_id': self.other.id})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(self.by_name('Mes proches')['member_count'], 1)
        self.assertEqual(self.call('POST', f'/relation-types/{circle_id}/members', self.me,
                                   {'user_id': 999999}).status_code, 404)
        self.assertEqual(self.call('POST', f'/relation-types/{circle_id}/members', self.me,
                                   {'user_id': self.me.id}).status_code, 400)
        # Une personne bloquée ne se range pas.
        self.env['social_safety.block'].sudo().create({'blocker_id': self.me.id, 'blocked_id': self.third.id})
        self.assertEqual(self.call('POST', f'/relation-types/{circle_id}/members', self.me,
                                   {'user_id': self.third.id}).status_code, 404)

        # Retirer : 204, puis 404 (plus dans le cercle).
        res = self.call('DELETE', f'/relation-types/{circle_id}/members/{self.other.id}', self.me)
        self.assertEqual(res.status_code, 204, res.text)
        self.assertEqual(self.by_name('Mes proches')['member_count'], 0)
        self.assertEqual(self.call('DELETE', f'/relation-types/{circle_id}/members/{self.other.id}',
                                   self.me).status_code, 404)

    def test_portal_does_not_show_my_personal_circle(self):
        """Mon cercle personnel reste invisible à la personne rangée (portail /my/circles)."""
        circle_id = self.call('POST', '/relation-types', self.me, {'name': 'Mes proches'}).json()['id']
        self.assertEqual(self.call('POST', f'/relation-types/{circle_id}/members', self.me,
                                   {'user_id': self.other.id}).status_code, 201)
        self.authenticate(self.other.login, self.other.login)
        page = self.url_open('/my/circles')
        self.assertEqual(page.status_code, 200)
        self.assertNotIn('Mes proches', page.text)
        self.assertNotIn('Mes proches', self.call('GET', '/relation-types', self.other).text)

    def test_reserved_to_members(self):
        outsider = new_test_user(self.env, login='hors.cercles@example.com', groups='base.group_portal')
        self.assertEqual(self.call('GET', '/relation-types', outsider).status_code, 403)
        self.assertEqual(self.call('POST', '/relation-types', outsider, {'name': 'X'}).status_code, 403)
