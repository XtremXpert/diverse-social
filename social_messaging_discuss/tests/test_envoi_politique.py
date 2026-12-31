"""Politique de fichiers à l'envoi : ce qu'un membre du portail peut déposer dans une conversation.

Le composeur OWL de Discuss (``/discuss/channel/<id>``) passe par la route native d'Odoo
``/mail/attachment/upload`` puis poste le message avec ``attachment_ids``. Les deux voies
appliquent la politique unique de ``social_messaging_discuss`` (celle de l'application mobile) :

* SVG, HTML, XHTML, JS et XML refusés par type **et** par extension ;
* photos JPEG/PNG/WebP réécrites sans métadonnées (position GPS, appareil), 4096 px au plus ;
* 15 Mo au plus ;
* rien n'est stocké pour un fichier refusé (ni pièce jointe, ni fichier dans le filestore).

Les envois des utilisateurs internes et des canaux d'équipe restent ceux d'Odoo.
"""
import io
import json
import os

from PIL import Image, PngImagePlugin

from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

PASSWORD = 'EnvoiPolicy1!'
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
HTML = b'<!DOCTYPE html><html><body><script>alert(1)</script></body></html>'
JS = b'fetch("/web/session/get_session_info").then(r => r.json());'
XML = b'<?xml version="1.0"?><racine><x>1</x></racine>'


def _photo(size=(800, 600), with_exif=False):
    """JPEG comme celui d'un téléphone : photo couchée (orientation EXIF 6) avec une position GPS."""
    image = Image.new('RGB', size, (200, 30, 60))
    out = io.BytesIO()
    if with_exif:
        exif = Image.Exif()
        exif[0x0112] = 6  # Orientation : à tourner de 90°
        exif[0x8825] = {1: 'N', 2: (45.0, 30.0, 0.0), 3: 'W', 4: (73.0, 34.0, 0.0)}  # GPSInfo
        image.save(out, 'JPEG', exif=exif)
    else:
        image.save(out, 'JPEG')
    return out.getvalue()


def _png(size=(400, 300), with_text=False):
    """PNG comme celui d'un logiciel de capture : chunks texte (auteur, commentaire, logiciel)."""
    image = Image.new('RGB', size, (30, 120, 200))
    out = io.BytesIO()
    if with_text:
        info = PngImagePlugin.PngInfo()
        info.add_text('Author', 'Jean Tremblay')
        info.add_text('Comment', 'photo prise chez moi, 123 rue Saint-Denis')
        info.add_text('Software', 'StudioPhoto 9')
        image.save(out, 'PNG', pnginfo=info)
    else:
        image.save(out, 'PNG')
    return out.getvalue()


