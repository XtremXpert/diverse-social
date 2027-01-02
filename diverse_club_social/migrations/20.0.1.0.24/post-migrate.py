"""Coquille du portail : rejoue le ménage de la navigation et de l'en-tête.

Idempotent : retire les entrées hors sujet (boutique, jeux, cours), désactive
l'élément de texte d'en-tête qui porte le numéro d'exemple et efface ce numéro
de la compagnie du site. Voir ``diverse_club_social.hooks``.
"""
from odoo import api, SUPERUSER_ID

from odoo.addons.diverse_club_social.hooks import _apply_diverse_setup


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    _apply_diverse_setup(env)
