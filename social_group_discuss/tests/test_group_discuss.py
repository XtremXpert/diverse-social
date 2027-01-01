import importlib.util
import os

from odoo.exceptions import AccessError, ValidationError
from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.social_group_discuss import _post_init_hook


def _post_migrate():
    """La fonction ``migrate`` du script de migration 20.0.2.0.0, chargée à la main."""
    path = os.path.join(get_module_path('social_group_discuss'), 'migrations', '20.0.2.0.0', 'post-migrate.py')
    spec = importlib.util.spec_from_file_location('sgd_post_migrate', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.migrate


@tagged('post_install', '-at_install')
class TestGroupDiscuss(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.a, cls.b, cls.c = (new_test_user(cls.env, login=f'{n}.groupe@example.com', groups='base.group_portal')
                               for n in 'abc')

    def members(self, channel):
        return channel.channel_member_ids.partner_id

    def _users(self, value):
        if isinstance(value, (tuple, list)):
            return self.env['res.users'].concat(*value) if value else self.env['res.users']
        return value

    def _group(self, name="Randonnée", members=None, admins=None):
        return self.env['social_group.group'].create({
            'name': name,
            'member_ids': [(6, 0, self._users(members if members is not None else self.a | self.b).ids)],
            'admin_ids': [(6, 0, self._users(admins if admins is not None else self.a).ids)],
        })

    # ── Création : lobby (tous) + admin (administrateurs) ────────────────────

    def test_group_gets_lobby_and_admin_at_creation(self):
        group = self._group()
        lobby, admin = group.lobby_channel_id, group.admin_channel_id
        self.assertEqual(len(group.channel_ids), 2, "deux conversations à la création du groupe")
        self.assertEqual((lobby.social_group_kind, admin.social_group_kind), ('lobby', 'admin'))
        self.assertEqual(lobby.channel_type, 'group')
        self.assertEqual(admin.channel_type, 'group')
        self.assertEqual((lobby.social_group_id, admin.social_group_id), (group, group))
        self.assertEqual(lobby.name, "Randonnée")
        self.assertEqual(admin.name, "Admin — Randonnée")
        self.assertEqual(self.members(lobby), (self.a | self.b).partner_id, "le lobby : tous les membres du groupe")
        self.assertEqual(self.members(admin), self.a.partner_id, "l'admin : les administrateurs seulement")
        self.assertEqual(group.channel_id, lobby, "channel_id reste la conversation principale (lobby)")

    def test_admin_conversation_follows_admins(self):
        group = self._group()
        admin = group.admin_channel_id
        group.write({'admin_ids': [(4, self.b.id)]})
        self.assertEqual(self.members(admin), (self.a | self.b).partner_id, "un nouvel administrateur entre")
        group.write({'admin_ids': [(3, self.a.id)]})
        self.assertEqual(self.members(admin), self.b.partner_id, "un administrateur retiré en sort")

    def test_lobby_follows_members(self):
        group = self._group()
        lobby = group.lobby_channel_id
        group.write({'member_ids': [(4, self.c.id), (3, self.a.id)]})
        self.assertEqual(self.members(lobby), (self.b | self.c).partner_id, "arrivées et départs suivis")
        self.assertEqual(self.members(group.admin_channel_id), self.a.partner_id,
                         "a quitté les membres mais reste administrateur : toujours dans l'admin")

    def test_group_without_members_gets_its_conversations_later(self):
        group = self._group(members=(), admins=())
        self.assertFalse(group.channel_ids, "ni lobby ni admin sans membres ni administrateurs")
        group.member_ids = self.a
        self.assertEqual(self.members(group.lobby_channel_id), self.a.partner_id)
        self.assertFalse(group.admin_channel_id, "pas d'administrateur, pas de conversation admin")
        group.admin_ids = self.a
        self.assertEqual(self.members(group.admin_channel_id), self.a.partner_id, "créée dès le premier admin")

    def test_admin_only_group(self):
        """Un groupe dont les administrateurs ne sont pas membres : l'admin les contient quand même."""
        group = self._group(members=(self.b,), admins=(self.a,))
        self.assertEqual(self.members(group.lobby_channel_id), self.b.partner_id)
        self.assertEqual(self.members(group.admin_channel_id), self.a.partner_id)

    def test_renaming_the_group(self):
        group = self._group()
        other = group.with_user(self.a)._create_conversation("Souper de samedi")
        group.name = "Randonnée d'automne"
        self.assertEqual(group.lobby_channel_id.name, "Randonnée d'automne")
        self.assertEqual(group.admin_channel_id.name, "Admin — Randonnée d'automne")
        self.assertEqual(other.name, "Souper de samedi", "une conversation nommée garde son nom")

    def test_unlink_group_leaves_conversations_without_members(self):
        group = self._group()
        channels = group.channel_ids
        group.unlink()
        self.assertEqual(len(channels), 2)
        self.assertFalse(channels.channel_member_ids, "groupe supprimé : plus personne dans ses conversations")
        self.assertFalse(channels.social_group_id, "les conversations ne pointent plus sur le groupe supprimé")

    # ── Autre conversation dans le même groupe ───────────────────────────────

    def test_admin_creates_another_conversation(self):
        group = self._group()
        chat = group.with_user(self.a)._create_conversation("  Souper de samedi  ")
        self.assertEqual(chat.name, "Souper de samedi", "nom de la conversation, espaces retirés")
        self.assertEqual((chat.social_group_id, chat.social_group_kind), (group, 'other'))
        self.assertEqual(chat.channel_type, 'group')
        self.assertEqual(self.members(chat), (self.a | self.b).partner_id, "même audience que le lobby")
        self.assertEqual(len(group.channel_ids), 3)
        # Elle suit les membres du groupe, comme le lobby.
        group.write({'member_ids': [(4, self.c.id)]})
        self.assertEqual(self.members(chat), (self.a | self.b | self.c).partner_id)

    def test_member_cannot_create_conversation(self):
        group = self._group()
        with self.assertRaises(AccessError):
            group.with_user(self.b)._create_conversation("Réservé aux admins")
        self.assertEqual(len(group.channel_ids), 2, "aucune conversation créée")

    def test_admin_outside_the_group_cannot_create(self):
        """Un administrateur qui n'est pas membre : il ne crée pas de conversation, il n'en
        ferait pas partie (les conversations du groupe ont exactement ses membres actifs)."""
        group = self._group(members=(self.b,), admins=(self.a,))
        with self.assertRaises(AccessError):
            group.with_user(self.a)._create_conversation("Sans être membre")
        self.assertEqual(len(group.channel_ids), 2)

    def test_conversation_name_is_checked(self):
        group = self._group()
        with self.assertRaises(ValidationError):
            group.with_user(self.a)._create_conversation("   ")
        group.with_user(self.a)._create_conversation("Souper")
        with self.assertRaises(ValidationError):
            group.with_user(self.a)._create_conversation("souper")
        with self.assertRaises(ValidationError):
            group.with_user(self.a)._create_conversation("x" * 81)

    def test_conversation_order(self):
        group = self._group()
        past = group.with_user(self.a)._create_conversation("Ancienne")
        fresh = group.with_user(self.a)._create_conversation("Nouvelle")
        # Dernière activité : l'ancienne plus vieille que la nouvelle.
        past.sudo().write({'last_interest_dt': '2026-01-01 10:00:00'})
        fresh.sudo().write({'last_interest_dt': '2026-01-02 10:00:00'})
        ordered = group._ordered_conversations()
        self.assertEqual(
            [c.social_group_kind for c in ordered], ['lobby', 'admin', 'other', 'other'],
            "lobby d'abord, admin ensuite, puis les autres")
        self.assertEqual(ordered[2], fresh, "les autres par activité récente")
        self.assertEqual(ordered[3], past)

    # ── Installation et migration ────────────────────────────────────────────

    def test_existing_groups_at_installation(self):
        """Groupe d'avant 20.0.2.0.0 : son canal unique devient le lobby, l'admin est créée."""
        group = self._group()
        lobby, admin = group.lobby_channel_id, group.admin_channel_id
        # État d'avant la montée de version : un seul canal, aucun lien groupe → canal. La
        # colonne channel_id n'existe plus que sur une base montée depuis l'ancienne version —
        # on la recrée le temps du test (le DDL est annulé avec la transaction).
        self.env.flush_all()
        self.env.cr.execute("ALTER TABLE social_group_group ADD COLUMN IF NOT EXISTS channel_id integer")
        # Seulement les canaux et le groupe de ce test : d'autres groupes peuvent exister en base
        # (données de démonstration), et la migration relie d'après cette colonne.
        self.env.cr.execute(
            "UPDATE discuss_channel SET social_group_id = NULL, social_group_kind = 'other' "
            "WHERE id IN %s", [(lobby.id, admin.id)])
        self.env.cr.execute("UPDATE social_group_group SET channel_id = %s WHERE id = %s", [lobby.id, group.id])
        admin.unlink()
        self.env.flush_all()
        self.env.invalidate_all()
        group = self.env['social_group.group'].browse(group.id)
        self.assertFalse(group.channel_ids)

        _post_migrate()(self.env.cr, '20.0.1.0.0')
        self.env.invalidate_all()
        group = self.env['social_group.group'].browse(group.id)
        self.assertEqual(group.lobby_channel_id, lobby, "le canal existant devient le lobby, sans le recréer")
        self.assertEqual(len(group.channel_ids), 2, "aucune conversation en double : le lobby existant + l'admin")
        self.assertEqual(lobby.social_group_id, group)
        self.assertEqual(lobby.social_group_kind, 'lobby')
        self.assertTrue(group.admin_channel_id, "la conversation admin est créée par la migration")
        self.assertEqual(self.members(group.admin_channel_id), self.a.partner_id)
        self.assertEqual(self.members(lobby), (self.a | self.b).partner_id)

    def test_post_init_hook_creates_missing_conversations(self):
        group = self._group()
        group.admin_channel_id.unlink()
        _post_init_hook(self.env)
        self.assertTrue(group.admin_channel_id, "la conversation admin manquante est créée")
        self.assertTrue(group.lobby_channel_id)

    # ── Conversation active d'un membre dans un groupe ───────────────────────

    def active_rows(self, group, user):
        return self.env['social_group.active_chat'].sudo().search([
            ('group_id', '=', group.id), ('user_id', '=', user.id)])

    def test_active_conversation_defaults_to_lobby(self):
        group = self._group()
        lobby = group.lobby_channel_id
        self.assertEqual(group._active_conversation(self.a), lobby)
        self.assertEqual(group._active_conversation(self.b), lobby,
                         "sans conversation choisie, le lobby du groupe")
        self.assertFalse(self.active_rows(group, self.a), "aucune ligne tant que rien n'est choisi")

    def test_set_active_conversation_is_remembered_per_member(self):
        group = self._group()
        lobby = group.lobby_channel_id
        other = group.with_user(self.a)._create_conversation("Souper de samedi")
        group._set_active_conversation(self.a, other)
        self.assertEqual(group._active_conversation(self.a), other)
        self.assertEqual(group._active_conversation(self.b), lobby,
                         "le choix de a ne change pas celui de b")
        # Choisir deux fois (la même, puis une autre) ne crée jamais une seconde ligne.
        group._set_active_conversation(self.a, other)
        group._set_active_conversation(self.a, lobby)
        self.assertEqual(len(self.active_rows(group, self.a)), 1)
        self.assertEqual(self.active_rows(group, self.a).channel_id, lobby)
        self.assertEqual(group._active_conversation(self.a), lobby)
        # Chaque groupe a sa conversation active pour un même membre.
        elsewhere = self._group(name="Ailleurs")
        elsewhere._set_active_conversation(self.a, elsewhere.lobby_channel_id)
        self.assertEqual(group._active_conversation(self.a), lobby)
        self.assertEqual(len(self.active_rows(group, self.a)), 1)
        self.assertEqual(len(self.active_rows(elsewhere, self.a)), 1)

    def test_active_conversation_must_be_one_the_member_sees(self):
        group = self._group()
        with self.assertRaises(AccessError):
            group._set_active_conversation(self.b, group.admin_channel_id)  # b n'est pas administrateur
        elsewhere = self._group(name="Ailleurs", members=(self.b,), admins=(self.b,))
        with self.assertRaises(AccessError):
            group._set_active_conversation(self.a, elsewhere.lobby_channel_id)
        self.assertFalse(self.active_rows(group, self.b), "refus : aucune conversation mémorisée")

    def test_admin_conversation_can_be_active_for_an_admin(self):
        group = self._group()
        group._set_active_conversation(self.a, group.admin_channel_id)
        self.assertEqual(group._active_conversation(self.a), group.admin_channel_id)

    def test_active_conversation_falls_back_to_lobby(self):
        group = self._group()
        other = group.with_user(self.a)._create_conversation("Souper")
        group._set_active_conversation(self.a, other)
        # a n'est plus membre de cette conversation (retiré à la main) : retour au lobby.
        other.sudo().channel_member_ids.filtered(lambda m: m.partner_id == self.a.partner_id).unlink()
        self.assertEqual(group._active_conversation(self.a), group.lobby_channel_id,
                         "une conversation qu'on ne voit plus ne reste pas active")
        # b devient administrateur, choisit l'admin, puis cesse de l'être : retour au lobby.
        group.write({'admin_ids': [(4, self.b.id)]})
        group._set_active_conversation(self.b, group.admin_channel_id)
        self.assertEqual(group._active_conversation(self.b), group.admin_channel_id)
        group.write({'admin_ids': [(3, self.b.id)]})
        self.assertEqual(group._active_conversation(self.b), group.lobby_channel_id)

    def test_active_conversation_removed_with_the_group(self):
        group = self._group()
        group._set_active_conversation(self.a, group.lobby_channel_id)
        self.assertEqual(len(self.active_rows(group, self.a)), 1)
        group.unlink()
        self.assertFalse(self.env['social_group.active_chat'].sudo().search([('user_id', '=', self.a.id)]),
                         "le groupe supprimé emporte la conversation active de ses membres")
