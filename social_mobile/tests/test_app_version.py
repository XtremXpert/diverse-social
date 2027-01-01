"""Contrôle de version par le serveur : /policy publie le minimum, les en-têtes X-App-* le font respecter."""
from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


@tagged('post_install', '-at_install')
class TestAppVersion(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Policy = cls.env['social_privacy.policy.version'].sudo()
        Policy.search([]).write({'is_active': False})
        Policy.create({
            'name': "Politique de test", 'version_number': '9.9', 'language': 'fr',
            'content': '<p>Texte</p>', 'is_active': True,
        })
        cls.user = new_test_user(cls.env, login='version.mobile@example.com', groups='base.group_portal')
        cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(cls.user)
        cls.key, _expires = cls.env['res.users.apikeys'].with_user(cls.user)._social_mobile_generate('test')

    def setUp(self):
        super().setUp()
        self._set_min(ios='', android='')
        self._headers = {}

    def _set_min(self, ios='', android=''):
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_str('social_mobile.min_app_version_ios', ios)
        ICP.set_str('social_mobile.min_app_version_android', android)

    def call(self, method, path, headers=None, auth=True):
        all_headers = {'Content-Type': 'application/json', **(headers or {})}
        if auth:
            all_headers['Authorization'] = f'Bearer {self.key}'
        return self.url_open(API + path, headers=all_headers, method=method)

    def app_headers(self, platform, version):
        return {'X-App-Platform': platform, 'X-App-Version': version}

    # ── /policy ──────────────────────────────────────────────────────────────

    def test_policy_publishes_min_versions(self):
        self._set_min(ios='1.1', android='0.6.20')
        res = self.call('GET', '/policy', auth=False)
        payload = res.json()
        self.assertEqual(payload['min_app_version'], {'ios': '1.1', 'android': '0.6.20'})
        # Base sans réglage : les deux chaînes vides, aucun contrôle.
        self._set_min()
        payload = self.call('GET', '/policy', auth=False).json()
        self.assertEqual(payload['min_app_version'], {'ios': '', 'android': ''})

    # ── Refus 426 ────────────────────────────────────────────────────────────

    def test_old_app_is_refused_with_426(self):
        self._set_min(ios='1.1', android='0.6.20')
        res = self.call('GET', '/me', headers=self.app_headers('ios', '1.0.9'))
        self.assertEqual(res.status_code, 426, res.text)
        body = res.json()['error']
        self.assertEqual(body['code'], 'upgrade_required')
        self.assertEqual(body['message'], 'Mise à jour requise')
        self.assertEqual(body['min_version'], '1.1')

        res = self.call('GET', '/me', headers=self.app_headers('android', '0.6.19'))
        self.assertEqual(res.status_code, 426, res.text)
        self.assertEqual(res.json()['error']['min_version'], '0.6.20')

    def test_app_at_or_above_minimum_passes(self):
        self._set_min(ios='1.1', android='0.6.20')
        self.assertEqual(self.call('GET', '/me', headers=self.app_headers('ios', '1.1')).status_code, 200)
        self.assertEqual(self.call('GET', '/me', headers=self.app_headers('ios', '1.2.0')).status_code, 200)
        self.assertEqual(self.call('GET', '/me', headers=self.app_headers('android', '0.6.20')).status_code, 200)
        # Comparaison numérique : 0.10.0 est plus récent que 0.9.10.
        self._set_min(android='0.9.10')
        self.assertEqual(self.call('GET', '/me', headers=self.app_headers('android', '0.10.0')).status_code, 200)

    def test_no_headers_never_refused(self):
        self._set_min(ios='9.9', android='9.9')
        self.assertEqual(self.call('GET', '/me').status_code, 200)
        # En-tête incomplet : pas de refus (on ne devine pas la plateforme).
        self.assertEqual(self.call('GET', '/me', headers={'X-App-Version': '0.1'}).status_code, 200)
        self.assertEqual(self.call('GET', '/me', headers={'X-App-Platform': 'ios'}).status_code, 200)
        # Plateforme inconnue ou version illisible : pas de refus.
        self.assertEqual(self.call('GET', '/me', headers=self.app_headers('web', '0.1')).status_code, 200)
        self.assertEqual(self.call('GET', '/me', headers=self.app_headers('ios', 'bêta')).status_code, 200)

    def test_platform_rules_are_separate(self):
        self._set_min(ios='2.0', android='')
        self.assertEqual(self.call('GET', '/me', headers=self.app_headers('android', '0.1')).status_code, 200)
        self.assertEqual(self.call('GET', '/me', headers=self.app_headers('ios', '0.1')).status_code, 426)

    def test_policy_itself_is_never_refused(self):
        """L'application doit pouvoir lire /policy pour connaître la version minimale."""
        self._set_min(ios='9.9')
        res = self.call('GET', '/policy', headers=self.app_headers('ios', '0.1'), auth=False)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['min_app_version']['ios'], '9.9')

    def test_every_mobile_route_is_checked(self):
        self._set_min(ios='9.9')
        headers = self.app_headers('ios', '1.0')
        for method, path in (('GET', '/me'), ('GET', '/profile'), ('POST', '/token/renew')):
            res = self.call(method, path, headers=headers)
            self.assertEqual(res.status_code, 426, f'{method} {path}')
            self.assertEqual(res.json()['error']['code'], 'upgrade_required')
