"""Publications dans l'API mobile (/api/social/v1/posts). Contrat : README.md du module."""
import base64
import datetime
import io
import os

from PIL import Image, ImageOps

from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext, plaintext2html
from odoo.tools.mimetypes import guess_mimetype

# Politique des photos, la même que celle des conversations (``social_messaging_discuss``) : le
# type vient du contenu, une photo est réécrite sans métadonnées, les formats qui s'exécutent dans
# la page sont refusés. Recopiée ici pour que ce module ne dépende pas du pin de ce dépôt.
MAX_FILE_BYTES = 15 * 1024 * 1024
FORBIDDEN_MIMETYPES = {
    'image/svg+xml', 'text/html', 'application/xhtml+xml', 'text/javascript', 'application/javascript',
    'application/x-javascript', 'text/xml', 'application/xml',
}
FORBIDDEN_EXTENSIONS = {'.svg', '.svgz', '.html', '.htm', '.xhtml', '.js', '.mjs', '.xml'}
CLEANED_IMAGES = {'image/jpeg': 'JPEG', 'image/png': 'PNG', 'image/webp': 'WEBP'}
MAX_IMAGE_SIDE = 4096
THUMB_SIDE = 512
NEUTRALIZED_MIMETYPE = 'application/octet-stream'


def _is_image(attachment):
    """Vraie image affichable : un SVG (ou tout format interdit) n'en est pas une."""
    mimetype = attachment.mimetype or NEUTRALIZED_MIMETYPE
    return mimetype.startswith('image/') and mimetype not in FORBIDDEN_MIMETYPES


def _clean_image(data, image_format):
    """Photo redressée (orientation EXIF), réduite à 4096 px, réenregistrée sans métadonnées."""
    try:
        with Image.open(io.BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source)
            image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            if image_format == 'JPEG' and image.mode not in ('RGB', 'L'):
                image = image.convert('RGB')
            out = io.BytesIO()
            # Sans « exif=… » ni « pnginfo=… » : aucune métadonnée n'est recopiée.
            image.save(out, image_format, **({'quality': 90} if image_format in ('JPEG', 'WEBP') else {}))
            return out.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise UserError(_("Image illisible.")) from e


