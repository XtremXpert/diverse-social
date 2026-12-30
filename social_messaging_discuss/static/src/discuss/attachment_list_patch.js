import { AttachmentList } from "@mail/core/common/attachment_list";
import { patch } from "@web/core/utils/patch";

/**
 * Listes de pièces jointes de Discuss : la photo d'une conversation s'affiche avec sa
 * miniature (512 px au plus, calculée par le serveur), le fichier avec sa taille lisible.
 */
patch(AttachmentList.prototype, {
    getImageUrl(attachment) {
        if (attachment.smd_thumb_url) {
            // smd_thumb_url porte déjà « ?thumb=1 » : « &unique » pour le cache du navigateur.
            const unique = attachment.checksum ? `&unique=${attachment.checksum}` : "";
            return `${attachment.smd_thumb_url}${unique}`;
        }
        return super.getImageUrl(attachment);
    },
    /** Taille du fichier en clair (« 12 Ko », « 3 Mo »). */
    smdFileSize(attachment) {
        const size = attachment.file_size || 0;
        if (size < 1024) {
            return `${size} o`;
        }
        if (size < 1024 * 1024) {
            return `${Math.round(size / 1024)} Ko`;
        }
        return `${Math.round(size / (1024 * 1024))} Mo`;
    },
});
