import io

from PIL import Image

from odoo import Command
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

PASSWORD = 'AttachTest1!'


def _photo(size=(800, 600)):
    out = io.BytesIO()
    Image.new('RGB', size, (200, 30, 60)).save(out, 'JPEG')
    return out.getvalue()


def _pdf():
    return b'%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n'


@tagged('social_messaging_discuss', 'attachments', 'post_install', '-at_install')
class TestDiscussAttachmentsBase(HttpCase):
    """Pièces jointes d'une conversation (photos et fichiers) : le membre les voit
    dans le fil, un tiers ne les obtient jamais."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.a, cls.b, cls.c, cls.staff = (
            new_test_user(cls.env, login=login, password=PASSWORD,
                          groups='base.group_portal,social_base.group_social_user')
            for login in ('att_a', 'att_b', 'att_c', 'att_staff')
        )
        Channel = cls.env['discuss.channel']
        # A parle à B et à C : C est membre d'une autre conversation que A-B.
        cls.chat_ab = Channel.with_user(cls.a).sudo()._get_or_create_chat([cls.b.partner_id.id])
        cls.chat_ac = Channel.with_user(cls.a).sudo()._get_or_create_chat([cls.c.partner_id.id])
        # Une photo et un fichier dans le même message, comme le composeur de Discuss sur le site.
        cls.photo, cls.doc = cls._post(
            cls.chat_ab, cls.a,
            ('plage.jpg', _photo(), 'image/jpeg'),
            ('menu.pdf', _pdf(), 'application/pdf'))

    @classmethod
    def _post(cls, channel, author, *files, as_superuser=False):
        """Message avec pièces jointes, comme le composeur de Discuss sur le site."""
        Attachment = cls.env['ir.attachment'].sudo() if as_superuser \
            else cls.env['ir.attachment'].with_user(author).sudo()
        attachments = Attachment
        for name, data, mimetype in files:
            attachments |= Attachment.create({
                'name': name, 'raw': data, 'mimetype': mimetype,
                'res_model': 'discuss.channel', 'res_id': channel.id,
            })
        message = channel.with_user(author).sudo().message_post(
            body='', message_type='comment', subtype_xmlid='mail.mt_comment')
        message.sudo().attachment_ids = [Command.link(a.id) for a in attachments]
        return attachments

    def _get(self, login, path, **kw):
        self.authenticate(login, PASSWORD)
        return self.url_open(path, **kw)

    def _url(self, attachment, query=''):
        return '/my/messages/attachment/%s%s' % (attachment.id, query)


class TestPortalAttachmentAccess(TestDiscussAttachmentsBase):

    def test_member_gets_the_image_and_a_thumbnail(self):
        res = self._get('att_b', self._url(self.photo))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers['Content-Type'], 'image/jpeg')
        self.assertEqual(res.content, bytes(self.photo.raw), "l'original, tel quel")
        self.assertEqual(res.headers['Content-Disposition'], "inline; filename*=UTF-8''plage.jpg")
        self.assertEqual(res.headers['X-Content-Type-Options'], 'nosniff')
        self.assertIn('private', res.headers['Cache-Control'])

        thumb = self._get('att_b', self._url(self.photo, '?thumb=1'))
        self.assertEqual(thumb.status_code, 200)
        self.assertEqual(thumb.headers['Content-Type'], 'image/jpeg')
        with Image.open(io.BytesIO(thumb.content)) as image:
            self.assertEqual(image.format, 'JPEG')
            self.assertEqual(max(image.size), 512, "miniature de 512 px au plus")
            self.assertEqual(image.size, (512, 384))

    def test_member_gets_the_file_and_can_download_it(self):
        res = self._get('att_b', self._url(self.doc))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers['Content-Type'], 'application/pdf')
        self.assertEqual(res.content, _pdf())
        self.assertIn('inline;', res.headers['Content-Disposition'])
        # ?thumb=1 sur un fichier : l'original, pas de miniature.
        got = self._get('att_b', self._url(self.doc, '?thumb=1'))
        self.assertEqual(got.content, _pdf())
        self.assertEqual(got.headers['Content-Type'], 'application/pdf')
        # ?download=1 : le navigateur enregistre le fichier.
        dl = self._get('att_b', self._url(self.doc, '?download=1'))
        self.assertEqual(dl.status_code, 200)
        self.assertTrue(dl.headers['Content-Disposition'].startswith('attachment;'),
                        dl.headers['Content-Disposition'])
        self.assertIn('menu.pdf', dl.headers['Content-Disposition'])

    def test_outsider_gets_not_found(self):
        for login in ('att_c', 'att_staff'):
            for query in ('', '?thumb=1', '?download=1'):
                res = self._get(login, self._url(self.photo, query), allow_redirects=False)
                self.assertEqual(res.status_code, 404, "%s a obtenu la photo (%s)" % (login, query))
                self.assertNotIn(self.photo.raw, res.content)
        # C est bien membre d'une conversation avec A : la sienne ne donne pas accès
        # aux pièces jointes de la conversation A-B.
        self.assertTrue(self.chat_ac.channel_member_ids.partner_id.filtered(lambda p: p == self.c.partner_id))

    def test_anonymous_is_not_served_the_image(self):
        self.authenticate(None, None)
        res = self.url_open(self._url(self.photo), allow_redirects=False)
        self.assertIn(res.status_code, (302, 303, 401, 403, 404))
        self.assertNotIn(self.photo.raw, res.content)

    def test_attachment_of_a_non_member_never_matches_another_conversation(self):
        # Une pièce jointe de la conversation A-C reste introuvable pour B.
        other = self._post(self.chat_ac, self.a, ('prive.jpg', _photo((40, 30)), 'image/jpeg'))
        self.assertEqual(self._get('att_b', self._url(other), allow_redirects=False).status_code, 404)
        self.assertEqual(self._get('att_c', self._url(other)).status_code, 200,
                         "le membre de la conversation y a droit")

    def test_unknown_attachment_and_forged_attachments_are_not_found(self):
        self.authenticate('att_b', PASSWORD)
        self.assertEqual(self.url_open('/my/messages/attachment/999999999').status_code, 404)
        # Pièce jointe du canal mais jamais jointe à un message.
        orphan = self.env['ir.attachment'].sudo().create({
            'name': 'orpheline.jpg', 'raw': _photo((20, 20)), 'mimetype': 'image/jpeg',
            'res_model': 'discuss.channel', 'res_id': self.chat_ab.id,
        })
        self.assertEqual(self.url_open(self._url(orphan)).status_code, 404)
        # Pièce jointe d'un autre modèle : le chemin de la conversation ne la sert pas.
        other = self.env['ir.attachment'].sudo().create({
            'name': 'autre.jpg', 'raw': _photo((20, 20)), 'mimetype': 'image/jpeg',
            'res_model': 'res.partner', 'res_id': self.b.partner_id.id,
        })
        self.assertEqual(self.url_open(self._url(other)).status_code, 404)

    def test_dangerous_file_is_never_served_as_a_page(self):
        # Un SVG déposé par un membre est déjà neutralisé par Odoo (text/plain, le membre n'a pas
        # de droit sur les vues) ; un SVG déposé par un éditeur du site garde son type. Dans les
        # deux cas le portail ne l'affiche jamais dans la page.
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        site_svg = self._post(self.chat_ab, self.a, ('joli.svg', svg, 'image/svg+xml'))
        self.assertEqual(site_svg.mimetype, 'text/plain',
                         "Odoo neutralise déjà le type d'un SVG déposé par un membre")
        res = self._get('att_b', self._url(site_svg))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers['Content-Type'], 'text/plain')

        # Un SVG déposé par un éditeur du site garde son type en base (droits sur les vues).
        editor_svg = self._post(self.chat_ab, self.a, ('joli2.svg', svg, 'image/svg+xml'), as_superuser=True)
        self.assertEqual(editor_svg.mimetype, 'image/svg+xml')
        res = self._get('att_b', self._url(editor_svg))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers['Content-Type'], 'application/octet-stream',
                         "jamais image/svg+xml : le navigateur ne doit pas l'exécuter")
        self.assertTrue(res.headers['Content-Disposition'].startswith('attachment;'))
        thumb = self._get('att_b', self._url(editor_svg, '?thumb=1'))
        self.assertEqual(thumb.headers['Content-Type'], 'application/octet-stream')
        self.assertEqual(thumb.content, svg, "pas de miniature d'un SVG")
        # Une pièce jointe interdite n'est pas annoncée comme image par le client Discuss.
        self.assertFalse(editor_svg._smd_is_image())
        self.assertFalse(editor_svg._smd_store_attachment_thumb_url())


class TestPortalAttachmentList(TestDiscussAttachmentsBase):
    """La liste du portail (/my/messages) annonce la pièce jointe du dernier message :
    vignette de la photo, carte nom + taille + lien de téléchargement pour un fichier."""

    def test_portal_list_shows_the_thumbnail_and_the_file_card(self):
        self.authenticate('att_b', PASSWORD)
        html = self.url_open('/my/messages').text
        self.assertIn(self._url(self.photo, '?thumb=1'), html, "vignette de la photo")
        self.assertIn('/discuss/channel/%s' % self.chat_ab.id, html)
        self.assertIn('menu.pdf', html)
        self.assertIn(self._url(self.doc, '?download=1'), html, "lien de téléchargement")
        self.assertRegex(html, r'menu\.pdf[\s\S]*?\d+(?:\.\d+)?\s*(?:bytes|Kb|Ko|Mb|Mo)',
                         "la taille du fichier est affichée")

    def test_portal_list_does_not_show_an_outsider_attachment(self):
        self.authenticate('att_c', PASSWORD)
        html = self.url_open('/my/messages').text
        self.assertNotIn(self._url(self.photo, '?thumb=1'), html)


@tagged('social_messaging_discuss', 'attachments', 'post_install', '-at_install')
class TestAttachmentStoreFields(TransactionCase):
    """Le client Discuss (OWL) reçoit l'URL du portail pour les pièces jointes
    d'une conversation : jamais /web/image, qui refuse un canal privé."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bob = new_test_user(cls.env, login='smd_bob', password=PASSWORD,
                                groups='base.group_portal,social_base.group_social_user')
        cls.channel = cls.env['discuss.channel'].sudo()._get_or_create_chat([cls.bob.partner_id.id])
        cls.attachment = cls.env['ir.attachment'].sudo().create({
            'name': 'plage.jpg', 'raw': _photo((64, 48)), 'mimetype': 'image/jpeg',
            'res_model': 'discuss.channel', 'res_id': cls.channel.id,
        })
        message = cls.channel.sudo().message_post(
            body='', message_type='comment', subtype_xmlid='mail.mt_comment')
        message.sudo().attachment_ids = [Command.link(cls.attachment.id)]
        cls.message = message

    def _store_attachment(self):
        from odoo.addons.mail.tools.discuss import Store
        store = Store()
        store.add(self.message, '_store_message_fields')
        data = store._build_result()
        rows = [a for a in data.get('ir.attachment', []) if a['id'] == self.attachment.id]
        self.assertEqual(len(rows), 1, data.get('ir.attachment'))
        return rows[0]

    def test_store_carries_the_portal_url_and_thumbnail(self):
        row = self._store_attachment()
        self.assertEqual(row['smd_url'], '/my/messages/attachment/%s' % self.attachment.id)
        self.assertEqual(row['smd_thumb_url'], '/my/messages/attachment/%s?thumb=1' % self.attachment.id)
        self.assertNotIn('/web/image', str(row.get('smd_url')))

    def test_store_has_no_portal_url_outside_a_conversation(self):
        other = self.env['ir.attachment'].sudo().create({
            'name': 'facture.pdf', 'raw': _pdf(), 'mimetype': 'application/pdf',
            'res_model': 'res.partner', 'res_id': self.bob.partner_id.id,
        })
        from odoo.addons.mail.tools.discuss import Store
        store = Store()
        store.add(other, '_store_attachment_fields')
        data = store._build_result()
        row = next(a for a in data['ir.attachment'] if a['id'] == other.id)
        self.assertFalse(row.get('smd_url'))
        self.assertFalse(row.get('smd_thumb_url'))

    def test_file_attachment_has_no_thumbnail_url(self):
        doc = self.env['ir.attachment'].sudo().create({
            'name': 'menu.pdf', 'raw': _pdf(), 'mimetype': 'application/pdf',
            'res_model': 'discuss.channel', 'res_id': self.channel.id,
        })
        self.assertEqual(doc._smd_store_attachment_url(), '/my/messages/attachment/%s' % doc.id)
        self.assertFalse(doc._smd_store_attachment_thumb_url())
