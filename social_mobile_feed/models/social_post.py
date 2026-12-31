"""Publications dans l'API mobile (/api/social/v1/posts). Contrat : README.md du module."""
import base64
import datetime
import os

from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext, plaintext2html
from odoo.tools.mimetypes import guess_mimetype

from odoo.addons.social_messaging_discuss.models.ir_attachment import (
    CLEANED_IMAGES,
    FORBIDDEN_EXTENSIONS,
    FORBIDDEN_MIMETYPES,
    MAX_FILE_BYTES,
)

PAGE_SIZE = 20
MAX_PAGE = 50
# Texte d'une publication ou d'un commentaire, en clair (le HTML est ajouté à l'enregistrement).
MAX_TEXT = 5000
VISIBILITIES = ('public', 'members', 'friends', 'private')
REACTION_TYPES = ('like', 'love', 'laugh', 'wow', 'sad', 'angry', 'celebrate', 'support')


def iso(value):
    return value.replace(tzinfo=datetime.UTC).isoformat() if value else None


class SocialPost(models.Model):
    """Le fil des publications de l'application mobile.

    Les lectures se font en sudo, après avoir restreint la recherche aux publications visibles par
    le membre (``_visibility_domain`` de ``social_base``, la même règle que le fil du site). Les
    écritures passent par l'utilisateur courant (``with_user``), jamais par sudo nu.
    """
    _inherit = 'social_base.post'

    # ── Visibilité ──────────────────────────────────────────────────────────

    @api.model
    def _mobile_visibility_params(self, user):
        """Connexions acceptées, groupes et personnes bloquées : les entrées de ``_visibility_domain``
        pour ce membre (mêmes sources que ``social_feed.service._feed_context``)."""
        env = self.env
        connections = env['club_social_profile.connection'].sudo().search([
            ('user_id', '=', user.id),
            ('state', '=', 'accepted'),
        ]).mapped('connected_user_id.id')
        groups = env['social_group.group'].sudo().search([('member_ids', 'in', [user.id])]).ids
        blocked = env['social_safety.block'].sudo().get_blocked_ids_for(user)
        return {
            'connection_user_ids': connections,
            'member_group_ids': groups,
            'blocked_user_ids': blocked,
        }

    @api.model
    def _mobile_visible_post(self, user, post_id):
        """La publication ``post_id`` si le membre y a droit, sinon un recordset vide.

        L'auteur garde toujours la sienne (brouillon, en modération).
        """
        Post = self.sudo()
        post_id = int(post_id)
        domain = [('id', '=', post_id)] + Post._visibility_domain(user, **self._mobile_visibility_params(user))
        post = Post.search(domain, limit=1)
        if post:
            return post
        own = Post.browse(post_id)
        if own.exists() and own.author_id.id == user.id:
            return own
        return Post.browse()

    # ── Lectures ────────────────────────────────────────────────────────────

    @api.model
    def _mobile_posts(self, user, limit=None, offset=None):
        """Fil des publications visibles par ``user``, de la plus récente à la plus ancienne."""
        limit = max(1, min(int(limit or PAGE_SIZE), MAX_PAGE))
        offset = max(0, int(offset or 0))
        Post = self.sudo()
        domain = Post._visibility_domain(user, **self._mobile_visibility_params(user))
        posts = Post.search(domain, order='create_date desc, id desc', limit=limit, offset=offset)
        return [p._mobile_payload(user) for p in posts]

    def _mobile_payload(self, user):
        self.ensure_one()
        Profile = self.env['club_social_profile.profile'].sudo()
        post = self.sudo()
        author = post.author_id
        reaction = post.reaction_ids.filtered(lambda r: r.user_id.id == user.id)[:1]
        return {
            'id': post.id,
            'body': (html2plaintext(post.content or '') or '').strip(),
            'author_user_id': author.id,
            'author_name': Profile._display_name_for_user(author) if author else '',
            'is_mine': author.id == user.id,
            'date': iso(post.create_date),
            'visibility': post.visibility,
            'like_count': post.like_count,
            'comment_count': post.comment_count,
            'my_reaction': reaction.type if reaction else None,
            'attachments': [
                post._mobile_attachment_payload(a)
                for a in post.attachment_ids.filtered(lambda a: a._smd_is_image())
            ],
        }

    @api.model
    def _mobile_attachment_payload(self, attachment):
        return {
            'id': attachment.id,
            'name': attachment.name or '',
            'mimetype': attachment.mimetype or 'application/octet-stream',
            'size': attachment.file_size or 0,
            'is_image': attachment._smd_is_image(),
        }

    def _mobile_attachment(self, user, attachment_id, thumb=False):
        """``(contenu, type)`` d'une photo de la publication, téléchargée par ``thumb`` (miniature
        512 px au plus). AccessError si la pièce jointe n'est pas une photo de cette publication ou
        si le membre ne peut pas voir la publication."""
        self.ensure_one()
        post = self._mobile_visible_post(user, self.id)
        if not post:
            raise UserError(_("Publication introuvable."))
        attachment = post.attachment_ids.filtered(lambda a: a.id == int(attachment_id))[:1]
        if not attachment or not attachment._smd_is_image():
            raise UserError(_("Photo introuvable."))
        return attachment._smd_content(thumb=thumb)

    def _mobile_comments(self, user):
        """Commentaires publiés de la publication (du plus ancien au plus récent)."""
        self.ensure_one()
        blocked = self.env['social_safety.block'].sudo().get_blocked_ids_for(user)
        domain = [('post_id', '=', self.id), ('state', '=', 'published')]
        if blocked:
            domain.append(('author_id', 'not in', blocked))
        comments = self.env['social_base.comment'].sudo().search(domain, order='create_date asc, id asc')
        return [c._mobile_payload(user) for c in comments]

    # ── Écritures ───────────────────────────────────────────────────────────

    @api.model
    def _mobile_create_post(self, user, text, visibility=None, name=None, data=None):
        """Écrit une publication au nom de ``user`` : texte, photo (``data`` en octets), ou les deux.

        Le type de la photo vient de son contenu, jamais de son nom ; elle est réenregistrée sans
        métadonnées (comme dans les conversations).
        """
        text = (text or '').strip() if isinstance(text, str) else ''
        if len(text) > MAX_TEXT:
            raise UserError(_("Publication trop longue (%(max)s caractères au plus).", max=MAX_TEXT))
        visibility = visibility or 'members'
        if visibility not in VISIBILITIES:
            raise UserError(_("Visibilité inconnue."))
        if not text and not data:
            raise UserError(_("Publication vide."))

        cleaned = None
        attachment_vals = None
        if data is not None:
            if not data:
                raise UserError(_("Photo vide."))
            if len(data) > MAX_FILE_BYTES:
                raise UserError(_("Photo trop lourde (%(max)s Mo au plus).", max=MAX_FILE_BYTES // (1024 * 1024)))
            filename = os.path.basename((name or '').strip())[:120] or 'photo.jpg'
            mimetype = guess_mimetype(data, default='application/octet-stream')
            if mimetype in FORBIDDEN_MIMETYPES or os.path.splitext(filename)[1].lower() in FORBIDDEN_EXTENSIONS:
                raise UserError(_("Ce type de fichier n'est pas accepté."))
            if not mimetype.startswith('image/'):
                raise UserError(_("Une publication ne porte qu'une photo."))
            cleaned = self.env['ir.attachment']._smd_clean_image(data, CLEANED_IMAGES[mimetype]) \
                if mimetype in CLEANED_IMAGES else data
            attachment_vals = {
                'name': filename,
                'datas': base64.b64encode(cleaned),
                'mimetype': mimetype,
                'res_model': 'social_base.post',
            }

        Post = self.with_user(user).sudo()
        post = Post.create({
            'content': plaintext2html(text) if text else '',
            'author_id': user.id,
            'visibility': visibility,
            'state': 'published',
        })
        if attachment_vals:
            attachment_vals['res_id'] = post.id
            self.env['ir.attachment'].sudo().create(attachment_vals)
            post.invalidate_recordset(['attachment_ids', 'media_type'])
        return post

    def _mobile_react(self, user, reaction_type):
        """Réaction du membre sur cette publication : même type une seconde fois = retirée,
        un autre type remplace le précédent (une seule réaction par membre)."""
        self.ensure_one()
        if reaction_type not in REACTION_TYPES:
            raise UserError(_("Réaction inconnue."))
        post = self.sudo()
        existing = post.reaction_ids.filtered(lambda r: r.user_id.id == user.id)[:1]
        Reaction = self.env['social_base.reaction'].sudo()
        if existing and existing.type == reaction_type:
            existing.unlink()
        elif existing:
            existing.write({'type': reaction_type})
        else:
            Reaction.create({'post_id': post.id, 'user_id': user.id, 'type': reaction_type})
        post.invalidate_recordset(['reaction_ids', 'like_count'])
        return post._mobile_payload(user)

    def _mobile_add_comment(self, user, text):
        """Commentaire du membre sur cette publication."""
        self.ensure_one()
        text = (text or '').strip() if isinstance(text, str) else ''
        if len(text) > MAX_TEXT:
            raise UserError(_("Commentaire trop long (%(max)s caractères au plus).", max=MAX_TEXT))
        if not text:
            raise UserError(_("Commentaire vide."))
        comment = self.env['social_base.comment'].sudo().create({
            'post_id': self.id,
            'author_id': user.id,
            'content': text,
        })
        return comment._mobile_payload(user)

    def _mobile_delete(self, user):
        """L'auteur (ou un administrateur du réseau) retire sa publication."""
        self.ensure_one()
        is_admin = user.has_group('social_base.group_social_admin')
        if self.author_id.id != user.id and not is_admin:
            raise UserError(_("Vous ne pouvez retirer que vos publications."))
        self.sudo().unlink()
