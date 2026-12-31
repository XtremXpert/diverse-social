import base64
import io
import json

from PIL import Image

from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


def _jpeg(color='red', side=64):
    out = io.BytesIO()
    Image.new('RGB', (side, side), color).save(out, 'JPEG')
    return out.getvalue()


@tagged('post_install', '-at_install')
class TestMobilePosts(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.a, cls.b, cls.c = (cls._make_member(f'{n}.feed.mobile@example.com') for n in 'abc')
        # A et B sont connectés ; C n'a aucun lien avec A.
        Connection = cls.env['club_social_profile.connection'].sudo()
        Connection.create({'user_id': cls.a.id, 'connected_user_id': cls.b.id, 'state': 'accepted'})
        Connection.create({'user_id': cls.b.id, 'connected_user_id': cls.a.id, 'state': 'accepted'})

    @classmethod
    def _make_member(cls, login):
        user = new_test_user(cls.env, login=login, groups='base.group_portal')
        profile = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(user)
        profile.stealth_name = login.split('.')[0].upper()
        cls.env['social_reputation.vouching'].with_user(cls.admin).sudo().vouch_for(user)
        membership = cls.env['club_membership.membership'].sudo().create({
            'partner_id': user.partner_id.id,
            'membership_type_id': cls.env.ref('club_membership.membership_type_regular').id,
        })
        membership.action_activate()
        return user

    def call(self, method, path, user, body=None):
        key, _exp = self.env['res.users.apikeys'].with_user(user)._social_mobile_generate('test')
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
        return self.url_open(API + path, data=json.dumps(body) if body is not None else None,
                             headers=headers, method=method)

    def publish(self, user, body='Bonjour le club', **extra):
        res = self.call('POST', '/posts', user, {'body': body, **extra})
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()['post']

    def feed(self, user, **params):
        query = '&'.join(f'{k}={v}' for k, v in params.items())
        res = self.call('GET', '/posts' + (f'?{query}' if query else ''), user)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()['posts']

    # ── Fil et écriture ─────────────────────────────────────────────────────

    def test_publish_and_feed(self):
        post = self.publish(self.a, 'Bonjour <b>le club</b> !')
        self.assertEqual(post['body'], 'Bonjour <b>le club</b> !', "texte rendu tel quel, jamais en HTML")
        self.assertEqual(post['author_name'], 'A', "pseudonyme, jamais le vrai nom")
        self.assertTrue(post['is_mine'])
        self.assertEqual(post['visibility'], 'members')
        self.assertEqual(post['like_count'], 0)
        self.assertEqual(post['attachments'], [])

        seen = self.feed(self.b)
        mine = [p for p in seen if p['id'] == post['id']][0]
        self.assertEqual(mine['author_name'], 'A')
        self.assertFalse(mine['is_mine'])
        self.assertEqual(mine['body'], 'Bonjour <b>le club</b> !')

        # Un post visible par tous les membres l'est aussi pour C, sans lien avec A.
        self.assertIn(post['id'], [p['id'] for p in self.feed(self.c)])

    def test_pagination_newest_first(self):
        ids = [self.publish(self.a, f'p{i}')['id'] for i in range(3)]
        newest = self.feed(self.b, limit=2)
        self.assertEqual([p['id'] for p in newest], [ids[2], ids[1]])
        # Le fil peut porter d'autres publications (données d'autres tests, base partagée) :
        # on ne regarde que les nôtres dans la suite de la pagination.
        older = [p['id'] for p in self.feed(self.b, limit=50) if p['id'] in ids]
        self.assertEqual(older, [ids[2], ids[1], ids[0]])
        page = [p['id'] for p in self.feed(self.b, limit=2, offset=2) if p['id'] in ids]
        self.assertEqual(page, [ids[0]])

    # ── Visibilité ──────────────────────────────────────────────────────────

    def test_visibility_follows_site_rules(self):
        friends = self.publish(self.a, 'pour mes relations', visibility='friends')
        private = self.publish(self.a, 'pour moi seule', visibility='private')
        self.assertEqual(self.call('POST', '/posts', self.a, {'body': 'x', 'visibility': 'inconnu'}).status_code, 403)

        b_ids = [p['id'] for p in self.feed(self.b)]
        c_ids = [p['id'] for p in self.feed(self.c)]
        self.assertIn(friends['id'], b_ids, "une connexion voit les publications « relations »")
        self.assertNotIn(friends['id'], c_ids, "sans lien, non")
        self.assertNotIn(private['id'], b_ids)
        self.assertNotIn(private['id'], c_ids)
        self.assertIn(private['id'], [p['id'] for p in self.feed(self.a)], "l'auteur voit toujours la sienne")

        # Un intrus ne peut ni commenter ni réagir à la publication « relations » de A.
        self.assertEqual(self.call('POST', f"/posts/{friends['id']}/comments", self.c, {'body': 'coucou'}).status_code, 404)
        self.assertEqual(self.call('POST', f"/posts/{friends['id']}/react", self.c, {'type': 'like'}).status_code, 404)

    def test_block_hides_author(self):
        post = self.publish(self.a, 'visible avant le blocage')
        self.assertIn(post['id'], [p['id'] for p in self.feed(self.b)])
        self.env['social_safety.block'].sudo().create({'blocker_id': self.b.id, 'blocked_id': self.a.id})
        self.assertNotIn(post['id'], [p['id'] for p in self.feed(self.b)], "bloqué : ses publications disparaissent")

    # ── Réactions et commentaires ───────────────────────────────────────────

    def test_react_and_comments(self):
        post = self.publish(self.a, 'Réagissez')
        pid = post['id']

        liked = self.call('POST', f'/posts/{pid}/react', self.b, {'type': 'like'})
        self.assertEqual(liked.status_code, 200, liked.text)
        self.assertEqual(liked.json()['post']['like_count'], 1)
        self.assertEqual(liked.json()['post']['my_reaction'], 'like')
        # Même réaction une seconde fois : retirée.
        again = self.call('POST', f'/posts/{pid}/react', self.b, {'type': 'like'}).json()['post']
        self.assertEqual(again['like_count'], 0)
        self.assertIsNone(again['my_reaction'])
        # Un autre type la remplace (une seule réaction par membre).
        love = self.call('POST', f'/posts/{pid}/react', self.b, {'type': 'love'}).json()['post']
        self.assertEqual(love['my_reaction'], 'love')
        self.assertEqual(self.call('POST', f'/posts/{pid}/react', self.b, {'type': 'inconnu'}).status_code, 403)

        added = self.call('POST', f'/posts/{pid}/comments', self.b, {'body': 'Bravo'})
        self.assertEqual(added.status_code, 201, added.text)
        comment = added.json()['comment']
        self.assertEqual(comment['body'], 'Bravo')
        self.assertEqual(comment['author_name'], 'B')
        self.assertTrue(comment['is_mine'], "le commentaire est de B, qui l'a écrit")
        comments = self.call('GET', f'/posts/{pid}/comments', self.a).json()['comments']
        self.assertEqual([c['body'] for c in comments], ['Bravo'])
        self.assertFalse(comments[0]['is_mine'], "pour A, ce commentaire n'est pas le sien")
        self.assertEqual(self.feed(self.a)[0]['comment_count'], 1)
        self.assertEqual(self.call('POST', f'/posts/{pid}/comments', self.b, {'body': '  '}).status_code, 403)

        # C ne peut pas retirer la publication de A ; A si.
        self.assertEqual(self.call('DELETE', f'/posts/{pid}', self.c).status_code, 403)
        self.assertEqual(self.call('DELETE', f"/posts/{pid}/comments/{comment['id']}", self.c).status_code, 403)
        self.assertEqual(self.call('DELETE', f'/posts/{pid}', self.a).status_code, 200)
        self.assertEqual(self.call('GET', f'/posts/{pid}/comments', self.a).status_code, 404)

    # ── Photos ──────────────────────────────────────────────────────────────

    def test_photo_post(self):
        jpeg = _jpeg()
        post = self.publish(self.a, 'Ma photo', data=base64.b64encode(jpeg).decode(), name='photo.jpg')
        self.assertEqual(len(post['attachments']), 1)
        att = post['attachments'][0]
        self.assertTrue(att['is_image'])
        self.assertEqual(att['mimetype'], 'image/jpeg')
        pid, aid = post['id'], att['id']

        # Téléchargement par un membre qui voit la publication.
        key, _exp = self.env['res.users.apikeys'].with_user(self.b)._social_mobile_generate('test')
        res = self.url_open(API + f'/posts/{pid}/attachments/{aid}',
                            headers={'Authorization': f'Bearer {key}'})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get('Content-Type'), 'image/jpeg')
        self.assertTrue(res.content.startswith(b'\xff\xd8'), "JPEG renvoyé")
        self.assertFalse(res.content[2:4] == b'\xff\xe1' and b'Exif' in res.content[:64], "sans métadonnées EXIF")

        # L'auteur peut télécharger la sienne ; un texte sans photo est refusé en photo.
        self.assertEqual(self.call('GET', f'/posts/{pid}/attachments/{aid}', self.a).status_code, 200)
        bad = self.call('POST', '/posts', self.a, {
            'body': '', 'data': base64.b64encode(b'pas une image').decode(), 'name': 'x.jpg'})
        self.assertEqual(bad.status_code, 403, "un contenu qui n'est pas une photo est refusé")
        self.assertEqual(self.call('POST', '/posts', self.a, {'body': '  '}).status_code, 403)

        # Publication « relations » : photo invisible pour C.
        friends = self.publish(self.a, 'photo privée', visibility='friends',
                               data=base64.b64encode(jpeg).decode(), name='photo.jpg')
        self.assertEqual(self.call(
            'GET', f"/posts/{friends['id']}/attachments/{friends['attachments'][0]['id']}", self.c).status_code, 404)
