"""Install/upgrade hooks for diverse_club_social.

Five concerns, all idempotent and re-run on every upgrade via
migrations/<version>/post-migrate.py:

1. Activate French (Canada) and make it the default for new users
   + the Diverse-Cité website (with English kept as alternate).
2. Translate the website navigation menus to French.
3. Restrict member-only menus to group_social_user so anonymous
   visitors don't see — and click into — login redirects.
4. Apply the Diverse-Cité seal to res.company + website + favicon
   from static/src/img/marque/.

Website-level steps only touch the Diverse-Cité site (base.default_website,
see _diverse_websites): the other sites of the DB — e.g. Skyline on
ww2.diverse-cite.com — keep their own name, languages, menus and images.
"""
import base64
import json
import re
from odoo.tools.binary import BinaryBytes
import logging
import os

_logger = logging.getLogger(__name__)

_HERE = os.path.dirname(os.path.abspath(__file__))


# ── Constants ──────────────────────────────────────────────────────────

PUBLIC_URLS = frozenset({
    '/',
    '/contactus',
    '/event',
    '#',  # top-level menu containers with no own URL
})

# Entrées de navigation retirées du réseau privé : la boutique Odoo, les jeux
# du site d'exemple (CathGame, ThatGame!) et la section « Cours » (eLearning
# public d'Odoo). Rien de tout cela n'appartient au club ; les modules qui les
# déclarent restent installés, seule l'entrée de menu du site disparaît.
WITHDRAWN_NAV_URLS = ('/shop', '/cathgame', '/thatgame', '/slides')

# Numéro d'exemple des gabarits de démarrage d'Odoo (+1 555-555-5556) : ce
# n'est pas le numéro du club, il ne doit apparaître nulle part.
PLACEHOLDER_PHONE_MARK = '555-555-5556'

# URL → nom FR. The container menus (Community / My Network / My Account)
# share their URL with their first child, so they're handled separately
# by CONTAINER_FR below (matched by English name).
MENU_FR_BY_URL = {
    '/':                       'Accueil',
    '/discover':               'Découvrir',
    '/my/dashboard':           'Tableau de bord',
    '/my/profile/bdsm':        'Profil BDSM',
    '/my/stories':             'Stories',          # garde EN (jargon réseau social)
    '/shop':                   'Boutique',
    '/my/messages':            'Messages',
    '/my/chats':               'Messages',
    '/my/groups':              'Groupes',
    '/my/circles':             'Cercles',
    '/event':                  'Événements',
    '/search':                 'Recherche',
    '/social/notifications':   'Notifications',
    '/my/gallery':             'Galerie',
    '/governance':             'Gouvernance',
    '/my/negotiation':         'Négociations',
    '/my/vouching':            'Parrainages',
    '/contactus':              'Nous joindre',
    '/safety':                 'Sécurité',
    '/my/consent':             'Consentement',
    '/my/privacy':             'Confidentialité',
    '/my/membership':          'Adhésion',
}

CONTAINER_FR_BY_EN = {
    'Community':    'Communauté',
    'My Network':   'Mon réseau',
    'My Account':   'Mon compte',
}

# Cible de réorganisation de la nav : url de menu feuille → (conteneur, sequence).
# conteneur ∈ {'community','network','account'} — résolu par site en website.menu réel.
# Sépare l'activité sociale (network) des réglages compte/sécurité (account),
# et regroupe le contenu partagé (Stories/Galerie) sous community.
# Résultat : Communauté=5, Mon réseau=6, Mon compte=6 (aucun dropdown > 6).
NAV_LAYOUT = {
    '/discover':             ('community', 10),
    '/search':               ('community', 20),
    '/my/stories':           ('community', 30),
    '/my/gallery':           ('community', 40),
    '/governance':           ('community', 50),
    '/my/dashboard':         ('network',   10),
    '/my/messages':          ('network',   20),
    '/my/groups':            ('network',   30),
    '/my/circles':           ('network',   40),
    '/my/negotiation':       ('network',   50),
    '/social/notifications': ('network',   60),
    '/my/profile/bdsm':      ('account',   10),
    '/my/vouching':          ('account',   20),
    '/my/membership':        ('account',   30),
    '/safety':               ('account',   40),
    '/my/consent':           ('account',   50),
    '/my/privacy':           ('account',   60),
}


