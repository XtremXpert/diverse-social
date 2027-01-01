"""Contrôle de version des applications mobiles, avant toute route de l'application.

La version minimale est réglée dans les paramètres système
(``social_mobile.min_app_version_ios`` / ``_android``, vide = pas de contrôle) et publiée par
``GET /api/social/v1/policy``. Quand l'application envoie ``X-App-Platform`` (ios|android) et
``X-App-Version`` et que sa version est inférieure au minimum, toute route de portée
``social_mobile`` répond 426 « Mise à jour requise ». Sans en-têtes, jamais de refus.
"""
import json
import re

from odoo import models
from odoo.http import request

SCOPE = 'social_mobile'
PLATFORMS = ('ios', 'android')
UPGRADE_MESSAGE = 'Mise à jour requise'


def parse_version(text):
    """Numéro de version en tuple d'entiers (« 0.6.15 », « 1.1 (3) » → (0, 6, 15), (1, 1)) ; None si illisible."""
    if not isinstance(text, str):
        return None
    match = re.match(r'^\s*v?(\d+(?:\.\d+)*)', text)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split('.'))


def is_older(version, minimum):
    """Vrai si ``version`` précède ``minimum`` (comparaison numérique, zéros complétés) ; réglage illisible = non."""
    current, required = parse_version(version), parse_version(minimum)
    if current is None or required is None:
        return False
    length = max(len(current), len(required))
    current += (0,) * (length - len(current))
    required += (0,) * (length - len(required))
    return current < required


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _dispatch(cls, endpoint):
        refusal = cls._social_mobile_version_refusal(endpoint.routing)
        if refusal is not None:
            return refusal
        return super()._dispatch(endpoint)

    @classmethod
    def _social_mobile_version_refusal(cls, routing):
        """Réponse 426 à renvoyer, ou ``None`` pour laisser passer.

        Seules les routes de l'application (auth « bearer », portée ``social_mobile``) sont
        contrôlées : ``/policy``, route publique, reste lisible pour connaître le minimum.
        """
        if routing.get('auth') != 'bearer' or routing.get('bearer_scope') != SCOPE:
            return None
        headers = request.httprequest.headers
        platform = (headers.get('X-App-Platform') or '').strip().lower()
        version = (headers.get('X-App-Version') or '').strip()
        if platform not in PLATFORMS or not version:
            return None
        minimum = request.env['ir.config_parameter'].sudo().get_str(
            'social_mobile.min_app_version_%s' % platform).strip()
        if not minimum or not is_older(version, minimum):
            return None
        payload = {'error': {'code': 'upgrade_required', 'message': UPGRADE_MESSAGE,
                             'min_version': minimum}}
        return request.make_response(
            json.dumps(payload, ensure_ascii=False),
            headers=[('Content-Type', 'application/json; charset=utf-8'), ('Cache-Control', 'no-store')],
            status=426)
