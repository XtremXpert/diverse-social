/** @odoo-module **/

/**
 * Lecteur d'appel vidéo du portail (/my/messages).
 *
 * L'appel se tient dans la page des messages, sans jamais ouvrir /discuss/channel :
 *  - le bouton « Appeler » d'une conversation (ou l'URL /my/messages?call=<id>, le room_url que
 *    la sonnerie envoie à l'appelé) demande d'abord la caméra et le micro — refusés, aucune
 *    session serveur n'est créée, donc personne ne sonne dans le vide ;
 *  - puis les routes JSON /my/messages/<id>/call/* (module social_mobile_call) négocient la
 *    session ; le média passe par le SFU d'Odoo avec son client officiel, `SfuClient` du bundle
 *    `mail.assets_odoo_sfu` (celui du rtc_service de Discuss). Pas de négociation maison, pas de
 *    client Discuss complet dans la page ;
 *  - la session est maintenue par un ping toutes les 25 s (Odoo efface une session sans nouvelles
 *    depuis 75 s) et libérée au raccrocher, à la fermeture de l'onglet (sendBeacon), ou quand le
 *    serveur dit qu'elle n'existe plus (410).
 *
 * Le jeton CSRF voyage dans l'URL (`?csrf_token=…`) : le dispatcheur d'Odoo ne lit pas de jeton
 * dans un corps JSON.
 */
import { loadBundle } from "@web/core/assets";

const PING_INTERVAL = 25_000;
const ENDED_DELAY = 1800;
const CONNECT_TIMEOUT = 10_000;
const SFU_BUNDLE = "mail.assets_odoo_sfu";

const ROUTES = {
    join: (id) => `/my/messages/${id}/call/join`,
    ping: (id) => `/my/messages/${id}/call/ping`,
    mute: (id) => `/my/messages/${id}/call/mute`,
    leave: (id) => `/my/messages/${id}/call/leave`,
};

const TEXT = {
    connecting: "Connexion à la caméra…",
    ringing: "Sonnerie…",
    "in-call": "En appel",
    ended: "Appel terminé",
    media_denied: "Accès à la caméra ou au micro refusé par le navigateur.",
    media_missing: "Aucune caméra ni micro disponible sur cet appareil.",
    not_found: "Conversation introuvable.",
    call_ended: "L'appel est terminé.",
    unavailable: "Les appels ne sont pas disponibles pour le moment.",
    sfu: "Le serveur d'appel ne répond pas. Réessayez dans un instant.",
    sfu_closed: "La connexion à l'appel a été fermée.",
    failed: "L'appel n'a pas pu démarrer.",
};

class PortalCallReader {
    constructor(root) {
        this.root = root;
        this.token = root.dataset.csrfToken || this._pageToken();
        this.overlay = root.querySelector("[data-o-smd-call-overlay]");
        this.noticeEl = root.querySelector("#o_smd_call_notice");
        this.localVideo = root.querySelector("#o_smd_call_local");
        this.remoteVideo = root.querySelector("#o_smd_call_remote");
        this.nameEl = root.querySelector("#o_smd_call_name");
        this.avatarEl = root.querySelector("#o_smd_call_avatar");
        this.statusEl = root.querySelector("#o_smd_call_status");
        this.state = "idle";
        this.channelId = null;
        this.sessionId = null;
        this.server = null;
        this.iceServers = [];
        this.localStream = null;
        this.audioTrack = null;
        this.videoTrack = null;
        this.remoteStreams = new Map();
        this.sfu = null;
        this.sfuModule = null;
        this.sfuConnected = false;
        this.pingTimer = null;
        this.closeTimer = null;
        this.connectTimer = null;
        this.ending = false;
    }

    // ── Mise en place ────────────────────────────────────────────────────────

