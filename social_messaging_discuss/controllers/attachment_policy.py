"""Pièces jointes téléversées par le composeur de Discuss : la route native /mail/attachment/upload.

Le composeur OWL du portail (``/discuss/channel/<id>``) ne passe pas par notre code : il
téléverse par la route d'Odoo. On la surcharge pour appliquer, aux seuls membres non internes et
dans une conversation (chat à deux ou groupe), la politique unique de ``social_messaging_discuss``
(``ir.attachment._smd_check_file`` — la même que l'application mobile) :

* SVG, HTML, XHTML, JS et XML refusés par type et par extension ;
* photos JPEG/PNG/WebP réécrites sans métadonnées ;
* 15 Mo au plus.

Un fichier refusé n'est **pas** créé (ni ligne, ni fichier dans le filestore). Le refus part dans
la forme d'erreur que le composeur sait afficher — ``{"error": {"message": …}}`` (celle du
dispatcher JSON-RPC, lue par le service de téléversement du web) : notification rouge avec la
raison, pièce jointe retirée du composeur, texte saisi conservé. Les utilisateurs internes
(backoffice Discuss) et les canaux qui ne sont pas des conversations (canal d'équipe, clavardage
en direct) passent directement par Odoo.
"""
import io
import json

from werkzeug.datastructures import FileStorage

from odoo.exceptions import UserError
from odoo.http import request

from odoo.addons.mail.controllers.attachment import AttachmentController
from odoo.addons.mail.tools.discuss import mail_route


class SmdAttachmentController(AttachmentController):

    @mail_route("/mail/attachment/upload", methods=["POST"], type="http", auth="public")
    def mail_attachment_upload(self, ufile, thread_id, thread_model, is_pending=False, **kwargs):
        # Même contrôle d'accès qu'Odoo avant tout : le fil visé est celui que le composeur nomme.
        thread = self._get_thread_with_access_for_post(thread_model, thread_id, **kwargs)
        if not thread or thread._name != 'discuss.channel' or not thread._smd_file_policy_applies():
            return super().mail_attachment_upload(
                ufile, thread_id, thread_model, is_pending=is_pending, **kwargs)
        Attachment = request.env['ir.attachment']
        try:
            name, data, mimetype = Attachment._smd_check_file(ufile.filename or '', ufile.read())
        except UserError as e:
            # Forme d'une erreur JSON-RPC attendue par le composeur (web file_upload_service) :
            # sans le sous-objet « message », le composeur n'afficherait que « An error occurred
            # while uploading. » — l'utilisateur doit lire pourquoi son fichier est refusé.
            return request.make_json_response({"error": {"message": str(e)}})
        cleaned = FileStorage(stream=io.BytesIO(data), filename=name, content_type=mimetype)
        response = super().mail_attachment_upload(
            cleaned, thread_id, thread_model, is_pending=is_pending, **kwargs)
        # Odoo déduit le type du nom du fichier (« photo.png » qui contient un JPEG sort en
        # image/png) : on impose celui du contenu, comme le fait l'application.
        try:
            attachment_id = json.loads(response.get_data())['data']['attachment_id']
        except (KeyError, TypeError, ValueError):
            return response
        attachment = Attachment.sudo().browse(attachment_id)
        if attachment.mimetype != mimetype:
            attachment.mimetype = mimetype
        return response
