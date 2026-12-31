from odoo.tests import HttpCase, tagged

ANDROID_UA = ('Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36')
IPHONE_UA = ('Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 '
             '(KHTML, like Gecko) Version/18.7 Mobile/15E148 Safari/604.1')


@tagged('post_install', '-at_install')
class TestAppDownload(HttpCase):
    """Page /app : le bouton du téléphone du visiteur est mis en premier, l'autre reste
    en lien de secours. Le lien d'installation de /me mène toujours à une adresse."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ICP = cls.env['ir.config_parameter'].sudo()
        cls.ICP.set_param('social_mobile.install_url', 'https://testflight.apple.com/join/abc123')
        cls.ICP.set_param('web.base.url', 'http://test')

    def page(self, user_agent):
        res = self.url_open('/app', headers={'User-Agent': user_agent})
        self.assertEqual(res.status_code, 200)
        return res.text

    def test_android_gets_the_apk_first(self):
        html = self.page(ANDROID_UA)
        self.assertLess(html.index('APK Android'), html.index('TestFlight'))

    def test_iphone_gets_testflight_first(self):
        html = self.page(IPHONE_UA)
        self.assertLess(html.index('TestFlight'), html.index('APK Android'))

    def test_android_redirect_goes_to_the_apk_or_release(self):
        self.ICP.set_param('social_mobile.apk_url', 'https://exemple.test/DiverseCite-1.2.3.apk')
        try:
            res = self.url_open('/app/android', allow_redirects=False, headers={'User-Agent': ANDROID_UA})
            self.assertEqual(res.status_code, 302)
            self.assertEqual(res.headers.get('Location'), 'https://exemple.test/DiverseCite-1.2.3.apk')
        finally:
            self.ICP.set_param('social_mobile.apk_url', False)

    def test_android_redirect_reads_the_release_when_nothing_is_set(self):
        # Sans apk_url réglé : soit le dernier APK lu sur la page des releases (mise en
        # cache), soit la page des releases elle-même si le réseau manque.
        self.ICP.set_param('social_mobile.apk_url', False)
        res = self.url_open('/app/android', allow_redirects=False, headers={'User-Agent': ANDROID_UA})
        self.assertEqual(res.status_code, 302)
        self.assertIn('diverse-android-dist', res.headers.get('Location', ''))

    def test_both_links_are_escaped(self):
        html = self.page(IPHONE_UA)
        self.assertIn('https://testflight.apple.com/join/abc123', html)
        self.assertNotIn('<script', html)

    def test_apk_url_setting_replaces_the_default(self):
        self.ICP.set_param('social_mobile.apk_url', 'https://exemple.test/DiverseCite-1.2.3.apk?a=1&b=2')
        try:
            html = self.page(ANDROID_UA)
            self.assertIn('https://exemple.test/DiverseCite-1.2.3.apk?a=1&amp;b=2', html)
        finally:
            self.ICP.set_param('social_mobile.apk_url', False)