@tagged('social_messaging_discuss', 'attachments', 'post_install', '-at_install')
class TestPolitiqueFichier(TransactionCase):
    """La politique unique elle-même (``ir.attachment._smd_check_file``) : un seul endroit décide."""

    def test_photo_avec_gps_est_reecrite_sans_metadonnees(self):
        data = _photo(with_exif=True)
        self.assertIn(b'Exif', data[:400], "la photo de départ porte bien ses métadonnées")
        name, cleaned, mimetype = self.env['ir.attachment']._smd_check_file('IMG_0001.jpg', data)
        self.assertEqual((name, mimetype), ('IMG_0001.jpg', 'image/jpeg'))
        self.assertNotIn(b'Exif', cleaned[:400], "métadonnées EXIF retirées")
        with Image.open(io.BytesIO(cleaned)) as image:
            self.assertEqual(image.size, (600, 800), "redressée d'après l'orientation EXIF")
            self.assertNotIn(0x8825, image.getexif(), "aucune position GPS")

    def test_photo_trop_grande_est_reduite_a_4096_px(self):
        _name, cleaned, mimetype = self.env['ir.attachment']._smd_check_file(
            'panorama.jpg', _photo((5000, 120)))
        self.assertEqual(mimetype, 'image/jpeg')
        with Image.open(io.BytesIO(cleaned)) as image:
            self.assertEqual(max(image.size), 4096)

    def test_photo_deja_conforme_n_est_pas_reecodee(self):
        data = _photo()
        _name, kept, mimetype = self.env['ir.attachment']._smd_check_file('plage.jpg', data)
        self.assertEqual((kept, mimetype), (data, 'image/jpeg'),
                         "une photo sans métadonnées et à la bonne taille n'est pas réencodée")

    def test_png_avec_metadonnees_texte_est_reecrite_sans_metadonnees(self):
        """Un PNG porte ses métadonnées en chunks texte (Author, Comment, Software…), pas en EXIF :
        la réécriture doit les retirer comme celles d'un JPEG."""
        data = _png(with_text=True)
        self.assertIn(b'Jean Tremblay', data, "le PNG de départ porte bien ses métadonnées")
        name, cleaned, mimetype = self.env['ir.attachment']._smd_check_file('capture.png', data)
        self.assertEqual((name, mimetype), ('capture.png', 'image/png'))
        for marque in (b'Jean Tremblay', b'123 rue Saint-Denis', b'StudioPhoto', b'tEXt', b'iTXt'):
            self.assertNotIn(marque, cleaned, "métadonnées PNG retirées")
        with Image.open(io.BytesIO(cleaned)) as image:
            self.assertEqual(image.size, (400, 300))

    def test_png_sans_metadonnees_n_est_pas_reecode(self):
        data = _png()
        _name, kept, mimetype = self.env['ir.attachment']._smd_check_file('capture.png', data)
        self.assertEqual((kept, mimetype), (data, 'image/png'),
                         "un PNG sans métadonnées et à la bonne taille n'est pas réencodé")

    def test_photo_avec_commentaire_jpeg_est_reecrite(self):
        """Le commentaire JPEG (segment COM) est une métadonnée : Pillow le réécrit à la
        sauvegarde depuis ``image.info`` s'il n'est pas retiré — il doit disparaître, et la photo
        nettoyée ne doit plus être réencodée (idempotence)."""
        image = Image.new('RGB', (120, 80), (10, 10, 10))
        out = io.BytesIO()
        image.save(out, 'JPEG', comment=b'secret-comment')
        data = out.getvalue()
        self.assertIn(b'secret-comment', data)
        _name, cleaned, mimetype = self.env['ir.attachment']._smd_check_file('photo.jpg', data)
        self.assertEqual(mimetype, 'image/jpeg')
        self.assertNotIn(b'secret-comment', cleaned, "commentaire JPEG retiré des octets")
        _n, again, _m = self.env['ir.attachment']._smd_check_file('photo.jpg', cleaned)
        self.assertEqual(again, cleaned, "photo nettoyée : pas de second réencodage")

    def test_formats_interdits_refuses_par_type_et_par_extension(self):
        cases = [
            ('collage.svg', SVG),               # type image/svg+xml
            ('page.html', HTML),                # type text/html
            ('app.js', JS),                     # type javascript et extension
            ('flux.xml', XML),                  # type XML et extension
            ('collage.png', SVG),               # SVG renommé en image
            ('notes.txt', HTML),                # page HTML renommée en texte
            ('page.html', b'juste du texte'),   # extension interdite malgré un contenu banal
            ('courrier.xhtml', b'<html><body>x</body></html>'),
        ]
        for name, data in cases:
            with self.subTest(name=name):
                with self.assertRaises(UserError) as ctx:
                    self.env['ir.attachment']._smd_check_file(name, data)
                self.assertIn("n'est pas accepté", str(ctx.exception))

    def test_fichier_de_plus_de_15_mo_refuse(self):
        with self.assertRaises(UserError) as ctx:
            self.env['ir.attachment']._smd_check_file('gros.bin', b'0' * (15 * 1024 * 1024 + 1))
        self.assertIn('Mo au plus', str(ctx.exception))

    def test_photo_normale_et_document_acceptes(self):
        name, data, mimetype = self.env['ir.attachment']._smd_check_file('plage.jpg', _photo())
        self.assertEqual((name, mimetype), ('plage.jpg', 'image/jpeg'))
        self.assertTrue(data)
        pdf = b'%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n'
        self.assertEqual(self.env['ir.attachment']._smd_check_file('menu.pdf', pdf),
                         ('menu.pdf', pdf, 'application/pdf'), "un document passe tel quel")


