from odoo import http, _
from odoo.http import request
from odoo.http.stream import content_disposition
from odoo.exceptions import AccessDenied, AccessError
from odoo.tools import html2plaintext
from odoo.tools.misc import human_size


class DiscussChatsPortal(http.Controller):
    """Messagerie privée via Discuss natif (variante A/B de social_messaging).

    - /my/chats : liste portail des conversations — les conversations à deux
      (discuss.channel de type chat) ET celles des groupes dont on est membre
      (type group). L'appartenance est toujours vérifiée sur l'utilisateur
      courant, jamais sur un sudo.
    - /discuss-message/<user_id> : ouvre/crée le chat Discuss avec un membre et
      redirige vers la page Discuss publique. Réutilise le MÊME canal que
      social_calling_discuss (/discuss-call) → chat et appel partagés.
    """

    # Exposer la conversation d'un groupe au même endroit que les conversations
    # à deux : le membre qui arrive par /my/messages (le chemin normal, et celui
    # que montre la démo) n'a sinon aucun moyen de voir ni d'ouvrir le groupe.
    # Cette constante est le seul interrupteur : la remettre à False rétablit
    # exactement l'écran d'avant (conversations à deux seulement).
    SHOW_GROUP_CHATS = True

    # Nombre maximal de messages montrés par une recherche dans une conversation.
    SEARCH_LIMIT = 100

    @http.route(['/my/messages', '/my/chats'], type='http', auth='user', website=True, sitemap=False)
    def my_chats(self, q=None, call=None, **kw):
        user = request.env.user
        q = (q or '').strip()
        # Appel vidéo demandé par l'URL (`?call=<id>`) : c'est le room_url que la sonnerie envoie
        # à l'appelé (social_calling, provider « portal »). Le lecteur de la page démarre l'appel
        # tout seul. Réservé aux membres de la conversation, comme la route de négociation :
        # un non-membre, ou un identifiant qui n'en est pas un, reçoit un 404 qui ne dit pas si
        # le canal existe.
        call_channel = None
        if call:
            try:
                call_channel_id = int(call)
            except (TypeError, ValueError):
                call_channel_id = 0
            call_channel = self._smd_search_channel(call_channel_id) if call_channel_id else None
            if not call_channel:
                raise request.not_found()
        Profile = request.env['club_social_profile.profile'].sudo()
        # Canaux dont l'utilisateur courant est membre : les deux types qui ont
        # un sens sur le portail. sudo + filtre explicite sur son membership (le
        # portail n'a pas de lecture large) ; les canaux de discussion d'équipe
        # (channel) restent hors de cette liste.
        types = ['chat', 'group'] if self.SHOW_GROUP_CHATS else ['chat']
        channels = request.env['discuss.channel'].sudo().search([
            ('channel_type', 'in', types),
            ('channel_member_ids.partner_id', '=', user.partner_id.id),
        ], order='last_interest_dt desc')

        chat_data = []
        for ch in channels:
            # Conversation de groupe : pas d'« autre participant » ; le nom du
            # canal est celui du groupe (les deux suivent group.name).
            is_group = ch.channel_type == 'group'
            other_partner = False
            other_user = False
            other_profile = None
            if not is_group:
                other_partner = ch.channel_member_ids.partner_id.filtered(
                    lambda p: p != user.partner_id)[:1]
                other_user = other_partner.user_ids[:1]
                other_profile = Profile.search(
                    [('user_id', '=', other_user.id)], limit=1) if other_user else None
            last_msg = ch.message_ids.sorted('id', reverse=True)[:1]
            preview = ''
            if last_msg:
                preview = (html2plaintext(last_msg.body or '') or '').strip()
                if len(preview) > 80:
                    preview = preview[:80] + '…'
            self_member = ch.channel_member_ids.filtered(
                lambda m: m.partner_id == user.partner_id)[:1]
            chat_data.append({
                'channel': ch,
                'is_group': is_group,
                # Nom affiché : celui du groupe, ou celui de l'autre personne.
                'display_name': ch.name if is_group else (
                    (other_profile and (other_profile.stealth_name or (other_user and other_user.name)))
                    or (other_user and other_user.name) or 'Inconnu'),
                # Nombre de membres, pour distinguer le groupe d'une conversation à deux.
                'member_count': len(ch.channel_member_ids),
                'other_user': other_user,
                'other_profile': other_profile,
                'preview': preview,
                'attachments': self._last_message_attachments(ch, last_msg),
                'last_date': last_msg.date if last_msg else False,
                'unread': self_member.message_unread_counter if self_member else 0,
                'search_url': '/my/chats/%s/search' % ch.id,
            })

        # Recherche par pseudonyme : ce qui est affiché, c'est le nom de la conversation
        # (pseudonyme du correspondant, ou nom du groupe). Le filtre porte donc sur la
        # même chaîne que celle montrée au membre — jamais sur le vrai nom des membres.
        if q:
            needle = q.casefold()
            chat_data = [cd for cd in chat_data if needle in (cd['display_name'] or '').casefold()]

        return request.render('social_messaging_discuss.portal_chats_list', {
            'chat_data': chat_data,
            'q': q,
            'call_channel_id': call_channel.id if call_channel else False,
            'page_name': 'chats',
        })

    # ── Recherche dans le corps des messages d'une conversation ──────────────
    #
    # Ce que le portail peut montrer d'un message, c'est ce que le membre verrait dans
    # le fil : le corps du message et le pseudonyme de son auteur. La recherche ne sort
    # jamais d'une conversation dont l'utilisateur est membre (404 sinon, sans dire si
    # la conversation existe).

    def _smd_search_channel(self, channel_id):
        """La conversation (chat à deux ou de groupe) dont l'utilisateur courant est
        membre, sinon None — 404 côté route, sans révéler son existence."""
        user = request.env.user
        types = ['chat', 'group'] if self.SHOW_GROUP_CHATS else ['chat']
        channel = request.env['discuss.channel'].sudo().search([
            ('id', '=', channel_id),
            ('channel_type', 'in', types),
            ('channel_member_ids.partner_id', '=', user.partner_id.id),
        ], limit=1)
        return channel or None

    def _smd_channel_display_name(self, channel, user):
        """Nom de la conversation tel que le membre le voit : nom du groupe, ou pseudonyme
        du correspondant pour une conversation à deux."""
        if channel.channel_type == 'group':
            return channel.name
        other_partner = channel.channel_member_ids.partner_id.filtered(
            lambda p: p != user.partner_id)[:1]
        return self._smd_name_for(other_partner, user) or _('Conversation')

    def _smd_name_for(self, partner, user):
        """Nom de `partner` tel que `user` a le droit de le voir : pseudonyme pour un
        membre du portail, vrai nom pour un utilisateur interne (modération)."""
        if not partner:
            return _('Système')
        if user._is_internal():
            return partner.name or ''
        other_user = partner.sudo().user_ids[:1]
        if not other_user:
            return partner.name or ''
        return request.env['club_social_profile.profile'].sudo()._display_name_for_user(other_user)

    def _smd_highlight(self, text, needle):
        """Découpe `text` en fragments ``[{'text': ..., 'match': bool}]`` : le gabarit
        échappe le texte et n'entoure de `<mark>` que les fragments trouvés."""
        if not needle:
            return [{'text': text, 'match': False}]
        low, low_needle = text.casefold(), needle.casefold()
        parts, start = [], 0
        while True:
            found = low.find(low_needle, start)
            if found < 0:
                break
            if found > start:
                parts.append({'text': text[start:found], 'match': False})
            parts.append({'text': text[found:found + len(needle)], 'match': True})
            start = found + len(needle)
        if start < len(text):
            parts.append({'text': text[start:], 'match': False})
        return parts or [{'text': text, 'match': False}]

    def _smd_excerpt(self, body, needle, size=90):
        """Extrait lisible autour de la première occurrence de `needle` (ou le début)."""
        text = ' '.join((html2plaintext(body or '') or '').split())
        found = text.casefold().find(needle.casefold()) if needle else -1
        if found >= 0 and found > size // 2:
            start = max(0, found - size // 2)
            text = '…' + text[start:]
        if len(text) > size * 2:
            text = text[:size * 2] + '…'
        return self._smd_highlight(text, needle)

    @http.route([
        '/my/messages/<int:channel_id>/search',
        '/my/chats/<int:channel_id>/search',
    ], type='http', auth='user', website=True, sitemap=False)
    def chat_search(self, channel_id, q=None, **kw):
        """Recherche dans le corps des messages d'une conversation du portail."""
        user = request.env.user
        channel = self._smd_search_channel(channel_id)
        if not channel:
            raise request.not_found()
        q = (q or '').strip()
        rows, truncated = [], False
        if q:
            # Candidats par `ilike` (indexé sur le corps), puis contrôle sur le TEXTE du
            # message : un terme qui ne figure que dans le HTML (balise, attribut, lien)
            # n'est pas une correspondance.
            needle = q.casefold()
            safe_q = q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            candidates = request.env['mail.message'].sudo().search([
                ('model', '=', 'discuss.channel'),
                ('res_id', '=', channel.id),
                ('body', 'ilike', safe_q),
            ], order='id desc', limit=self.SEARCH_LIMIT + 1)
            for message in candidates:
                text = ' '.join((html2plaintext(message.body or '') or '').split())
                if needle not in text.casefold():
                    continue
                if len(rows) >= self.SEARCH_LIMIT:
                    truncated = True
                    break
                rows.append({
                    'date': message.date,
                    'author': self._smd_name_for(message.author_id, user),
                    'excerpt': self._smd_excerpt(message.body, q),
                })
        return request.render('social_messaging_discuss.portal_chats_search', {
            'channel': channel,
            'channel_name': self._smd_channel_display_name(channel, user),
            'q': q,
            'rows': rows,
            'truncated': truncated,
            'page_name': 'chats',
        })

    def _last_message_attachments(self, channel, last_msg):
        """Pièces jointes du dernier message, pour la vignette et la carte de fichier du portail.

        Seulement celles réellement attachées à un message du canal (même règle que la route
        qui les sert) : le portail n'annonce jamais un lien qui répondrait 404.
        """
        if not last_msg:
            return []
        rows = []
        for att in last_msg.sudo().attachment_ids:
            url = att._smd_store_attachment_url()
            if not url or att.res_id != channel.id:
                continue
            rows.append({
                'id': att.id,
                'name': att.name or 'Fichier',
                'is_image': att._smd_is_image(),
                'size': human_size(att.file_size or 0) or '',
                'url': url,
                'thumb_url': att._smd_store_attachment_thumb_url() or url,
                'download_url': url + '?download=1',
            })
        return rows

    @http.route('/my/messages/attachment/<int:attachment_id>', type='http', auth='user', sitemap=False)
    def attachment(self, attachment_id, thumb=None, download=None, **kw):
        """Pièce jointe d'une conversation dont le membre connecté fait partie.

        Jamais /web/image : la pièce jointe d'un canal privé n'est servie qu'à ses membres —
        404 pour tout autre utilisateur, membre d'une autre conversation compris.
        ``?thumb=1`` : miniature d'une image ; ``?download=1`` : fichier à enregistrer.
        """
        user = request.env.user
        channel, attachment = request.env['discuss.channel']._smd_attachment_allowed(user, attachment_id)
        if not channel:
            raise request.not_found()
        try:
            data, mimetype = channel._smd_attachment(
                user, attachment.id, thumb=str(thumb or '').lower() in ('1', 'true'))
        except AccessError:
            raise request.not_found() from None
        # Un SVG, une page ou un script part toujours en téléchargement, jamais dans la page.
        inline = mimetype != 'application/octet-stream' and str(download or '').lower() not in ('1', 'true')
        return request.make_response(data, headers=[
            ('Content-Type', mimetype),
            ('Content-Length', str(len(data))),
            ('Content-Disposition', content_disposition(
                attachment.name or 'fichier', disposition_type='inline' if inline else 'attachment')),
            ('Cache-Control', 'private, max-age=86400'),
            ('X-Content-Type-Options', 'nosniff'),
        ])

    @http.route(['/discuss-message/<int:user_id>'], type='http', auth='user', website=True)
    def discuss_message_start(self, user_id, **kw):
        user = request.env.user
        other = request.env['res.users'].sudo().browse(user_id)
        if not other.exists() or other.id == user.id or not other.partner_id:
            return request.redirect('/my/messages')

        # Blocage mutuel (défense en profondeur ; _get_or_create_chat re-checke).
        if request.env['social_safety.block'].sudo().is_blocked(user, other):
            raise AccessDenied()

        # Politique de contact : autorité côté controller, avec le vrai
        # utilisateur (le check modèle est neutralisé sous sudo). Redirection
        # douce vers le profil plutôt qu'une page d'erreur.
        if not request.env['discuss.channel']._smd_can_open_chat_ui(other):
            return request.redirect('/profile/%s?msg=connect_first' % other.id)

        # sudo : la création de discuss.channel est réservée aux internes ;
        # .sudo() bypass l'ACL SANS changer self.env.user (reste l'utilisateur
        # portail) → le bon partenaire est ajouté comme membre.
        channel = request.env['discuss.channel'].sudo()._get_or_create_chat(
            [other.partner_id.id])
        return request.redirect('/discuss/channel/%s' % channel.id)
