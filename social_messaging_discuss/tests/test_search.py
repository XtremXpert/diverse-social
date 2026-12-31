from markupsafe import Markup

from odoo.tests import HttpCase, new_test_user, tagged

PASSWORD = 'SearchTest1!'


@tagged('social_messaging_discuss', 'search', 'post_install', '-at_install')
class TestPortalConversationSearch(HttpCase):
    """Recherche dans la messagerie du portail : filtrer les conversations par pseudonyme
    (!my/chats), et chercher dans le corps des messages d'une conversation."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.alice, cls.bob, cls.carol = (
            new_test_user(cls.env, login=login, password=PASSWORD,
                          groups='base.group_portal,social_base.group_social_user')
            for login in ('sch_alice', 'sch_bob', 'sch_carol')
        )
        # Pseudonymes : c'est ce que le portail affiche pour les autres membres.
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

    def _post(self, channel, author, text):
        return channel.with_user(author).sudo().message_post(
            body=Markup('<p>%s</p>') % text, message_type='comment',
            subtype_xmlid='mail.mt_comment')

    def test_chats_page_has_a_search_box(self):
        self.authenticate('sch_alice', PASSWORD)
        html = self.url_open('/my/chats').text
        self.assertIn('name="q"', html, "la liste doit porter une barre de recherche")
        self.assertIn('/my/chats', html)
        self.assertIn('/discuss/channel/%s' % self.chat_ab.id, html)

    def test_search_filters_conversations_by_pseudonym(self):
        self.authenticate('sch_alice', PASSWORD)
        html = self.url_open('/my/chats?q=lutin').text
        self.assertIn('/discuss/channel/%s' % self.chat_ab.id, html, "la conversation de Lutin Bleu reste")
        self.assertNotIn('/discuss/channel/%s' % self.chat_ac.id, html, "celle de Fée Rouge est filtrée")
        self.assertIn('Lutin Bleu', html)
        # le terme cherché est conservé dans le champ
        self.assertRegex(html, r'name="q"[^>]*value="lutin"')

    def test_search_is_case_insensitive(self):
        self.authenticate('sch_alice', PASSWORD)
        html = self.url_open('/my/chats?q=LUTIN').text
        self.assertIn('/discuss/channel/%s' % self.chat_ab.id, html)

    def test_search_without_match_says_no_conversation(self):
        self.authenticate('sch_alice', PASSWORD)
        html = self.url_open('/my/chats?q=zzzzintrouvable').text
        self.assertNotIn('/discuss/channel/%s' % self.chat_ab.id, html)
        self.assertNotIn('/discuss/channel/%s' % self.chat_ac.id, html)
        self.assertIn('Aucune conversation', html)

    def test_search_never_shows_a_conversation_of_another_member(self):
        # Le pseudonyme de Bob ne doit rien faire apparaître pour Carol.
        self.authenticate('sch_carol', PASSWORD)
        html = self.url_open('/my/chats?q=lutin').text
        self.assertNotIn('/discuss/channel/%s' % self.chat_ab.id, html)

    def test_conversation_row_offers_to_search_inside(self):
        self.authenticate('sch_alice', PASSWORD)
        html = self.url_open('/my/chats').text
        self.assertIn('/my/chats/%s/search' % self.chat_ab.id, html,
                      "un lien « rechercher dans cette conversation » par conversation")
        self.assertIn('Rechercher dans cette conversation', html)

    def test_search_inside_a_conversation_finds_the_message_body(self):
        self._post(self.chat_ab, self.bob, 'On va à la plage samedi, qui vient ?')
        self.authenticate('sch_alice', PASSWORD)
        res = self.url_open('/my/chats/%s/search?q=plage' % self.chat_ab.id)
        self.assertEqual(res.status_code, 200)
        html = res.text
        self.assertIn('On va à la <mark>plage</mark> samedi', html, "l'extrait est montré, le terme mis en évidence")
        self.assertIn('Lutin Bleu', html, "l'auteur du message est son pseudonyme")
        self.assertNotIn('sch_bob', html)

    def test_search_inside_a_conversation_ignores_case(self):
        self._post(self.chat_ab, self.bob, 'Rendez-vous à la plage')
        self.authenticate('sch_alice', PASSWORD)
        for term in ('PLAGE', 'Plage'):
            res = self.url_open('/my/chats/%s/search?q=%s' % (self.chat_ab.id, term))
            self.assertEqual(res.status_code, 200)
            self.assertIn('<mark>', res.text, term)

    def test_search_inside_a_conversation_never_shows_another_conversation(self):
        self._post(self.chat_ab, self.bob, 'secret du chat AB plage')
        self._post(self.chat_ac, self.carol, 'discussion ac seulement')
        self.authenticate('sch_carol', PASSWORD)
        # Carol n'est pas membre du chat A-B : la recherche y répond 404, sans dire qu'il existe.
        res = self.url_open('/my/chats/%s/search?q=plage' % self.chat_ab.id, allow_redirects=False)
        self.assertEqual(res.status_code, 404)
        self.assertNotIn('secret du chat', res.text)
        # sa propre conversation ne montre pas le message de l'autre
        own = self.url_open('/my/chats/%s/search?q=plage' % self.chat_ac.id)
        self.assertNotIn('secret du chat', own.text)

    def test_search_treats_wildcards_as_plain_text(self):
        # Un « % » ou un « _ » tapé dans la barre est un caractère, pas un joker SQL.
        self.authenticate('sch_alice', PASSWORD)
        for term in ('%25', '_'):
            html = self.url_open('/my/chats?q=%s' % term).text
            self.assertNotIn('/discuss/channel/%s' % self.chat_ab.id, html, term)
            res = self.url_open('/my/chats/%s/search?q=%s' % (self.chat_ab.id, term))
            self.assertEqual(res.status_code, 200, term)
            self.assertNotIn('o_smd_portal_search_result', res.text, term)

    def test_search_inside_a_group_conversation(self):
        group = self.env['social_group.group'].with_user(self.env.ref('base.user_admin')).create({
            'name': 'Randonnée du dimanche',
            'member_ids': [(6, 0, [self.alice.id])],
        })
        channel = group.channel_id
        self._post(channel, self.env.ref('base.user_admin'), 'Départ devant la boulangerie à 9 h')
        self.authenticate('sch_alice', PASSWORD)
        res = self.url_open('/my/chats/%s/search?q=boulangerie' % channel.id)
        self.assertEqual(res.status_code, 200)
        self.assertIn('<mark>boulangerie</mark>', res.text)
        self.assertIn('Randonnée du dimanche', res.text)

    def test_search_inside_a_conversation_without_term_shows_the_form(self):
        self.authenticate('sch_alice', PASSWORD)
        res = self.url_open('/my/chats/%s/search' % self.chat_ab.id)
        self.assertEqual(res.status_code, 200)
        self.assertIn('name="q"', res.text)
        self.assertIn('/my/chats/%s/search' % self.chat_ab.id, res.text)

    def test_search_inside_a_conversation_is_refused_when_blocked_member(self):
        # Le blocage n'empêche pas la lecture de l'historique : rien de nouveau ici,
        # mais un canal de type « channel » (équipe) n'est pas une conversation du portail.
        team = self.env['discuss.channel'].sudo().create({'name': 'Équipe interne', 'channel_type': 'channel'})
        self.authenticate('sch_alice', PASSWORD)
        res = self.url_open('/my/chats/%s/search?q=equipe' % team.id, allow_redirects=False)
        self.assertEqual(res.status_code, 404, "seules les conversations du portail sont cherchables")
