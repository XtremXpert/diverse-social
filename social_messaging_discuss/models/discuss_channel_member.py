from odoo import models


class DiscussChannelMember(models.Model):
    """Le blocage social garde aussi les appels, pas seulement les messages.

    ``_rtc_join_call`` est le point de passage unique de toute entrée dans un appel
    Discuss : route portail (/my/messages/<id>/call/join), API mobile, route native
    /mail/rtc/channel/join_call, et écran Discuss. Sans ce garde, deux personnes dont
    l'une a bloqué l'autre pouvaient s'appeler alors qu'elles ne peuvent plus s'écrire.

    Même règle que ``message_post`` : ``_smd_assert_not_blocked_on_post`` (qui ne
    s'applique qu'aux conversations à deux, ``channel_type == 'chat'``). Le contrôle
    porte sur le membre qui entre en appel (``with_user`` de l'appelant), pas sur un
    sudo : ``self.env.user`` reste l'utilisateur réel.
    """
    _inherit = 'discuss.channel.member'

    def _rtc_join_call(self, store=None, check_rtc_session_ids=None, camera=False):
        for member in self:
            channel = member.channel_id
            if channel.channel_type in ('chat', 'group'):
                channel._smd_assert_not_blocked_on_post()
        return super()._rtc_join_call(
            store=store, check_rtc_session_ids=check_rtc_session_ids, camera=camera)
