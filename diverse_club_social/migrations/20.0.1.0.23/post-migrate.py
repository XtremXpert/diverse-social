"""Charte : nommer l'adresse réelle de la fiche désirs et limites (/my/negotiation).

Le paramètre social_help.charter_html est en noupdate : sur une base déjà installée, la
correction du fichier de données ne s'applique pas. On remplace ici l'ancien lien pluriel
(qui rendait 404) — la nouvelle route /my/negotiations reste servie en alias.
"""


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        "SELECT id, value FROM ir_config_parameter WHERE key = 'social_help.charter_html'"
    )
    for param_id, value in cr.fetchall():
        if value and '/my/negotiations' in value:
            cr.execute(
                "UPDATE ir_config_parameter SET value = %s WHERE id = %s",
                (value.replace('/my/negotiations', '/my/negotiation'), param_id),
            )
