"""Le français par défaut du portail : la langue du navigateur ne choisit rien.

Odoo remplit le contexte de session avec la langue préférée du navigateur
(Accept-Language) puis redirige le visiteur sans cookie vers ``/en`` : un
navigateur configuré en anglais imposait donc l'anglais au site du club.

Le portail sert le français par défaut ; l'anglais reste un choix explicite —
adresse préfixée (``/en``) ou sélecteur de langue (cookie ``frontend_lang``).
Pour un visiteur anonyme qui n'a encore rien choisi, on remet donc la langue
du site (``website.default_lang_id``) dans le contexte avant le calcul de la
langue de la requête.
"""
from odoo import models
from odoo.http import request


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _match(cls, path):
        cls._use_website_default_lang(path)
        return super()._match(path)

    @classmethod
    def _use_website_default_lang(cls, path):
        """Impose la langue du site quand rien ne l'a choisie explicitement."""
        if not request or not request.env:
            return
        # Un membre connecté garde sa langue de compte ; seul l'anonyme est visé.
        if request.env.uid and not request.env.user._is_public():
            return
        # Choix déjà fait par le sélecteur de langue (cookie posé par Odoo).
        if request.httprequest.cookies.get('frontend_lang'):
            return
        # Choix explicite par l'adresse : /en, /fr, /en/...
        frontend = request.env['res.lang']._get_frontend()
        url_codes = {info.url_code for info in frontend.values()} | set(frontend)
        first_segment = path.split('/', 2)[1] if path.startswith('/') else ''
        if first_segment in url_codes:
            return
        website = request.env['website'].sudo().search([], order='id', limit=1)
        lang = website.default_lang_id.code
        if lang and request.env.context.get('lang') != lang:
            request.update_context(lang=lang)
