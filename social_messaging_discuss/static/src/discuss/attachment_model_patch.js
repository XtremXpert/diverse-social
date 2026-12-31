import { Attachment } from "@mail/core/common/attachment_model";
import { patch } from "@web/core/utils/patch";

/**
 * Pièce jointe d'une conversation Diverse-Cité.
 *
 * Le serveur joint à la pièce jointe d'un canal l'URL du portail (`smd_url`), qui vérifie
 * l'appartenance à la conversation ; /web/image ne sert pas un canal privé à un membre du
 * portail. Les autres pièces jointes (chatter, documents) gardent leur URL habituelle.
 */
patch(Attachment.prototype, {
    get urlRoute() {
        return this.smd_url || super.urlRoute;
    },
});