# ── 1. Language activation ─────────────────────────────────────────────

def _ensure_fr_ca(env):
    """Install fr_CA translations + set as default for new users."""
    Lang = env['res.lang']
    fr = Lang.with_context(active_test=False).search([('code', '=', 'fr_CA')], limit=1)
    if not fr:
        _logger.warning("res.lang fr_CA not in registry, skipping i18n setup")
        return
    if not fr.active:
        env['base.language.install'].create({
            'lang_ids': [(4, fr.id)],
            'overwrite': True,
        }).lang_install()
        _logger.info("Installed fr_CA translations")
    # Default lang for newly created res.users (existing users untouched)
    env['ir.default'].set('res.users', 'lang', 'fr_CA')

    # Ensure company partner lang is fr_CA (controls default lang for guests/emails)
    company = env.user.company_id
    if company.partner_id.lang != 'fr_CA':
        company.partner_id.sudo().write({'lang': 'fr_CA'})


def _diverse_websites(env):
    """The website(s) the setup applies to: the Diverse-Cité site only.

    It is base.default_website (website 1); fall back on the oldest site
    if that xmlid is gone. Every other website is left alone."""
    website = env.ref('base.default_website', raise_if_not_found=False)
    return website or env['website'].search([], order='id', limit=1)


# ── 2. Website language config ─────────────────────────────────────────

def _configure_websites(env):
    """For the Diverse-Cité website: fr_CA + en_US enabled, fr_CA default,
    name 'Diverse-Cité' (overrides Odoo's default 'My Website')."""
    fr = env['res.lang'].search([('code', '=', 'fr_CA')], limit=1)
    en = env['res.lang'].search([('code', '=', 'en_US')], limit=1)
    if not fr or not en:
        return
    for website in _diverse_websites(env):
        vals = {}
        target_langs = {fr.id, en.id}
        if set(website.language_ids.ids) != target_langs:
            vals['language_ids'] = [(6, 0, list(target_langs))]
        if website.default_lang_id != fr:
            vals['default_lang_id'] = fr.id
        if website.name != 'Diverse-Cité':
            vals['name'] = 'Diverse-Cité'
        if vals:
            website.write(vals)
            _logger.info("Configured website %s: %s", website.id, list(vals))


# ── 3. Menu translation ────────────────────────────────────────────────

def _translate_menus(env):
    """Add the fr_CA name to website menus where missing.

    Idempotent: only writes when the existing fr_CA name differs.
    Container menus (Community / My Network / My Account) are matched
    by their English name because they share a URL with a child.
    """
    Menu = env['website.menu']
    menus = Menu.search([('website_id', 'in', _diverse_websites(env).ids)])
    changed = 0
    for m in menus:
        en_name = m.with_context(lang='en_US').name or ''
        fr_name = MENU_FR_BY_URL.get(m.url) or CONTAINER_FR_BY_EN.get(en_name)
        if not fr_name:
            continue
        current_fr = m.with_context(lang='fr_CA').name
        if current_fr == fr_name:
            continue
        m.with_context(lang='fr_CA').write({'name': fr_name})
        changed += 1
    if changed:
        _logger.info("Translated %d website menus to fr_CA", changed)


# ── 4. Menu gating ─────────────────────────────────────────────────────