def _attachment_content(attachment, thumb=False):
    """``(contenu, type)`` de la pièce jointe ; ``thumb`` : miniature JPEG de 512 px au plus pour
    une image (l'original si elle est illisible)."""
    data = bytes(attachment.raw or b'')
    mimetype = attachment.mimetype or NEUTRALIZED_MIMETYPE
    if mimetype in FORBIDDEN_MIMETYPES:
        return data, NEUTRALIZED_MIMETYPE
    if thumb and mimetype.startswith('image/'):
        try:
            with Image.open(io.BytesIO(data)) as source:
                image = ImageOps.exif_transpose(source)
                image.thumbnail((THUMB_SIDE, THUMB_SIDE))
                out = io.BytesIO()
                image.convert('RGB').save(out, 'JPEG', quality=80)
                return out.getvalue(), 'image/jpeg'
        except (OSError, ValueError, Image.DecompressionBombError):
            pass  # image illisible : l'original, tel quel
    return data, mimetype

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
    def _mobile_posts(self, user, limit=None, offset=None, intent=None, group_id=None):
        """Fil des publications visibles par ``user``, de la plus récente à la plus ancienne.

        ``intent`` : code de catégorie (party, seeking, share, question) ; ``group_id`` : un groupe
        dont le membre fait partie (une publication de groupe n'est visible que de ses membres).
        """
        limit = max(1, min(int(limit or PAGE_SIZE), MAX_PAGE))
        offset = max(0, int(offset or 0))
        Post = self.sudo()
        domain = Post._visibility_domain(user, **self._mobile_visibility_params(user))
        if intent:
            domain.append(('category_id.code', '=', intent))
        if group_id:
            domain.append(('group_id', '=', int(group_id)))
        posts = Post.search(domain, order='create_date desc, id desc', limit=limit, offset=offset)
        return [p._mobile_payload(user) for p in posts]

    def _mobile_payload(self, user):
        self.ensure_one()
        Profile = self.env['club_social_profile.profile'].sudo()
        post = self.sudo()
        author = post.author_id
        reaction = post.reaction_ids.filtered(lambda r: r.user_id.id == user.id)[:1]
        author_name = Profile._display_name_for_user(author) if author else ''
        category = post.category_id
        return {
            'id': post.id,
            'body': (html2plaintext(post.content or '') or '').strip(),
            'author_user_id': author.id,
            'author_name': author_name,
            # Contrat du fil par intention : author, created_at, intent, group_id.
            'author': author_name,
            'created_at': iso(post.create_date),
            'intent': category.code if category else None,
            'group_id': post.group_id.id or None,
            'is_mine': author.id == user.id,
            'date': iso(post.create_date),
            'visibility': post.visibility,
            'like_count': post.like_count,
            'comment_count': post.comment_count,
            'my_reaction': reaction.type if reaction else None,
            'attachments': [
                post._mobile_attachment_payload(a)
                for a in post.attachment_ids.filtered(_is_image)
            ],
        }

    @api.model
    def _mobile_attachment_payload(self, attachment):
        return {
            'id': attachment.id,
            'name': attachment.name or '',
            'mimetype': attachment.mimetype or 'application/octet-stream',
            'size': attachment.file_size or 0,
            'is_image': _is_image(attachment),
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
        if not attachment or not _is_image(attachment):
            raise UserError(_("Photo introuvable."))
        return _attachment_content(attachment, thumb=thumb)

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
    def _mobile_create_post(self, user, text, visibility=None, name=None, data=None,
                            intent=None, group_id=None):
        """Écrit une publication au nom de ``user`` : texte, photo (``data`` en octets), ou les deux.

        ``intent`` : code de la catégorie d'intention ; ``group_id`` : publier dans un groupe
        (réservé à ses membres). Le type de la photo vient de son contenu, jamais de son nom ;
        elle est réenregistrée sans métadonnées (comme dans les conversations).
        """
        text = (text or '').strip() if isinstance(text, str) else ''
        if len(text) > MAX_TEXT:
            raise UserError(_("Publication trop longue (%(max)s caractères au plus).", max=MAX_TEXT))
        visibility = visibility or 'members'
        if visibility not in VISIBILITIES:
            raise UserError(_("Visibilité inconnue."))
        if not text and not data:
            raise UserError(_("Publication vide."))

        category = None
        if intent:
            category = self.env['social_post_categories.category'].sudo().search(
                [('code', '=', intent), ('active', '=', True)], limit=1)
            if not category:
                raise UserError(_("Intention inconnue."))
        group = None
        if group_id:
            group = self.env['social_group.group'].sudo().browse(int(group_id)).exists()
            if not group:
                raise UserError(_("Groupe introuvable."))
            if user not in group.member_ids:
                raise UserError(_("Vous devez être membre du groupe pour y publier."))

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
            cleaned = _clean_image(data, CLEANED_IMAGES[mimetype]) \
                if mimetype in CLEANED_IMAGES else data
            attachment_vals = {
                'name': filename,
                # Odoo 20 : `datas` est ignoré (avertissement « Use raw, datas has beeen
                # removed ») et la pièce jointe restait vide ; le contenu s'écrit en `raw`.
                'raw': cleaned,
                'mimetype': mimetype,
                'res_model': 'social_base.post',
            }

        Post = self.with_user(user).sudo()
        values = {
            'content': plaintext2html(text) if text else '',
            'author_id': user.id,
            'visibility': visibility,
            'state': 'published',
        }
        if category:
            values['category_id'] = category.id
        if group:
            values['group_id'] = group.id
        post = Post.create(values)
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
