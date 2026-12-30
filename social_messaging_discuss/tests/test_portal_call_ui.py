"""Lecteur d'appel vidéo du portail (/my/messages) : ce que la page doit porter.

Le média lui-même (SfuClient, tuiles vidéo) se vérifie dans le navigateur ; ici on fixe le
contrat serveur de la page : un bouton « Appeler » par conversation dont on est membre
(jamais pour une conversation d'un autre), l'URL `/my/messages?call=<id>` que la sonnerie
envoie à l'appelé (200 pour un membre, 404 pour tout autre), et un lecteur qui ne prend
jamais `/web/image` pour les données de la conversation.
"""
from lxml import html as lxml_html

from odoo import Command
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, new_test_user, tagged

PASSWORD = 'CallUiTest1!'


@tagged('social_messaging_discuss', 'portal_call_ui', 'post_install', '-at_install')
class TestPortalCallReader(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.alice, cls.bob, cls.carol = (
            new_test_user(cls.env, login=login, password=PASSWORD,
                          groups='base.group_portal,social_base.group_social_user')
            for login in ('pc_alice', 'pc_bob', 'pc_carol'))
        Profile = cls.env['club_social_profile.profile'].sudo()
        for user, pseudo in ((cls.bob, 'Lutin Bleu'), (cls.carol, 'Fée Rouge')):
            profile = Profile.search([('user_id', '=', user.id)], limit=1)
            if profile:
                profile.write({'stealth_name': pseudo})
            else:
                Profile.create({'user_id': user.id, 'stealth_name': pseudo})
        cls.chat_ab = cls.env['discuss.channel'].with_user(cls.alice).sudo()._get_or_create_chat(
            [cls.bob.partner_id.id])
        cls.chat_ac = cls.env['discuss.channel'].with_user(cls.alice).sudo()._get_or_create_chat(
            [cls.carol.partner_id.id])
        cls.group = cls.env['discuss.channel'].sudo().create({
            'name': 'Sorties appel video',
            'channel_type': 'group',
            'channel_member_ids': [
                Command.create({'partner_id': cls.alice.partner_id.id}),
                Command.create({'partner_id': cls.bob.partner_id.id}),
            ],
        })

    def _page(self, user, url='/my/messages', status=200, allow_redirects=True):
        self.authenticate(user.login, PASSWORD)
        res = self.url_open(url, allow_redirects=allow_redirects)
        self.assertEqual(res.status_code, status,
                         "%s → %s attendu %s" % (url, res.status_code, status))
        return res.text

    def _buttons(self, html):
        doc = lxml_html.fromstring(html)
        return doc.xpath('//button[@data-o-smd-call-start]')

    def _source(self, *parts):
        path = '/'.join((get_module_path('social_messaging_discuss'),) + parts)
        with open(path, encoding='utf-8') as handle:
            return handle.read()

    # ── Bouton d'appel par conversation ────────────────────────────────────────

    def test_conversation_row_offers_a_call_button_with_channel_id(self):
        html = self._page(self.alice)
        buttons = self._buttons(html)
        by_channel = {btn.get('data-channel-id'): btn for btn in buttons}
        self.assertIn(str(self.chat_ab.id), by_channel,
                      "la conversation avec Lutin Bleu porte un bouton « Appeler »")
        self.assertIn(str(self.chat_ac.id), by_channel)
        self.assertIn('Appeler', by_channel[str(self.chat_ab.id)].text_content())

    def test_group_conversation_also_offers_the_call_button(self):
        html = self._page(self.alice)
        channels = [btn.get('data-channel-id') for btn in self._buttons(html)]
        self.assertIn(str(self.group.id), channels,
                      "une conversation de groupe s'appelle aussi (même règle que le serveur)")

    def test_call_button_is_not_inside_the_discuss_link(self):
        # Le clic ne doit jamais ouvrir /discuss/channel : le bouton n'est donc pas dans le lien.
        html = self._page(self.alice)
        for btn in self._buttons(html):
            self.assertEqual(btn.get('type'), 'button')
            self.assertFalse(btn.xpath('ancestor::a'),
                             "un bouton d'appel dans un <a href=\"/discuss/channel/…\"> naviguerait")

    def test_no_call_button_for_a_conversation_the_user_is_not_in(self):
        html = self._page(self.carol)
        channels = [btn.get('data-channel-id') for btn in self._buttons(html)]
        self.assertNotIn(str(self.chat_ab.id), channels,
                         "Carol n'est pas membre du chat Alice-Bob : aucun bouton d'appel")
        self.assertNotIn(str(self.group.id), channels)

    # ── /my/messages?call=<id> : le room_url de la sonnerie ───────────────────

    def test_call_url_opens_the_page_for_a_member(self):
        html = self._page(self.alice, '/my/messages?call=%s' % self.chat_ab.id)
        doc = lxml_html.fromstring(html)
        root = doc.xpath('//*[@data-o-smd-call-root]')
        self.assertEqual(len(root), 1, "la page porte le lecteur d'appel")
        self.assertEqual(root[0].get('data-auto-call-channel'), str(self.chat_ab.id),
                         "l'appel de l'URL démarre tout seul à l'ouverture")

    def test_call_url_does_not_open_for_a_non_member(self):
        self.authenticate(self.carol.login, PASSWORD)
        res = self.url_open('/my/messages?call=%s' % self.chat_ab.id, allow_redirects=False)
        self.assertEqual(res.status_code, 404,
                         "un non-membre ne reçoit pas la page avec l'appel ouvert")
        self.assertNotIn('Lutin Bleu', res.text, "le 404 ne dit rien de la conversation")

    def test_call_url_answers_404_for_an_unknown_channel(self):
        self.authenticate(self.alice.login, PASSWORD)
        for channel_id in ('999999999', 'abc', '-1'):
            res = self.url_open('/my/messages?call=%s' % channel_id, allow_redirects=False)
            self.assertEqual(res.status_code, 404, channel_id)

    def test_page_without_call_param_does_not_autostart(self):
        html = self._page(self.alice)
        doc = lxml_html.fromstring(html)
        root = doc.xpath('//*[@data-o-smd-call-root]')[0]
        self.assertFalse(root.get('data-auto-call-channel'))

    # ── Lecteur : tuiles, boutons, jamais /web/image ───────────────────────────

    def test_overlay_carries_local_and_remote_tiles_and_controls(self):
        doc = lxml_html.fromstring(self._page(self.alice))
        overlay = doc.xpath('//*[@data-o-smd-call-overlay]')
        self.assertEqual(len(overlay), 1)
        local = doc.xpath('//video[@id="o_smd_call_local"]')[0]
        remote = doc.xpath('//video[@id="o_smd_call_remote"]')[0]
        self.assertIn('autoplay', local.attrib)
        self.assertIn('playsinline', local.attrib)
        self.assertIn('muted', local.attrib, "la tuile locale est muette, sinon on s'entend en écho")
        self.assertIn('autoplay', remote.attrib)
        self.assertNotIn('muted', remote.attrib, "la tuile distante doit s'entendre")
        actions = doc.xpath('//button[@data-o-smd-call-action]')
        self.assertEqual(sorted(btn.get('data-o-smd-call-action') for btn in actions),
                         ['camera', 'hangup', 'mute'])

    def test_call_reader_never_uses_web_image(self):
        # Le lecteur réutilise l'URL d'avatar déjà rendue par la liste des conversations ;
        # il ne fabrique jamais d'URL /web/image pour une donnée de la conversation.
        script = self._source('static', 'src', 'js', 'portal_call.js')
        self.assertNotIn('/web/image', script)
        self.assertIn('getUserMedia', script)
        self.assertIn('mail.assets_odoo_sfu', script, "le moteur média est celui d'Odoo (SfuClient)")
        template = self._source('views', 'portal_chats.xml')
        reader = template[template.index('o_smd_call_root'):]
        self.assertNotIn('/web/image', reader)

    def test_call_reader_keeps_the_session_alive_and_leaves(self):
        script = self._source('static', 'src', 'js', 'portal_call.js')
        self.assertIn('/call/ping', script)
        self.assertIn('/call/leave', script)
        self.assertIn('sendBeacon', script, "la fermeture de l'onglet libère la session")
        self.assertIn('getUserMedia', script,
                      "caméra et micro demandés avant le join (prouvé dans le navigateur)")

    def test_portal_ring_declines_through_the_portal_route(self):
        ring = self._source('..', 'social_calling', 'static', 'src', 'js', 'incoming_call.js')
        self.assertIn('/call/decline', ring,
                      "refuser un appel du portail passe par la route du portail")
        self.assertIn('/mail/rtc/channel/leave_call', ring,
                      "le refus Discuss reste sur sa route (pas de régression)")