def _restrict_member_menus(env):
    """Add group_social_user to every website.menu whose URL isn't public.

    Idempotent: re-running adds the group only where it's missing.
    Applies to the Diverse-Cité website only (see _diverse_websites).
    """
    group = env.ref('social_base.group_social_user', raise_if_not_found=False)
    if not group:
        _logger.warning("group_social_user not found, skipping menu gating")
        return
    Menu = env['website.menu']
    menus = Menu.search([
        ('website_id', 'in', _diverse_websites(env).ids),
        ('url', '!=', False),
    ])
    changed = 0
    for menu in menus:
        if menu.url in PUBLIC_URLS:
            continue
        if group in menu.group_ids:
            continue
        menu.write({'group_ids': [(4, group.id)]})
        changed += 1
    if changed:
        _logger.info("Restricted %d website menus to group_social_user", changed)


def _open_contact_menu(env):
    """Make the Contact Us menu visible to anonymous visitors.

    `_restrict_member_menus` is additive: it never removes the group, so
    a menu gated by an earlier version stays hidden even once its URL is
    promoted into PUBLIC_URLS. This complements it by *stripping*
    group_social_user from the /contactus menu so the public user sees it.
    Idempotent: only writes when the group is still present.
    """
    group = env.ref('social_base.group_social_user', raise_if_not_found=False)
    if not group:
        _logger.warning("group_social_user not found, skipping contact menu opening")
        return
    menus = env['website.menu'].search([
        ('website_id', 'in', _diverse_websites(env).ids),
        ('url', '=', '/contactus'),
    ])
    changed = 0
    for menu in menus:
        if group in menu.group_ids:
            menu.write({'group_ids': [(3, group.id)]})
            changed += 1
    if changed:
        _logger.info("Opened Contact Us menu to anonymous visitors (%d)", changed)


# ── 5. Coquille : nav du club, sans le numéro d'exemple ────────────────

def _withdraw_offtopic_nav(env):
    """Retire de la navigation du réseau privé les entrées hors sujet.

    Boutique (``/shop``), CathGame (``/cathgame``), ThatGame! (``/thatgame``)
    et la section « Cours » (``/slides``, eLearning public d'Odoo) ne relèvent
    pas du club. Idempotent : supprime les ``website.menu`` du site qui
    portent ces adresses ; les modules qui les déclarent restent installés.
    """
    Menu = env['website.menu']
    removed = 0
    for website in _diverse_websites(env):
        menus = Menu.with_context(website_id=website.id).search([
            ('website_id', '=', website.id),
            ('url', 'in', list(WITHDRAWN_NAV_URLS)),
        ])
        for menu in menus:
            removed += 1
            menu.unlink()
    if removed:
        env['website'].invalidate_model(['menu_id'])
        _logger.info("Withdrew %d off-topic website menus", removed)


def _blank_placeholder_phone(env):
    """Efface le numéro d'exemple (+1 555-555-5556) de la compagnie du site.

    Un vrai numéro est laissé tel quel : seul le gabarit de démonstration part.
    """
    for company in _diverse_websites(env).company_id:
        if PLACEHOLDER_PHONE_MARK in (company.phone or ''):
            company.sudo().write({'phone': False})
            _logger.info("Blanked placeholder phone of company %s", company.id)


def _hide_placeholder_header_element(env):
    """L'en-tête du portail ne porte plus le numéro d'exemple.

    « +1 555-555-5556 » est le texte de l'élément de texte d'en-tête des
    gabarits de démarrage d'Odoo (clé ``website.header_text_element``). On
    désactive ce gabarit quand il porte le numéro d'exemple ; un texte
    d'en-tête réel (sans ce numéro) reste en place. Idempotent.
    """
    View = env['ir.ui.view'].with_context(active_test=False)
    views = View.search([('key', '=', 'website.header_text_element')])
    placeholders = views.filtered(
        lambda v: PLACEHOLDER_PHONE_MARK in (v.with_context(lang='en_US').arch_db or '')
        or PLACEHOLDER_PHONE_MARK in (v.arch_db or ''))
    if placeholders.filtered('active'):
        placeholders.filtered('active').write({'active': False})
        _logger.info("Hid %d placeholder header text element(s)", len(placeholders))


