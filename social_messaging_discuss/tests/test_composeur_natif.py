import json

from markupsafe import Markup

from odoo.tests import HttpCase, new_test_user, tagged

PASSWORD = 'NatifTest1!'
# Début d'un MP4/AAC (signature « ftyp ») : c'est ce que dépose l'application mobile.
M4A = b'\x00\x00\x00\x1cftypM4A \x00\x00\x00\x00M4A isomiso2' + b'\x00' * 64


@tagged('social_messaging_discuss', 'composer', 'post_install', '-at_install')
class TestComposeurNatif(HttpCase):
    """Ce que le portail reçoit de Discuss 20 sans une ligne de code de notre part :
    répondre en citation (``parent_id``) et lire un message vocal dans le fil.

    Ces tests fixent le comportement dont dépend le portail : si une version d'Odoo
    change ces contrats, la réponse en citation ou le lecteur vocal cassent — on veut
    le voir ici, pas en production.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.alice, cls.bob, cls.carol = (
            new_test_user(cls.env, login=login, password=PASSWORD,
                          groups='base.group_portal,social_base.group_social_user')
            for login in ('nat_alice', 'nat_bob', 'nat_carol')
        )
        cls.chat = cls.env['discuss.channel'].with_user(cls.alice).sudo()._get_or_create_chat(
            [cls.bob.partner_id.id])
        cls.message = cls.chat.with_user(cls.bob).sudo().message_post(
            body=Markup('<p>Le programme de samedi</p>'), message_type='comment',
            subtype_xmlid='mail.mt_comment')

    def _post(self, thread, payload):
        """POST /mail/message/post, exactement comme le composeur OWL du portail."""
        res = self.url_open(
            '/mail/message/post',
            data=json.dumps({'params': {
                'thread_model': thread._name, 'thread_id': thread.id, 'post_data': payload,
            }}),
            headers={'Content-Type': 'application/json'},
        )
        return res

    # ── Répondre en citation ────────────────────────────────────────────────

    def test_reply_carries_the_parent_message(self):
        self.authenticate('nat_alice', PASSWORD)
        res = self._post(self.chat, {
            'body': '<p>Oui, je viens</p>', 'message_type': 'comment',
            'subtype_xmlid': 'mail.mt_comment', 'parent_id': self.message.id,
        })
        self.assertEqual(res.status_code, 200, res.text[:300])
        payload = res.json()['result']
        reply = self.env['mail.message'].sudo().browse(payload['message_id'])
        self.assertEqual(reply.parent_id, self.message, "le fil de réponse natif : parent_id")
        self.assertEqual(reply.model, 'discuss.channel')
        self.assertEqual(reply.res_id, self.chat.id)

    def test_reply_without_parent_is_a_plain_message(self):
        self.authenticate('nat_alice', PASSWORD)
        res = self._post(self.chat, {
            'body': '<p>Message simple</p>', 'message_type': 'comment',
            'subtype_xmlid': 'mail.mt_comment',
        })
        self.assertEqual(res.status_code, 200, res.text[:300])
        sent = self.env['mail.message'].sudo().browse(res.json()['result']['message_id'])
        self.assertFalse(sent.parent_id)

    def test_reply_is_refused_to_a_non_member(self):
        self.authenticate('nat_carol', PASSWORD)
        res = self._post(self.chat, {
            'body': '<p>intrus</p>', 'message_type': 'comment',
            'subtype_xmlid': 'mail.mt_comment', 'parent_id': self.message.id,
        })
        payload = res.json()
        self.assertFalse(payload.get('result', {}).get('message_id'),
                         "une non-membre ne répond pas dans la conversation : %s" % payload)
        self.assertFalse(self.env['mail.message'].sudo().search([
            ('body', 'ilike', 'intrus'), ('model', '=', 'discuss.channel'),
            ('res_id', '=', self.chat.id)]))

    # ── Aperçu des messages vocaux ──────────────────────────────────────────

    def _post_voice(self):
        """Message vocal de l'application : .m4a, type audio/mp4, marqué « vocal »."""
        attachment = self.env['ir.attachment'].with_user(self.bob).sudo().create({
            'name': 'vocal.m4a', 'raw': M4A, 'mimetype': 'audio/mp4',
            'res_model': 'discuss.channel', 'res_id': self.chat.id,
        })
        message = self.chat.with_user(self.bob).sudo().message_post(
            body='', message_type='comment', subtype_xmlid='mail.mt_comment')
        message.sudo().attachment_ids = [(6, 0, attachment.ids)]
        attachment.sudo()._set_voice_metadata()
        self.voice_message = message
        return attachment

    def test_voice_message_is_sent_to_the_client_as_a_voice(self):
        from odoo.addons.mail.tools.discuss import Store
        attachment = self._post_voice()
        store = Store()
        store.add(self.voice_message, '_store_message_fields')
        rows = store._build_result().get('ir.attachment', [])
        row = next(a for a in rows if a['id'] == attachment.id)
        self.assertTrue(row.get('voice_ids'), "voice_ids non vide → le client Discuss montre le lecteur vocal")
        self.assertEqual(row['mimetype'], 'audio/mp4')

    def test_member_can_read_the_voice_file_through_the_discuss_route(self):
        attachment = self._post_voice()
        self.authenticate('nat_alice', PASSWORD)
        res = self.url_open('/web/content/%s?access_token=%s' % (
            attachment.id, attachment._get_raw_access_token()))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers['Content-Type'], 'audio/mp4')
        self.assertEqual(res.content, M4A)

    def test_outsider_does_not_get_the_voice_file(self):
        attachment = self._post_voice()
        self.authenticate('nat_carol', PASSWORD)
        # Sans le jeton de la pièce jointe, la route ne sert rien : c'est le jeton,
        # remis aux seuls membres, qui autorise la lecture du fichier vocal.
        res = self.url_open('/web/content/%s' % attachment.id, allow_redirects=False)
        self.assertIn(res.status_code, (302, 303, 403, 404))
        self.assertNotIn(M4A, res.content)
