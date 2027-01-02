"""Cercles personnels nommés : types de cercle privés (owner = le membre), invisibles des autres."""
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestPersonalCircles(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.me = new_test_user(cls.env, login='perso.moi@example.com', groups='base.group_portal')
        cls.other = new_test_user(cls.env, login='perso.autre@example.com', groups='base.group_portal')
        cls.profile_me = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(cls.me)
        cls.profile_other = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(cls.other)
        for user in (cls.me, cls.other):
            cls.env['social_reputation.vouching'].with_user(cls.admin).sudo().vouch_for(user)
            membership = cls.env['club_membership.membership'].sudo().create({
                'partner_id': user.partner_id.id,
                'membership_type_id': cls.env.ref('club_membership.membership_type_regular').id,
            })
            membership.action_activate()
        cls.Circle = cls.env['social_circles.circle']
        cls.CircleType = cls.env['social_circles.circle_type']

    def test_create_personal_circle_is_private(self):
        circle = self.profile_me.create_personal_circle("Mes proches", "Depuis toujours")
        self.assertEqual(circle.type_id.owner_user_id, self.me)
        self.assertEqual(circle.display_name, "Mes proches")
        self.assertEqual(circle.description, "Depuis toujours")
        # Doublon pour le même membre refusé ; un autre membre peut avoir le même nom chez lui.
        with self.assertRaises(ValidationError):
            self.profile_me.create_personal_circle("mes proches")
        other_circle = self.profile_other.create_personal_circle("Mes proches")
        self.assertEqual(other_circle.type_id.owner_user_id, self.other)
        with self.assertRaises(ValidationError):
            self.profile_me.create_personal_circle("   ")

    def test_personal_circle_does_not_open_detailed_profile(self):
        circle = self.profile_me.create_personal_circle("Mes proches")
        circle.add_member(self.other)
        self.profile_me.detailed_visibility = 'circles'
        self.assertFalse(self.profile_me.can_see_detailed_info(self.other),
                         "un cercle personnel est privé : il n'ouvre pas mes informations détaillées")
        self.assertFalse(self.profile_me.is_in_any_circle(self.other))
        # Un cercle du catalogue (partagé) ouvre toujours l'accès, lui.
        admin_type = self.CircleType.search([('owner_user_id', '=', False), ('is_default', '=', False)], limit=1)
        if admin_type:
            shared = self.Circle.create({'profile_id': self.profile_me.id, 'type_id': admin_type.id})
            shared.add_member(self.other)
            self.assertTrue(self.profile_me.can_see_detailed_info(self.other))

    def test_portal_keeps_its_rules(self):
        """Le portail /my/circles liste mes cercles personnels, propose les types du
        catalogue (jamais les types personnels des autres) et refuse un type d'autrui."""
        mine = self.profile_me.create_personal_circle("Mes proches")
        theirs = self.profile_other.create_personal_circle("Ses secrets")

        self.authenticate(self.me.login, self.me.login)
        csrf = self.csrf_token()
        page = self.url_open('/my/circles')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Mes proches', page.text, "mon cercle personnel figure sur mon portail")
        self.assertNotIn('Ses secrets', page.text, "le type personnel d'un autre membre n'est pas proposé")
        # Créer un cercle avec le type personnel d'un autre : refusé (redirection, rien de créé).
        res = self.url_open('/my/circles/create',
                            data={'csrf_token': csrf, 'type_id': str(theirs.type_id.id), 'name': 'Vol'})
        self.assertEqual(res.status_code, 200)  # redirection suivie vers /my/circles?error=...
        self.assertFalse(self.Circle.search_count([('profile_id', '=', self.profile_me.id),
                                                   ('type_id', '=', theirs.type_id.id)]))
        # Le portail crée toujours un cercle du catalogue comme avant.
        catalog_type = self.CircleType.search([('owner_user_id', '=', False),
                                               ('id', 'not in', self.profile_me.circle_ids.type_id.ids)], limit=1)
        if catalog_type:
            res = self.url_open('/my/circles/create',
                                data={'csrf_token': csrf, 'type_id': str(catalog_type.id), 'name': 'Catalogue'})
            self.assertEqual(res.status_code, 200)
            self.assertTrue(self.Circle.search_count([('profile_id', '=', self.profile_me.id),
                                                      ('type_id', '=', catalog_type.id)]))
        # Mon cercle personnel reste supprimable depuis le portail.
        res = self.url_open(f'/my/circles/{mine.id}/delete', data={'csrf_token': csrf})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(mine.exists())

    def test_personal_types_are_hidden_from_other_users_orm(self):
        """Lecture ORM : un membre ne lit pas les types personnels des autres."""
        theirs = self.profile_other.create_personal_circle("Ses secrets")
        visible = self.CircleType.with_user(self.me).search([])
        self.assertNotIn(theirs.type_id, visible)
        self.assertIn(theirs.type_id, self.CircleType.with_user(self.other).search([]))
        self.assertTrue(self.CircleType.with_user(self.me).search_count([('owner_user_id', '=', False)]) >= 1,
                        "le catalogue admin reste lisible")
