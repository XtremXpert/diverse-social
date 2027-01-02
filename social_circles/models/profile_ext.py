from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class ClubSocialProfile(models.Model):
    _inherit = 'club_social_profile.profile'

    circle_ids = fields.One2many(
        'social_circles.circle', 'profile_id', string='Circles',
    )
    circle_count = fields.Integer(compute='_compute_circle_count')

    # ── Visibility tiers ─────────────────────────────────────────────────────
    # Who can see the detailed sections (bio, orientation, looking_for, location)
    detailed_visibility = fields.Selection([
        ('members', 'All Members'),
        ('circles', 'Any Circle'),
        ('specific', 'Specific Circle'),
        ('connections', 'Connections Only'),
        ('private', 'Only Me'),
    ], default='members',
        # Not required=True: Odoo's default evaluation is bypassed on some
        # exotic create paths (mail.thread auto-provisioning, copy(), etc.)
        # so the NOT NULL constraint would crash those callers. The compute-
        # reading code in can_see_detailed_info falls back to a deny-all
        # branch on NULL, which is the safe failure mode.
        string='Detailed Info Visible To',
        help='Controls who can read bio, orientation, location, looking-for.')

    detailed_visibility_circle_id = fields.Many2one(
        'social_circles.circle',
        string='Specific Circle',
        domain="[('profile_id', '=', id)]",
        help='Only visible when Detailed Info = Specific Circle.',
    )

    @api.depends('circle_ids')
    def _compute_circle_count(self):
        for p in self:
            p.circle_count = len(p.circle_ids)

    @api.constrains('detailed_visibility', 'detailed_visibility_circle_id')
    def _check_specific_circle(self):
        for p in self:
            if p.detailed_visibility == 'specific' and not p.detailed_visibility_circle_id:
                raise ValidationError(_(
                    'Please select a circle when using "Specific Circle" visibility.'
                ))
            if p.detailed_visibility_circle_id and p.detailed_visibility_circle_id.profile_id != p:
                raise ValidationError(_('The selected circle must belong to this profile.'))

    # ── API ───────────────────────────────────────────────────────────────────

    def get_circles_for(self, viewer_user):
        """Cercles de ce profil (du catalogue partagé) qui contiennent viewer_user.

        Les cercles personnels (type dont le membre est propriétaire, lot serveur 2) sont
        privés : y être rangé ne donne aucun droit de visibilité.
        """
        self.ensure_one()
        return self.circle_ids.filtered(
            lambda c: not c.type_id.owner_user_id and viewer_user in c.member_ids)

    def create_personal_circle(self, name, description=None):
        """Cercle personnel nommé (« Mes relations », lot serveur 2).

        Crée un type de cercle privé (``owner_user_id`` = ce membre) et le cercle de ce profil
        qui le porte : nom libre, visible de moi seul. Le rangement des personnes est direct
        (``circle.add_member``), sans consentement ni invitation.
        """
        self.ensure_one()
        name = (name or '').strip()
        description = (description or '').strip() or False
        if not name:
            raise ValidationError(_("Donnez un nom à ce cercle."))
        if len(name) > 60:
            raise ValidationError(_("Nom trop long : 60 caractères au plus."))
        if len(description or '') > 500:
            raise ValidationError(_("Description trop longue : 500 caractères au plus."))
        if any(c.display_name.casefold() == name.casefold() for c in self.sudo().circle_ids):
            raise ValidationError(_("Un de vos cercles porte déjà ce nom."))
        circle_type = self.env['social_circles.circle_type'].sudo().create({
            'name': name, 'description': description, 'owner_user_id': self.user_id.id, 'sequence': 50,
        })
        return self.env['social_circles.circle'].sudo().create({
            'profile_id': self.id, 'type_id': circle_type.id, 'name': name,
            'description': description, 'sequence': 50,
        })

    def is_in_any_circle(self, viewer_user):
        self.ensure_one()
        return bool(self.get_circles_for(viewer_user))

    def can_see_detailed_info(self, viewer_user):
        """Return True if viewer_user is allowed to see sensitive profile sections."""
        self.ensure_one()
        if viewer_user == self.user_id:
            return True

        v = self.detailed_visibility
        if v == 'private':
            return False
        if v == 'members':
            return viewer_user.has_group('social_base.group_social_user')
        if v == 'circles':
            return self.is_in_any_circle(viewer_user)
        if v == 'specific':
            circle = self.detailed_visibility_circle_id
            return bool(circle and circle.has_member(viewer_user))
        if v == 'connections':
            return self.env['club_social_profile.connection'].is_connected(
                self.user_id, viewer_user
            )
        return False

    def get_visibility_level_for(self, viewer_user):
        """Return a string label describing the viewer's access tier."""
        self.ensure_one()
        if viewer_user == self.user_id:
            return 'owner'
        circles = self.get_circles_for(viewer_user)
        if circles:
            return 'circle:%s' % ','.join(circles.mapped('display_name'))
        if self.env['club_social_profile.connection'].is_connected(self.user_id, viewer_user):
            return 'connection'
        if viewer_user.has_group('social_base.group_social_user'):
            return 'member'
        return 'anonymous'

    def ensure_circle(self, type_id):
        """Return the circle of the given type for this profile, creating it if absent."""
        self.ensure_one()
        circle = self.circle_ids.filtered(lambda c: c.type_id.id == type_id.id)
        if not circle:
            circle = self.env['social_circles.circle'].sudo().create({
                'profile_id': self.id,
                'type_id': type_id.id,
                'sequence': type_id.sequence,
            })
        return circle

    def _get_default_circle_type(self):
        """Return the default circle type (is_default=True), or False."""
        return self.env['social_circles.circle_type'].sudo().search(
            [('is_default', '=', True)], limit=1
        )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        default_type = records._get_default_circle_type()
        if not default_type:
            return records
        # Provision the default circle for every new profile so that
        # accepted connections have a landing circle immediately.
        Circle = self.env['social_circles.circle'].sudo()
        for profile in records:
            Circle.create({
                'profile_id': profile.id,
                'type_id': default_type.id,
                'sequence': default_type.sequence,
            })
        return records
