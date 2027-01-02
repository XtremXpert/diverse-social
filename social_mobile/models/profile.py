import datetime
import io

from odoo import _, api, models, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tools import BinaryBytes

# Champs que l'application lit et modifie, comme les trois étapes de /onboarding sur le site.
TEXT_FIELDS = {'pronouns': 64, 'bio': 2000, 'city': 128, 'region': 128, 'quote': 200}
SELECTION_FIELDS = ('gender', 'orientation', 'availability', 'visibility', 'statut', 'looking_for')
OPTION_MODELS = {'looking_for_ids': 'club_social_profile.looking_for', 'language_ids': 'club_social_profile.language'}
ADULT_AGE = 18

# Profil libertin (lot serveur 2) : vocabulaire de l'API ↔ champs existants du profil.
# Le rôle est porté par `bdsm_role` (club_social_profile_bdsm) et l'expérience par `experience`
# (mêmes clés en base : nouveau / intermediate / experimente — voir social_discovery).
ROLE_OPTIONS = [('switch', 'Switch'), ('dominant', 'Dominant·e'), ('soumis', 'Soumis·e'), ('autre', 'Autre')]
ROLES = frozenset(value for value, _label in ROLE_OPTIONS)
EXPERIENCE_OPTIONS = [('debutant', 'Débutant·e'), ('intermediaire', 'Intermédiaire'),
                      ('experimente', 'Expérimenté·e')]
EXPERIENCE_TO_STORED = {'debutant': 'nouveau', 'intermediaire': 'intermediate', 'experimente': 'experimente'}
EXPERIENCE_FROM_STORED = {stored: value for value, stored in EXPERIENCE_TO_STORED.items()}
# Taille de la vignette voilée et rayon du flou (la photo source fait 400 px au plus).
VEILED_SIZE = 200


