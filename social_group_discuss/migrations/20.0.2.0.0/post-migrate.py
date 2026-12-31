"""20.0.1.0.0 → 20.0.2.0.0 : un groupe peut avoir plusieurs conversations.

Le canal unique d'un groupe (``social_group_group.channel_id``) devient son lobby — même canal,
mêmes membres, aucun message déplacé — et la conversation des administrateurs est créée pour
les groupes qui ont des administrateurs. ``channel_id`` n'est plus écrit par le module (champ
calculé sur le lobby) : sa colonne est encore là, lue une dernière fois ici.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'social_group_group' AND column_name = 'channel_id'
    """)
    if not cr.fetchone():
        return
    cr.execute("""
        UPDATE discuss_channel c SET social_group_id = g.id, social_group_kind = 'lobby'
          FROM social_group_group g
         WHERE g.channel_id = c.id AND c.social_group_id IS NULL
    """)
    _logger.info("social_group_discuss : %s conversation(s) de groupe devenue(s) lobby", cr.rowcount)
    env = api.Environment(cr, SUPERUSER_ID, {})
    # Le lien vient d'être posé en SQL : vider le cache avant de synchroniser, sinon un groupe
    # déjà lu dans cette transaction paraîtrait sans conversation et en recevrait une seconde.
    env.invalidate_all()
    env['social_group.group'].sudo().search([])._sync_channels()