@tagged('social_messaging_discuss', 'attachments', 'post_install', '-at_install')
class TestEnvoiFichiersBase(HttpCase):
    """Fixture : deux membres du portail dans une conversation à deux, un membre du site."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.a, cls.b, cls.c = (
            new_test_user(cls.env, login=login, password=PASSWORD,
                          groups='base.group_portal,social_base.group_social_user')
            for login in ('envoi_a', 'envoi_b', 'envoi_c'))
        cls.staff = new_test_user(cls.env, login='envoi_staff', password=PASSWORD,
                                  groups='base.group_user,social_base.group_social_user')
        cls.chat = cls.env['discuss.channel'].with_user(cls.a).sudo()._get_or_create_chat(
            [cls.b.partner_id.id])
        # Une conversation de groupe (type group) : le membre du portail y côtoie un interne.
        cls.groupe = cls.env['discuss.channel'].sudo().create({
            'name': 'Randonnée', 'channel_type': 'group',
        })
        cls.groupe.sudo()._add_members(
            partners=cls.a.partner_id | cls.staff.partner_id, post_joined_message=False)

    # ── Outils ──────────────────────────────────────────────────────────────

    def _upload(self, data, name, mimetype, login='envoi_a', thread=None, is_pending=True):
        """Comme le composeur OWL : POST /mail/attachment/upload (multipart)."""
        thread = thread or self.chat
        self.authenticate(login, PASSWORD)
        with mute_logger('odoo.http'):
            res = self.url_open(
                '/mail/attachment/upload',
                data={
                    'csrf_token': self.csrf_token(),
                    'is_pending': 'true' if is_pending else 'false',
                    'thread_id': thread.id,
                    'thread_model': thread._name,
                },
                files={'ufile': (name, data, mimetype)},
            )
        self.assertEqual(res.status_code, 200, res.text)
        return json.loads(res.content.decode())

    def _post(self, post_data, login='envoi_a', thread=None):
        """Comme le composeur OWL : POST /mail/message/post (JSON-RPC) ; rend la réponse brute."""
        thread = thread or self.chat
        self.authenticate(login, PASSWORD)
        with mute_logger('odoo.http'):
            res = self.url_open(
                '/mail/message/post',
                json={
                    'jsonrpc': '2.0', 'method': 'call', 'id': 1,
                    'params': {
                        'thread_model': 'discuss.channel',
                        'thread_id': thread.id,
                        'post_data': post_data,
                    },
                },
            )
        self.assertEqual(res.status_code, 200, res.text)
        return json.loads(res.content.decode())

    def _filestore_files(self):
        """Fichiers réellement présents dans le filestore de cette base."""
        root = self.env['ir.attachment']._filestore()
        found = set()
        for dirpath, _dirnames, filenames in os.walk(root):
            for filename in filenames:
                found.add(os.path.relpath(os.path.join(dirpath, filename), root))
        return found

    def _attachment(self, attachment_id):
        return self.env['ir.attachment'].sudo().browse(attachment_id)


class TestUploadPortail(TestEnvoiFichiersBase):
    """La route native /mail/attachment/upload, pour un membre du portail dans une conversation."""

    def test_formats_interdits_refuses_et_rien_n_est_stocke(self):
        rows_before = self.env['ir.attachment'].sudo().search([]).ids
        files_before = self._filestore_files()
        postes = [
            ('collage.svg', SVG, 'image/svg+xml'),
            ('page.html', HTML, 'text/html'),
            ('app.js', JS, 'application/javascript'),
            ('flux.xml', XML, 'text/xml'),
            ('collage.png', SVG, 'image/svg+xml'),   # le type annoncé ne fait pas foi
            ('notes.txt', HTML, 'text/plain'),       # page HTML renommée
        ]
        for name, data, mimetype in postes:
            with self.subTest(name=name):
                body = self._upload(data, name, mimetype)
                self.assertNotIn('data', body, "%s a été accepté" % name)
                # Le service de téléversement de Discuss fait notification.add(response.error) :
                # une chaîne (comme la route native), pas un objet affiché « [object Object] ».
                self.assertIsInstance(body.get('error'), str,
                                      "la forme d'erreur attendue par le composeur est une chaîne")
                self.assertIn("n'est pas accepté", body['error'], body)
        self.assertEqual(self.env['ir.attachment'].sudo().search([]).ids, rows_before,
                         "aucune pièce jointe créée pour un fichier refusé")
        self.assertEqual(self._filestore_files(), files_before,
                         "aucun fichier dans le filestore après un refus")

    def test_fichier_de_plus_de_15_mo_refuse(self):
        body = self._upload(b'0' * (15 * 1024 * 1024 + 1), 'gros.bin', 'application/octet-stream')
        self.assertNotIn('data', body)
        self.assertIsInstance(body.get('error'), str, body)
        self.assertIn('Mo au plus', body['error'], body)
        self.assertFalse(self.env['ir.attachment'].sudo().search([('name', '=', 'gros.bin')]))

    def test_photo_avec_position_gps_stockee_sans_exif(self):
        data = _photo(with_exif=True)
        self.assertIn(b'Exif', data[:400])
        body = self._upload(data, 'IMG_0001.jpg', 'image/jpeg')
        attachment = self._attachment(body['data']['attachment_id'])
        self.assertEqual(attachment.mimetype, 'image/jpeg')
        stored = bytes(attachment.raw)
        self.assertNotIn(b'Exif', stored[:400], "métadonnées EXIF retirées avant stockage")
        with Image.open(io.BytesIO(stored)) as image:
            self.assertEqual(image.size, (600, 800), "redressée d'après l'orientation EXIF")
            self.assertNotIn(0x8825, image.getexif(), "aucune position GPS")

    def test_png_avec_metadonnees_texte_televerse_sans_metadonnees(self):
        """Le PNG déposé dans le composeur par un membre est stocké sans ses chunks texte."""
        body = self._upload(_png(with_text=True), 'capture.png', 'image/png')
        attachment = self._attachment(body['data']['attachment_id'])
        self.assertEqual(attachment.mimetype, 'image/png')
        stored = bytes(attachment.raw)
        self.assertNotIn(b'Jean Tremblay', stored)
        self.assertNotIn(b'tEXt', stored)

    def test_photo_de_plus_de_4096_px_reduite(self):
        body = self._upload(_photo((5000, 120)), 'panorama.jpg', 'image/jpeg')
        attachment = self._attachment(body['data']['attachment_id'])
        with Image.open(io.BytesIO(bytes(attachment.raw))) as image:
            self.assertLessEqual(max(image.size), 4096)

    def test_photo_normale_acceptee(self):
        body = self._upload(_photo(), 'plage.jpg', 'image/jpeg')
        attachment = self._attachment(body['data']['attachment_id'])
        self.assertEqual(attachment.name, 'plage.jpg')
        self.assertEqual(attachment.mimetype, 'image/jpeg')
        with Image.open(io.BytesIO(bytes(attachment.raw))) as image:
            self.assertEqual(image.size, (800, 600))

    def test_piece_jointe_du_composeur_est_liee_au_message_poste(self):
        """Le parcours normal du composeur reste entier : téléverser, puis poster."""
        body = self._upload(_photo(), 'plage.jpg', 'image/jpeg')
        attachment = self._attachment(body['data']['attachment_id'])
        posted = self._post({
            'body': '<p>voici la plage</p>',
            'attachment_ids': [attachment.id],
            'attachment_tokens': [attachment._get_ownership_token()],
        })
        self.assertIn('result', posted, posted)
        message = self.env['mail.message'].sudo().browse(posted['result']['message_id'])
        self.assertIn(attachment, message.attachment_ids)
        self.assertEqual(attachment.res_model, 'discuss.channel')
        self.assertEqual(attachment.res_id, self.chat.id)
        # L'autre membre la télécharge par la route du portail (l'original stocké, sans EXIF).
        self.authenticate('envoi_b', PASSWORD)
        got = self.url_open('/my/messages/attachment/%s' % attachment.id)
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.content, bytes(attachment.raw))

    def test_envoyeur_interne_inchange(self):
        """Le backoffice Discuss n'est pas touché : un utilisateur interne envoie son SVG."""
        body = self._upload(SVG, 'collage.svg', 'image/svg+xml', login='envoi_staff', thread=self.groupe)
        self.assertIn('data', body, body)
        attachment = self._attachment(body['data']['attachment_id'])
        self.assertEqual(bytes(attachment.raw), SVG, "le fichier de l'interne est stocké tel quel")
        posted = self._post({
            'body': '<p>maquette</p>',
            'attachment_ids': [attachment.id],
            'attachment_tokens': [attachment._get_ownership_token()],
        }, login='envoi_staff', thread=self.groupe)
        self.assertIn('result', posted, posted)

    def test_conversation_de_groupe_refuse_comme_une_conversation_a_deux(self):
        body = self._upload(SVG, 'collage.svg', 'image/svg+xml', thread=self.groupe)
        self.assertNotIn('data', body, body)
        self.assertIsInstance(body.get('error'), str, body)
        self.assertIn("n'est pas accepté", body['error'], body)

    def test_canal_dequipe_inchange(self):
        """Un canal d'équipe (channel) n'est pas une conversation : la politique du réseau n'y joue pas."""
        canal = self.env['discuss.channel'].sudo().create({
            'name': 'Équipe', 'channel_type': 'channel', 'group_public_id': False,
        })
        canal.sudo()._add_members(partners=self.a.partner_id, post_joined_message=False)
        body = self._upload(SVG, 'collage.svg', 'image/svg+xml', thread=canal, is_pending=False)
        self.assertIn('data', body, body)