class ClubSocialProfileMobile(models.Model):
    _inherit = 'club_social_profile.profile'

    # ── Profil libertin (lot serveur 2) ──────────────────────────────────────
    # Le rôle et l'expérience réutilisent les champs de club_social_profile_bdsm (lus et écrits
    # seulement s'ils existent) ; statut, « ce que je cherche » et « je ne joue pas sans mon
    # partenaire » sont nouveaux.
    statut = fields.Selection([
        ('single', 'Célibataire'),
        ('couple', 'En couple'),
        ('couple_ouvert', 'Couple ouvert'),
        ('poly', 'Polyamoureux·se'),
    ], string="Statut")
    partner_required = fields.Boolean("Je ne joue pas sans mon partenaire")
    looking_for = fields.Selection([
        ('maintenant', 'Maintenant'),
        ('planifie', 'Je planifie'),
        ('discuter', 'Juste discuter'),
    ], string="Ce que je cherche")

    # Cache de la photo voilée : vignette floutée produite une fois par photo (voir
    # _mobile_veiled_image), jetée dès que la photo change.
    photo_veiled = fields.Image("Photo voilée (application)", max_width=VEILED_SIZE,
                                max_height=VEILED_SIZE, attachment=True, copy=False)

    # ── Lecture ──────────────────────────────────────────────────────────────

    def _mobile_payload(self):
        """Profil du membre et choix possibles, libellés dans sa langue."""
        self.ensure_one()
        profile = self.with_context(lang=self.user_id.lang)
        values = {name: profile[name] or None for name in TEXT_FIELDS}
        values.update({name: profile[name] or None for name in SELECTION_FIELDS})
        values.update({
            'birth_year': profile.birth_year or None,
            'digest_email_enabled': profile.digest_email_enabled,
            'looking_for_ids': profile.looking_for_ids.ids,
            'language_ids': profile.language_ids.ids,
            'has_photo': bool(profile.profile_image),
            'partner_required': bool(profile.partner_required),
            'role': profile._mobile_role(),
            'experience': profile._mobile_experience(),
        })
        described = profile.fields_get(list(SELECTION_FIELDS), ['selection'])
        options = {name: [{'value': v, 'label': label} for v, label in described[name]['selection']]
                   for name in SELECTION_FIELDS}
        for name, model in OPTION_MODELS.items():
            records = profile.env[model].sudo().with_context(lang=self.user_id.lang).search([])
            options[name] = [{'id': r.id, 'name': r.name} for r in records]
        options['role'] = [{'value': v, 'label': label} for v, label in ROLE_OPTIONS]
        options['experience'] = [{'value': v, 'label': label} for v, label in EXPERIENCE_OPTIONS]
        return {'profile': values, 'options': options, 'onboarding_done': profile.onboarding_done,
                'adult_age': ADULT_AGE}

    def _mobile_role(self):
        """Rôle libertin exposé à l'application : switch / dominant / soumis / autre."""
        self.ensure_one()
        if 'bdsm_role' not in self._fields or not self.bdsm_role:
            return None
        return self.bdsm_role if self.bdsm_role in ROLES else 'autre'

    def _mobile_experience(self):
        """Expérience exposée à l'application : debutant / intermediaire / experimente."""
        self.ensure_one()
        if 'experience' not in self._fields or not self.experience:
            return None
        return EXPERIENCE_FROM_STORED.get(self.experience)

    # ── Modification ─────────────────────────────────────────────────────────

    @api.model
    def _mobile_birth_year(self, value):
        """Année de naissance valide d'un adulte, sinon ``UserError`` (0 efface)."""
        if value in (None, '', 0):
            return 0
        try:
            year = int(value)
        except (TypeError, ValueError):
            raise UserError(_("Année de naissance invalide.")) from None
        this_year = datetime.date.today().year
        if not 1900 < year <= this_year:
            raise UserError(_("Année de naissance invalide."))
        if this_year - year < ADULT_AGE:
            raise UserError(_("Le club est réservé aux personnes de %s ans ou plus.", ADULT_AGE))
        return year

    def _mobile_update(self, data):
        """Écrit les champs reçus (les autres restent tels quels). ``onboarding_done`` n'en fait pas partie."""
        self.ensure_one()
        vals = {}
        for name, size in TEXT_FIELDS.items():
            if name in data:
                text = data[name]
                if text is not None and not isinstance(text, str):
                    raise UserError(_("Champ « %s » : texte attendu.", name))
                vals[name] = (text or '').strip()[:size] or False
        allowed = {name: {v for v, _label in self._fields[name].selection} for name in SELECTION_FIELDS}
        for name in SELECTION_FIELDS:
            if name in data:
                if data[name] is not None and data[name] not in allowed[name]:
                    raise UserError(_("Champ « %s » : valeur inconnue.", name))
                vals[name] = data[name] or False
        if 'birth_year' in data:
            vals['birth_year'] = self._mobile_birth_year(data['birth_year'])
        if 'digest_email_enabled' in data:
            vals['digest_email_enabled'] = bool(data['digest_email_enabled'])
        if 'partner_required' in data:
            if not isinstance(data['partner_required'], bool):
                raise UserError(_("Champ « partner_required » : booléen attendu."))
            vals['partner_required'] = data['partner_required']
        if 'role' in data:
            if 'bdsm_role' not in self._fields:
                raise UserError(_("Le rôle n'est pas disponible sur ce serveur."))
            if data['role'] is not None and data['role'] not in ROLES:
                raise UserError(_("Champ « role » : valeur inconnue."))
            vals['bdsm_role'] = data['role'] or False
        if 'experience' in data:
            if 'experience' not in self._fields:
                raise UserError(_("L'expérience n'est pas disponible sur ce serveur."))
            stored = EXPERIENCE_TO_STORED.get(data['experience']) if data['experience'] else False
            if data['experience'] and not stored:
                raise UserError(_("Champ « experience » : valeur inconnue."))
            vals['experience'] = stored or False
        for name, model in OPTION_MODELS.items():
            if name in data:
                ids = data[name]
                if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
                    raise UserError(_("Champ « %s » : liste d'identifiants attendue.", name))
                vals[name] = [(6, 0, self.env[model].sudo().browse(ids).exists().ids)]
        if vals:
            self.sudo().write(vals)

    def _mobile_set_photo(self, data):
        """Photo de profil (octets d'une image) ; Odoo la réduit à 400 × 400."""
        self.ensure_one()
        try:
            self.sudo().write({'profile_image': BinaryBytes(data)})
            self.flush_recordset(['profile_image'])
        except (UserError, ValidationError, ValueError) as e:
            raise UserError(_("Image illisible.")) from e

    def _mobile_complete(self):
        """Fin de l'accueil dans l'application : exige l'année de naissance d'un adulte."""
        self.ensure_one()
        if not self.birth_year:
            raise UserError(_("L'année de naissance est obligatoire."))
        self._mobile_birth_year(self.birth_year)
        self.sudo().write({'onboarding_done': True})

    # ── Discrétion (lot serveur 2) ───────────────────────────────────────────

    def _mobile_is_invisible(self, now=None):
        """Vrai tant que l'invisibilité temporaire court (le membre se cache de tous)."""
        self.ensure_one()
        return bool(self.invisible_until and self.invisible_until > (now or fields.Datetime.now()))

    def _mobile_grid_allows(self, viewer):
        """La grille de ``viewer`` montre-t-elle ce profil (réglage « qui peut me voir ») ?"""
        self.ensure_one()
        if self.grid_visibility == 'all':
            return True
        if self.grid_visibility == 'verified':
            return bool(self.age_verified)
        # 'circle' : uniquement les membres de mes cercles personnels (ceux de mon profil).
        if 'social_circles.circle' in self.env:
            return bool(self.env['social_circles.circle'].sudo().search_count([
                ('profile_id', '=', self.id), ('member_ids', 'in', [viewer.id])], limit=1))
        return False

    def _mobile_is_visible_to(self, viewer):
        """La fiche de ce profil est-elle visible par ``viewer`` dans l'application ?

        Visible : soi-même, un profil « membres » ou une connexion acceptée. Jamais un profil
        banni, ni un membre invisible (discrétion). Vaut aussi pour la recherche
        (``social_search``) et pour la photo voilée.
        """
        self.ensure_one()
        if self.user_id == viewer:
            return True
        if getattr(self, 'is_banned', False) or self._mobile_is_invisible():
            return False
        if self.visibility == 'members':
            return True
        Connection = self.env['club_social_profile.connection'].sudo()
        return bool(Connection.is_connected(viewer, self.user_id)
                    or Connection.is_connected(self.user_id, viewer))

    # ── Fiche d'un membre vue par un autre (API mobile) ──────────────────────

    def _mobile_nickname(self):
        """Pseudonyme affiché aux autres membres (jamais le vrai nom quand un pseudonyme existe)."""
        self.ensure_one()
        return self.env['club_social_profile.profile']._display_name_for_user(self.user_id)

    def _mobile_verified(self):
        """Membre vérifié : année de naissance d'adulte confirmée (18 ans et plus)."""
        self.ensure_one()
        return bool(self.age_verified)

    def _mobile_photo_url(self, veiled=True):
        """Adresse de la photo de profil pour l'application, ou ``None`` sans photo."""
        self.ensure_one()
        if not self.profile_image:
            return None
        base = self.env['ir.config_parameter'].sudo().get_str('web.base.url').rstrip('/')
        url = '%s/api/social/v1/users/%s/photo' % (base, self.user_id.id)
        return url + '?veiled=1' if veiled else url

    def _mobile_avatar_url(self):
        """Adresse de la photo pour une grille (recherche, proximité) : toujours la version
        voilée — jamais de photo nette dans la grille."""
        self.ensure_one()
        return self._mobile_photo_url(veiled=True)

    def _mobile_photo_visible_to(self, viewer):
        """La photo NETTE de ce profil est-elle servie à ``viewer`` ? Soi-même, ou une demande
        de photo acceptée."""
        self.ensure_one()
        if viewer == self.user_id:
            return True
        if 'social_mobile.photo_request' not in self.env:
            return False
        return bool(self.env['social_mobile.photo_request'].sudo().search_count([
            ('requester_id', '=', viewer.id), ('target_id', '=', self.user_id.id),
            ('state', '=', 'accepted')], limit=1))

    def _mobile_avatar_url_for(self, viewer):
        """Adresse de la photo pour la fiche d'un membre : nette si le demandeur y a droit."""
        self.ensure_one()
        return self._mobile_photo_url(veiled=not self._mobile_photo_visible_to(viewer))

    def _mobile_veiled_image(self):
        """Octets JPEG de la photo floutée (vignette 200 px), générée à la demande puis gardée
        en cache sur le profil (``photo_veiled``)."""
        self.ensure_one()
        if not self.profile_image:
            return None
        if not self.photo_veiled:
            try:
                from PIL import Image, ImageFilter  # noqa: PLC0415
            except ImportError:
                return None
            try:
                with Image.open(io.BytesIO(self.profile_image.content)) as image:
                    image = image.convert('RGB')
                    image.thumbnail((VEILED_SIZE, VEILED_SIZE))
                    # Flou proportionnel à la taille : on reconnaît la silhouette, pas le visage.
                    image = image.filter(ImageFilter.GaussianBlur(radius=max(6, image.width // 12)))
                    output = io.BytesIO()
                    image.save(output, format='JPEG', quality=80)
            except Exception:  # noqa: BLE001 - image illisible : pas de vignette
                return None
            self.sudo().write({'photo_veiled': BinaryBytes(output.getvalue())})
        return self.photo_veiled.content if self.photo_veiled else None

    def write(self, vals):
        # Nouvelle photo : la vignette voilée en cache ne vaut plus rien.
        res = super().write(vals)
        if 'profile_image' in vals and 'photo_veiled' not in vals:
            self.sudo().write({'photo_veiled': False})
        return res

