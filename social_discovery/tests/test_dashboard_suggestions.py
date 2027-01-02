"""La carte « ✨ Vous pourriez aimer » sur /my/dashboard (social_discovery).

Le gabarit de base (`club_social_profile.portal_dashboard`) reçoit la carte par
héritage xpath de `social_discovery.portal_dashboard_suggestions` ; le gabarit
Diverse (`diverse_club_social.portal_dashboard_diverse`, qui remplace le premier
quand il est installé) appelle la carte directement. Dans les deux cas un membre
onboardé doit voir la carte avec un candidat.
"""
from odoo.tests import HttpCase, tagged


@tagged('social_discovery', 'post_install', '-at_install')
class TestDashboardSuggestions(HttpCase):

    def _membre_onboarde(self, login, name, city=None):
        group_user = self.env.ref('base.group_user')
        group_social = self.env.ref('social_base.group_social_user')
        user = self.env['res.users'].sudo().create({
            'name': name,
            'login': login,
            'email': f'{login}@dashboard.test',
            'password': 'Test1234!',
            'group_ids': [(4, group_user.id), (4, group_social.id)],
        })
        profile = self.env['club_social_profile.profile'].sudo().search(
            [('user_id', '=', user.id)], limit=1,
        )
        if not profile:
            profile = self.env['club_social_profile.profile'].sudo().create(
                {'user_id': user.id},
            )
        vals = {'onboarding_done': True, 'visibility': 'members'}
        if city:
            vals['city'] = city
        profile.sudo().write(vals)
        return user

    def test_dashboard_montre_la_carte_suggestions(self):
        alice = self._membre_onboarde('disc_dash_alice', 'Alice Découverte', city='Montréal')
        bob = self._membre_onboarde('disc_dash_bob', 'Bob Découverte', city='Montréal')
        self.authenticate(alice.login, 'Test1234!')

        resp = self.url_open('/my/dashboard')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('Vous pourriez aimer', resp.text)
        self.assertIn(f'/profile/{bob.id}', resp.text)
        self.assertNotIn('No title', resp.text)
