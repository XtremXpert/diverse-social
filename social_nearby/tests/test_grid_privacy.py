"""Discrétion dans la grille : qui peut me voir, invisible, photo voilée (/nearby)."""
import datetime
import io
import json

from PIL import Image

from odoo import fields
from odoo.tools import BinaryBytes
from odoo.tests import HttpCase, new_test_user, tagged

API = '/api/social/v1'
MONTREAL = (45.50170, -73.56730)


def png_bytes(colour=(30, 90, 200)):
    buffer = io.BytesIO()
    Image.new('RGB', (64, 64), colour).save(buffer, format='PNG')
    return buffer.getvalue()


@tagged('post_install', '-at_install')
class TestGridPrivacy(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref('base.user_admin')
        cls.viewer = cls._make_member('grille.regard@example.com', nickname='Regard')
        cls.Position = cls.env['social_nearby.position']

    @classmethod
    def _make_member(cls, login, nickname=None, **profile_vals):
        user = new_test_user(cls.env, login=login, groups='base.group_portal')
        profile = cls.env['club_social_profile.profile'].sudo().get_or_create_for_user(user)
        profile.write(dict({'onboarding_done': True, 'birth_year': 1985}, **profile_vals))
        if nickname:
            profile.stealth_name = nickname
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

    def at(self, user, point=MONTREAL):
        self.Position.with_user(user)._api_report(*point)

    def nearby_ids(self):
        res = self.call('GET', '/nearby', self.viewer)
        self.assertEqual(res.status_code, 200, res.text)
        return {p['user_id'] for p in res.json()['people']}

    def profile_of(self, user):
        return self.env['club_social_profile.profile'].sudo().search([('user_id', '=', user.id)], limit=1)

    # ── Qui peut me voir ─────────────────────────────────────────────────────

    def test_grid_visibility_filters_who_sees_me(self):
        tout = self._make_member('grille.tout@example.com', grid_visibility='all')
        verifie = self._make_member('grille.verifie@example.com', grid_visibility='verified')
        cercle = self._make_member('grille.cercle@example.com', grid_visibility='circle')
        non_verifie = self._make_member('grille.nonverifie@example.com', grid_visibility='verified')
        self.profile_of(non_verifie).birth_year = 0  # pas d'année d'adulte : non vérifié
        self.at(self.viewer)
        for user in (tout, verifie, cercle, non_verifie):
            self.at(user)

        ids = self.nearby_ids()
        self.assertIn(tout.id, ids, "all : tous les membres me voient")
        self.assertIn(verifie.id, ids, "verified : le regardeur est un membre vérifié")
        self.assertNotIn(non_verifie.id, ids, "verified : un membre non vérifié ne me voit pas")
        self.assertNotIn(cercle.id, ids, "circle : je ne suis pas dans son cercle")

        # Le regardeur entre dans son cercle personnel : il me voit.
        self.profile_of(cercle).create_personal_circle("Mes proches").add_member(self.viewer)
        self.assertIn(cercle.id, self.nearby_ids())
        self.assertIn(self.viewer.id, {p['user_id'] for p in self.Position._api_grid(cercle)['people']},
                      "et moi je ne le vois pas moins")

    def test_invisible_member_leaves_the_grid(self):
        other = self._make_member('grille.invisible@example.com')
        self.at(self.viewer)
        self.at(other)
        self.assertIn(other.id, self.nearby_ids())
        self.profile_of(other).invisible_until = fields.Datetime.now() + datetime.timedelta(hours=2)
        self.assertNotIn(other.id, self.nearby_ids(), "invisible : absent de la grille")
        # Échu : réapparaît.
        self.profile_of(other).invisible_until = fields.Datetime.now() - datetime.timedelta(seconds=1)
        self.assertIn(other.id, self.nearby_ids())

    # ── Photo voilée ─────────────────────────────────────────────────────────

    def test_grid_tile_carries_veiled_avatar_and_route_serves_it(self):
        other = self._make_member('grille.photo@example.com')
        self.profile_of(other).write({'profile_image': BinaryBytes(png_bytes())})
        self.at(self.viewer)
        self.at(other)
        tiles = self.call('GET', '/nearby', self.viewer).json()['people']
        tile = next(p for p in tiles if p['user_id'] == other.id)
        self.assertIn(f'/users/{other.id}/photo?veiled=1', tile['avatar_url'],
                      "la grille ne porte jamais la photo nette")

        res = self.call('GET', f'/users/{other.id}/photo?veiled=1', self.viewer)
        self.assertEqual(res.status_code, 200, res.text)
        with Image.open(io.BytesIO(res.content)) as image:
            self.assertLessEqual(max(image.size), 200, "vignette floutée réduite")
        # La version nette n'est pas servie sans demande acceptée.
        self.assertEqual(self.call('GET', f'/users/{other.id}/photo', self.viewer).status_code, 404)
        # Après acceptation par l'autre : nette pour ce demandeur seulement.
        request = self.env['social_mobile.photo_request'].sudo().create({
            'requester_id': self.viewer.id, 'target_id': other.id, 'state': 'pending'})
        request._decide('accepted')
        res = self.call('GET', f'/users/{other.id}/photo', self.viewer)
        self.assertEqual(res.status_code, 200, res.text)
        with Image.open(io.BytesIO(res.content)) as image:
            self.assertEqual(image.size, (64, 64), "photo d'origine")
        third = self._make_member('grille.tiers@example.com')
        self.assertEqual(self.call('GET', f'/users/{other.id}/photo', third).status_code, 404)
        # Chacun voit toujours sa propre photo nette.
        self.profile_of(other).write({'profile_image': BinaryBytes(png_bytes())})
        self.assertEqual(self.call('GET', f'/users/{other.id}/photo', other).status_code, 200)

        # Photo voilée d'un membre invisible : 404.
        self.profile_of(other).invisible_until = fields.Datetime.now() + datetime.timedelta(hours=1)
        self.assertEqual(self.call('GET', f'/users/{other.id}/photo?veiled=1', self.viewer).status_code, 404)

    def test_profile_card_grid_search_avatar_always_veiled(self):
        if not self.env['ir.module.module'].sudo().search_count(
                [('name', '=', 'social_mobile_members'), ('state', '=', 'installed')]):
            self.skipTest("social_mobile_members n'est pas installé sur cette base")
        other = self._make_member('grille.recherche@example.com', nickname='Cherché')
        self.profile_of(other).write({'profile_image': BinaryBytes(png_bytes())})
        members = self.call('GET', '/members?q=cherché', self.viewer).json()['members']
        self.assertEqual(len(members), 1)
        self.assertIn(f'/users/{other.id}/photo?veiled=1', members[0]['avatar_url'])
