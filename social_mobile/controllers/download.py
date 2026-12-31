"""Page de téléchargement de l'application mobile, servie par le site du club.

Une seule adresse, /app, pour les deux téléphones : le serveur regarde l'agent
demandeur et met le bouton qui convient en premier (APK signé pour Android,
TestFlight pour iPhone), l'autre restant en lien de secours. C'est l'adresse
collée dans le QR des parrains (``social_mobile.install_url``) et dans le
courriel d'invitation.

La page est autonome (pas de gabarit de site) : elle doit rester lisible même
si la personne n'est pas connectée ou si le site est en travaux.
"""
import re

from odoo import http
from odoo.http import request
from odoo.tools import html_escape

# La dernière release publiée des APK signés. Son nom change à chaque version ; la
# page /app/android lit donc l'API GitHub pour prendre l'adresse du fichier (mise en
# cache dans ``social_mobile.apk_url_cache``), et retombe sur la page des releases si
# le réseau manque. Le paramètre ``social_mobile.apk_url`` (Paramètres › Application
# mobile) force une adresse exacte sans attendre.
DEFAULT_APK_URL = 'https://github.com/diverse-cite-com/diverse-android-dist/releases/latest'
ANDROID_DETECTOR = re.compile(r'Android', re.IGNORECASE)


def is_android(user_agent):
    return bool(user_agent and ANDROID_DETECTOR.search(user_agent))


class SocialMobileApp(http.Controller):

    @http.route('/app', type='http', auth='public', methods=['GET'], sitemap=True)
    def download_page(self, **kw):
        params = request.env['ir.config_parameter'].sudo()
        apk_url = params.get_str('social_mobile.apk_url') or DEFAULT_APK_URL
        ios_url = params.get_str('social_mobile.install_url') or ''
        mobile = is_android(request.httprequest.headers.get('User-Agent'))
        html = self._page(apk_url, ios_url, mobile)
        return request.make_response(html, headers=[
            ('Content-Type', 'text/html; charset=utf-8'),
            ('Cache-Control', 'no-cache'),
        ])

    @http.route('/app/android', type='http', auth='public', methods=['GET'], sitemap=False)
    def android_redirect(self, **kw):
        """Lien à mettre derrière un QR ou un bouton Android : redirige vers l'APK.

        Le fichier d'une release GitHub a un nom qui change à chaque version ; l'adresse
        du dernier APK publié vient de l'API GitHub et reste en cache.
        """
        params = request.env['ir.config_parameter'].sudo()
        apk_url = params.get_str('social_mobile.apk_url') or self._latest_apk_url()
        # local=False : l'APK est sur GitHub, pas sur ce site (sinon Odoo ne garderait que le chemin).
        return request.redirect(apk_url, code=302, local=False)

    def _latest_apk_url(self):
        """L'adresse directe du dernier APK publié, ou la page des releases à défaut.

        La page HTML des releases ne contient pas le nom du fichier (GitHub le sert en
        script) : c'est l'API JSON des releases qui le donne. Le résultat est mis en
        cache dans un paramètre pour ne pas appeler GitHub à chaque visite.
        """
        params = request.env['ir.config_parameter'].sudo()
        cached = params.get_str('social_mobile.apk_url_cache')
        if cached:
            return cached
        try:
            import requests  # le client HTTP d'Odoo, avec son délai et sa politique de proxy
            api = ('https://api.github.com/repos/diverse-cite-com/diverse-android-dist/'
                   'releases/latest')
            release = requests.get(api, headers={'Accept': 'application/vnd.github+json'},
                                   timeout=6).json()
            urls = [a.get('browser_download_url') for a in release.get('assets') or []
                    if (a.get('name') or '').lower().endswith('.apk')]
        except Exception:  # noqa: BLE001 - réseau coupé : la page des releases reste valable
            urls = []
        if not urls:
            return DEFAULT_APK_URL
        params.set_str('social_mobile.apk_url_cache', urls[0])
        return urls[0]

    def _page(self, apk_url, ios_url, android):
        def escape(text):
            return html_escape(text or '')  # markupsafe.escape : & < > " ' sont échappés

        apk_button = (
            "<a class='btn android' href='%s'>Télécharger l'APK Android</a>"
            % escape(apk_url)
        )
        if ios_url:
            ios_button = (
                "<a class='btn ios' href='%s'>Installer sur iPhone (TestFlight)</a>" % escape(ios_url)
            )
        else:
            ios_button = (
                "<p class='note'>L'installation sur iPhone se fait par invitation TestFlight : "
                "demandez le lien à votre parrain.</p>"
            )
        step_android = (
            "<p>1. Appuyez sur <b>Télécharger l'APK Android</b>.</p>"
            "<p>2. Ouvrez le fichier téléchargé et autorisez l'installation "
            "(Android demande « Installer des applications inconnues » pour le navigateur).</p>"
            "<p>3. Ouvrez Diverse-Cité, entrez votre courriel et montrez votre code à votre parrain.</p>"
        )
        step_ios = (
            "<p>1. Appuyez sur <b>Installer sur iPhone (TestFlight)</b> et acceptez l'invitation.</p>"
            "<p>2. Installez TestFlight, puis Diverse-Cité.</p>"
            "<p>3. Ouvrez Diverse-Cité, entrez votre courriel et montrez votre code à votre parrain.</p>"
        )
        if android:
            primary, primary_steps = apk_button, step_android
            other, other_steps, other_label = ios_button, step_ios, "iPhone"
        else:
            primary, primary_steps = ios_button, step_ios
            other, other_steps, other_label = apk_button, step_android, "Android"
        return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Installer Diverse-Cité</title>
<style>
body {{ font-family: -apple-system, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 24px;
        background: #1a1a2e; color: #f2f2f2; }}
h1 {{ color: #e94560; font-size: 1.5rem; }}
.card {{ max-width: 640px; margin: 0 auto; }}
.btn {{ display: block; padding: 14px 18px; border-radius: 12px; margin: 12px 0; text-align: center;
        text-decoration: none; font-weight: 600; font-size: 1.05rem; }}
.android {{ background: #3ddc84; color: #0b1f12; }}
.ios {{ background: #f2f2f2; color: #1a1a2e; }}
.note {{ color: #b8b8c8; font-size: 0.9rem; }}
.alt {{ border-top: 1px solid #3a3a55; margin-top: 28px; padding-top: 16px; }}
.alt h2 {{ font-size: 1rem; color: #b8b8c8; }}
</style></head>
<body><div class="card">
<h1>Installer Diverse-Cité</h1>
<p>L'application du club. L'accès passe toujours par le parrainage d'un membre.</p>
{primary}
{primary_steps}
<div class="alt">
<h2>ou pour {other_label}</h2>
{other}
{other_steps}
</div>
</div></body></html>"""
