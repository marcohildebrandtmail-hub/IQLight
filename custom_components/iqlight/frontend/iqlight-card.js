/* IQLight 0.11.0 · custom Lovelace card · zero dependencies */
import { escapeHtml } from "./iqlight-utils.js?v=0.11.0";

const CARD_CSS = `
ha-card { padding: 14px; }
.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
}
.title { font-size: 15px; font-weight: 700; display: flex; align-items: center; gap: 8px; }
.badge {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
}
.badge.lock { background: rgba(245,158,11,0.18); color: #f59e0b; }
.badge.open { background: rgba(16,185,129,0.18); color: #10b981; }
.badge.off { background: rgba(239,68,68,0.18); color: #ef4444; }
.head-right { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.master-btn {
  appearance: none;
  border: 1px solid transparent;
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.master-btn.on { background: rgba(16,185,129,0.2); color: #10b981; border-color: rgba(16,185,129,0.45); }
.master-btn.off { background: rgba(239,68,68,0.2); color: #ef4444; border-color: rgba(239,68,68,0.45); }
.grid.disabled { opacity: 0.45; }
.tile:disabled { cursor: not-allowed; }
.rooms-head { font-size: 12px; font-weight: 700; opacity: 0.8; margin: 4px 0 6px; }
.room-switches { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.room-switch {
  appearance: none;
  border: 1px solid transparent;
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.room-switch.on { background: rgba(16,185,129,0.2); color: #10b981; border-color: rgba(16,185,129,0.45); }
.room-switch.off { background: rgba(107,114,128,0.18); color: var(--secondary-text-color, #9ca3af); border-color: rgba(107,114,128,0.4); }
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
  gap: 8px;
}
.tile {
  appearance: none;
  border: 1px solid var(--divider-color, rgba(255,255,255,0.12));
  background: var(--secondary-background-color, rgba(128,128,128,0.08));
  color: var(--primary-text-color);
  border-radius: 12px;
  padding: 10px 8px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  font-weight: 600;
  text-align: center;
}
.tile.active {
  background: var(--accent, #3b82f6);
  border-color: transparent;
  color: #fff;
}
.foot {
  margin-top: 10px;
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.foot button {
  appearance: none;
  border: 1px solid var(--divider-color, rgba(255,255,255,0.14));
  background: transparent;
  color: var(--primary-text-color);
  border-radius: 8px;
  padding: 5px 10px;
  font-size: 11px;
  cursor: pointer;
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
    if (first) {
      this._connect();
    }
  }

  connectedCallback() {
    // Lovelace views and HA panels detach and re-attach elements; resubscribe so
    // live updates keep working after the element comes back.
    if (this._hass && !this._unsub && !this._connecting) {
      this._connect();
    }
  }

  disconnectedCallback() {
    if (this._unsub) {
      this._unsub();
      this._unsub = null;
    }
  }

  async _connect() {
    this._connecting = true;
    try {
      const sub = await this._hass.connection.subscribeMessage(
        (msg) => {
          this._state = msg;
          this._render();
        },
        { type: "iqlight/subscribe" }
      );
      if (!this.isConnected) {
        sub();
        return;
      }
      this._unsub = sub;
      this._state = await this._hass.callWS({ type: "iqlight/get" });
      this._render();
    } catch {
      this._render();
    } finally {
      this._connecting = false;
    }
  }

  async _activate(id) {
    if (!this._hass || this._state?.enabled === false) return;
    await this._hass.callWS({ type: "iqlight/profile/activate", profile_id: id });
  }

  async _setEnabled(enabled) {
    if (!this._hass) return;
    const res = await this._hass.callWS({ type: "iqlight/set_enabled", enabled: Boolean(enabled) });
    if (res?.state) {
      this._state = res.state;
      this._render();
    }
  }

  async _setRoomEnabled(roomId, enabled) {
    if (!this._hass) return;
    const res = await this._hass.callWS({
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
    if (!this._hass || this._state?.enabled === false) return;
    await this._hass.callWS({ type: "iqlight/undo" });
  }

  _render() {
    const title = this._config.title || "IQLight";
    const st = this._state;
    if (!st) {
      this.shadowRoot.innerHTML = `<style>${CARD_CSS}</style><ha-card><div class="title">${escapeHtml(title)}</div></ha-card>`;
      return;
    }

    const enabled = st.enabled !== false;
    const rooms = st.rooms || [];
    const activeRoomCount = rooms.filter((rm) => Boolean(st.room_status?.[rm.id]?.room_switch)).length;
    const partialActive = !enabled && activeRoomCount > 0;
    this.shadowRoot.innerHTML = `
      <style>${CARD_CSS}</style>
      <ha-card>
        <div class="head">
          <div class="title">
            <ha-icon icon="mdi:lightbulb-group"></ha-icon>
            ${escapeHtml(title)}
          </div>
          <div class="head-right">
            <button id="master-btn" class="master-btn ${enabled ? "on" : "off"}" title="IQLight Hauptschalter">
              <ha-icon icon="${enabled ? "mdi:power" : "mdi:power-off"}" style="--mdc-icon-size:14px;"></ha-icon>
              ${enabled ? "AN" : "AUS"}
            </button>
            <span class="badge ${partialActive ? "lock" : !enabled ? "off" : st.automations_locked ? "lock" : "open"}">
              ${partialActive ? `${activeRoomCount}/${rooms.length} Räume aktiv` : !enabled ? "Pausiert" : st.automations_locked ? "Automatik gesperrt" : "Automatik aktiv"}
            </span>
          </div>
        </div>
        ${
          !enabled && (st.rooms || []).length
            ? `<div class="rooms-head">Raumschalter</div>
              <div class="room-switches">
                ${(st.rooms || [])
                  .map((room) => {
                    const on = Boolean(st.room_status?.[room.id]?.room_switch);
                    return `<button class="room-switch ${on ? "on" : "off"}" data-room-switch="${escapeHtml(room.id)}" data-on="${on ? "1" : "0"}">
                      <ha-icon icon="${escapeHtml(room.icon || "mdi:sofa-outline")}" style="--mdc-icon-size:14px;"></ha-icon>
                      ${escapeHtml(room.name)}
                    </button>`;
                  })
                  .join("")}
              </div>`
            : ""
        }
        <div class="grid ${enabled ? "" : "disabled"}">
          ${st.profiles
            .map(
              (p) => `
              <button class="tile ${p.id === st.active_profile_id ? "active" : ""}" style="--accent:${escapeHtml(p.color)}" data-id="${escapeHtml(p.id)}" ${enabled ? "" : "disabled"}>
                <ha-icon icon="${escapeHtml(p.icon)}"></ha-icon>
                <span>${escapeHtml(p.name)}</span>
              </button>`
            )
            .join("")}
        </div>
        ${
          enabled && st.undo_available
            ? `<div class="foot"><button id="undo-btn">Vorherigen Zustand wiederherstellen</button></div>`
            : ""
        }
      </ha-card>
    `;

    this.shadowRoot.getElementById("master-btn")?.addEventListener("click", () => this._setEnabled(!enabled));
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

  getCardSize() {
    return 3;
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