class TestPostMessagePortail(TestEnvoiFichiersBase):
    """La seconde voie : /mail/message/post avec attachment_ids (pièce jointe fabriquée hors
    conversation, ou téléversée avant que la conversation ne soit connue)."""

    def _pending(self, name, data, mimetype=None):
        """Pièce jointe en attente, comme Odoo en crée lors d'un téléversement hors conversation."""
        vals = {
            'name': name, 'raw': data,
            'res_model': 'mail.compose.message', 'res_id': 0,
        }
        if mimetype:
            vals['mimetype'] = mimetype
        return self.env['ir.attachment'].with_user(self.a).sudo().create(vals)

    def test_piece_jointe_interdite_refusee_au_post_et_supprimee(self):
        attachment = self._pending('collage.svg', SVG)
        store_fname = attachment.store_fname
        self.assertTrue(store_fname, "le fichier est bien stocké avant l'essai")
        res = self._post({
            'body': '<p>regarde ce dessin</p>',
            'attachment_ids': [attachment.id],
            'attachment_tokens': [attachment._get_ownership_token()],
        })
        self.assertIn('error', res, res)
        self.assertIn("n'est pas accepté", res['error']['data']['message'])
        # Pas d'envoi partiel : rien n'est publié dans la conversation.
        self.assertFalse(self.env['mail.message'].sudo().search([
            ('model', '=', 'discuss.channel'), ('res_id', '=', self.chat.id),
            ('body', 'ilike', 'regarde ce dessin'),
        ]), "aucun message publié avec la pièce jointe refusée")
        self.env.invalidate_all()
        self.assertFalse(self.env['ir.attachment'].sudo().search([('id', '=', attachment.id)]),
                         "la pièce jointe refusée est supprimée (pas de ligne orpheline)")
        # Le fichier ne reste pas dans le filestore : soit la collecte l'a déjà pris, soit il est
        # marqué pour elle (liste de contrôle du filestore).
        full_path = self.env['ir.attachment']._full_path(store_fname)
        check_path = os.path.join(self.env['ir.attachment']._full_path('checklist'), store_fname)
        if os.path.exists(full_path):
            self.assertTrue(os.path.exists(check_path),
                            "le fichier refusé est marqué pour la collecte du filestore")

    def test_photo_interdite_renommee_refusee_au_post(self):
        # Type annoncé « image » mais contenu SVG : refusé par le contenu.
        attachment = self._pending('photo.jpg', SVG, mimetype='image/jpeg')
        res = self._post({
            'body': '<p>ma photo</p>',
            'attachment_ids': [attachment.id],
            'attachment_tokens': [attachment._get_ownership_token()],
        })
        self.assertIn('error', res, res)
        self.assertIn("n'est pas accepté", res['error']['data']['message'])
        self.env.invalidate_all()
        self.assertFalse(self.env['ir.attachment'].sudo().search([('id', '=', attachment.id)]))

    def test_photo_interdite_gps_est_reecrite_au_post(self):
        """Une photo en attente, téléversée hors conversation, est réécrite elle aussi au post."""
        attachment = self._pending('IMG_0002.jpg', _photo(with_exif=True), mimetype='image/jpeg')
        res = self._post({
            'body': '<p>notre randonnée</p>',
            'attachment_ids': [attachment.id],
            'attachment_tokens': [attachment._get_ownership_token()],
        })
        self.assertIn('result', res, res)
        self.env.invalidate_all()
        attachment.invalidate_recordset()
        stored = bytes(attachment.raw)
        self.assertNotIn(b'Exif', stored[:400], "EXIF retiré au moment du post")
        self.assertEqual(attachment.file_size, len(stored), "taille recalculée après réécriture")
        with Image.open(io.BytesIO(stored)) as image:
            self.assertEqual(image.size, (600, 800))
            self.assertNotIn(0x8825, image.getexif())

    def test_piece_jointe_attachments_texte_est_controlee(self):
        """`message_post(attachments=[(nom, contenu)])` accepte une **chaîne** (Odoo l'encode) :
        un membre ne doit pas contourner la politique en passant par cette liste."""
        channel = self.chat.with_user(self.a)
        rows = self.env['ir.attachment'].sudo().search([]).ids
        with self.assertRaises(UserError) as ctx:
            channel.message_post(body="<p>svg en chaîne</p>",
                                 attachments=[('collage.svg', SVG.decode())],
                                 message_type='comment', subtype_xmlid='mail.mt_comment')
        self.assertIn("n'est pas accepté", str(ctx.exception))
        self.assertEqual(self.env['ir.attachment'].sudo().search([]).ids, rows,
                         "aucune pièce jointe créée par le contournement")

    def test_piece_jointe_d_un_tiers_n_est_ni_controlee_ni_supprimee(self):
        """Un membre ne peut pas faire supprimer la pièce jointe de quelqu'un d'autre en la
        glissant dans son message : Odoo ne lie que les pièces jointes du membre, la politique
        ne doit donc ni la contrôler ni la supprimer."""
        autre = self.env['ir.attachment'].with_user(self.b).sudo().create({
            'name': 'collage.svg', 'raw': SVG,
            'res_model': 'mail.compose.message', 'res_id': 0,
        })
        res = self._post({
            'body': '<p>essai</p>',
            'attachment_ids': [autre.id],
            'attachment_tokens': [autre._get_ownership_token()],
        })
        self.assertIn('result', res, res)
        message = self.env['mail.message'].sudo().browse(res['result']['message_id'])
        self.assertFalse(message.attachment_ids, "la pièce jointe d'un tiers n'est pas liée")
        self.env.invalidate_all()
        self.assertTrue(self.env['ir.attachment'].sudo().search([('id', '=', autre.id)]),
                        "la pièce jointe du tiers est intacte")
        self.assertEqual(bytes(autre.raw), SVG)
