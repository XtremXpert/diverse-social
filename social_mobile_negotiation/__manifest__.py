{
    'name': 'Social Mobile — Negotiation',
    'version': '20.0.1.0.0',
    'category': 'Social / Communication',
    'summary': "Désirs et limites du membre dans l'application mobile : fiche, partage dans une conversation, accord mutuel",
    'description': """
Fiche « désirs et limites » du membre dans l'API mobile (``/api/social/v1``) :

* la fiche personnelle (catégories du documents de négociation : limites dures, limites douces,
  hors de la table, désirs), créée à la demande ;
* partage d'un bouton dans une conversation : un message porte le résumé de la fiche et le partage
  reste « visible sur accord mutuel » — l'autre membre accepte la réception ;
* la fiche partagée n'est lisible dans la conversation qu'après cet accord.
""",
    'author': 'XtremXpert',
    'license': 'LGPL-3',
    'depends': [
        'social_mobile',
        'social_mobile_chat',
        'social_negotiation',
    ],
    'data': [
        'security/ir.access.csv',
    ],
    'installable': True,
    'application': False,
}