PLACEHOLDER_TEMPLATE_KEYS = ('website.footer_custom', 'website.header_text_element')

_PLACEHOLDER_ELEMENT_RE = re.compile(
    r'\s*<li>(?:(?!</li>).)*' + PLACEHOLDER_PHONE_MARK + r'(?:(?!</li>).)*</li>',
    re.S)


def _scrub_placeholder_phone(env):
    """Retire le numéro d'exemple des gabarits (pied de page, en-tête).

    Le numéro est écrit en clair dans les gabarits générés par les thèmes de
    démarrage d'Odoo ; on retire l'élément qui le porte, dans chaque langue
    où il est traduit. Idempotent.
    """
    cr = env.cr
    cr.execute(
        "SELECT id, arch_db FROM ir_ui_view WHERE key = ANY(%s) AND arch_db::text LIKE %s",
        (list(PLACEHOLDER_TEMPLATE_KEYS), '%' + PLACEHOLDER_PHONE_MARK + '%'),
    )
    rows = cr.fetchall()
    for view_id, arch_db in rows:
        cleaned = {
            lang: _PLACEHOLDER_ELEMENT_RE.sub('', text)
            for lang, text in (arch_db or {}).items()
            if isinstance(text, str)
        }
        if cleaned != arch_db:
            cr.execute(
                "UPDATE ir_ui_view SET arch_db = %s::jsonb WHERE id = %s",
                (json.dumps(cleaned), view_id),
            )
    if rows:
        env['ir.ui.view'].invalidate_model(['arch_db'])
        _logger.info("Scrubbed placeholder phone from %d template(s)", len(rows))


# ── 6. Logo + favicon ──────────────────────────────────────────────────

# Resolved relative to this hooks.py. Same files as the ones set on
# www.diverse-cite.com, so the byte comparison makes a re-run a no-op.
# - logo-societe : sceau noir et or + « Diverse-Cité » sur fond clair.
#   res.company.logo feeds the email layouts, the backend and the PDF
#   reports, all on white.
# - logo-site : sceau seul, round like the old medallion so the header
#   menu keeps its width.
_COMPANY_LOGO_REL_PATH = ('static', 'src', 'img', 'marque', 'logo-societe.png')
_WEBSITE_LOGO_REL_PATH = ('static', 'src', 'img', 'marque', 'logo-site.png')
_FAVICON_REL_PATH = ('static', 'src', 'img', 'marque', 'favicon.png')


def _differs(current, new):
    """Compare un champ Binary (BinaryValue en Odoo 20) au contenu voulu."""
    return bytes(current or b"") != bytes(new)


def _read_image_b64(*path_parts):
    """Return the raw bytes of a file relative to addons/diverse_club_social/.
    Returns None if the file is missing."""
    full = os.path.join(_HERE, *path_parts)
    if not os.path.exists(full):
        return None
    with open(full, 'rb') as f:
        # Odoo 20 : les champs Binary s'écrivent avec une BinaryValue (bytes bruts)
        return BinaryBytes(f.read())


