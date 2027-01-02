"""La page portail /right-now : son titre vient d'additional_title (Odoo 20)."""
import re

from odoo.tests import HttpCase, tagged


def _page_title(html):
    match = re.search(r'<title>(.*?)</title>', html, re.S)
    return match.group(1).strip() if match else ''


@tagged('social_right_now', 'post_install', '-at_install')
class TestPortalRightNow(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        admin = cls.env.ref('base.user_admin')
        admin.sudo().write({
            'group_ids': [(4, cls.env.ref('social_base.group_social_user').id)],
        })

    def test_right_now_page_title(self):
        self.authenticate('admin', 'admin')
        resp = self.url_open('/right-now')
        self.assertEqual(resp.status_code, 200)
        title = _page_title(resp.text)
        self.assertTrue(title.startswith('Disponible maintenant | '), title)
