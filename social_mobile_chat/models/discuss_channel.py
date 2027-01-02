import datetime

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import html2plaintext, plaintext2html

from odoo.addons.social_messaging_discuss.models.discuss_channel import MAX_BODY
from odoo.addons.social_messaging_discuss.models.ir_attachment import (
    FORBIDDEN_MIMETYPES,
)

PAGE_SIZE = 50
# Message vocal de l'application : AAC dans un conteneur MP4 (.m4a), ~0,25 Mo par minute à 32 kb/s.
VOICE_MIMETYPE = 'audio/mp4'
MAX_VOICE_BYTES = 3 * 1024 * 1024


# Conversations visibles dans l'application : chats à deux, groupes (dont les relations) et canaux.
MOBILE_TYPES = ('chat', 'group', 'channel')

# Présence dans une conversation : l'application relève les messages toutes les 4 s ; au-delà de
# ce délai, l'autre n'y est plus (application fermée, autre écran, téléphone verrouillé).
PRESENT_SECONDS = 15

def iso(value):
    return value.replace(tzinfo=datetime.UTC).isoformat() if value else None


class DiscussChannel(models.Model):
    """Messagerie de l'application mobile.

    Les conversations de l'application sont les chats à deux, les conversations de relation
    (``social_relation``) et les conversations de groupe et canaux Discuss dont le membre fait partie. Toutes les lectures se font en sudo, mais toujours après avoir vérifié
    que l'utilisateur courant est membre du canal ; les envois passent par ``message_post`` avec
    l'utilisateur courant, donc par le contrôle de blocage de ``social_messaging_discuss``."""
    _inherit = 'discuss.channel'

    @api.model
    def _mobile_channels(self, user):
        """Canaux de messagerie mobile dont ``user`` est membre, du plus récent au plus ancien."""
        relation_channels = self.env['social_relation.relation'].sudo().search([
            ('channel_id', '!=', False), ('state', '=', 'active'),
            ('member_ids', 'any', [('user_id', '=', user.id), ('state', '=', 'accepted')]),
        ]).channel_id
        # Chats à deux, groupes et canaux Discuss : seulement ceux dont le membre fait partie.
        chats = self.sudo().search([
            ('channel_type', 'in', MOBILE_TYPES),
            ('channel_member_ids.partner_id', '=', user.partner_id.id),
        ])
        return (chats | relation_channels).sorted(lambda c: c.last_interest_dt or c.create_date, reverse=True)

    def _mobile_check_member(self, user):
        """Le canal, en sudo, si ``user`` en est membre et que c'est une conversation mobile.

        Une conversation archivée (fermée par un administrateur de groupe, lot serveur 2) n'est
        plus une conversation de l'application : AccessError, comme une conversation inconnue.
        """
        self.ensure_one()
        channel = self.sudo()
        if (not channel.active or channel.channel_type not in MOBILE_TYPES
                or user.partner_id not in channel.channel_member_ids.partner_id):
            raise AccessError(_("Conversation introuvable."))
        return channel

    def _mobile_relation(self):
        return self.env['social_relation.relation'].sudo().search([('channel_id', '=', self.id)], limit=1)

    def _mobile_meet(self):
        """Rencontre portée par ce canal, si le module social_meet est installé."""
        if 'social_meet.meet' not in self.env:
            return self.env['discuss.channel']
        return self.env['social_meet.meet'].sudo().search([('channel_id', '=', self.id)], limit=1)

    def _mobile_mark_present(self, user):
        """Note que ``user`` regarde la conversation maintenant (relevé de l'application mobile)."""
        member = self.sudo().channel_member_ids.filtered(lambda m: m.partner_id == user.partner_id)[:1]
        if not member:
            return
        now = fields.Datetime.now()
        if not member.mobile_present_at or (now - member.mobile_present_at).total_seconds() >= 3:
            member.sudo().write({'mobile_present_at': now})

    def _mobile_others_present(self, user):
        """Vrai si au moins un autre membre regarde la conversation en ce moment."""
        limit = fields.Datetime.now() - datetime.timedelta(seconds=PRESENT_SECONDS)
        return bool(self.sudo().channel_member_ids.filtered(
            lambda m: m.partner_id != user.partner_id and m.mobile_present_at and m.mobile_present_at >= limit))

    def _mobile_payload(self, user):
        """Résumé d'une conversation pour la liste : titre, dernier message, non-lus."""
        channel = self._mobile_check_member(user)
        Profile = self.env['club_social_profile.profile'].sudo()
        member = channel.channel_member_ids.filtered(lambda m: m.partner_id == user.partner_id)[:1]
        last = self.env['mail.message'].sudo().search([
            ('model', '=', 'discuss.channel'), ('res_id', '=', channel.id), ('message_type', '=', 'comment'),
        ], order='id desc', limit=1)
        payload = {
            'id': channel.id,
            'unread': member.message_unread_counter if member else 0,
            'last_message': self._mobile_message(last, user, Profile) if last else None,
            'last_activity': iso(channel.last_interest_dt or channel.create_date),
        }
        if channel.channel_type == 'chat':
            other = channel.channel_member_ids.partner_id.filtered(lambda p: p != user.partner_id).user_ids[:1]
            payload.update({
                'kind': 'chat',
                'title': Profile._display_name_for_user(other) if other else channel.name,
                'other_user_id': other.id or None,
                'relation_id': None,
                # Bloqué dans un sens ou l'autre : l'application affiche « Débloquer ».
                'blocked': bool(other) and self.env['social_safety.block'].sudo().is_blocked(user, other),
            })
        elif relation := channel._mobile_relation():
            payload.update({
                'kind': 'relation',
                'title': relation.name or channel.name,
                'other_user_id': None,
                'relation_id': relation.id,
                'blocked': False,
            })
        elif meet := channel._mobile_meet():
            # Conversation d'une rencontre (social_meet) : son nom d'événement.
            payload.update({
                'kind': 'meet',
                'title': meet._event_name() or channel.name,
                'other_user_id': None,
                'relation_id': None,
                'blocked': False,
            })
        else:
            # Groupe ou canal Discuss : son nom, sinon les pseudonymes des autres membres.
            others = channel.channel_member_ids.partner_id.filtered(lambda p: p != user.partner_id).user_ids
            names = [Profile._display_name_for_user(u) for u in others[:4]]
            payload.update({
                'kind': 'group',
                'title': channel.name or ", ".join(names) + ("…" if len(others) > 4 else ""),
                'other_user_id': None,
                'relation_id': None,
                'blocked': False,
            })
        return payload

    @api.model
    def _mobile_message(self, message, user, Profile):
        author = message.author_id.user_ids[:1]
        deleted = bool(message.mobile_deleted)
        # sudo : pièces jointes d'un message déjà lisible par le membre (vérifié par l'appelant).
        attachments = message.sudo().attachment_ids if not deleted else self.env['ir.attachment']
        voice = attachments.filtered('voice_ids')[:1]
        return {
            'id': message.id,
            'author_user_id': author.id or None,
            'author_name': Profile._display_name_for_user(author) if author else (message.author_id.name or ''),
            'is_mine': message.author_id == user.partner_id,
            # Message retiré : corps vidé, marqueur pour les deux côtés, plus de pièce jointe.
            'body': _("Message supprimé") if deleted else (html2plaintext(message.body or '') or '').strip(),
            'deleted': deleted,
            'date': iso(message.date),
            # Message vocal (de l'application ou de Discuss) : à télécharger par /attachments/<id>.
            'voice': {'attachment_id': voice.id, 'mimetype': voice.mimetype} if voice else None,
            # Photos et fichiers (de l'application ou du site) : /attachments/<id>, ?thumb=1 pour une image.
            'attachments': [self._mobile_attachment_payload(a) for a in attachments - voice],
            # Ancien champ, gardé pour les versions installées de l'application.
            'attachment_count': len(attachments - voice),
        }

    @api.model
    def _mobile_attachment_payload(self, attachment):
        mimetype = attachment.mimetype or 'application/octet-stream'
        return {
            'id': attachment.id,
            'name': attachment.name or '',
            'mimetype': mimetype,
            'size': attachment.file_size or 0,
            'is_image': mimetype.startswith('image/') and mimetype not in FORBIDDEN_MIMETYPES,
        }

    def _mobile_messages(self, user, before=None, after=None, limit=PAGE_SIZE):
        """Messages (texte, du plus ancien au plus récent) : une page avant ``before``, ou les
        nouveaux après ``after`` (relève périodique)."""
        channel = self._mobile_check_member(user)
        domain = [('model', '=', 'discuss.channel'), ('res_id', '=', channel.id), ('message_type', '=', 'comment')]
        if before:
            domain.append(('id', '<', int(before)))
        if after:
            domain.append(('id', '>', int(after)))
        limit = max(1, min(int(limit or PAGE_SIZE), 200))
        order = 'id asc' if after else 'id desc'
        messages = self.env['mail.message'].sudo().search(domain, order=order, limit=limit)
        Profile = self.env['club_social_profile.profile'].sudo()
        return [self._mobile_message(m, user, Profile) for m in messages.sorted('id')]

    def _mobile_post(self, user, body):
        """Envoie un message texte au nom de ``user`` (contrôle de blocage compris)."""
        channel = self._mobile_check_member(user)
        body = (body or '').strip()
        if not body:
            raise UserError(_("Message vide."))
        if len(body) > MAX_BODY:
            raise UserError(_("Message trop long (%(max)s caractères au plus).", max=MAX_BODY))
        # sudo() ne change pas l'utilisateur courant : l'auteur reste le membre, et le contrôle
        # de blocage de social_messaging_discuss s'applique.
        message = channel.with_user(user).sudo().message_post(
            body=plaintext2html(body), message_type='comment', subtype_xmlid='mail.mt_comment')
        member = channel.channel_member_ids.filtered(lambda m: m.partner_id == user.partner_id)[:1]
        if member:
            member._mark_as_read(message.id)
        return self._mobile_message(message, user, self.env['club_social_profile.profile'].sudo())

    def _mobile_post_voice(self, user, data):
        """Envoie un message vocal (.m4a) au nom de ``user``, comme le fait Discuss : pièce jointe
        marquée vocale, contrôle de blocage et notification compris."""
        channel = self._mobile_check_member(user)
        if not data:
            raise UserError(_("Message vocal vide."))
        if len(data) > MAX_VOICE_BYTES:
            raise UserError(_("Message vocal trop long."))
        # Conteneur MP4 : « ftyp » à l'octet 4. Le type annoncé par l'appareil ne fait pas foi.
        if data[4:8] != b'ftyp':
            raise UserError(_("Format audio non pris en charge."))
        message = channel.with_user(user).sudo().message_post(
            body='', message_type='comment', subtype_xmlid='mail.mt_comment',
            attachments=[('Message vocal.m4a', data, {'voice': True})])
        message.sudo().attachment_ids.mimetype = VOICE_MIMETYPE
        member = channel.channel_member_ids.filtered(lambda m: m.partner_id == user.partner_id)[:1]
        if member:
            member._mark_as_read(message.id)
        return self._mobile_message(message, user, self.env['club_social_profile.profile'].sudo())

    def _mobile_post_file(self, user, name, data, body=None):
        """Envoie une photo ou un fichier au nom de ``user``, avec une légende facultative.

        La politique (type déduit du contenu, photo réenregistrée sans métadonnées, formats
        interdits refusés) est celle de ``social_messaging_discuss`` — la même que le portail.
        """
        channel = self._mobile_check_member(user)
        message = channel._smd_post_file(user, name, data, body)
        member = channel.channel_member_ids.filtered(lambda m: m.partner_id == user.partner_id)[:1]
        if member:
            member._mark_as_read(message.id)
        return self._mobile_message(message, user, self.env['club_social_profile.profile'].sudo())

    @api.model
    def _mobile_clean_image(self, data, image_format):
        """Photo redressée (orientation EXIF), réduite à 4096 px, réenregistrée sans métadonnées."""
        return self.env['ir.attachment']._smd_clean_image(data, image_format)

    def _mobile_attachment(self, user, attachment_id, thumb=False):
        """Pièce jointe d'un message de cette conversation : ``(contenu, type)`` ; ``thumb`` : une
        miniature JPEG de 512 px au plus pour une image. AccessError si l'utilisateur n'en est pas
        membre ou si la pièce jointe appartient à une autre conversation.

        Même politique et même contrôle d'appartenance que la route du portail.
        """
        channel = self._mobile_check_member(user)
        return channel._smd_attachment(user, attachment_id, thumb=thumb)

    def _mobile_channel_message(self, message_id):
        """Message texte de cette conversation (jamais une notification système), en sudo."""
        channel = self.sudo()
        try:
            message_id = int(message_id)
        except (TypeError, ValueError):
            return self.env['mail.message']
        return self.env['mail.message'].sudo().search([
            ('id', '=', message_id), ('model', '=', 'discuss.channel'), ('res_id', '=', channel.id),
            ('message_type', '=', 'comment')], limit=1)

    def _mobile_delete_message(self, user, message_id):
        """Retire un message de la conversation : son auteur, ou un administrateur du groupe
        dont la conversation (lobby, admin, autre) porte le canal. Corps vidé, marqueur
        « Message supprimé », pièces jointes supprimées — pour les deux côtés."""
        channel = self._mobile_check_member(user)
        message = channel._mobile_channel_message(message_id)
        if not message:
            raise AccessError(_("Message introuvable."))
        author = message.author_id.user_ids[:1]
        allowed = author == user
        if (not allowed and 'social_group_id' in channel._fields and channel.social_group_id
                and 'social_group.group' in self.env):
            allowed = channel.social_group_id.is_admin(user)
        if not allowed:
            raise UserError(_("Vous ne pouvez pas retirer ce message."))
        if message.mobile_deleted:
            return message
        attachments = message.sudo().attachment_ids
        message.sudo().write({'body': '', 'mobile_deleted': True})
        if attachments:
            attachments.sudo().unlink()
        return message

    def _mobile_leave(self, user):
        """Quitte une conversation : le membre en est retiré (l'historique reste aux autres).
        Le lobby d'un groupe ne se quitte pas (la porte de sortie est le départ du groupe)."""
        channel = self._mobile_check_member(user)
        member = channel.channel_member_ids.filtered(lambda m: m.partner_id == user.partner_id)[:1]
        if member:
            member.sudo().unlink()
        return True

    def _mobile_mark_read(self, user, last_message_id):
        channel = self._mobile_check_member(user)
        member = channel.channel_member_ids.filtered(lambda m: m.partner_id == user.partner_id)[:1]
        if member and last_message_id:
            member._mark_as_read(int(last_message_id))

    @api.model
    def _mobile_open_chat(self, user, other):
        """Conversation à deux avec ``other`` : la politique de contact et le blocage de
        social_messaging_discuss s'appliquent (une conversation existante reste toujours ouverte)."""
        if not other or other == user or not other.active:
            raise UserError(_("Membre introuvable."))
        if self.env['social_safety.block'].sudo().is_blocked(user, other):
            raise UserError(_("Vous ne pouvez pas écrire à cette personne."))
        Channel = self.with_user(user)
        if not Channel._smd_can_open_chat_ui(other):
            raise UserError(_("Vous ne pouvez écrire qu'à vos connexions, aux membres de vos groupes et cercles, "
                              "ou à une personne disponible maintenant."))
        # sudo : la création de canal est réservée aux internes ; l'utilisateur courant reste
        # le membre, qui est donc bien ajouté à la conversation.
        return Channel.sudo()._get_or_create_chat([other.partner_id.id])