    bind() {
        document.addEventListener("click", (ev) => {
            const button = ev.target.closest("[data-o-smd-call-start]");
            if (!button) {
                return;
            }
            ev.preventDefault();
            this.start(parseInt(button.dataset.channelId, 10));
        });
        for (const button of this.overlay.querySelectorAll("[data-o-smd-call-action]")) {
            button.addEventListener("click", () => this._onAction(button.dataset.oSmdCallAction));
        }
        const leave = () => this._beaconLeave();
        window.addEventListener("pagehide", leave);
        window.addEventListener("beforeunload", leave);
    }

    autostart() {
        // /my/messages?call=<id> : le room_url envoyé par la sonnerie.
        const channelId = parseInt(this.root.dataset.autoCallChannel || "", 10);
        if (channelId) {
            this.start(channelId);
        }
    }

    // ── Cycle d'un appel ─────────────────────────────────────────────────────

    async start(channelId) {
        if (!channelId || this.state !== "idle") {
            return;
        }
        this.channelId = channelId;
        this.ending = false;
        this._hideNotice();
        this._identity(channelId);
        this._setState("connecting");
        this._showOverlay();

        // Caméra et micro AVANT toute session serveur : refusés, rien ne sonne chez l'autre.
        let stream;
        try {
            stream = await navigator.mediaDevices.getUserMedia({video: true, audio: true});
        } catch (error) {
            this._fail(error && error.name === "NotFoundError" ? TEXT.media_missing : TEXT.media_denied);
            return;
        }
        if (this.state !== "connecting") {
            // L'appel a été abandonné pendant la demande de permission.
            for (const track of stream.getTracks()) {
                track.stop();
            }
            return;
        }
        this.localStream = stream;
        this.audioTrack = stream.getAudioTracks()[0] || null;
        this.videoTrack = stream.getVideoTracks()[0] || null;
        this.localVideo.srcObject = stream;

        const joined = await this._post(ROUTES.join(this.channelId), {});
        if (!joined.ok) {
            this._fail(this._errorMessage(joined.status, joined.data));
            return;
        }
        this.sessionId = joined.data.session_id;
        this.server = joined.data.server || {};
        this.iceServers = joined.data.ice_servers || [];
        this._applyCall(joined.data.call);
        this._startPing();
        await this._connectSfu();
    }

    _applyCall(call) {
        // « sonne » tant qu'on est seul dans la conversation ; « en appel » dès que l'autre est là.
        if (!call || this.ending) {
            return;
        }
        const others = (call.participants || []).filter((p) => !p.is_self).length;
        if (others > 0) {
            this._setState("in-call");
        } else if (this.state === "connecting" || this.state === "ringing") {
            this._setState("ringing");
        }
    }

    // ── Média : le SFU d'Odoo ────────────────────────────────────────────────

    _sfuModule() {
        if (typeof odoo === "undefined" || !odoo.loader) {
            return null;
        }
        for (const name of ["@mail/../lib/odoo_sfu/odoo_sfu", "@_custom/mail/../lib/odoo_sfu/odoo_sfu"]) {
            const found = odoo.loader.modules.get(name);
            if (found) {
                return found;
            }
        }
        for (const [name, mod] of odoo.loader.modules.entries()) {
            if (name.endsWith("lib/odoo_sfu/odoo_sfu")) {
                return mod;
            }
        }
        return null;
    }

    async _connectSfu() {
        let sfuModule = null;
        try {
            await loadBundle(SFU_BUNDLE);
            sfuModule = this._sfuModule();
        } catch (error) {
            sfuModule = null;
        }
        if (this.ending) {
            return;
        }
        if (!sfuModule) {
            await this._abort(TEXT.sfu);
            return;
        }
        this.sfuModule = sfuModule;
        this.sfu = new sfuModule.SfuClient();
        this.sfu.addEventListener("stateChange", (ev) => this._onSfuState(ev.detail && ev.detail.state));
        this.sfu.addEventListener("update", (ev) => {
            const detail = ev.detail || {};
            this._onSfuUpdate(detail.name, detail.payload);
        });
        this.connectTimer = setTimeout(() => {
            if (!this.sfuConnected) {
                this._abort(TEXT.sfu);
            }
        }, CONNECT_TIMEOUT);
        try {
            await this.sfu.connect(this.server.url, this.server.token, {
                channelUUID: this.server.channel_uuid,
                iceServers: this.iceServers,
            });
        } catch (error) {
            await this._abort(TEXT.sfu);
        }
    }

