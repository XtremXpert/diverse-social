from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestInvitationAppLink(TransactionCase):
    """Le courriel d'invitation au parrainage porte le lien d'installation de
    l'application : TestFlight s'il est réglé, sinon la page /app du site."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.params = cls.env['ir.config_parameter'].sudo()
        cls.params.set_str('web.base.url', 'https://www.diverse-cite.test')
        cls.sponsor = cls.env.ref('base.user_admin')
        cls.vouching = cls.env['social_reputation.vouching'].sudo().create({
            'sponsor_id': cls.sponsor.id,
            'invite_email': 'filleule@example.com',
            'invite_token': 'jeton-de-test',
            'state': 'invited',
        })

    def test_app_link_defaults_to_the_download_page(self):
        self.params.set_str('social_mobile.install_url', False)
        self.assertEqual(self.vouching._get_app_download_url(),
                         'https://www.diverse-cite.test/app')

    def test_app_link_prefers_the_install_url_setting(self):
        self.params.set_str('social_mobile.install_url', 'https://testflight.apple.com/join/abc')
        try:
            self.assertEqual(self.vouching._get_app_download_url(),
                             'https://testflight.apple.com/join/abc')
        finally:
            self.params.set_str('social_mobile.install_url', False)

    def test_invitation_email_renders_the_link(self):
        self.params.set_str('social_mobile.install_url', 'https://testflight.apple.com/join/abc')
        try:
            rendered = self.env.ref('social_reputation.mail_template_vouching_invitation') \
                ._render_field('body_html', [self.vouching.id])
            self.assertIn('https://testflight.apple.com/join/abc', rendered[self.vouching.id])
        finally:
            self.params.set_str('social_mobile.install_url', False)
