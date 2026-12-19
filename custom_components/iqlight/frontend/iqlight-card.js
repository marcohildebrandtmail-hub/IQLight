/* IQLight 0.2.0 · custom Lovelace card · zero dependencies */
import { escapeHtml } from "./iqlight-utils.js?v=0.2.0";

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
    if (!this._hass) return;
    await this._hass.callWS({ type: "iqlight/profile/activate", profile_id: id });
  }

  async _undo() {
    if (!this._hass) return;
    await this._hass.callWS({ type: "iqlight/undo" });
  }

  _render() {
    const title = this._config.title || "IQLight";
    const st = this._state;
    if (!st) {
      this.shadowRoot.innerHTML = `<style>${CARD_CSS}</style><ha-card><div class="title">${escapeHtml(title)}</div></ha-card>`;
      return;
    }

    this.shadowRoot.innerHTML = `
      <style>${CARD_CSS}</style>
      <ha-card>
        <div class="head">
          <div class="title">
            <ha-icon icon="mdi:lightbulb-group"></ha-icon>
            ${escapeHtml(title)}
          </div>
          <span class="badge ${st.automations_locked ? "lock" : "open"}">
            ${st.automations_locked ? "Automatik gesperrt" : "Automatik aktiv"}
          </span>
        </div>
        <div class="grid">
          ${st.profiles
            .map(
              (p) => `
              <button class="tile ${p.id === st.active_profile_id ? "active" : ""}" style="--accent:${escapeHtml(p.color)}" data-id="${escapeHtml(p.id)}">
                <ha-icon icon="${escapeHtml(p.icon)}"></ha-icon>
                <span>${escapeHtml(p.name)}</span>
              </button>`
            )
            .join("")}
        </div>
        ${
          st.undo_available
            ? `<div class="foot"><button id="undo-btn">Vorherigen Zustand wiederherstellen</button></div>`
            : ""
        }
      </ha-card>
    `;

    this.shadowRoot.querySelectorAll("[data-id]").forEach((el) =>
      el.addEventListener("click", () => this._activate(el.dataset.id))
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
