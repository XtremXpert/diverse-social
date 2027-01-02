"""Coquille et ton du portail : nav sans boutique/jeux/cours, sans le numéro
d'exemple, et français par défaut (la langue du navigateur ne choisit rien).
"""
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.diverse_club_social import hooks

# Un vrai navigateur : Odoo sert la langue par défaut sans rediriger les robots
# (curl, Googlebot), donc un test avec l'agent par défaut ne prouverait rien.
BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
NAV_RETIREE = ('/shop', '/cathgame', '/thatgame', '/slides')


@tagged('post_install', '-at_install', 'diverse_club_social')
class TestCoquilleNav(TransactionCase):
    """La navigation du réseau privé n'offre plus la boutique, les jeux ni les cours."""

    def test_entrees_retirees_de_la_nav(self):
        site = hooks._diverse_websites(self.env)
        Menu = self.env['website.menu'].with_context(website_id=site.id)
        for url in NAV_RETIREE:
            Menu.create({
                'name': url,
                'url': url,
                'website_id': site.id,
                'parent_id': site.menu_id.id,
            })
        hooks._withdraw_offtopic_nav(self.env)
        restants = Menu.search([
            ('website_id', '=', site.id),
            ('url', 'in', list(NAV_RETIREE)),
        ])
        self.assertFalse(restants, "entrées encore visibles : %s" % restants.mapped('url'))
        self.assertTrue(
            Menu.search([('website_id', '=', site.id), ('url', '=', '/event')]),
            "les entrées légitimes de la navigation restent en place",
        )

    def test_numero_d_exemple_efface(self):
        """Le +1 555-555-5556 n'est pas un numéro du club : il quitte la compagnie."""
        company = hooks._diverse_websites(self.env).company_id
        company.write({'phone': '+1 555-555-5556'})
        hooks._blank_placeholder_phone(self.env)
        self.assertNotIn('555-555', company.phone or '')

    def test_vrai_numero_conserve(self):
        company = hooks._diverse_websites(self.env).company_id
        company.write({'phone': '+1 514 555-0100'})
        hooks._blank_placeholder_phone(self.env)
        self.assertEqual(company.phone, '+1 514 555-0100')

    def test_gabarit_pied_de_page_sans_numero_d_exemple(self):
        """Le gabarit de pied de page ne garde pas le numéro d'exemple."""
        View = self.env['ir.ui.view'].with_context(active_test=False)
        vue = View.search([('key', '=', 'website.footer_custom')], limit=1)
        if not vue:
            self.skipTest("aucun gabarit de pied de page dans la base")
        arch = vue.with_context(lang='en_US').arch_db or ''
        if '555-555-5556' not in arch:
            arch = arch.replace(
                '</ul>',
                '<li><a href="tel:+1 555-555-5556">+1 555-555-5556</a></li></ul>', 1)
            vue.with_context(lang='en_US').write({'arch_db': arch})
        hooks._scrub_placeholder_phone(self.env)
        self.assertNotIn('555-555-5556', vue.with_context(lang='en_US').arch_db or '')

    def test_entete_numero_d_exemple_desactive(self):
        """L'élément de texte d'en-tête qui porte le numéro d'exemple est désactivé."""
        View = self.env['ir.ui.view'].with_context(active_test=False)
        vue = View.search([('key', '=', 'website.header_text_element')], limit=1)
        if vue:
            self.assertIn('555-555-5556', vue.arch_db or '',
                          "le gabarit de démarrage porte le numéro d'exemple")
            vue.write({'active': True})
        else:
            vue = View.create({
                'name': 'Header Text element',
                'key': 'website.header_text_element',
                'type': 'qweb',
                'arch': '<data><a href="tel:+1 555-555-5556">+1 555-555-5556</a></data>',
            })
        hooks._hide_placeholder_header_element(self.env)
        self.assertFalse(vue.active, "l'élément d'en-tête au numéro d'exemple est désactivé")


@tagged('post_install', '-at_install', 'diverse_club_social')
class TestCoquilleHttp(HttpCase):

    def test_accueil_sans_numero_ni_boutique(self):
        page = self.url_open('/', timeout=60)
        self.assertEqual(page.status_code, 200)
        content = page.content.decode()
        header = content[content.find('<header'):content.find('</header>')]
        self.assertTrue(header, "l'en-tête du site doit être rendu")
        self.assertNotIn('555-555-5556', header, "le numéro d'exemple ne s'affiche plus")
        self.assertNotIn('555-555-5556', content, "ni ailleurs sur la page")
        self.assertNotIn('href="/shop"', content, "la Boutique quitte la navigation")

    def test_anglais_du_navigateur_ne_choisit_pas_la_langue(self):
        self.opener.cookies.clear()
        page = self.url_open(
            '/',
            headers={'Accept-Language': 'en-US,en;q=0.9', 'User-Agent': BROWSER_UA},
            allow_redirects=False,
            timeout=60,
        )
        self.assertNotIn(page.status_code, (301, 302, 303),
                         "la langue du navigateur ne redirige pas vers /en")
        self.assertEqual(page.status_code, 200)
        self.assertIn('frontend_lang=fr_CA', page.headers.get('Set-Cookie', ''))
        self.assertIn(b'<html lang="fr-CA"', page.content)

    def test_anglais_reste_un_choix_explicite(self):
        self.opener.cookies.clear()
        page = self.url_open(
            '/en',
            headers={'Accept-Language': 'fr-CA', 'User-Agent': BROWSER_UA},
            allow_redirects=False,
            timeout=60,
        )
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'<html lang="en-US"', page.content)
