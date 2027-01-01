from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

# Nom le plus long d'une conversation créée dans un groupe.
MAX_NAME = 80


class SocialGroup(models.Model):
    """Groupes et leurs conversations Discuss : un lobby (tous les membres), une conversation
    d'administration (les administrateurs seulement), et les autres conversations du groupe.

    Le lien groupe → conversations est porté par le canal (``discuss.channel.social_group_id``
    et ``social_group_kind``) ; ``channel_id`` reste la conversation principale (le lobby) pour
    ce qui la lisait déjà (page du groupe sur le portail).
    """
    _inherit = 'social_group.group'

    channel_ids = fields.One2many('discuss.channel', 'social_group_id', "Conversations")
    lobby_channel_id = fields.Many2one('discuss.channel', "Lobby", compute='_compute_group_channels')
    admin_channel_id = fields.Many2one('discuss.channel', "Conversation des administrateurs",
                                       compute='_compute_group_channels')
    channel_id = fields.Many2one('discuss.channel', "Conversation", compute='_compute_group_channels')

    @api.depends('channel_ids', 'channel_ids.social_group_kind')
    def _compute_group_channels(self):
        for group in self:
            group.lobby_channel_id = group.channel_ids.filtered(
                lambda c: c.social_group_kind == 'lobby')[:1]
            group.admin_channel_id = group.channel_ids.filtered(
                lambda c: c.social_group_kind == 'admin')[:1]
            group.channel_id = group.lobby_channel_id

    @api.model_create_multi
    def create(self, vals_list):
        groups = super().create(vals_list)
        groups._sync_channels()
        return groups

    def write(self, vals):
        res = super().write(vals)
        if 'member_ids' in vals or 'admin_ids' in vals:
            self._sync_channels()
        if 'name' in vals:
            for group in self.sudo():
                group.lobby_channel_id.sudo().name = group._conversation_name('lobby')
                group.admin_channel_id.sudo().name = group._conversation_name('admin')
        return res

    def unlink(self):
        # Groupe supprimé : ses conversations n'ont plus de membres (l'historique reste aux
        # administrateurs).
        self.channel_ids.sudo().channel_member_ids.unlink()
        return super().unlink()

    # ── Conversations du groupe ──────────────────────────────────────────────

    def _conversation_name(self, kind):
        """Nom d'une conversation tenue par le groupe : son nom, ou « Admin — <nom> ». Une
        conversation créée par un administrateur garde le nom qu'il lui a donné."""
        self.ensure_one()
        if kind == 'admin':
            return _("Admin — %s", self.name)
        return self.name

    def _conversation_users(self, kind):
        """Qui est dans une conversation du type ``kind`` : les administrateurs pour l'admin,
        tous les membres actifs du groupe pour le lobby et les autres conversations."""
        self.ensure_one()
        if kind == 'admin':
            return self.admin_ids.filtered('active')
        return self.member_ids.filtered('active')

    def _ordered_conversations(self):
        """Conversations du groupe dans l'ordre d'affichage : le lobby, la conversation des
        administrateurs, puis les autres, de la plus active à la moins active."""
        self.ensure_one()
        rank = {'lobby': 0, 'admin': 1}
        return self.channel_ids.sorted(
            lambda c: (rank.get(c.social_group_kind, 2), -(c.last_interest_dt or c.create_date).timestamp()))

    def _sync_channels(self):
        """Crée les conversations manquantes (lobby, admin) et met leurs membres à jour."""
        for group in self.sudo():
            group._sync_conversation('lobby')
            group._sync_conversation('admin')
            for channel in group.channel_ids.filtered(lambda c: c.social_group_kind == 'other'):
                group._sync_channel_members(channel, group._conversation_users('other'))

    def _conversation(self, kind):
        """La conversation du groupe pour ce type, lue en base (pas le champ calculé : une
        synchronisation ne doit jamais croire une conversation absente à cause d'un cache)."""
        self.ensure_one()
        return self.env['discuss.channel'].sudo().search([
            ('social_group_id', '=', self.id), ('social_group_kind', '=', kind)], limit=1)

    def _sync_conversation(self, kind):
        self.ensure_one()
        users = self._conversation_users(kind)
        channel = self._conversation(kind)
        if not channel:
            if not users:
                return
            channel = self.env['discuss.channel'].sudo()._create_group(users, name=self._conversation_name(kind))
            channel.sudo().write({'social_group_id': self.id, 'social_group_kind': kind})
            # ``_create_group`` ajoute l'utilisateur courant : on remet les seuls membres du groupe.
            self._sync_channel_members(channel, users)
            return
        channel.sudo().name = self._conversation_name(kind)
        self._sync_channel_members(channel, users)

    def _sync_channel_members(self, channel, users):
        """Mêmes membres que le groupe : ``_create_group`` ajoute aussi l'utilisateur courant,
        qui n'est pas forcément du groupe, et les partants doivent sortir."""
        partners = users.partner_id
        channel.sudo().channel_member_ids.filtered(lambda m: m.partner_id not in partners).unlink()
        missing = partners - channel.sudo().channel_member_ids.partner_id
        if missing:
            channel.sudo()._add_members(partners=missing, post_joined_message=False)

    def _create_conversation(self, name):
        """Nouvelle conversation dans ce groupe (nom obligatoire, unique dans le groupe), créée
        par un administrateur avec tous les membres du groupe. Réservée aux administrateurs."""
        self.ensure_one()
        user = self.env.user
        # Il faut être administrateur du groupe ET en être membre : une conversation du groupe a
        # exactement ses membres actifs, son créateur ne peut pas y être ajouté en plus.
        if not self.is_admin(user) or user not in self.member_ids:
            raise AccessError(_("Seuls les administrateurs du groupe peuvent créer une conversation."))
        name = (name or '').strip()
        if not name:
            raise ValidationError(_("Donnez un nom à la conversation."))
        if len(name) > MAX_NAME:
            raise ValidationError(_("Nom trop long (%(max)s caractères au plus).", max=MAX_NAME))
        if any(c.name and c.name.casefold() == name.casefold() for c in self.sudo().channel_ids):
            raise ValidationError(_("Une conversation de ce groupe porte déjà ce nom."))
        users = self.sudo()._conversation_users('other')
        channel = self.env['discuss.channel'].sudo()._create_group(users, name=name)
        channel.sudo().write({'social_group_id': self.id, 'social_group_kind': 'other'})
        self.sudo()._sync_channel_members(channel, users)
        return channel.with_env(self.env)

    # ── Conversation active d'un membre ──────────────────────────────────────

    def _member_conversations(self, user):
        """Conversations du groupe où ``user`` est membre, dans l'ordre d'affichage (lobby, admin,
        puis les autres par activité récente)."""
        self.ensure_one()
        return self._ordered_conversations().filtered(
            lambda c: user.partner_id in c.channel_member_ids.partner_id)

    def _active_conversation(self, user):
        """Conversation active du groupe pour ``user`` : la dernière qu'il a ouverte, à défaut le
        lobby, à défaut la première conversation qu'il voit. Une conversation mémorisée que le
        membre ne voit plus (il l'a quittée, il n'est plus administrateur) est ignorée."""
        self.ensure_one()
        visible = self._member_conversations(user)
        stored = self.env['social_group.active_chat'].sudo().search([
            ('group_id', '=', self.id), ('user_id', '=', user.id)], limit=1).channel_id
        if stored and stored in visible:
            return stored
        return visible.filtered(lambda c: c.social_group_kind == 'lobby')[:1] or visible[:1]

    def _set_active_conversation(self, user, channel):
        """Mémorise la conversation active de ``user`` dans ce groupe (une seule ligne par membre
        et par groupe). Refuse une conversation que le membre ne voit pas dans ce groupe."""
        self.ensure_one()
        channel = channel.sudo()
        if channel not in self._member_conversations(user):
            raise AccessError(_("Conversation introuvable."))
        rows = self.env['social_group.active_chat'].sudo()
        row = rows.search([('group_id', '=', self.id), ('user_id', '=', user.id)], limit=1)
        if row:
            if row.channel_id != channel:
                row.write({'channel_id': channel.id})
        else:
            rows.create({'group_id': self.id, 'user_id': user.id, 'channel_id': channel.id})
        return channel
