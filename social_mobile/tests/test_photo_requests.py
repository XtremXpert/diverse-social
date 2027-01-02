"""Photo voilée par défaut, dévoilée sur demande acceptée (API mobile)."""
import io
import json

from PIL import Image

from odoo.tools import BinaryBytes
from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'


def png_bytes(width=120, height=120, colour=(200, 30, 60)):
    buffer = io.BytesIO()
    Image.new('RGB', (width, height), colour).save(buffer, format='PNG')
    return buffer.getvalue()


@tagged('post_install', '-at_install')
class TestPhotoRequests(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.me = cls._make_member('photo.moi@example.com', nickname='Moi')
        cls.other = cls._make_member('photo.autre@example.com', nickname='Autre')
        cls.third = cls._make_member('photo.tiers@example.com', nickname='Tiers')
        cls.profile_other = cls.env['club_social_profile.profile'].sudo().search(
            [('user_id', '=', cls.other.id)], limit=1)
        cls.profile_other.write({'profile_image': BinaryBytes(png_bytes())})
        cls.profile_other.write({'onboarding_done': True, 'birth_year': 1990})

    @classmethod
    def _make_member(cls, login, nickname=None):
        user = new_test_user(cls.env, login=login, groups='base.group_portal')
        profile = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(user)
        profile.write({'onboarding_done': True, 'birth_year': 1985})
        if nickname:
            profile.stealth_name = nickname
        cls.env['social_reputation.vouching'].with_user(cls.admin).sudo().vouch_for(user)
        membership = cls.env['club_membership.membership'].sudo().create({
            'partner_id': user.partner_id.id,
            'membership_type_id': cls.env.ref('club_membership.membership_type_regular').id,
        })
        membership.action_activate()
        return user

    def _module_installed(self, module):
        return bool(self.env['ir.module.module'].sudo().search_count(
            [('name', '=', module), ('state', '=', 'installed')]))

    def call(self, method, path, user, body=None):
        key, _exp = self.env['res.users.apikeys'].with_user(user)._social_mobile_generate('test')
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
        return self.url_open(API + path, data=json.dumps(body) if body is not None else None,
                             headers=headers, method=method)

    def card(self, viewer, target):
        return self.call('GET', f'/members/{target.id}', viewer).json()

    def test_veiled_by_default_then_clear_after_acceptance(self):
        card = self.card(self.me, self.other)
        self.assertEqual(card['avatar_url'], self.profile_other._mobile_avatar_url(),
                         "la fiche montre la photo voilée tant que rien n'est accepté")
        self.assertIn('veiled=1', card['avatar_url'])
        # La grille (recherche) : toujours la version voilée, même après acceptation.
        self.assertEqual(card['avatar_url'].split('?')[1], 'veiled=1')

        res = self.call('POST', f'/members/{self.other.id}/photo-request', self.me)
        self.assertEqual(res.status_code, 201, res.text)
        request_id = res.json()['id']
        self.assertTrue(request_id)
        # Une demande existe déjà : on renvoie la même, sans doublon.
        again = self.call('POST', f'/members/{self.other.id}/photo-request', self.me)
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(again.json()['id'], request_id)
        self.assertEqual(self.env['social_mobile.photo_request'].sudo().search_count(
            [('requester_id', '=', self.me.id)]), 1)

        # Notification à l'autre (dans l'application) : c'est elle qui porte la demande.
        notifications = self.env['club_social_profile.notification'].sudo().search([
            ('user_id', '=', self.other.id), ('actor_id', '=', self.me.id)])
        self.assertTrue(notifications.filtered(lambda n: n.type == 'photo_request'), "notification photo_request")
        self.assertEqual(notifications.filtered(lambda n: n.type == 'photo_request')[0].ref_id, request_id)

        # Avant décision, la fiche ne montre toujours pas la photo nette.
        self.assertIn('veiled=1', self.card(self.me, self.other)['avatar_url'])

        # Le tiers ne voit pas la demande de quelqu'un d'autre : il ne peut pas y répondre.
        self.assertEqual(self.call('POST', f'/photo-requests/{request_id}/accept', self.third).status_code, 404)
        listed = self.call('GET', '/photo-requests', self.other).json()['items']
        self.assertEqual([(i['id'], i['user_id']) for i in listed], [(request_id, self.me.id)])
        self.assertEqual(self.call('GET', '/photo-requests', self.me).json()['items'], [])

        # Le membre accepte : la photo nette est servie à ce demandeur seulement.
        res = self.call('POST', f'/photo-requests/{request_id}/accept', self.other)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()['state'], 'accepted')
        card = self.card(self.me, self.other)
        self.assertTrue(card['avatar_url'].endswith(f'/users/{self.other.id}/photo'),
                        "photo nette : sans ?veiled=1")
        # L'autre fiche (tiers) garde la version voilée ; la grille l'a toujours.
        self.assertIn('veiled=1', self.card(self.third, self.other)['avatar_url'])
        if self._module_installed('social_mobile_members'):
            entry = next(m for m in self.call('GET', '/members?q=autre', self.me).json()['members']
                         if m['user_id'] == self.other.id)
            self.assertIn('veiled=1', entry['avatar_url'], "jamais de photo nette dans la grille")
        # Se décider deux fois : 409.
        self.assertEqual(self.call('POST', f'/photo-requests/{request_id}/decline', self.other).status_code, 409)

    def test_decline_and_reask(self):
        res = self.call('POST', f'/members/{self.other.id}/photo-request', self.me)
        request_id = res.json()['id']
        res = self.call('POST', f'/photo-requests/{request_id}/decline', self.other)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()['state'], 'declined')
        self.assertIn('veiled=1', self.card(self.me, self.other)['avatar_url'])
        # Une nouvelle demande rouvre la demande refusée.
        res = self.call('POST', f'/members/{self.other.id}/photo-request', self.me)
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(res.json()['id'], request_id)

    def test_validation(self):
        # Soi-même : 400. Membre inconnu : 404.
        self.assertEqual(self.call('POST', f'/members/{self.me.id}/photo-request', self.me).status_code, 400)
        self.assertEqual(self.call('POST', '/members/999999/photo-request', self.me).status_code, 404)
        self.assertEqual(self.call('POST', '/photo-requests/999999/accept', self.other).status_code, 404)
        # Bloqué : 404 (on ne demande pas la photo de quelqu'un qui nous a bloqués).
        self.env['social_safety.block'].sudo().create({'blocker_id': self.other.id, 'blocked_id': self.third.id})
        self.assertEqual(self.call('POST', f'/members/{self.other.id}/photo-request', self.third).status_code, 404)
        outsider = new_test_user(self.env, login='hors.photo@example.com', groups='base.group_portal')
        self.assertEqual(self.call('POST', f'/members/{self.other.id}/photo-request', outsider).status_code, 403)

    def test_veiled_thumbnail_is_generated_and_cached(self):
        """La vignette floutée est produite une fois puis servie depuis le cache du profil."""
        self.assertFalse(self.profile_other.photo_veiled, "rien de généré avant la première demande")
        data = self.profile_other._mobile_veiled_image()
        self.assertTrue(data)
        with Image.open(io.BytesIO(data)) as image:
            self.assertLessEqual(max(image.size), 200)
            # Photo unie : le flou laisse la teinte moyenne, pas le piqué d'origine.
            self.assertNotEqual(image.getpixel((5, 5)), (200, 30, 60))
        self.assertTrue(self.profile_other.photo_veiled, "vignette mise en cache sur le profil")
        self.assertEqual(self.profile_other._mobile_veiled_image(), data, "cache réutilisé")
        # Changer la photo jette la vignette en cache.
        self.profile_other.write({'profile_image': BinaryBytes(png_bytes(colour=(10, 200, 30)))})
        self.assertFalse(self.profile_other.photo_veiled)