    _onSfuState(state) {
        if (!this.sfu || this.ending || !this.sfuModule) {
            return;
        }
        const states = this.sfuModule.SFU_CLIENT_STATE;
        if (state === states.CONNECTED) {
            this.sfuConnected = true;
            clearTimeout(this.connectTimer);
            if (this.audioTrack) {
                this.sfu.updateUpload("audio", this.audioTrack);
            }
            if (this.videoTrack) {
                this.sfu.updateUpload("camera", this.videoTrack);
            }
        } else if (state === states.CLOSED) {
            this._endCall(TEXT.sfu_closed);
        }
    }

    _onSfuUpdate(name, payload) {
        if (!this.sfu || !payload || this.ending || !this.sfuModule) {
            return;
        }
        const updates = this.sfuModule.CLIENT_UPDATE;
        if (name === updates.TRACK) {
            this._onRemoteTrack(payload);
        } else if (name === updates.DISCONNECT) {
            this._onRemoteLeave(payload.sessionId);
        }
    }

    _onRemoteTrack({sessionId, track}) {
        if (!track) {
            return;
        }
        let stream = this.remoteStreams.get(sessionId);
        if (!stream) {
            stream = new MediaStream();
            this.remoteStreams.set(sessionId, stream);
        }
        for (const existing of stream.getTracks()) {
            if (existing.kind === track.kind) {
                stream.removeTrack(existing);
            }
        }
        stream.addTrack(track);
        if (track.kind === "video") {
            this.remoteVideo.srcObject = stream;
            const played = this.remoteVideo.play();
            if (played && played.catch) {
                played.catch(() => {});
            }
        } else if (!this.remoteVideo.srcObject) {
            this.remoteVideo.srcObject = stream;
        }
        this._setState("in-call");
    }

    _onRemoteLeave(sessionId) {
        const stream = this.remoteStreams.get(sessionId);
        if (stream) {
            for (const track of stream.getTracks()) {
                track.stop();
            }
            this.remoteStreams.delete(sessionId);
        }
        if (!this.remoteStreams.size && this.state === "in-call") {
            // L'autre a raccroché : l'appel se termine, sans attendre le clic sur Raccrocher.
            this._endCall(TEXT.call_ended);
        }
    }

    // ── Boutons ──────────────────────────────────────────────────────────────

    _onAction(action) {
        if (action === "hangup") {
            if (this.state === "idle" || this.state === "ended") {
                return;
            }
            this._endCall(TEXT.ended);
        } else if (action === "mute") {
            this._toggleMute();
        } else if (action === "camera") {
            this._toggleCamera();
        }
    }

    async _toggleMute() {
        if (!this.audioTrack || this.state === "idle" || this.state === "ended") {
            return;
        }
        const muted = this.audioTrack.enabled; // on coupe si le micro est ouvert
        this.audioTrack.enabled = !muted;
        this._setPressed("mute", muted);
        if (!this.sessionId) {
            return;
        }
        const res = await this._post(ROUTES.mute(this.channelId), {
            session_id: this.sessionId,
            muted,
        });
        if (res.status === 410) {
            this._endCall(this._errorMessage(410, res.data));
        } else if (res.ok && res.data && res.data.call) {
            this._applyCall(res.data.call);
        }
    }

    _toggleCamera() {
        if (!this.videoTrack || this.state === "idle" || this.state === "ended") {
            return;
        }
        const off = this.videoTrack.enabled; // on coupe si la caméra est ouverte
        this.videoTrack.enabled = !off;
        this._setPressed("camera", off);
        this.localVideo.classList.toggle("o_smd_camera_off", off);
    }

