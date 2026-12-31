from pathlib import Path

from odoo.tests import TransactionCase, tagged

CALL_END_ALONE = '/social_calling_discuss/static/src/js/call_end_alone.js'
RTC_FRONTEND_PATCH = '/social_calling_discuss/static/src/js/rtc_frontend_patch.js'
RTC_SERVICE = '/mail/static/src/discuss/call/common/rtc_service.js'
MODULE_DIR = Path(__file__).resolve().parent.parent


@tagged('post_install', '-at_install')
class TestCallEndAloneBundle(TransactionCase):
    """Le JS de fin d'appel doit voyager avec le client Discuss qu'il importe.

    Il importe ``@mail/discuss/call/common/rtc_service`` : déclaré dans un paquet qui ne
    contient pas le client Discuss (``web.assets_frontend``), il ne se charge jamais et
    laisse le portail sur l'avertissement d'Odoo.
    """

    def bundle_files(self, bundle):
        return [path for path, _full_path, _bundle, _modified
                in self.env['ir.asset']._get_asset_paths(bundle, {})]

    def test_served_with_the_public_discuss_page(self):
        files = self.bundle_files('mail.assets_public')
        self.assertIn(CALL_END_ALONE, files, "la page d'appel du portail héberge le JS")
        self.assertIn(RTC_SERVICE, files, "et l'import qu'il fait se résout dans le même paquet")

    def test_not_in_the_site_frontend_bundle(self):
        self.assertNotIn(CALL_END_ALONE, self.bundle_files('web.assets_frontend'),
                         "le site n'a pas de client Discuss : y déclarer le JS le casse")

    def test_kept_for_internal_users(self):
        files = self.bundle_files('web.assets_backend')
        self.assertIn(CALL_END_ALONE, files)
        self.assertIn(RTC_SERVICE, files)

    def test_rtc_frontend_patch_is_retired(self):
        """Le pansement ``rtc_frontend_patch.js`` n'est plus déclaré ni livré.

        Odoo 20 branche lui-même les services d'appel sur ``/discuss/channel/<id>``
        (``rtcService.dependencies`` + ``Rtc.start()``) : le fichier n'a plus lieu d'être
        dans les paquets qui portent le client Discuss.
        """
        for bundle in ('mail.assets_public', 'web.assets_frontend', 'web.assets_backend'):
            self.assertNotIn(RTC_FRONTEND_PATCH, self.bundle_files(bundle),
                             f"{bundle} ne déclare plus le pansement")
        self.assertFalse((MODULE_DIR / 'static/src/js/rtc_frontend_patch.js').exists(),
                         "le fichier du pansement est retiré du module")

    def test_disconnect_waits_for_the_server_message(self):
        """``notifyServerDisconnect`` laisse une grâce au message ``ended_alone``.

        Odoo retire la session du store avant de livrer le message (autre lot de bus) :
        sans attente, le patch tranche trop tôt et affiche l'avertissement d'Odoo.
        """
        js = (MODULE_DIR / 'static/src/js/call_end_alone.js').read_text()
        self.assertRegex(js, r'ENDED_ALONE_GRACE_MS\s*=\s*1_?000\s*;',
                         "la grâce est de 1 seconde")
        self.assertIn('patch(Rtc.prototype', js, "le patch porte sur Rtc.prototype")
        patch_body = js.split('patch(Rtc.prototype', 1)[1]
        self.assertIn('setTimeout', patch_body, "la décision est différée, pas immédiate")
        deferred = patch_body.split('setTimeout', 1)[1]
        self.assertIn('endedAlone.delete(sessionId)', deferred,
                      "le message du serveur est regardé au bout de la grâce, pas avant")
        self.assertIn('ENDED_ALONE_GRACE_MS', deferred)
