{
    'name': 'Social Mobile Feed',
    'version': '20.0.1.0.0',
    'category': 'Social / Communication',
    'summary': "Publications dans l'application mobile : fil, écrire, réagir, commenter, photos",
    'description': """
Publications (``social_base.post``) dans l'API de l'application mobile (``/api/social/v1/posts``) :

* le fil des publications visibles par le membre (mêmes règles de visibilité que le fil du site) ;
* écrire une publication (texte et photo), réagir, commenter, supprimer la sienne ;
* les photos sont réécrites sans métadonnées, comme celles des conversations
  (``social_messaging_discuss``).
""",
    'author': 'XtremXpert',
    'license': 'LGPL-3',
    'depends': [
        'social_mobile',
        'social_feed',
        'social_messaging_discuss',
    ],
    'data': [],
    'installable': True,
}