    _setPressed(action, pressed) {
        const button = this.overlay.querySelector(`[data-o-smd-call-action="${action}"]`);
        if (button) {
            button.setAttribute("aria-pressed", pressed ? "true" : "false");
        }
    }

    // ── Maintien de la session ───────────────────────────────────────────────

    _startPing() {
        this._stopPing();
        this.pingTimer = setInterval(() => this._ping(), PING_INTERVAL);
    }

    _stopPing() {
        if (this.pingTimer) {
            clearInterval(this.pingTimer);
            this.pingTimer = null;
        }
    }

    async _ping() {
        if (!this.sessionId || this.ending) {
            return;
        }
        const res = await this._post(ROUTES.ping(this.channelId), {session_id: this.sessionId});
        if (res.status === 410) {
            this._endCall(this._errorMessage(410, res.data));
            return;
        }
        if (res.ok && res.data && res.data.call) {
            this._applyCall(res.data.call);
        }
    }

    _beaconLeave() {
        if (!this.sessionId || !this.channelId) {
            return;
        }
        const sessionId = this.sessionId;
        this.sessionId = null;
        const url = `${ROUTES.leave(this.channelId)}?csrf_token=${encodeURIComponent(this.token)}`;
        const body = JSON.stringify({session_id: sessionId});
        try {
            if (navigator.sendBeacon && navigator.sendBeacon(url, new Blob([body], {type: "application/json"}))) {
                return;
            }
        } catch (error) {
            // sendBeacon indisponible : fetch keepalive
        }
        try {
            fetch(url, {
                method: "POST",
                credentials: "same-origin",
                keepalive: true,
                headers: {"Content-Type": "application/json"},
                body,
            });
        } catch (error) {
            // l'onglet se ferme : le serveur effacera la session après 75 s
        }
    }

    // ── Fin et nettoyage ─────────────────────────────────────────────────────

    async _abort(message) {
        // SFU injoignable : on ne laisse pas de session derrière soi.
        const sessionId = this.sessionId;
        this.sessionId = null;
        this._stopPing();
        if (sessionId && this.channelId) {
            await this._post(ROUTES.leave(this.channelId), {session_id: sessionId});
        }
        this._fail(message);
    }

    _endCall(reason) {
        if (this.ending) {
            return;
        }
        this.ending = true;
        this._stopPing();
        const sessionId = this.sessionId;
        this.sessionId = null;
        if (sessionId && this.channelId) {
            this._post(ROUTES.leave(this.channelId), {session_id: sessionId});
        }
        this._disconnectSfu();
        this._stopLocalMedia();
        this._clearRemote();
        this._setState("ended");
        if (reason) {
            this.statusEl.textContent = reason;
        }
        clearTimeout(this.closeTimer);
        this.closeTimer = setTimeout(() => this._finish(), ENDED_DELAY);
    }

    _finish() {
        this.ending = false;
        this.channelId = null;
        this.server = null;
        this.iceServers = [];
        this._setState("idle");
        this._hideOverlay();
    }

    _fail(message) {
        this.ending = false;
        this._stopPing();
        this._disconnectSfu();
        this._stopLocalMedia();
        this._clearRemote();
        clearTimeout(this.closeTimer);
        this.sessionId = null;
        this.channelId = null;
        this.server = null;
        this.iceServers = [];
        this._setState("idle");
        this._hideOverlay();
        this._notice(message);
    }

    _disconnectSfu() {
        clearTimeout(this.connectTimer);
        const sfu = this.sfu;
        this.sfu = null;
        this.sfuConnected = false;
        if (sfu) {
            try {
                sfu.disconnect();
            } catch (error) {
                // déjà fermé
            }
        }
    }

