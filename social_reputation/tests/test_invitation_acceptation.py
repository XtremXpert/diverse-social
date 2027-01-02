import re

from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install', 'social_reputation')
class TestInvitationAcceptation(HttpCase):
    """Après l'inscription sur invitation, la personne lit la charte.

    L'accès est par parrainage : il n'y a plus de formule à acheter derrière
    le formulaire d'inscription, donc plus de renvoi vers /membership.
    """

    def test_inscription_envoyee_vers_la_charte(self):
        vouching = self.env['social_reputation.vouching'].sudo().create({
            'sponsor_id': self.env.ref('base.user_admin').id,
            'invite_email': 'invitee.charte@example.com',
            'invite_token': 'jeton-charte-test',
            'state': 'invited',
        })
        formulaire = self.url_open(f'/vouching/accept/{vouching.invite_token}')
        self.assertEqual(formulaire.status_code, 200)
        # Le jeton CSRF du formulaire, comme un navigateur le renvoie.
        csrf = re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                         formulaire.content.decode()).group(1)
        reponse = self.url_open(
            f'/vouching/accept/{vouching.invite_token}/submit',
            data={
                'csrf_token': csrf,
                'name': 'Invitee Charte',
                'password': 'MotDePasse123!',
                'password_confirm': 'MotDePasse123!',
            },
            allow_redirects=False,
        )
        self.assertIn(reponse.status_code, (302, 303))
        destination = reponse.headers.get('Location', '')
        self.assertTrue(destination.endswith('/community/help'),
                        "l'invité·e est envoyé·e à la charte, pas à /membership : %s" % destination)
