/* IQLight 0.61.1 · custom Lovelace card · zero dependencies */
import { escapeHtml, liveSubscription } from "./iqlight-utils.js?v=0.61.1";
import { DESIGN_CSS, LOGO, masterSwitch } from "./iqlight-design.js?v=0.61.1";

const NOT_ALLOWED = "Dein Benutzerkonto hat dafür keine Berechtigung.";

const CARD_CSS = `
${DESIGN_CSS}
ha-card {
  display: block;
  container: controls / inline-size;
  color: var(--iq-ink);
  padding: 16px;
}
.head, .foot button, .tile, .status {
  display: flex;
  align-items: center;
  gap: 10px;
}
.head { margin-bottom: 14px; }
.title { font-size: 17px; font-weight: 600; line-height: 1.3; letter-spacing: -.3px; }
.status { font-size: 12px; line-height: 1.4; color: var(--iq-muted); margin-top: 2px; gap: 5px; }
.status ha-icon { --mdc-icon-size: 15px; }
.master-btn { margin-left: auto; }
.master-btn span { display: none; }
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 160px), 1fr));
  gap: 8px;
}
.tile {
  text-align: left;
  border-radius: 14px;
  padding: 10px;
  min-height: 62px;
  background: var(--iq-soft);
  border: 1px solid transparent;
  font-size: 13px;
  font-weight: 500;
  line-height: 1.35;
}
.tile .iq-icon { width: 34px; height: 34px; border-radius: 11px; }
.tile ha-icon { --mdc-icon-size: 21px; }
.tile .check { --mdc-icon-size: 17px; margin-left: auto; color: var(--iq-link); }
.tile.active { background: var(--iq-tint); border-color: var(--iq-link); font-weight: 600; }
.tile:not(:disabled):hover, .room-switch:hover { border-color: var(--iq-link); }
.rooms-head { font-size: 13px; font-weight: 500; margin-bottom: 6px; }
.room-switches { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
.foot { padding-top: 12px; }
.foot button {
  justify-content: center;
  width: 100%;
  color: var(--iq-link);
  font-size: 13px;
  font-weight: 500;
  border: none;
  border-radius: 10px;
  padding: 8px;
  background: transparent;
}
.foot button:hover { background: var(--iq-tint); }
@container controls (min-width: 470px) {
  .master-btn span { display: inline; }
}
@container controls (max-width: 355px) {
  .tile { gap: 6px; padding: 8px; }
  .tile .iq-icon { width: 28px; height: 30px; border-radius: 9px; }
  .tile .check { display: none; }
  .tile.active .iq-icon { background: var(--iq-primary); color: white; }
}
`;

class IQLightCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = {};
    this._state = null;
    this._unsub = null;
  }

  setConfig(config) {
    this._config = config || {};
    this._render();
  }

  set hass(hass) {
    const first = !this._hass && hass;
    this._hass = hass;
    if (first && this.isConnected) {
      this._connect(); // otherwise connectedCallback does it
    }
  }

  connectedCallback() {
    // Lovelace views and HA panels detach and re-attach elements; resubscribe so
    // live updates keep working after the element comes back.
    if (this._hass && !this._unsub) {
      this._connect();
    }
  }

  disconnectedCallback() {
    if (this._unsub) {
      this._unsub();
      this._unsub = null;
    }
  }

  _connect() {
    this._unsub = liveSubscription(this._hass.connection, {
      onState: (msg) => {
        this._state = msg;
        this._render();
      },
      onError: (err) => {
        this._denied = err?.code === "unauthorized";
        this._render();
      },
    });
  }

  /** Like callWS, but shows a failure as Home Assistant's own message at the bottom. */
  async _call(msg) {
    try {
      return await this._hass.callWS(msg);
    } catch (err) {
      const denied = err?.code === "unauthorized";
      const message = `IQLight: ${denied ? NOT_ALLOWED : err?.message || err}`;
      this.dispatchEvent(
        new CustomEvent("hass-notification", { bubbles: true, composed: true, detail: { message } })
      );
      return null;
    }
  }

  async _activate(id) {
    if (!this._hass || !this._canActivate()) return;
    await this._call({ type: "iqlight/profile/activate", profile_id: id });
  }

  async _setEnabled(enabled) {
    if (!this._hass) return;
    const res = await this._call({ type: "iqlight/set_enabled", enabled: Boolean(enabled) });
    if (res?.state) {
      this._state = res.state;
      this._render();
    }
  }

  async _setRoomEnabled(roomId, enabled) {
    if (!this._hass) return;
    const res = await this._call({
      type: "iqlight/room/set_enabled",
      room_id: roomId,
      enabled: Boolean(enabled),
    });
    if (res?.state) {
      this._state = res.state;
      this._render();
    }
  }

  async _undo() {
    if (!this._hass || !this._canActivate()) return;
    await this._call({ type: "iqlight/undo" });
  }

  _canActivate() {
    const st = this._state;
    return Boolean(st) && (st.can_activate ?? st.enabled !== false);
  }

  _render() {
    // Most changes in a room are not visible here: keep the focus and what is being pressed.
    const html = this._html();
    if (html === this._shown) return;
    this._shown = html;
    this.shadowRoot.innerHTML = html;
    this.shadowRoot.getElementById("master-btn")?.addEventListener("click", () =>
      this._setEnabled(this._state.enabled === false)
    );
    this.shadowRoot.querySelectorAll("[data-id]").forEach((el) =>
      el.addEventListener("click", () => this._activate(el.dataset.id))
    );
    this.shadowRoot.querySelectorAll("[data-room-switch]").forEach((el) =>
      el.addEventListener("click", () =>
        this._setRoomEnabled(el.dataset.roomSwitch, el.dataset.on !== "1")
      )
    );
    this.shadowRoot.getElementById("undo-btn")?.addEventListener("click", () => this._undo());
  }

  _html() {
    const title = this._config.title || "IQLight";
    const st = this._state;
    if (!st) {
      return `<style>${CARD_CSS}</style><ha-card><div class="title">${escapeHtml(title)}</div>${this._denied ? `<div class="status">${NOT_ALLOWED}</div>` : ""}</ha-card>`;
    }

    const enabled = st.enabled !== false;
    const rooms = st.rooms || [];
    const activeRoomCount = rooms.filter((rm) => Boolean(st.room_status?.[rm.id]?.room_switch)).length;
    const partialActive = !enabled && activeRoomCount > 0;
    const canActivate = this._canActivate();
    return `
      <style>${CARD_CSS}</style>
      <ha-card>
        <div class="head">
          ${LOGO}
          <div>
            <div class="title">${escapeHtml(title)}</div>
            <div class="status">
              <ha-icon icon="mdi:${!enabled ? "power" : st.automations_locked ? "lock-outline" : "lock-open-variant-outline"}"></ha-icon>
              ${partialActive ? `${activeRoomCount}/${rooms.length} Räume aktiv` : !enabled ? "Pausiert" : st.automations_locked ? "Externe Automatik gesperrt" : "Externe Automatik frei"}
            </div>
          </div>
          ${masterSwitch("master-btn", enabled)}
        </div>
        ${
          !enabled && (st.rooms || []).length
            ? `<div class="rooms-head">Raumschalter</div>
              <div class="room-switches">
                ${(st.rooms || [])
                  .map((room) => {
                    const on = Boolean(st.room_status?.[room.id]?.room_switch);
                    return `<button class="room-switch ${on ? "on" : "off"}" data-room-switch="${escapeHtml(room.id)}" aria-pressed="${on}" data-on="${on ? "1" : "0"}">
                      <ha-icon icon="${escapeHtml(room.icon || "mdi:sofa-outline")}" style="--mdc-icon-size:14px;"></ha-icon>
                      ${escapeHtml(room.name)} · ${on ? "An" : "Aus"}
                    </button>`;
                  })
                  .join("")}
              </div>`
            : ""
        }
        <div class="grid">
          ${st.profiles
            .map(
              (p) => `
              <button class="tile ${p.id === st.active_profile_id ? "active" : ""}" style="--accent:${escapeHtml(p.color)}" data-id="${escapeHtml(p.id)}" aria-pressed="${p.id === st.active_profile_id}" ${canActivate ? "" : "disabled"}>
                <span class="iq-icon"><ha-icon icon="${escapeHtml(p.icon)}"></ha-icon></span>
                <span>${escapeHtml(p.name)}</span>
                ${p.id === st.active_profile_id ? '<ha-icon class="check" icon="mdi:check-circle"></ha-icon>' : ""}
              </button>`
            )
            .join("")}
        </div>
        ${
          canActivate && st.undo_available
            ? `<div class="foot"><button id="undo-btn"><ha-icon icon="mdi:undo"></ha-icon> Vorherigen Zustand wiederherstellen</button></div>`
            : ""
        }
      </ha-card>
    `;
  }

  static getStubConfig() {
    return {};
  }

  static getConfigForm() {
    return {
      schema: [{ name: "title", selector: { text: {} } }],
      computeLabel: () => "Überschrift",
      computeHelper: () => "Leer lassen für „IQLight“",
    };
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  getCardSize() {
    return 1 + Math.ceil((this._state?.profiles?.length || 8) / 2);
  }
}

if (!customElements.get("iqlight-card")) {
  customElements.define("iqlight-card", IQLightCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "iqlight-card")) {
  window.customCards.push({
    type: "iqlight-card",
    name: "IQLight Lichtprofile",
    description: "1-Klick-Steuerung für alle IQLight-Lichtprofile",
  });
}