def _apply_logo(env):
    """Set res.company.logo/favicon, website.logo and website.favicon from
    static/src/img/marque/. Idempotent: skips when the target already holds
    the same bytes.

    res.company.favicon matters because web_favicon (OCA) serves the
    *company* favicon whenever the render context has no website_id
    (i.e. the backend / web client). Without it the backend keeps the
    randomized default Odoo favicon."""
    company_logo = _read_image_b64(*_COMPANY_LOGO_REL_PATH)
    website_logo = _read_image_b64(*_WEBSITE_LOGO_REL_PATH)
    favicon = _read_image_b64(*_FAVICON_REL_PATH)
    if not (company_logo and website_logo):
        _logger.warning("Brand logos not found, skipping logo application")
        return
    # web_favicon adds res.company.favicon; guard for setups without it.
    company_has_favicon = 'favicon' in env['res.company']._fields
    for company in _diverse_websites(env).company_id:
        vals = {}
        if _differs(company.logo, company_logo):
            vals['logo'] = company_logo
        if favicon and company_has_favicon and _differs(company.favicon, favicon):
            vals['favicon'] = favicon
        if vals:
            company.write(vals)
            _logger.info("Set logo/favicon on res.company %s: %s", company.id, list(vals))
    # website.write() re-encodes the favicon as a 256 px ICO: compare against
    # that stored form, otherwise every run rewrites it.
    website_favicon = None
    if favicon:
        favicon_vals = {'favicon': favicon}
        env['website']._handle_favicon(favicon_vals)
        website_favicon = favicon_vals['favicon']
    for website in _diverse_websites(env):
        vals = {}
        if _differs(website.logo, website_logo):
            vals['logo'] = website_logo
        if website_favicon and _differs(website.favicon, website_favicon):
            vals['favicon'] = favicon
        if vals:
            website.write(vals)
            _logger.info("Set logo/favicon on website %s", website.id)


# ── 6. Repair an orphaned nav root ─────────────────────────────────────

def _ensure_website_menu_root(env):
    """Repair websites whose top-nav root (website.menu_id) is empty.

    Symptom: the whole top navigation renders empty for everyone (anonymous
    and members alike). Cause: the social leaf menus carry website_id=<site>
    while their container/root menus (defined in club_social_profile with no
    website_id) stayed website_id=False. Odoo's `website._compute_menu` only
    considers menus where website_id == the website, so it finds no parent-less
    (root) menu → website.menu_id is False → nothing is rendered.

    Fix: for any website whose menu_id is False *but* that already owns some
    menus (the broken split tree), adopt the remaining generic (website_id=False)
    menus — root + public containers — into that website, so a parent-less
    owned root exists again. Single-site safe; on a healthy install menu_id is
    set so this is a no-op. Runs first in the combined setup (the account
    container + nav reorg need a resolved root); the public menus it may adopt
    (Home/Shop/Events/Contact us) are all in PUBLIC_URLS, so the later
    _restrict_member_menus leaves them public.
    """
    Menu = env['website.menu']
    for website in _diverse_websites(env):
        if website.menu_id:
            continue  # nav root resolves → nothing to repair
        if not Menu.search_count([('website_id', '=', website.id)]):
            continue  # website owns no menu at all → not the split-tree case
        generic = Menu.search([('website_id', '=', False)])
        if not generic:
            continue
        generic.write({'website_id': website.id})
        env['website'].invalidate_model(['menu_id'])
        _logger.info(
            "Repaired nav root of website %s: adopted %d generic menus (menu_id now %s)",
            website.id, len(generic), website.menu_id.id,
        )


# ── 7. Navigation IA : 3 conteneurs équilibrés ────────────────────────

def _nav_containers(env, website):
    """Return (community, network, account) top-level container menus for a
    website, resolved by their English name among the children of the nav root.

    Resolving by en_US name (not env.ref) is robust to COW/website_id copies and
    to translation: _translate_menus only adds the fr_CA term, the en_US value
    stays 'Community'/'My Network'/'My Account'. Returns empty recordsets when a
    container is missing."""
    Menu = env['website.menu'].with_context(lang='en_US')
    root = website.menu_id
    if not root:
        empty = env['website.menu'].browse()
        return empty, empty, empty

    def by_name(name_en):
        return Menu.search([
            ('website_id', '=', website.id),
            ('parent_id', '=', root.id),
            ('name', '=', name_en),
        ], limit=1)

    return by_name('Community'), by_name('My Network'), by_name('My Account')


