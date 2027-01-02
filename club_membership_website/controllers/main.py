from odoo.http import Controller, request, route


class ClubMembershipWebsite(Controller):
    """Page du parrainage : le club n'a pas de formule à vendre.

    L'accès au réseau se fait uniquement par parrainage d'un membre actif ;
    l'inscription sur invitation passe par le lien reçu par courriel
    (``/vouching/accept/<jeton>``, module social_reputation).
    """

    @route('/membership', auth='public', website=True, sitemap=True)
    def membership_page(self, **kw):
        return request.render('club_membership_website.membership_page', {})
