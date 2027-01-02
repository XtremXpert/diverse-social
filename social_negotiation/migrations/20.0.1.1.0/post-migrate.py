"""Carte de portail « Négociations » : l'adresse réelle est désormais /my/negotiations."""


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        "UPDATE portal_entry SET url = '/my/negotiations' WHERE url = '/my/negotiation'"
    )