def _ensure_account_container(env):
    """Create the 'My Account' top-level nav container if missing.

    Created with website_id=<site> (never False) and parented to website.menu_id
    — creating it generic (website_id=False) would re-introduce the orphaned-root
    bug fixed by [[_ensure_website_menu_root]] (migration 1.0.6). Placed right
    after 'My Network'. Idempotent."""
    Menu = env['website.menu']
    for website in _diverse_websites(env):
        root = website.menu_id
        if not root:
            continue  # _ensure_website_menu_root must repair the root first
        _, network, account = _nav_containers(env, website)
        if account:
            continue
        seq = (network.sequence + 1) if network else 35
        Menu.create({
            'name': 'My Account',
            'url': '/my/home',
            'parent_id': root.id,
            'website_id': website.id,
            'sequence': seq,
        })
        env['website'].invalidate_model(['menu_id'])
        _logger.info("Created 'My Account' nav container on website %s (seq %s)", website.id, seq)


def _reorganize_nav(env):
    """Re-parent and re-sequence the social leaf menus into the 3 containers
    per NAV_LAYOUT, site-specifically and idempotently.

    Matches leaves by URL (not xmlid) so it is robust to modules not installed
    on a given site (e.g. lorage without negotiation/BDSM) and to COW copies.
    Excludes top-level containers that share a leaf's URL (e.g. the Community
    container historically carries url='/discover') via parent_id != root."""
    Menu = env['website.menu']
    for website in _diverse_websites(env):
        root = website.menu_id
        if not root:
            continue
        community, network, account = _nav_containers(env, website)
        targets = {'community': community, 'network': network, 'account': account}
        changed = 0
        # Fix container URLs so they point to real pages instead of '#' or '/'.
        # This prevents dead links when users click the parent menu item.
        CONTAINER_URLS = {
            community: '/discover',
            network: '/my/dashboard',
            account: '/my/home',
        }
        for container, target_url in CONTAINER_URLS.items():
            if container and container.url != target_url:
                container.url = target_url
                changed += 1
        # Keep the 3 member containers consecutive (Communauté, Mon réseau,
        # Mon compte) instead of interleaved with the public Shop/Events menus.
        for container, seq in ((community, 21), (network, 22), (account, 23)):
            if container and container.sequence != seq:
                container.sequence = seq
                changed += 1
        for url, (marker, seq) in NAV_LAYOUT.items():
            container = targets.get(marker)
            if not container:
                continue
            leaves = Menu.search([
                ('website_id', '=', website.id),
                ('url', '=', url),
                ('parent_id', '!=', root.id),
            ])
            for leaf in leaves:
                vals = {}
                if leaf.parent_id.id != container.id:
                    vals['parent_id'] = container.id
                if leaf.sequence != seq:
                    vals['sequence'] = seq
                if vals:
                    leaf.write(vals)
                    changed += 1
        if changed:
            env['website'].invalidate_model(['menu_id'])
            _logger.info("Reorganized %d nav menus on website %s", changed, website.id)


# ── Combined entry point ───────────────────────────────────────────────

def _apply_diverse_setup(env):
    """Run all setup steps in the order the next one expects."""
    _ensure_fr_ca(env)
    _configure_websites(env)
    _ensure_website_menu_root(env)    # ① root nav must exist before...
    _ensure_account_container(env)    # ② ...creating the 'My Account' container
    _reorganize_nav(env)              # ③ re-parent/re-sequence into 3 containers
    _translate_menus(env)             # ④ translate containers (incl. Mon compte) + leaves
    _restrict_member_menus(env)       # ⑤ gate non-public leaves
    _open_contact_menu(env)
    _withdraw_offtopic_nav(env)       # ⑥ boutique, jeux, cours : hors du réseau privé
    _hide_placeholder_header_element(env)
    _scrub_placeholder_phone(env)
    _blank_placeholder_phone(env)
    _apply_logo(env)


def post_init_hook(env):
    """Called once when diverse_club_social is first installed."""
    _apply_diverse_setup(env)
