"""Le palmarès public des membres sort du portail du club.

``website_profile`` (Odoo) publie ``/profile/users`` : un classement des
membres par points de karma, semaine / mois / de tous les temps, lisible sans
connexion. Sur un réseau libertin, un classement de membres est l'inverse de
la discrétion : la page n'est plus servie (404, connecté ou non).

Le module s'installe seul quand ``website_profile`` est installé (auto_install)
et ne touche à rien d'autre : les fiches membres du club sont celles de
``club_social_profile``.
"""
from odoo import http
from odoo.http import request
from odoo.addons.website_profile.controllers.main import WebsiteProfile


class WebsiteProfilePrivate(WebsiteProfile):

    @http.route()
    def view_all_users_page(self, page=1, **kwargs):
        raise request.not_found()
