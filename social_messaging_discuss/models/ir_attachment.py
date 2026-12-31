"""Pièces jointes des conversations (photos et fichiers) : la politique commune au site et à
l'application mobile — formats acceptés, réécriture des photos, miniature, contrôle d'accès.

Le module ``social_mobile_chat`` (API de l'application) ne définit plus sa propre politique : il
appelle celle-ci, comme le portail et le client Discuss.
"""
import io
import os

from PIL import Image, ImageOps

from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.tools.mimetypes import guess_mimetype

# Pièce jointe envoyée dans une conversation (photo, document).
MAX_FILE_BYTES = 15 * 1024 * 1024
# Jamais acceptés d'un membre : ouverts dans Discuss sur le site, ils exécuteraient du code chez
# les autres (le garde-fou SVG d'Odoo ne joue pas ici : l'envoi se fait en sudo).
FORBIDDEN_MIMETYPES = {
    'image/svg+xml', 'text/html', 'application/xhtml+xml', 'text/javascript', 'application/javascript',
    'application/x-javascript', 'text/xml', 'application/xml',
}
FORBIDDEN_EXTENSIONS = {'.svg', '.svgz', '.html', '.htm', '.xhtml', '.js', '.mjs', '.xml'}
# Photos réenregistrées sans métadonnées (EXIF : position GPS exacte, appareil, date).
CLEANED_IMAGES = {'image/jpeg': 'JPEG', 'image/png': 'PNG', 'image/webp': 'WEBP'}
MAX_IMAGE_SIDE = 4096
THUMB_SIDE = 512
# Clés de ``Image.info`` qui décrivent le format lui-même (densité, profil de couleur, boucle d'un
# GIF/WebP…) et non la personne : tout le reste (EXIF, XMP, chunks texte PNG « Author »,
# « Comment », « Software », « Description », commentaire JPEG) est une métadonnée à retirer.
STRUCTURAL_IMAGE_INFO = {
    'dpi', 'gamma', 'icc_profile', 'transparency', 'srgb', 'interlace', 'aspect', 'background',
    'duration', 'loop', 'version', 'jfif', 'jfif_version', 'jfif_unit', 'jfif_density',
    'progressive', 'progression', 'adobe', 'adobe_transform', 'bits', 'compression',
}
# Servi en téléchargement seul : un SVG, une page ou un script ne s'ouvre jamais dans la page.
NEUTRALIZED_MIMETYPE = 'application/octet-stream'


