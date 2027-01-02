from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install', 'website_profile_private')
class TestProfileUsersPrivate(HttpCase):
    """La page publique du palmarès des membres n'est plus servie."""

    def test_palmares_404_sans_session(self):
        for url in ('/profile/users', '/profile/users?group_by=week',
                    '/profile/users?group_by=month', '/profile/users/page/2'):
            with self.subTest(url=url):
                response = self.url_open(url, allow_redirects=False)
                self.assertEqual(response.status_code, 404, url)

    def test_palmares_404_pour_un_membre_connecte(self):
        # Un membre a sa langue de compte : la redirection de langue est suivie,
        # la page du palmarès reste un 404.
        self.authenticate('admin', 'admin')
        response = self.url_open('/profile/users')
        self.assertEqual(response.status_code, 404)
