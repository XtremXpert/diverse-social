from odoo.tests import TransactionCase, tagged

CALL_END_ALONE = '/social_calling_discuss/static/src/js/call_end_alone.js'
RTC_SERVICE = '/mail/static/src/discuss/call/common/rtc_service.js'


@tagged('post_install', '-at_install')
class TestCallEndAloneBundle(TransactionCase):
    """Le JS de fin d'appel doit voyager avec le client Discuss qu'il importe.

    Il importe ``@mail/discuss/call/common/rtc_service`` : déclaré dans un paquet qui ne
    contient pas le client Discuss (``web.assets_frontend``), il ne se charge jamais et
    laisse le portail sur l'avertissement d'Odoo.
    """

    def bundle_files(self, bundle):
        return [path for path, _full_path, _bundle, _modified
                in self.env['ir.asset']._get_asset_paths(bundle, {})]

    def test_served_with_the_public_discuss_page(self):
        files = self.bundle_files('mail.assets_public')
        self.assertIn(CALL_END_ALONE, files, "la page d'appel du portail héberge le JS")
        self.assertIn(RTC_SERVICE, files, "et l'import qu'il fait se résout dans le même paquet")

    def test_not_in_the_site_frontend_bundle(self):
        self.assertNotIn(CALL_END_ALONE, self.bundle_files('web.assets_frontend'),
                         "le site n'a pas de client Discuss : y déclarer le JS le casse")

    def test_kept_for_internal_users(self):
        files = self.bundle_files('web.assets_backend')
        self.assertIn(CALL_END_ALONE, files)
        self.assertIn(RTC_SERVICE, files)