class IrAttachment(models.Model):
    _inherit = 'ir.attachment'

    def _smd_is_image(self):
        """Vraie image affichable : un SVG (ou tout format interdit) n'en est pas une."""
        self.ensure_one()
        mimetype = self.mimetype or NEUTRALIZED_MIMETYPE
        return mimetype.startswith('image/') and mimetype not in FORBIDDEN_MIMETYPES

    def _smd_content(self, thumb=False):
        """``(contenu, type)`` de la pièce jointe ; ``thumb`` : miniature JPEG de 512 px au plus
        pour une image (l'original si elle est illisible).

        Un type interdit (SVG, HTML, XML, JS) sort en ``application/octet-stream`` : le navigateur
        ne doit jamais l'afficher dans la page, même servi au membre de la conversation.
        """
        self.ensure_one()
        data = bytes(self.raw or b'')
        mimetype = self.mimetype or NEUTRALIZED_MIMETYPE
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

    @api.model
    def _smd_image_needs_cleaning(self, data):
        """Vraie si la photo porte encore des métadonnées (EXIF, XMP, chunks texte PNG, commentaire)
        ou dépasse la taille permise. Une photo déjà conforme n'est pas réencodée : le contrôle
        passe plusieurs fois (téléversement, envoi, application) et deux réencodages dégradent
        l'image."""
        try:
            with Image.open(io.BytesIO(data)) as image:
                if max(image.size) > MAX_IMAGE_SIDE:
                    return True
                if image.getexif():
                    return True
                return any(key not in STRUCTURAL_IMAGE_INFO for key in image.info)
        except (OSError, ValueError, Image.DecompressionBombError):
            return True  # illisible : la réécriture lèvera « illisible » et le fichier sera refusé

    @api.model
    def _smd_check_file(self, name, data, mimetype=None):
        """La politique unique des pièces jointes d'une conversation (portail, Discuss, application).

        ``(nom, données, type)`` : nom sans chemin, données réécrites sans métadonnées pour une
        photo, type déduit du contenu — jamais du nom ni de ce que le client annonce. Lève
        ``UserError`` avec un message lisible si le fichier est refusé.
        """
        raw_name = os.path.basename((name or '').strip())
        extension = os.path.splitext(raw_name)[1].lower()
        name = raw_name[:120] or _("Fichier")
        if not data:
            raise UserError(_("Fichier vide."))
        if len(data) > MAX_FILE_BYTES:
            raise UserError(_(
                "Le fichier « %(name)s » est trop lourd (%(max)s Mo au plus).",
                name=name, max=MAX_FILE_BYTES // (1024 * 1024)))
        guessed = guess_mimetype(data, default='application/octet-stream')
        if (guessed in FORBIDDEN_MIMETYPES or mimetype in FORBIDDEN_MIMETYPES
                or extension in FORBIDDEN_EXTENSIONS):
            raise UserError(_(
                "Le fichier « %(name)s » n'est pas accepté : les images SVG, pages HTML et "
                "scripts ne peuvent pas être envoyés. Envoyez une photo (JPEG, PNG, WebP) ou "
                "un document.", name=name))
        if guessed in CLEANED_IMAGES and self._smd_image_needs_cleaning(data):
            try:
                data = self._smd_clean_image(data, CLEANED_IMAGES[guessed])
            except UserError as e:
                raise UserError(_(
                    "Le fichier « %(name)s » est illisible comme image.", name=name)) from e
        return name, data, guessed

    @api.model
    def _smd_clean_image(self, data, image_format):
        """Photo redressée (orientation EXIF), réduite à 4096 px, réenregistrée sans métadonnées."""
        try:
            with Image.open(io.BytesIO(data)) as source:
                image = ImageOps.exif_transpose(source)
                image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
                if image_format == 'JPEG' and image.mode not in ('RGB', 'L'):
                    image = image.convert('RGB')
                # Pillow réécrit certaines clés de ``image.info`` à la sauvegarde même sans les
                # passer en paramètre (le commentaire JPEG, segment COM, par exemple) : on retire
                # tout ce qui n'est pas structurel avant d'enregistrer.
                for key in [k for k in image.info if k not in STRUCTURAL_IMAGE_INFO]:
                    image.info.pop(key, None)
                out = io.BytesIO()
                # Sans « exif=… » ni « pnginfo=… » : aucune métadonnée n'est recopiée.
                image.save(out, image_format, **({'quality': 90} if image_format in ('JPEG', 'WEBP') else {}))
                return out.getvalue()
        except (OSError, ValueError, Image.DecompressionBombError) as e:
            raise UserError(_("Image illisible.")) from e

    @api.model
    def _smd_delete_after_rollback(self, attachment_ids):
        """Supprime pour de bon des pièces jointes refusées, dans un curseur neuf.

        Appelée au moment où la transaction qui a refusé l'envoi est annulée : un ``unlink`` fait
        dans cette transaction serait annulé avec elle (la ligne reviendrait), donc on repasse
        après le rollback — même mécanique que le journal des appareils d'Odoo. Le fichier du
        filestore part avec la ligne.
        """
        with self.env.registry.cursor() as cr:
            self.env(cr=cr)['ir.attachment'].sudo().browse(attachment_ids).exists().unlink()

    # ── URLs du portail, pour le client Discuss (OWL) ────────────────────────
    # Jamais /web/image : la pièce jointe d'un canal privé n'est servie qu'au membre de la
    # conversation, par une route qui vérifie l'appartenance (404 sinon).

    def _smd_store_attachment_url(self):
        self.ensure_one()
        if self.res_model != 'discuss.channel' or not self.res_id:
            return False
        return '/my/messages/attachment/%d' % self.id

    def _smd_store_attachment_thumb_url(self):
        self.ensure_one()
        if not self._smd_store_attachment_url() or not self._smd_is_image():
            return False
        return '/my/messages/attachment/%d?thumb=1' % self.id

    def _store_attachment_fields(self, res, **kwargs):
        super()._store_attachment_fields(res, **kwargs)
        res.attr('smd_url', lambda a: a._smd_store_attachment_url())
        res.attr('smd_thumb_url', lambda a: a._smd_store_attachment_thumb_url())
