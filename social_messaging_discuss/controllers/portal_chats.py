from odoo import http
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

    @http.route(['/my/messages', '/my/chats'], type='http', auth='user', website=True, sitemap=False)
    def my_chats(self, **kw):
        user = request.env.user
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
            })
        return request.render('social_messaging_discuss.portal_chats_list', {
            'chat_data': chat_data,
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
