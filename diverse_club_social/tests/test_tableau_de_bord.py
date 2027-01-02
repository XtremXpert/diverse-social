"""Tableau de bord Diverse : les greffes de la barre latérale sont rendues.

Le tableau de bord Diverse (`diverse_club_social.portal_dashboard_diverse`)
remplace `club_social_profile.portal_dashboard` pour la route `/my/dashboard`.
Les cartes que d'autres modules ajoutaient par héritage à l'ancien gabarit — les
suggestions de `social_discovery` et l'encart de parrainage de `social_reputation`
— doivent rester rendues sur le nouveau gabarit.
"""
from odoo.tests import HttpCase, tagged


@tagged('diverse_club_social', 'post_install', '-at_install')
class TestTableauDeBordDiverse(HttpCase):

    def _membre_onboarde(self, login, name):
        """Un membre social dont le profil est complété (visible dans les suggestions)."""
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
        profile.sudo().write({'onboarding_done': True, 'visibility': 'members'})
        return user

    def test_dashboard_montre_les_suggestions(self):
        """La carte « ✨ Vous pourriez aimer » est rendue avec un candidat."""
        alice = self._membre_onboarde('dash_alice', 'Alice Dashboard')
        bob = self._membre_onboarde('dash_bob', 'Bob Dashboard')
        self.authenticate(alice.login, 'Test1234!')

        resp = self.url_open('/my/dashboard')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('Vous pourriez aimer', resp.text)
        self.assertIn(bob.name, resp.text,
                      "le candidat proposé apparaît dans la carte")

    def test_dashboard_montre_le_parrainage(self):
        """L'encart « 🤝 Parrainer » de social_reputation est rendu."""
        alice = self._membre_onboarde('dash_invite', 'Alice Parrainage')
        self.authenticate(alice.login, 'Test1234!')

        resp = self.url_open('/my/dashboard')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('Parrainer', resp.text)
        self.assertIn('/my/vouching/invite', resp.text)
