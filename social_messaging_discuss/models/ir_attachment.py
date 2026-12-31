"""Pièces jointes des conversations (photos et fichiers) : la politique commune au site et à
l'application mobile — formats acceptés, réécriture des photos, miniature, contrôle d'accès.

Le module ``social_mobile_chat`` (API de l'application) ne définit plus sa propre politique : il
appelle celle-ci, comme le portail et le client Discuss.
"""
import io

from PIL import Image, ImageOps

from odoo import _, api, models
from odoo.exceptions import UserError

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
    def _smd_clean_image(self, data, image_format):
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