    _stopLocalMedia() {
        if (this.localStream) {
            for (const track of this.localStream.getTracks()) {
                track.stop();
            }
        }
        this.localStream = null;
        this.audioTrack = null;
        this.videoTrack = null;
        this.localVideo.srcObject = null;
        this.localVideo.classList.remove("o_smd_camera_off");
        this._setPressed("mute", false);
        this._setPressed("camera", false);
    }

    _clearRemote() {
        for (const stream of this.remoteStreams.values()) {
            for (const track of stream.getTracks()) {
                track.stop();
            }
        }
        this.remoteStreams.clear();
        this.remoteVideo.srcObject = null;
    }

    // ── Écran ────────────────────────────────────────────────────────────────

    _identity(channelId) {
        const row = document.querySelector(`[data-o-smd-chat-row="${channelId}"]`);
        this.nameEl.textContent = (row && row.dataset.displayName) || "Appel";
        // L'avatar est celui que la liste des conversations a déjà rendu : le lecteur ne
        // fabrique aucune URL d'image pour les données de la conversation.
        const img = row ? row.querySelector(".o_smd_avatar img") : null;
        const src = img ? img.getAttribute("src") : "";
        if (src) {
            this.avatarEl.src = src;
            this.avatarEl.hidden = false;
        } else {
            this.avatarEl.removeAttribute("src");
            this.avatarEl.hidden = true;
        }
    }

    _setState(state, text) {
        this.state = state;
        this.overlay.dataset.callState = state;
        this.root.dataset.callState = state;
        const label = text || TEXT[state] || "";
        this.statusEl.textContent = label;
    }

    _showOverlay() {
        this.overlay.hidden = false;
    }

    _hideOverlay() {
        this.overlay.hidden = true;
    }

    _notice(message) {
        this.noticeEl.textContent = message || TEXT.failed;
        this.noticeEl.hidden = false;
    }

    _hideNotice() {
        this.noticeEl.textContent = "";
        this.noticeEl.hidden = true;
    }

    // ── Réseau ───────────────────────────────────────────────────────────────

    async _post(url, payload) {
        const target = `${url}?csrf_token=${encodeURIComponent(this.token)}`;
        try {
            const response = await fetch(target, {
                method: "POST",
                credentials: "same-origin",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify(payload || {}),
            });
            let data = null;
            try {
                data = await response.json();
            } catch (error) {
                data = null;
            }
            return {ok: response.ok, status: response.status, data};
        } catch (error) {
            return {ok: false, status: 0, data: null};
        }
    }

    _errorMessage(status, data) {
        const serverMessage = data && data.error && data.error.message;
        // 403 : le message du portail tel quel (blocage, conversation en lecture seule).
        if (status === 403) {
            return serverMessage || TEXT.failed;
        }
        if (status === 410) {
            return serverMessage || TEXT.call_ended;
        }
        if (status === 503) {
            return serverMessage || TEXT.unavailable;
        }
        if (status === 404) {
            return serverMessage || TEXT.not_found;
        }
        return serverMessage || TEXT.failed;
    }

    _pageToken() {
        // Repli : le jeton csrf_token de la page (odoo.csrf_token, meta ou champ caché).
        if (typeof odoo !== "undefined" && odoo.csrf_token) {
            return odoo.csrf_token;
        }
        const meta = document.querySelector('meta[name="csrf-token"]');
        if (meta) {
            return meta.getAttribute("content") || "";
        }
        const input = document.querySelector('input[name="csrf_token"]');
        return input ? input.value : "";
    }
}

function boot() {
    const root = document.querySelector("[data-o-smd-call-root]");
    if (!root || root.dataset.callReader === "1") {
        return;
    }
    root.dataset.callReader = "1";
    const reader = new PortalCallReader(root);
    reader.bind();
    reader.autostart();
    // Marqueur de disponibilité pour les tests navigateur (sans effet fonctionnel).
    document.documentElement.dataset.oSmdCallReader = "1";
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
} else {
    boot();
}
