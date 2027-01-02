"""Recherche de membres et fiche profil dans l'API mobile (/api/social/v1/members). Contrat : README.md."""
from odoo import fields, http
from odoo.http import request

from odoo.addons.social_mobile.controllers.main import API, ROUTE, error, iso, json_response

EXTRA_FIELDS = ('statut', 'role', 'experience', 'looking_for')
DEFAULT_LIMIT = 20
MAX_LIMIT = 50


def _profile_value(profile, name):
    """Valeur d'un champ du profil libertin s'il existe, sinon ``None`` (jamais d'erreur)."""
    if name not in profile._fields:
        return None
    value = profile[name]
    kind = profile._fields[name].type
    if kind == 'many2many':
        return [record.display_name for record in value] or None
    if kind == 'many2one':
        return value.display_name or None
    return value or None


class SocialMobileMembersApi(http.Controller):

    def _member_or_error(self):
        if not request.env.user.has_group('social_base.group_social_user'):
            return error(403, 'not_member', "Réservé aux membres.")
        return None

    def _relation_users(self, user):
        """Membres des relations actives acceptées de ``user`` (union des co-membres)."""
        relations = request.env['social_relation.relation'].sudo().search([
            ('state', '=', 'active'),
            ('member_ids', 'any', [('user_id', '=', user.id), ('state', '=', 'accepted')]),
        ])
        return relations.accepted_user_ids - user

    def _invited_by(self, user):
        """Pseudonyme du parrain actif (première ligne de parrainage), ou ``None``."""
        vouching = request.env['social_reputation.vouching'].sudo().search(
            [('newcomer_id', '=', user.id), ('state', '=', 'active')], order='id asc', limit=1)
        if not vouching.sponsor_id:
            return None
        return request.env['club_social_profile.profile']._display_name_for_user(vouching.sponsor_id)

    def _meets_honored(self, user):
        """Rencontres terminées, non annulées, auxquelles le membre a participé (hôte ou invité).

        Zéro quand ``social_meet`` n'est pas installé (le module n'en dépend pas).
        """
        if 'social_meet.meet' not in request.env:
            return 0
        return request.env['social_meet.meet'].sudo().search_count([
            ('date_end', '<=', fields.Datetime.now()),
            ('state', '!=', 'cancelled'),
            ('participant_ids', 'any', [('user_id', '=', user.id), ('state', '=', 'joined')]),
        ])

    def _can_message(self, target):
        """La politique de contact de la messagerie (connexion, groupe, cercle, dispo, fil existant)."""
        if target == request.env.user:
            return False
        return bool(request.env['discuss.channel']._smd_can_open_chat_ui(target))

    # ── GET /members ─────────────────────────────────────────────────────────

    @http.route(f'{API}/members', methods=['GET'], **ROUTE)
    def search_members(self, q=None, limit=None, **_kw):
        """Recherche par pseudonyme : ``?q=loup&limit=20``. Jamais de position, bloqués exclus."""
        if err := self._member_or_error():
            return err
        try:
            limit = int(limit) if limit not in (None, '') else DEFAULT_LIMIT
        except (TypeError, ValueError):
            return error(400, 'invalid', "Paramètre « limit » invalide.")
        limit = max(1, min(limit, MAX_LIMIT))
        user = request.env.user
        profiles = request.env['social_search.service'].member_profiles(q or '', limit=limit)
        relation_users = self._relation_users(user)
        return json_response({'members': [{
            'user_id': profile.user_id.id,
            'nickname': profile._mobile_nickname(),
            'avatar_url': profile._mobile_avatar_url(),
            'verified': profile._mobile_verified(),
            'member_since': iso(profile.user_id.create_date),
            'statut': _profile_value(profile, 'statut'),
            'is_relation': profile.user_id in relation_users,
        } for profile in profiles if profile.user_id]})

    # ── GET /members/<user_id> ───────────────────────────────────────────────

    @http.route(f'{API}/members/<int:user_id>', methods=['GET'], **ROUTE)
    def member_detail(self, user_id):
        """Fiche d'un membre : identité publique, confiance (parrain, vérifié, rencontres), profil."""
        if err := self._member_or_error():
            return err
        viewer = request.env.user
        target = request.env['res.users'].sudo().browse(user_id).exists()
        Profile = request.env['club_social_profile.profile'].sudo()
        profile = Profile.search([('user_id', '=', user_id)], limit=1) if target.active else Profile
        if not target or not profile or not profile._mobile_is_visible_to(viewer):
            return error(404, 'not_found', "Membre introuvable.")
        blocked = request.env['social_safety.block'].sudo().is_blocked(viewer, target)
        if blocked:
            return error(404, 'not_found', "Membre introuvable.")
        card = profile._mobile_libertine_fields()
        card.update({
            'user_id': target.id,
            'nickname': profile._mobile_nickname(),
            'member_since': iso(target.create_date),
            'invited_by': self._invited_by(target),
            'verified': profile._mobile_verified(),
            'meets_honored': self._meets_honored(target),
            'bio': profile.bio or None,
            # Photo nette seulement pour un demandeur dont la demande a été acceptée (ou
            # soi-même) ; sinon la version voilée. La grille (/members) n'a jamais la nette.
            'avatar_url': profile._mobile_avatar_url_for(viewer),
            'can_message': self._can_message(target),
            'blocked': blocked,
        })
        return json_response(card)
