from odoo import api, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools import plaintext2html

# Types de conversations du réseau (les canaux d'équipe et le clavardage en direct restent ceux
# d'Odoo). Les pièces jointes y sont servies aux membres par le portail et la politique de
# fichiers s'applique aux envois des membres non internes.
SMD_ATTACHMENT_TYPES = ('chat', 'group', 'channel')
SMD_CONVERSATION_TYPES = ('chat', 'group')
MAX_BODY = 4000


class DiscussChannel(models.Model):
    """Applique le blocage social_safety sur la messagerie Discuss.

    Discuss natif n'a AUCUNE notion de blocage. Pour un réseau social avec
    blocage + panic mode, c'est une exigence de sécurité : deux personnes qui
    se sont bloquées ne doivent ni démarrer une conversation, ni s'envoyer de
    message.

    Le point critique est `message_post` : la route native /mail/message/post
    (auth=public) fait `thread.sudo().message_post(...)` et contourne donc tout
    controller custom. `.sudo()` ne change PAS `self.env.user`, on peut donc
    baser le check sur l'utilisateur réellement connecté.

    Scope STRICT : uniquement les chats 1:1 (`channel_type == 'chat'`). On ne
    touche jamais aux canaux d'équipe, groupes, livechat ou au Discuss interne
    → aucune régression sur la messagerie interne d'Odoo.
    """
    _inherit = 'discuss.channel'

    def _smd_blocking_user(self):
        """Retourne l'utilisateur courant SI le blocage social doit être évalué,
        sinon None (contexte public/invité → pas de relation de blocage)."""
        user = self.env.user
        if not user or user._is_public():
            return None
        return user

    def _smd_assert_not_blocked_on_post(self):
        """Lève UserError si l'auteur courant est bloqué (ou a bloqué) l'autre
        membre d'un chat 1:1. No-op pour tout autre type de canal."""
        sender = self._smd_blocking_user()
        if not sender:
            return
        Block = self.env['social_safety.block'].sudo()
        for channel in self:
            if channel.channel_type != 'chat':
                continue
            others = channel.sudo().channel_member_ids.partner_id.filtered(
                lambda p: p != sender.partner_id)
            for other_partner in others:
                other_user = other_partner.user_ids[:1]
                if other_user and Block.is_blocked(sender, other_user):
                    raise UserError(_(
                        "Vous ne pouvez pas envoyer de message à cette personne."))

    def message_post(self, *, message_type="notification", partner_ids=None, **kwargs):
        # On ne bloque que les messages "humains". Les messages système
        # (notification / user_notification : « X a rejoint », etc.) ne doivent
        # jamais lever — ils font partie de la machinerie Discuss.
        if message_type not in ("notification", "user_notification"):
            self._smd_assert_not_blocked_on_post()
        return super().message_post(
            message_type=message_type, partner_ids=partner_ids, **kwargs)

    # ── Politique de contact : qui peut OUVRIR une nouvelle conversation ──────
    #
    # Par défaut, Discuss laisse n'importe qui écrire à n'importe qui. Sur ce
    # réseau, la communication passe par la confiance : on ne peut démarrer une
    # NOUVELLE conversation qu'avec une connexion, un membre d'un groupe commun,
    # une personne rangée dans un cercle (dans un sens ou l'autre), ou une
    # personne « Disponible maintenant » (hook, Phase 2). Un utilisateur interne
    # peut écrire à tous si le réglage social_messaging_discuss.internal_bypass
    # est actif.
    #
    # Grand-père : les conversations DÉJÀ existantes ne sont jamais fermées — le
    # gating ne s'applique qu'à la création. On ne touche donc pas message_post.

    def _smd_gating_user(self):
        """Utilisateur courant SI la politique de contact doit s'appliquer.

        Skip si public, superuser (appels sudo — le controller fait alors
        autorité avec le vrai utilisateur) ou non-membre social (admins
        internes via le backend Discuss)."""
        user = self.env.user
        if not user or user._is_public() or self.env.su:
            return None
        if not user.has_group('social_base.group_social_user'):
            return None
        return user

    def _smd_can_message(self, sender, other_user):
        """True si `sender` a le droit d'ouvrir une nouvelle conversation avec
        `other_user` selon la politique sociale."""
        if not other_user or other_user == sender:
            return True
        env = self.env
        # 0. Destinataire hors du monde social (agent Hermes, compte technique : utilisateur
        #    interne sans le groupe social) : la politique des membres ne s'applique pas —
        #    sans quoi un admin ne peut pas ouvrir de conversation avec un agent.
        if other_user._is_internal() and not other_user.has_group('social_base.group_social_user'):
            return True
        # 0 bis. Utilisateur interne, si le réglage « Utilisateurs internes :
        #    écrire à tout membre » est actif (Paramètres › Discuss).
        if sender._is_internal() and env['ir.config_parameter'].sudo().get_bool(
                'social_messaging_discuss.internal_bypass'):
            return True
        # 1. Connexion acceptée (bidirectionnel)
        Conn = env['club_social_profile.connection'].sudo()
        if Conn.is_connected(sender, other_user) or Conn.is_connected(other_user, sender):
            return True
        # 2. Groupe commun
        if 'social_group.group' in env:
            if env['social_group.group'].sudo().search_count([
                ('member_ids', 'in', sender.id),
                ('member_ids', 'in', other_user.id),
            ], limit=1):
                return True
        # 3. Cercle partagé (l'un range l'autre)
        if 'social_circles.circle' in env:
            if env['social_circles.circle'].sudo().search_count([
                '|',
                '&', ('profile_id.user_id', '=', sender.id), ('member_ids', 'in', other_user.id),
                '&', ('profile_id.user_id', '=', other_user.id), ('member_ids', 'in', sender.id),
            ], limit=1):
                return True
        # 4. Exception « Disponible maintenant » — hook, surchargé en Phase 2
        if self._smd_message_exception(sender, other_user):
            return True
        return False

    def _smd_message_exception(self, sender, other_user):
        """Point d'extension : `social_right_now` autorisera le contact vers une
        personne ayant une session « Disponible maintenant » active."""
        return False

    def _smd_chat_exists_with(self, partner_ids):
        """Un chat 1:1 existe-t-il déjà entre l'utilisateur courant et ces
        partenaires ? (grand-père des conversations en cours)"""
        want = set(partner_ids) | {self.env.user.partner_id.id}
        domain = [('channel_type', '=', 'chat')]
        for pid in want:
            domain.append(('channel_member_ids.partner_id', '=', pid))
        for ch in self.sudo().search(domain):
            if set(ch.channel_member_ids.partner_id.ids) == want:
                return True
        return False

    def _smd_can_open_chat_ui(self, other_user):
        """Pour l'UI (bouton Message) et le controller : autorisé si la politique
        permet une nouvelle conversation OU si un fil existe déjà."""
        user = self.env.user
        if not other_user or other_user == user or user._is_public():
            return False
        if self._smd_can_message(user, other_user):
            return True
        return self._smd_chat_exists_with(other_user.partner_id.ids)

    def _get_or_create_chat(self, partners_to):  # Odoo 20 : plus de paramètre pin
        # Défense en profondeur + UX : empêche d'ouvrir/réouvrir un chat avec une
        # personne bloquée (les controllers /discuss-message et /discuss-call
        # checkent aussi, mais ceci protège tout chemin futur).
        sender = self._smd_blocking_user()
        if sender:
            Block = self.env['social_safety.block'].sudo()
            Partner = self.env['res.partner'].sudo()
            for pid in partners_to:
                other_user = Partner.browse(pid).user_ids[:1]
                if (other_user and other_user != sender
                        and Block.is_blocked(sender, other_user)):
                    raise UserError(_(
                        "Vous ne pouvez pas démarrer une conversation avec "
                        "cette personne."))
        # Politique de contact — uniquement pour une NOUVELLE conversation.
        gating = self._smd_gating_user()
        if gating and not self._smd_chat_exists_with(partners_to):
            Partner = self.env['res.partner'].sudo()
            for pid in partners_to:
                other_user = Partner.browse(pid).user_ids[:1]
                if (other_user and other_user != gating
                        and not self._smd_can_message(gating, other_user)):
                    raise UserError(_(
                        "Vous ne pouvez écrire qu'à vos connexions, aux membres "
                        "de vos groupes et cercles, ou à une personne disponible "
                        "maintenant. Envoyez d'abord une demande de connexion."))
        return super()._get_or_create_chat(partners_to)

    # ── Pièces jointes : qui voit quoi (portail, Discuss et application mobile) ─
    #
    # Une pièce jointe de conversation n'est jamais servie par /web/image ni /web/content : un
    # canal privé n'ouvre pas son dossier au membre du portail, et un tiers ne doit pas l'obtenir
    # en devinant un identifiant. Une route du portail la sert, après avoir vérifié l'appartenance
    # au canal de la pièce jointe — la même vérification pour l'application mobile.

    def _smd_check_member(self, user):
        """Le canal, en sudo, si ``user`` en est membre ; AccessError sinon (jamais sur un sudo)."""
        self.ensure_one()
        channel = self.sudo()
        if user._is_public() or user.partner_id not in channel.channel_member_ids.partner_id:
            raise AccessError(_("Conversation introuvable."))
        return channel

    @api.model
    def _smd_attachment_allowed(self, user, attachment_id):
        """``(canal, pièce jointe)`` si ``user`` peut voir cette pièce jointe de conversation,
        sinon une paire vide.

        L'appartenance est toujours vérifiée sur ``user`` : membre du canal de la pièce jointe,
        et pièce jointe réellement attachée à un message de ce canal (ni pièce jointe orpheline,
        ni pièce jointe d'un autre modèle).
        """
        Attachment = self.env['ir.attachment'].sudo()
        try:
            attachment = Attachment.browse(int(attachment_id or 0)).exists()
        except (TypeError, ValueError):
            return self.browse(), Attachment.browse()
        if attachment and attachment.res_model == 'discuss.channel' and attachment.res_id:
            channel = self.sudo().browse(attachment.res_id).exists()
            if (channel and channel.channel_type in SMD_ATTACHMENT_TYPES
                    and not user._is_public()
                    and user.partner_id in channel.channel_member_ids.partner_id
                    and self.env['mail.message'].sudo().search_count([
                        ('model', '=', 'discuss.channel'), ('res_id', '=', channel.id),
                        ('attachment_ids', 'in', attachment.ids)], limit=1)):
                return channel, attachment
        return self.browse(), Attachment.browse()

    def _smd_attachment(self, user, attachment_id, thumb=False):
        """Contenu d'une pièce jointe de cette conversation : ``(données, type)``.

        AccessError si ``user`` n'est pas membre du canal, si la pièce jointe appartient à une
        autre conversation ou si elle n'est jointe à aucun message. ``thumb`` : miniature JPEG de
        512 px au plus pour une image.
        """
        self.ensure_one()
        channel, attachment = self._smd_attachment_allowed(user, attachment_id)
        if not attachment or channel != self.sudo():
            raise AccessError(_("Pièce jointe introuvable."))
        return attachment._smd_content(thumb=thumb)

    # ── Politique de fichiers à l'envoi (portail, Discuss natif, application mobile) ──

    def _smd_file_policy_applies(self):
        """Vraie si l'envoi courant passe par la politique de fichiers du réseau : un membre non
        interne (portail) qui écrit dans une conversation — chat à deux ou groupe. Les envois des
        utilisateurs internes (backoffice Discuss) et des canaux qui ne sont pas des conversations
        (canal d'équipe, clavardage en direct) restent ceux d'Odoo."""
        self.ensure_one()
        user = self.env.user
        return (self.channel_type in SMD_CONVERSATION_TYPES
                and not user._is_public() and not user._is_internal())

    def _process_attachments_for_post(self, attachments, attachment_ids, message_values):
        # Tout message de conversation passe ici : le composeur OWL du portail (après
        # /mail/attachment/upload), l'application mobile et le clavier d'API. Les pièces jointes
        # déjà en attente du membre sont contrôlées ici aussi : un client peut téléverser un
        # fichier hors conversation puis tenter de le rattacher à un message.
        if self and all(channel._smd_file_policy_applies() for channel in self):
            attachments, attachment_ids = self._smd_check_posted_files(attachments, attachment_ids)
        return super()._process_attachments_for_post(attachments, attachment_ids, message_values)

    def _smd_check_posted_files(self, attachments, attachment_ids):
        """Applique la politique unique aux pièces jointes d'un message (``(attachments, attachment_ids)``).

        Les photos en attente sont réécrites sans métadonnées et leur type est remis sur celui du
        contenu (Odoo le déduit du nom du fichier). Une pièce jointe refusée n'est jamais liée au
        message : l'envoi échoue avec un message clair et elle est supprimée pour de bon.
        """
        Attachment = self.env['ir.attachment'].sudo()
        if attachment_ids:
            # Même filtre qu'Odoo juste après, pour un membre : seules ses propres pièces
            # jointes en attente seront liées — celles d'un tiers sont ignorées, on n'y touche pas.
            pending = Attachment.browse(attachment_ids).filtered(
                lambda a: (a.res_model in ('mail.compose.message', 'mail.scheduled.message')
                           and a.create_uid.id == self.env.uid))
            refused = Attachment.browse()
            reasons = []
            for attachment in pending:
                raw = bytes(attachment.raw or b'')
                try:
                    _name, data, mimetype = Attachment._smd_check_file(
                        attachment.name, raw, mimetype=attachment.mimetype)
                except UserError as e:
                    refused |= attachment
                    reasons.append(str(e))
                    continue
                if data != raw:
                    attachment.write({'raw': data})
                if mimetype != attachment.mimetype:
                    attachment.write({'mimetype': mimetype})
            if refused:
                self.env.cr.postrollback.add(
                    lambda ids=refused.ids: Attachment._smd_delete_after_rollback(ids))
                raise UserError(' '.join(reasons))
        if attachments:
            checked = []
            for item in attachments:
                if not item or len(item) < 2:
                    checked.append(item)
                    continue
                name, content = item[0], item[1]
                # Odoo accepte une chaîne dans ``attachments`` et l'encode lui-même : la politique
                # doit voir les mêmes octets que ce qu'Odoo stockera, sinon ce chemin contourne le
                # contrôle du type (un SVG passé en chaîne).
                if isinstance(content, str):
                    info = item[2] if len(item) > 2 and isinstance(item[2], dict) else {}
                    try:
                        content = content.encode(info.get('encoding') or 'utf-8')
                    except (UnicodeEncodeError, LookupError):
                        content = content.encode('utf-8')
                elif hasattr(content, 'as_bytes') and not isinstance(content, bytes):
                    content = content.as_bytes()
                if content is None or not isinstance(content, (bytes, bytearray)):
                    checked.append(item)
                    continue
                # Format de la méthode d'Odoo : (nom, contenu) ou (nom, contenu, infos).
                name, data, _mimetype = Attachment._smd_check_file(name, bytes(content))
                checked.append((name, data, *item[2:]))
            attachments = checked
        return attachments, attachment_ids

    def _smd_post_file(self, user, name, data, body=None):
        """Envoie une photo ou un fichier au nom de ``user``, avec une légende facultative.

        Le type vient du contenu (jamais du nom ni de l'appareil) ; une photo est réenregistrée
        sans métadonnées ; les formats qui s'exécutent dans la page sont refusés — politique
        unique de ``ir.attachment._smd_check_file``. Le contrôle de blocage s'applique : le
        message est publié avec l'utilisateur courant.
        """
        channel = self._smd_check_member(user)
        name, data, mimetype = self.env['ir.attachment']._smd_check_file(name, data)
        body = (body or '').strip()
        if len(body) > MAX_BODY:
            raise UserError(_("Message trop long (%(max)s caractères au plus).", max=MAX_BODY))
        message = channel.with_user(user).sudo().message_post(
            body=plaintext2html(body) if body else '', message_type='comment',
            subtype_xmlid='mail.mt_comment', attachments=[(name, data)])
        message.sudo().attachment_ids.mimetype = mimetype
        return message
