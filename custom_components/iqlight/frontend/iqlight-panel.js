/* IQLight 0.12.1 · native ES module sidebar panel · zero build step */
import {
  PRESET_COLORS,
  PRESET_ICONS,
  brightnessToPercent,
  escapeHtml,
  formatTimestamp,
  groupItemsByArea,
  itemSummary,
  itemSwatchColor,
  percentToBrightness,
  profileStatsText,
} from "./iqlight-utils.js?v=0.12.1";
import { bindCombinedTab, renderCombinedTab } from "./iqlight-combined.js?v=0.12.1";
import { bindModeRooms, bindRoomsTab, renderModeRooms, renderRoomsTab } from "./iqlight-rooms.js?v=0.12.1";

const FRONTEND_VERSION = "0.12.1";
const PANEL_TAG = "iqlight-panel-0-12-1";

const PANEL_CSS = `
:host {
  display: block;
  overflow-anchor: none;
  min-height: 100vh;
  background: var(--primary-background-color, #111827);
  color: var(--primary-text-color, #f3f4f6);
  font-family: var(--paper-font-body1_-_font-family, system-ui, -apple-system, sans-serif);
}
* { box-sizing: border-box; }
.wrap {
  max-width: 1120px;
  margin: 0 auto;
  padding: 16px 16px 48px;
}
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
}
.brand-icon {
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: linear-gradient(135deg, #3b82f6, #8b5cf6);
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
}
.brand h1 {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  letter-spacing: -0.01em;
}
.brand small {
  color: var(--secondary-text-color, #9ca3af);
  font-size: 12px;
}
.status-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--card-background-color, #1f2937);
  border: 1px solid var(--divider-color, rgba(255,255,255,0.09));
  border-left: 5px solid var(--accent, #10b981);
  margin-bottom: 16px;
}
.status-main {
  display: flex;
  align-items: center;
  gap: 12px;
}
.status-title {
  font-size: 16px;
  font-weight: 700;
}
.status-sub {
  font-size: 12px;
  color: var(--secondary-text-color, #9ca3af);
  margin-top: 2px;
}
.badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
}
.badge-lock { background: rgba(245, 158, 11, 0.18); color: #f59e0b; }
.badge-open { background: rgba(16, 185, 129, 0.18); color: #10b981; }
.badge-info { background: rgba(59, 130, 246, 0.16); color: #60a5fa; }
.tabs,
.section,
.room-card {
  scroll-margin-top: 72px;
}
.kelvin-range::-webkit-slider-thumb {
  -webkit-appearance: none;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: #fff;
  border: 2px solid var(--primary-color, #3b82f6);
  box-shadow: 0 1px 4px rgba(0,0,0,0.35);
}
.kelvin-range::-moz-range-thumb {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #fff;
  border: 2px solid var(--primary-color, #3b82f6);
}
.room-rules-slot { grid-column: 1 / -1; }
.room-rules-slot > .section { margin-bottom: 0; }
.tabs {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  padding-bottom: 6px;
  margin-bottom: 16px;
  border-bottom: 1px solid var(--divider-color, rgba(255,255,255,0.09));
}
.tab {
  appearance: none;
  border: none;
  background: transparent;
  color: var(--secondary-text-color, #9ca3af);
  padding: 9px 14px;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.tab:hover { background: rgba(128,128,128,0.12); color: var(--primary-text-color); }
.tab.active {
  background: var(--primary-color, #3b82f6);
  color: #fff;
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
  gap: 14px;
}
.card {
  background: var(--card-background-color, #1f2937);
  border: 1px solid var(--divider-color, rgba(255,255,255,0.09));
  border-radius: 14px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  position: relative;
}
.card.active-card {
  border-color: var(--accent, #3b82f6);
  box-shadow: 0 0 0 1px var(--accent, #3b82f6);
}
.card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}
.card-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
.pill-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  flex-shrink: 0;
}
.card-name { font-size: 15px; font-weight: 700; }
.card-desc {
  font-size: 12px;
  color: var(--secondary-text-color, #9ca3af);
  line-height: 1.4;
}
.card-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: auto;
  padding-top: 6px;
}
.btn {
  appearance: none;
  border: 1px solid var(--divider-color, rgba(255,255,255,0.14));
  background: transparent;
  color: var(--primary-text-color);
  padding: 8px 12px;
  border-radius: 10px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.btn:hover { background: rgba(128,128,128,0.14); }
.btn-primary {
  background: var(--primary-color, #3b82f6);
  border-color: transparent;
  color: #fff;
}
.btn-primary:hover { filter: brightness(1.08); background: var(--primary-color, #3b82f6); }
.btn-danger { color: #ef4444; border-color: rgba(239,68,68,0.35); }
.btn-danger:hover { background: rgba(239,68,68,0.12); }
.btn-sm { padding: 6px 9px; font-size: 11px; }
.section {
  background: var(--card-background-color, #1f2937);
  border: 1px solid var(--divider-color, rgba(255,255,255,0.09));
  border-radius: 14px;
  padding: 16px;
  margin-bottom: 14px;
}
.section h2 {
  margin: 0 0 12px;
  font-size: 15px;
  font-weight: 700;
}
.form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}
label.field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 12px;
  font-weight: 600;
  color: var(--secondary-text-color, #9ca3af);
}
input[type="text"], input[type="number"], input[type="time"], select, textarea {
  width: 100%;
  padding: 9px 11px;
  border-radius: 9px;
  border: 1px solid var(--divider-color, rgba(255,255,255,0.16));
  background: var(--primary-background-color, #111827);
  color: var(--primary-text-color, #f3f4f6);
  font-size: 13px;
}
input[type="color"] {
  width: 36px;
  height: 32px;
  padding: 2px;
  border-radius: 7px;
  border: 1px solid var(--divider-color, rgba(255,255,255,0.16));
  background: var(--primary-background-color, #111827);
  cursor: pointer;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.chip {
  border: 1px solid var(--divider-color, rgba(255,255,255,0.16));
  background: transparent;
  color: var(--primary-text-color);
  border-radius: 999px;
  padding: 5px 11px;
  font-size: 12px;
  cursor: pointer;
}
.chip.selected {
  background: var(--primary-color, #3b82f6);
  border-color: transparent;
  color: #fff;
}
.check-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  margin: 6px 0;
  cursor: pointer;
}
.item-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 10px;
  border-bottom: 1px solid var(--divider-color, rgba(255,255,255,0.07));
  flex-wrap: wrap;
}
.item-row:last-child { border-bottom: none; }
.item-left {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 180px;
  flex: 1;
}
.swatch {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  border: 1px solid rgba(255,255,255,0.28);
  flex-shrink: 0;
}
.item-meta { font-size: 11px; color: var(--secondary-text-color, #9ca3af); }
.toast {
  position: fixed;
  right: 16px;
  bottom: 16px;
  z-index: 99;
  padding: 10px 14px;
  border-radius: 10px;
  background: #111827;
  color: #fff;
  border: 1px solid rgba(255,255,255,0.16);
  box-shadow: 0 8px 24px rgba(0,0,0,0.35);
  font-size: 13px;
}
.toast.err { background: #7f1d1d; }
.notice {
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(59,130,246,0.12);
  border: 1px solid rgba(59,130,246,0.28);
  font-size: 12px;
  line-height: 1.45;
  margin-bottom: 12px;
}
.swatch-picker { display: flex; gap: 6px; flex-wrap: wrap; }
.color-dot {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: 2px solid transparent;
  cursor: pointer;
}
.room-slots {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  margin-top: 10px;
}
.room-slot {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  padding: 6px 8px;
  border-radius: 8px;
  background: rgba(128,128,128,0.08);
}
.room-slot b { margin-left: auto; }
.room-editor-slots {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
  margin-top: 14px;
}
.room-box {
  border: 1px solid var(--divider-color, rgba(255,255,255,0.12));
  border-radius: 12px;
  padding: 12px;
  margin-bottom: 10px;
}
details.room-box > summary {
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  list-style: none;
}
details.room-box > summary::-webkit-details-marker { display: none; }
details.room-box[open] > summary { margin-bottom: 10px; }
.room-box-body { padding-top: 4px; }
.form-grid.compact { margin-top: 8px; }
.chip-x {
  border: none;
  background: transparent;
  color: inherit;
  cursor: pointer;
  font-size: 14px;
  padding: 0 0 0 4px;
}
.color-dot.selected { border-color: #fff; transform: scale(1.1); }
.pill-icon.sm { width: 28px; height: 28px; border-radius: 8px; }
.room-mode-box { background: rgba(128,128,128,0.04); }
.pill-badges { display: inline-flex; flex-wrap: wrap; gap: 5px; margin-left: auto; }
.sub-card {
  background: rgba(128,128,128,0.06);
  border: 1px solid var(--divider-color, rgba(255,255,255,0.08));
  border-radius: 10px;
  padding: 11px 12px;
  margin-top: 10px;
}
.sub-card-title {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  font-size: 13px;
  font-weight: 700;
  margin-bottom: 6px;
}
.override-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding: 7px 0;
  border-bottom: 1px solid var(--divider-color, rgba(255,255,255,0.07));
  font-size: 12px;
}
.override-row:last-child { border-bottom: none; }
.override-fields {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  flex: 1;
  justify-content: flex-end;
}
.override-fields select { width: auto; min-width: 140px; max-width: 240px; }
.kind-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.01em;
  background: color-mix(in srgb, var(--kc, #6b7280) 22%, transparent);
  color: var(--kc, #d1d5db);
  border: 1px solid color-mix(in srgb, var(--kc, #6b7280) 45%, transparent);
  white-space: nowrap;
}
.filter-row { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 6px; }
.chip.chip-sm { padding: 3px 8px; font-size: 11px; }
.mode-pills { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.mode-pills .chip { display: inline-flex; align-items: center; gap: 5px; }
.kelvin-btns { display: inline-flex; gap: 3px; }
.kelvin-btns .btn-sm { padding: 4px 6px; font-size: 10px; }
.master-btn {
  appearance: none;
  border: 1px solid transparent;
  border-radius: 999px;
  padding: 8px 14px;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.master-btn.on { background: rgba(16,185,129,0.2); color: #10b981; border-color: rgba(16,185,129,0.45); }
.master-btn.off { background: rgba(239,68,68,0.2); color: #ef4444; border-color: rgba(239,68,68,0.45); }
.master-off-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 12px 15px;
  border-radius: 12px;
  background: rgba(239,68,68,0.12);
  border: 1px solid rgba(239,68,68,0.38);
  color: var(--primary-text-color, #f3f4f6);
  font-size: 13px;
  line-height: 1.4;
  margin-bottom: 14px;
}
.btn:disabled { opacity: 0.45; cursor: not-allowed; }
.room-switches { display: flex; flex-wrap: wrap; gap: 6px; width: 100%; }
.room-switch {
  appearance: none;
  border: 1px solid transparent;
  border-radius: 999px;
  padding: 6px 12px;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.room-switch.on { background: rgba(16,185,129,0.2); color: #10b981; border-color: rgba(16,185,129,0.45); }
.room-switch.off { background: rgba(107,114,128,0.18); color: var(--secondary-text-color, #9ca3af); border-color: rgba(107,114,128,0.4); }
.motion-flow {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 10px;
  background: rgba(59, 130, 246, 0.08);
  border: 1px solid rgba(59, 130, 246, 0.22);
  font-size: 12px;
  margin-bottom: 10px;
}
.motion-flow b { font-weight: 700; }
.motion-flow .arrow { color: var(--primary-color, #3b82f6); font-weight: 700; }
.power-note {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 6px 10px;
  border-radius: 9px;
  background: rgba(249, 115, 22, 0.1);
  border: 1px solid rgba(249, 115, 22, 0.28);
  font-size: 12px;
  margin-bottom: 10px;
}
.seg-toggle {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--divider-color, rgba(128, 128, 128, 0.35));
  border-radius: 999px;
  overflow: hidden;
  background: rgba(128, 128, 128, 0.08);
  flex-shrink: 0;
}
.seg-btn {
  appearance: none;
  border: none;
  background: transparent;
  color: var(--secondary-text-color, #9ca3af);
  font-size: 11px;
  font-weight: 700;
  padding: 4px 10px;
  cursor: pointer;
  line-height: 1.2;
}
.seg-btn.active {
  background: var(--primary-color, #3b82f6);
  color: #fff;
}
.global-hint {
  font-size: 12px;
  color: var(--secondary-text-color, #9ca3af);
  padding: 6px 10px;
  border-radius: 8px;
  background: rgba(128, 128, 128, 0.08);
  margin-bottom: 8px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.subpanel-toggle {
  appearance: none;
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 7px 10px;
  border-radius: 8px;
  border: 1px dashed var(--divider-color, rgba(128, 128, 128, 0.35));
  background: rgba(128, 128, 128, 0.06);
  color: var(--primary-text-color, #f3f4f6);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  text-align: left;
}
.subpanel-toggle:hover { background: rgba(128, 128, 128, 0.14); }
.warn-hint {
  font-size: 12px;
  color: #f59e0b;
  padding: 6px 10px;
  border-radius: 8px;
  background: rgba(245, 158, 11, 0.12);
  border: 1px solid rgba(245, 158, 11, 0.32);
  margin-bottom: 6px;
}
.sub-card.muted {
  opacity: 0.78;
  padding: 9px 12px;
}
.drawer-footer {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--divider-color, rgba(255, 255, 255, 0.09));
}
.cal-box {
  margin-top: 8px;
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(20, 184, 166, 0.08);
  border: 1px solid rgba(20, 184, 166, 0.32);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.cal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  flex-wrap: wrap;
  font-size: 12px;
  font-weight: 700;
}
.cal-row {
  padding: 9px 10px;
  border-radius: 9px;
  background: rgba(128, 128, 128, 0.06);
  border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.08));
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.cal-slider-row {
  display: grid;
  grid-template-columns: minmax(82px, 108px) 1fr minmax(58px, auto);
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.cal-range {
  width: 100%;
  accent-color: #14b8a6;
  cursor: pointer;
  margin: 0;
  min-height: 28px;
}
.cal-val {
  text-align: right;
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  font-size: 12px;
  white-space: nowrap;
}
`;

class IQLightPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._unsub = null;
    this._state = null;
    this._catalog = null;
    this._tab = "profiles";
    this._toast = null;
    this._toastTimer = null;

    // Snapshot tab state
    this._snapName = "";
    this._snapIcon = "mdi:party-popper";
    this._snapColor = "#8b5cf6";
    this._snapDesc = "";
    this._snapAreas = new Set();
    this._snapIncludeOff = false;
    this._snapIncludePresets = true;
    this._snapSkipGroups = true;
    this._snapLock = true;
    this._snapPreview = null;

    // Editor tab state
    this._editProfile = null;
    this._editProfileDirty = false;
    this._editAdvancedOpen = false;
    this._addEntityId = "";
    this._openModeRooms = new Set();
    this._openSubPanels = new Set();
    this._showAllBlockers = false;

    // Rooms tab state
    this._editRoom = null;
    this._roomSlotFilters = {};
    this._roomRulesId = null;
    this._roomRulesModeId = null;
    this._roomRulesDraft = null;
    this._roomRulesDirty = false;
    this._roomsGlobalOpen = false;
    this._roomsGlobalModeId = null;
    this._roomsGlobalDraft = null;
    this._roomsGlobalDirty = false;

    // Combined CCT lights & calibration state
    this._editCombined = null;
    this._clReplaceInRooms = true;
    this._calDrafts = {};
    this._calPreviewTimers = {};
    this._roomCalOpen = false;
    this._roomCalKelvin = 5000;

    // Banner / settings state
    this._masterRoomsOpen = false;
    this._settingsDraft = null;
    this._deferredRender = false;
  }

  set hass(hass) {
    const first = !this._hass && hass;
    this._hass = hass;
    if (first) {
      this._connect();
    }
  }

  // HA sets `narrow` on custom panels; kept for compatibility.
  set narrow(value) {
    this._narrow = Boolean(value);
  }

  get narrow() {
    return Boolean(this._narrow);
  }

  // The panel body is re-rendered with innerHTML on every state push. The
  // IQAlarm-style navigation bar lives outside it, so taps are never lost to a
  // live re-render and the menu button stays reachable while scrolling.
  _contentRoot() {
    let content = this.shadowRoot.getElementById("iq-content");
    if (!content) {
      this.shadowRoot.innerHTML = `<div id="iq-nav"></div><div id="iq-content"></div>`;
      content = this.shadowRoot.getElementById("iq-content");
    }
    this._renderNav();
    return content;
  }

  _renderNav() {
    const nav = this.shadowRoot.getElementById("iq-nav");
    if (!nav || nav.dataset.ready === "1") return;
    nav.dataset.ready = "1";
    nav.innerHTML = `
      <style>
        .ha-nav {
          position: sticky;
          top: 0;
          z-index: 10;
          display: flex;
          align-items: center;
          gap: 10px;
          min-height: 58px;
          padding: 6px 10px;
          padding-top: calc(6px + env(safe-area-inset-top, 0px));
          background: var(--card-background-color, #1e293b);
          color: var(--primary-text-color, #f3f4f6);
          border-bottom: 1px solid var(--divider-color, rgba(128, 128, 128, 0.22));
          box-sizing: border-box;
        }
        .ha-nav-btn {
          width: 42px;
          height: 42px;
          flex-shrink: 0;
          border: none;
          border-radius: 50%;
          background: transparent;
          color: inherit;
          display: flex;
          align-items: center;
          justify-content: center;
          cursor: pointer;
          -webkit-tap-highlight-color: transparent;
        }
        .ha-nav-btn:hover { background: rgba(128, 128, 128, 0.14); }
        .ha-nav-btn:active { background: rgba(128, 128, 128, 0.24); }
        .ha-nav-brand {
          display: flex;
          align-items: center;
          gap: 10px;
          flex: 1;
          min-width: 0;
        }
        .ha-nav-logo {
          width: 36px;
          height: 36px;
          flex-shrink: 0;
          border-radius: 10px;
          background: linear-gradient(135deg, #3b82f6, #8b5cf6);
          color: #fff;
          display: flex;
          align-items: center;
          justify-content: center;
          box-shadow: 0 3px 10px rgba(99, 102, 241, 0.35);
        }
        .ha-nav-copy { min-width: 0; }
        .ha-nav-title {
          font-size: 17px;
          font-weight: 700;
          line-height: 1.15;
          letter-spacing: -0.01em;
        }
        .ha-nav-sub {
          font-size: 11px;
          color: var(--secondary-text-color, #9ca3af);
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
      </style>
      <header class="ha-nav">
        <button class="ha-nav-btn" id="btn-ha-menu" title="Seitenmenü öffnen" aria-label="Seitenmenü öffnen">
          <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
            <line x1="3" y1="6" x2="21" y2="6"></line>
            <line x1="3" y1="12" x2="21" y2="12"></line>
            <line x1="3" y1="18" x2="21" y2="18"></line>
          </svg>
        </button>
        <div class="ha-nav-brand">
          <div class="ha-nav-logo"><ha-icon icon="mdi:lightbulb-group" style="--mdc-icon-size:20px;"></ha-icon></div>
          <div class="ha-nav-copy">
            <div class="ha-nav-title">IQLight</div>
            <div class="ha-nav-sub">Lichtmodi, Räume &amp; Bewegungsmelder · v${FRONTEND_VERSION}</div>
          </div>
        </div>
        <button class="ha-nav-btn" id="btn-ha-home" title="Zur Startseite" aria-label="Zur Startseite">
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M3 10.5L12 3l9 7.5"></path>
            <path d="M5 9.5V20h14V9.5"></path>
          </svg>
        </button>
      </header>`;
    nav.querySelector("#btn-ha-menu").addEventListener("click", () => this._toggleHaMenu());
    nav.querySelector("#btn-ha-home").addEventListener("click", () => this._navigateHome());
  }

  // Same event HA's and IQAlarm's menu buttons fire; opens the sidebar drawer.
  _toggleHaMenu() {
    this.dispatchEvent(
      new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true })
    );
  }

  // Escape hatch that always works: go to HA's default dashboard the same way
  // HA's navigate() does.
  _navigateHome() {
    window.history.pushState(null, "", "/");
    const ev = new Event("location-changed", { bubbles: true, composed: true });
    ev.detail = { replace: false };
    window.dispatchEvent(ev);
  }

  connectedCallback() {
    this._renderNav();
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
          this._renderUnlessTyping();
        },
        { type: "iqlight/subscribe" }
      );
      if (!this.isConnected) {
        sub();
        return;
      }
      this._unsub = sub;
      this._state = await this._hass.callWS({ type: "iqlight/get" });
      this._catalog = await this._hass.callWS({ type: "iqlight/catalog" });
      this._render();
    } catch (err) {
      this._showToast(`Verbindungsfehler: ${err?.message || err}`, true);
      this._render();
    } finally {
      this._connecting = false;
    }
  }

  // Live pushes (e.g. motion in a room) must not steal focus while typing.
  _renderUnlessTyping() {
    const active = this.shadowRoot.activeElement;
    if (active && ["INPUT", "SELECT", "TEXTAREA"].includes(active.tagName)) {
      if (!this._deferredRender) {
        this._deferredRender = true;
        active.addEventListener(
          "blur",
          () => {
            this._deferredRender = false;
            setTimeout(() => this._render(), 0);
          },
          { once: true }
        );
      }
      return;
    }
    this._render();
  }

  _newMode() {
    this._editProfile = {
      name: "Neuer Modus",
      icon: "mdi:party-popper",
      color: "#8b5cf6",
      description: "",
      lock_automations: true,
      locked_areas: [],
      sync_blockers: [],
      items: [],
      transition: 1,
      repeat_count: 1,
      room_defaults: {
        motion_enabled: false,
        motion_off_minutes: 5,
        motion_off_action: "off",
        motion_lux_sensor: null,
        motion_max_lux: null,
        motion_only_when_dark: false,
        motion_time_from: null,
        motion_time_to: null,
        switch_action: "ignore",
        switch_brightness_pct: 100,
        switch_pause_minutes: 0,
        window_action: "normal",
      },
      rooms: {},
    };
    this._editProfileDirty = false;
    this._tab = "editor";
    this._scrollTo = ".tabs";
    this._render();
  }

  _confirmDiscard(targetTab = null) {
    const leavingRooms =
      this._tab === "rooms" &&
      targetTab !== "rooms" &&
      (this._roomRulesDirty || this._roomsGlobalDirty);
    const leavingEditor =
      this._tab === "editor" && targetTab !== "editor" && this._editProfileDirty;
    if (targetTab === null) {
      if (!this._editProfileDirty && !this._roomRulesDirty && !this._roomsGlobalDirty) return true;
      return window.confirm("Du hast ungespeicherte Änderungen. Wirklich verwerfen?");
    }
    if (!leavingRooms && !leavingEditor) return true;
    if (!window.confirm("Du hast ungespeicherte Änderungen. Wirklich verwerfen?")) return false;
    if (leavingRooms) {
      this._roomRulesDirty = false;
      this._roomRulesDraft = null;
      this._roomRulesId = null;
      this._roomsGlobalDirty = false;
      this._roomsGlobalOpen = false;
      this._roomsGlobalDraft = null;
    }
    if (leavingEditor) {
      this._editProfileDirty = false;
      const saved = this._editProfile?.id
        ? (this._state?.profiles || []).find((x) => x.id === this._editProfile.id)
        : null;
      this._editProfile = saved ? JSON.parse(JSON.stringify(saved)) : null;
    }
    return true;
  }

  _markEditDirty() {
    this._editProfileDirty = true;
    this.shadowRoot?.querySelectorAll('[data-dirty-badge="ed"]').forEach((el) => {
      el.style.display = "";
    });
  }

  _showToast(message, isErr = false) {
    this._toast = { message, isErr };
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => {
      this._toast = null;
      this._render();
    }, 4200);
    this._render();
  }

  async _activate(profileId) {
    try {
      const res = await this._hass.callWS({
        type: "iqlight/profile/activate",
        profile_id: profileId,
      });
      this._state = res.state;
      const r = res.result;
      const errNote = r.errors?.length ? ` (${r.errors.length} Hinweise)` : "";
      const prof = res.state.profiles.find((p) => p.id === profileId);
      this._showToast(`Modus „${prof?.name || profileId}“ aktiv${r.applied ? ` · ${r.applied} Elemente geschaltet` : ""}${errNote}`);
    } catch (err) {
      this._showToast(`Fehler: ${err?.message || err}`, true);
    }
  }

  async _undo() {
    try {
      const res = await this._hass.callWS({ type: "iqlight/undo", switch_to_normal: false });
      this._state = res.state;
      this._showToast(`Vorheriger Zustand wiederhergestellt (${res.result.applied} Elemente)`);
    } catch (err) {
      this._showToast(`Fehler beim Rückgängigmachen: ${err?.message || err}`, true);
    }
  }

  async _loadPreview() {
    try {
      const res = await this._hass.callWS({
        type: "iqlight/preview_capture",
        areas: Array.from(this._snapAreas),
        include_off: this._snapIncludeOff,
        include_presets: this._snapIncludePresets,
        skip_light_groups: this._snapSkipGroups,
      });
      this._snapPreview = res.items || [];
      this._render();
    } catch (err) {
      this._showToast(`Vorschau fehlgeschlagen: ${err?.message || err}`, true);
    }
  }

  async _saveSnapshot(overwriteProfileId = null) {
    const name = overwriteProfileId
      ? this._state.profiles.find((p) => p.id === overwriteProfileId)?.name || this._snapName
      : this._snapName.trim();
    if (!name) {
      this._showToast("Bitte zuerst einen Namen für den Modus eingeben", true);
      return;
    }
    try {
      const payload = {
        type: "iqlight/profile/capture",
        name,
        icon: this._snapIcon,
        color: this._snapColor,
        description: this._snapDesc,
        areas: Array.from(this._snapAreas),
        include_off: this._snapIncludeOff,
        include_presets: this._snapIncludePresets,
        skip_light_groups: this._snapSkipGroups,
        lock_automations: this._snapLock,
      };
      if (overwriteProfileId) payload.profile_id = overwriteProfileId;
      const res = await this._hass.callWS(payload);
      this._state = res.state;
      this._snapName = "";
      this._snapDesc = "";
      this._snapPreview = null;
      this._tab = "profiles";
      this._showToast(
        `Modus „${res.profile.name}“ gespeichert (${res.profile.items.length} Elemente)`
      );
    } catch (err) {
      this._showToast(`Speichern fehlgeschlagen: ${err?.message || err}`, true);
    }
  }

  async _duplicateProfile(profileId) {
    try {
      const res = await this._hass.callWS({
        type: "iqlight/profile/duplicate",
        profile_id: profileId,
      });
      this._state = res.state;
      this._editProfile = JSON.parse(JSON.stringify(res.profile));
      this._editProfileDirty = false;
      this._tab = "editor";
      this._scrollTo = ".tabs";
      this._showToast(`Modus „${res.profile.name}“ erstellt`);
    } catch (err) {
      this._showToast(`Duplizieren fehlgeschlagen: ${err?.message || err}`, true);
    }
  }

  async _deleteProfile(profileId) {
    const prof = this._state?.profiles?.find((p) => p.id === profileId);
    if (!prof) return;
    if (!window.confirm(`Modus „${prof.name}“ wirklich löschen?`)) return;
    try {
      const res = await this._hass.callWS({
        type: "iqlight/profile/delete",
        profile_id: profileId,
      });
      this._state = res.state;
      if (this._editProfile?.id === profileId) {
        this._editProfile = null;
        this._editProfileDirty = false;
      }
      this._showToast(`Modus „${prof.name}“ gelöscht`);
    } catch (err) {
      this._showToast(`Löschen fehlgeschlagen: ${err?.message || err}`, true);
    }
  }

  _openEditor(profileId) {
    const prof = this._state?.profiles?.find((p) => p.id === profileId);
    if (!prof) return;
    this._editProfile = JSON.parse(JSON.stringify(prof));
    this._editProfileDirty = false;
    this._tab = "editor";
    this._scrollTo = ".tabs";
    this._render();
  }

  async _saveEditor() {
    if (!this._editProfile) return;
    try {
      const res = await this._hass.callWS({
        type: "iqlight/profile/save",
        profile: this._editProfile,
      });
      this._state = res.state;
      this._editProfile = JSON.parse(JSON.stringify(res.profile));
      this._editProfileDirty = false;
      this._showToast(`Modus „${res.profile.name}“ gespeichert`);
    } catch (err) {
      this._showToast(`Speichern fehlgeschlagen: ${err?.message || err}`, true);
    }
  }

  async _setEnabled(enabled) {
    try {
      const res = await this._hass.callWS({
        type: "iqlight/set_enabled",
        enabled: Boolean(enabled),
      });
      this._state = res.state;
      this._showToast(
        res.enabled
          ? "IQLight eingeschaltet"
          : "Hauptschalter AUS – nur Räume mit Raumschalter AN werden gesteuert"
      );
    } catch (err) {
      this._showToast(`Fehler: ${err?.message || err}`, true);
    }
  }

  async _setRoomEnabled(roomId, enabled) {
    try {
      const res = await this._hass.callWS({
        type: "iqlight/room/set_enabled",
        room_id: roomId,
        enabled: Boolean(enabled),
      });
      this._state = res.state;
      const name = (res.state.rooms || []).find((x) => x.id === roomId)?.name || roomId;
      this._showToast(`Raumschalter ${name}: ${res.enabled ? "AN" : "AUS"}`);
    } catch (err) {
      this._showToast(`Fehler: ${err?.message || err}`, true);
    }
  }

  _renderRoomSwitches() {
    const st = this._state;
    const rooms = st.rooms || [];
    if (!rooms.length) {
      return `<div class="item-meta">Noch keine Räume angelegt. Sobald es Räume gibt, kannst du sie hier einzeln einschalten.</div>`;
    }
    const status = st.room_status || {};
    return `<div class="room-switches">${rooms
      .map((room) => {
        const on = Boolean(status[room.id]?.room_switch);
        return `<button class="room-switch ${on ? "on" : "off"}" data-room-switch="${escapeHtml(room.id)}" data-on="${on ? "1" : "0"}" title="Raumschalter ${escapeHtml(room.name)}">
          <ha-icon icon="${escapeHtml(room.icon || "mdi:sofa-outline")}" style="--mdc-icon-size:14px;"></ha-icon>
          ${escapeHtml(room.name)}: ${on ? "AN" : "AUS"}
        </button>`;
      })
      .join("")}</div>`;
  }

  async _saveSettings(formData) {
    try {
      const res = await this._hass.callWS({
        type: "iqlight/settings/save",
        settings: formData,
      });
      this._state = res.state;
      this._settingsDraft = JSON.parse(JSON.stringify(res.state?.settings || {}));
      this._showToast("Einstellungen gespeichert");
    } catch (err) {
      this._showToast(`Fehler: ${err?.message || err}`, true);
    }
  }

  _renderProfilesTab() {
    const profiles = this._state?.profiles || [];
    const activeId = this._state?.active_profile_id;
    const enabled = this._state?.enabled !== false;
    return `
      <div style="display:flex;justify-content:flex-end;margin-bottom:10px;">
        <button class="btn btn-primary" id="btn-new-mode"><ha-icon icon="mdi:plus"></ha-icon> Neuer Modus</button>
      </div>
      <div class="grid">
        ${profiles
          .map((p) => {
            const isActive = p.id === activeId;
            return `
            <div class="card ${isActive ? "active-card" : ""}" style="--accent:${escapeHtml(p.color)}">
              <div class="card-head">
                <div class="card-title-row">
                  <div class="pill-icon" style="background:${escapeHtml(p.color)}">
                    <ha-icon icon="${escapeHtml(p.icon)}"></ha-icon>
                  </div>
                  <div>
                    <div class="card-name">${escapeHtml(p.name)}</div>
                    <div class="item-meta">${escapeHtml(profileStatsText(p))}</div>
                  </div>
                </div>
                <span class="badge ${p.room_defaults?.motion_enabled ? "badge-open" : "badge-lock"}">
                  <ha-icon icon="${p.room_defaults?.motion_enabled ? "mdi:motion-sensor" : "mdi:motion-sensor-off"}" style="--mdc-icon-size:14px;"></ha-icon>
                  ${p.room_defaults?.motion_enabled ? "Bewegung" : "Ohne Bewegung"}
                </span>
              </div>
              ${p.description ? `<div class="card-desc">${escapeHtml(p.description)}</div>` : ""}
              <div class="card-actions">
                <button class="btn btn-primary" data-act="activate" data-id="${escapeHtml(p.id)}" ${enabled ? "" : `disabled title="Hauptschalter ist AUS"`}>
                  <ha-icon icon="mdi:play"></ha-icon> ${isActive ? "Erneut anwenden" : "Aktivieren"}
                </button>
                <button class="btn btn-sm" data-act="edit" data-id="${escapeHtml(p.id)}">
                  <ha-icon icon="mdi:pencil-outline"></ha-icon> Bearbeiten
                </button>
                <button class="btn btn-sm" data-act="duplicate" data-id="${escapeHtml(p.id)}" title="Modus duplizieren">
                  <ha-icon icon="mdi:content-copy"></ha-icon>
                </button>
                ${
                  !p.builtin
                    ? `<button class="btn btn-sm btn-danger" data-act="delete" data-id="${escapeHtml(p.id)}">
                        <ha-icon icon="mdi:delete-outline"></ha-icon>
                       </button>`
                    : ""
                }
              </div>
            </div>`;
          })
          .join("")}
      </div>
    `;
  }

  _renderSnapshotTab() {
    const areas = this._catalog?.areas || [];
    const previewHtml =
      this._snapPreview === null
        ? `<div class="item-meta">Klicke auf „Vorschau laden“, um genau zu sehen, welche Lichter &amp; WLED-Presets aufgenommen werden.</div>`
        : this._snapPreview.length === 0
          ? `<div class="item-meta">Aktuell sind in den gewählten Bereichen keine passenden Lichter aktiv.</div>`
          : groupItemsByArea(this._snapPreview, areas)
              .map(
                (g) => `
                <div style="margin-top:10px;">
                  <div style="font-size:12px;font-weight:700;margin-bottom:4px;opacity:0.8;">${escapeHtml(g.label)} (${g.items.length})</div>
                  ${g.items
                    .map(
                      (item) => `
                      <div class="item-row">
                        <div class="item-left">
                          <span class="swatch" style="background:${itemSwatchColor(item)}"></span>
                          <div>
                            <div style="font-size:13px;font-weight:600;">${escapeHtml(item.name || item.entity_id)}</div>
                            <div class="item-meta">${escapeHtml(item.entity_id)}</div>
                          </div>
                        </div>
                        <span class="badge badge-info">${escapeHtml(itemSummary(item))}</span>
                      </div>`
                    )
                    .join("")}
                </div>`
              )
              .join("");

    return `
      <div class="section">
        <h2>Live-Snapshot als neuen Modus speichern</h2>
        <div class="notice">
          Stelle dein Haus einfach live so ein, wie es dir gefällt (Hue, Shellys, WLED-Presets) – und speichere den Zustand hier mit einem Klick als Modus. Bestehende Automatisierungen werden dabei nicht verändert.
        </div>
        <div class="form-grid">
          <label class="field">Name des Modus
            <input type="text" id="snap-name" placeholder="z. B. Party, Halloween, Gemütlich" value="${escapeHtml(this._snapName)}" />
          </label>
          <label class="field">Kurzbeschreibung (optional)
            <input type="text" id="snap-desc" placeholder="z. B. Besuch am Abend im EG + Terrasse" value="${escapeHtml(this._snapDesc)}" />
          </label>
          <label class="field">Symbol
            <select id="snap-icon">
              ${PRESET_ICONS.map(
                (ic) =>
                  `<option value="${ic}" ${this._snapIcon === ic ? "selected" : ""}>${ic.replace("mdi:", "")}</option>`
              ).join("")}
            </select>
          </label>
          <label class="field">Akzentfarbe
            <div class="swatch-picker">
              ${PRESET_COLORS.map(
                (c) =>
                  `<button type="button" class="color-dot ${this._snapColor === c ? "selected" : ""}" style="background:${c}" data-snap-color="${c}"></button>`
              ).join("")}
            </div>
          </label>
        </div>

        <div style="margin-top:14px;">
          <div style="font-size:12px;font-weight:600;color:var(--secondary-text-color);margin-bottom:6px;">
            Bereiche filtern (nichts gewählt = ganzes Haus):
          </div>
          <div class="chips">
            ${areas
              .map(
                (a) =>
                  `<button type="button" class="chip ${this._snapAreas.has(a.area_id) ? "selected" : ""}" data-snap-area="${escapeHtml(a.area_id)}">${escapeHtml(a.name)}</button>`
              )
              .join("")}
          </div>
        </div>

        <div style="margin-top:12px;">
          <label class="check-row"><input type="checkbox" id="snap-lock" ${this._snapLock ? "checked" : ""} /> Automatik-Sperre aktivieren (<code>binary_sensor.iqlight_automatik_gesperrt = on</code>)</label>
          <label class="check-row"><input type="checkbox" id="snap-presets" ${this._snapIncludePresets ? "checked" : ""} /> WLED-/Szenen-Voreinstellungen mit speichern</label>
          <label class="check-row"><input type="checkbox" id="snap-off" ${this._snapIncludeOff ? "checked" : ""} /> Auch ausgeschaltete Lichter mit speichern (werden beim Aktivieren explizit ausgeschaltet)</label>
          <label class="check-row"><input type="checkbox" id="snap-skip-groups" ${this._snapSkipGroups ? "checked" : ""} /> Hue-/Licht-Gruppen überspringen (Einzellichter bevorzugen)</label>
        </div>

        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:14px;">
          <button class="btn" id="btn-snap-preview"><ha-icon icon="mdi:eye-outline"></ha-icon> Vorschau laden</button>
          <button class="btn btn-primary" id="btn-snap-save"><ha-icon icon="mdi:content-save-outline"></ha-icon> Als Modus speichern</button>
        </div>
      </div>

      <div class="section">
        <h2>Snapshot-Vorschau ${this._snapPreview ? `(${this._snapPreview.length} Elemente)` : ""}</h2>
        ${previewHtml}
      </div>
    `;
  }

  _renderEditorTab() {
    if (!this._editProfile) {
      return `
        <div class="section">
          <h2>Modus-Editor</h2>
          <p class="card-desc">Wähle im Tab <b>Modi</b> einen Modus über „Bearbeiten“ aus oder lege mit „Neuer Modus“ einen eigenen an.</p>
        </div>`;
    }
    const p = this._editProfile;
    const cat = {
      areas: [],
      lights: [],
      scenes: [],
      presets: [],
      switches: [],
      blockers: [],
      ...(this._catalog || {}),
    };
    const addOptions = [
      ...cat.scenes.map((x) => ({ id: x.entity_id, label: `[Szene] ${x.name}` })),
      ...cat.presets.map((x) => ({ id: x.entity_id, label: `[Preset] ${x.name}` })),
      ...cat.lights.map((x) => ({ id: x.entity_id, label: `[Licht] ${x.name}` })),
      ...cat.switches.map((x) => ({ id: x.entity_id, label: `[Schalter] ${x.name}` })),
    ];
    const lockedAreas = new Set(p.locked_areas || []);
    const profileBlockers = new Set(p.sync_blockers || []);
    const isBuiltinNoItems = p.id === "normal" || p.id === "free_design";
    const visibleBlockers = this._showAllBlockers
      ? cat.blockers
      : cat.blockers.filter(
          (b) =>
            profileBlockers.has(b.entity_id) ||
            /party|block|sperr|licht|besuch/i.test(`${b.entity_id} ${b.name}`)
        );

    return `
      <div class="section">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:12px;">
          <h2 style="margin:0;">${p.id ? "Modus bearbeiten" : "Neuer Modus"}: ${escapeHtml(p.name)}</h2>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <button class="btn btn-primary" id="btn-edit-save"><ha-icon icon="mdi:content-save"></ha-icon> Speichern</button>
            <span class="badge badge-lock" data-dirty-badge="ed" style="${this._editProfileDirty ? "" : "display:none;"}">Ungespeichert</span>
            <button class="btn" id="btn-edit-back">Zurück</button>
          </div>
        </div>
        <div class="form-grid">
          <label class="field">Name
            <input type="text" id="ed-name" value="${escapeHtml(p.name)}" />
          </label>
          <label class="field">Beschreibung
            <input type="text" id="ed-desc" value="${escapeHtml(p.description || "")}" />
          </label>
          <label class="field">Akzentfarbe
            <div class="swatch-picker">
              ${PRESET_COLORS.map(
                (c) =>
                  `<button type="button" class="color-dot ${p.color === c ? "selected" : ""}" style="background:${c}" data-ed-color="${c}"></button>`
              ).join("")}
            </div>
          </label>
          <label class="field">Symbol
            <select id="ed-icon">
              ${PRESET_ICONS.map(
                (ic) => `<option value="${ic}" ${p.icon === ic ? "selected" : ""}>${ic.replace("mdi:", "")}</option>`
              ).join("")}
            </select>
          </label>
        </div>
      </div>

      ${renderModeRooms(this)}

      ${
        isBuiltinNoItems
          ? `<div class="section"><div class="item-meta">${
              p.id === "normal"
                ? "„Natürliches Licht“ schaltet hausweit keine festen Lichter – die Räume oben legen fest, was beim Aktivieren und bei Bewegung passiert."
                : "„Freies Design“ schaltet bewusst keine Lichter, sondern friert nur den aktuellen Zustand ein."
            }</div></div>`
          : `
      <div class="section">
        <h2>Zusätzliche Lichter für das ganze Haus (${p.items.length})</h2>
        <div class="item-meta" style="margin-bottom:10px;">Optional: Szenen, WLED-Presets, Lichter oder Schalter außerhalb deiner Räume (z. B. Garten), die beim Aktivieren gesetzt werden.</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
          <select id="ed-add-select" style="flex:1;min-width:220px;">
            <option value="">Entität hinzufügen (Szene, Preset, Licht, Schalter)…</option>
            ${addOptions
              .map((o) => `<option value="${escapeHtml(o.id)}">${escapeHtml(o.label)}</option>`)
              .join("")}
          </select>
          <button class="btn" id="btn-ed-add"><ha-icon icon="mdi:plus"></ha-icon> Hinzufügen</button>
        </div>
        ${
          p.items.length === 0
            ? `<div class="item-meta">Keine zusätzlichen Lichter.</div>`
            : p.items
                .map((item, idx) => {
                  const pct = brightnessToPercent(item.brightness);
                  const isLight = item.entity_id.startsWith("light.");
                  const lightMeta = isLight
                    ? cat.lights.find((l) => l.entity_id === item.entity_id)
                    : null;
                  const showColorPicker =
                    lightMeta?.kind !== "iqlight_cct" &&
                    (!(lightMeta?.supported_color_modes || []).length ||
                      lightMeta.supported_color_modes.some((m) =>
                        ["rgb", "rgbw", "rgbww", "hs", "xy"].includes(String(m).toLowerCase())
                      ));
                  const isSelect =
                    item.entity_id.startsWith("select.") ||
                    item.entity_id.startsWith("input_select.");
                  const presetMeta = isSelect
                    ? cat.presets.find((pr) => pr.entity_id === item.entity_id)
                    : null;
                  const rgb = Array.isArray(item.rgb_color) ? item.rgb_color : null;
                  const hex = rgb
                    ? `#${rgb.map((c) => Number(c).toString(16).padStart(2, "0")).join("")}`
                    : "#ffffff";
                  return `
                  <div class="item-row">
                    <div class="item-left">
                      <span class="swatch" style="background:${itemSwatchColor(item)}"></span>
                      <div>
                        <div style="font-size:13px;font-weight:600;">${escapeHtml(item.name || item.entity_id)}</div>
                        <div class="item-meta">${escapeHtml(item.entity_id)} · ${escapeHtml(itemSummary(item))}</div>
                      </div>
                    </div>
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                      ${
                        isLight || item.entity_id.startsWith("switch.")
                          ? `<button class="btn btn-sm" data-ed-toggle="${idx}">${item.state === "on" ? "An" : "Aus"}</button>`
                          : ""
                      }
                      ${
                        isLight && item.state === "on"
                          ? `<input type="number" min="1" max="100" value="${pct ?? 100}" style="width:70px;" data-ed-bri="${idx}" title="Helligkeit %" />
                             ${showColorPicker ? `<input type="color" value="${hex}" data-ed-color-item="${idx}" title="RGB-Farbe" />` : ""}
                             <input type="number" min="1500" max="10000" step="100" value="${item.color_temp_kelvin ?? ""}" placeholder="K" style="width:76px;" data-ed-kelvin="${idx}" title="Farbtemperatur in Kelvin" />
                             <span class="kelvin-btns">
                               <button type="button" class="btn btn-sm" data-ed-kpreset="${idx}|2700" title="Warmweiß 2700 K">W</button>
                               <button type="button" class="btn btn-sm" data-ed-kpreset="${idx}|4000" title="Neutralweiß 4000 K">N</button>
                               <button type="button" class="btn btn-sm" data-ed-kpreset="${idx}|6000" title="Kaltweiß 6000 K">K</button>
                             </span>`
                          : ""
                      }
                      ${
                        isSelect && presetMeta?.options?.length
                          ? `<select style="width:160px;" data-ed-opt="${idx}">
                              ${presetMeta.options
                                .map(
                                  (opt) =>
                                    `<option value="${escapeHtml(opt)}" ${item.option === opt ? "selected" : ""}>${escapeHtml(opt)}</option>`
                                )
                                .join("")}
                             </select>`
                          : ""
                      }
                      <button class="btn btn-sm btn-danger" data-ed-del="${idx}"><ha-icon icon="mdi:close"></ha-icon></button>
                    </div>
                  </div>`;
                })
                .join("")
        }
      </div>`
      }

      <details id="ed-advanced" class="room-box section" style="margin-top:14px;" ${this._editAdvancedOpen ? "open" : ""}>
        <summary>
          <ha-icon icon="mdi:cog-outline" style="--mdc-icon-size:18px;"></ha-icon>
          <b>Erweiterte Optionen &amp; alte HA-Automationen</b>
          <span class="item-meta">Übergangszeit, Wiederholungen, Auto-Reset &amp; Kompatibilitäts-Sperren</span>
        </summary>
        <div class="room-box-body">
          <div class="form-grid">
            <label class="field">Übergangszeit (s)
              <input type="number" id="ed-trans" min="0" max="60" step="0.5" value="${p.transition ?? 1}" />
            </label>
            <label class="field">Wiederholungen (z. B. 2× für langsame Geräte)
              <input type="number" id="ed-repeat" min="1" max="3" step="1" value="${p.repeat_count ?? 1}" />
            </label>
            <label class="field">Auto-Reset Auslöser (optional, z. B. Im Bett)
              <select id="ed-reset">
                <option value="">Kein automatischer Reset</option>
                ${cat.blockers
                  .map(
                    (b) =>
                      `<option value="${escapeHtml(b.entity_id)}" ${p.auto_reset_entity === b.entity_id ? "selected" : ""}>${escapeHtml(b.name)} (${escapeHtml(b.entity_id)})</option>`
                  )
                  .join("")}
              </select>
            </label>
            <label class="field">Auto-Reset bei Zustand
              <input type="text" id="ed-reset-state" placeholder="on" value="${escapeHtml(p.auto_reset_state || "on")}" />
            </label>
          </div>
          ${
            p.id !== "normal"
              ? `<label class="check-row" style="margin-top:10px;"><input type="checkbox" id="ed-lock" ${p.lock_automations ? "checked" : ""} /> Externe Automationen sperren (<code>binary_sensor.iqlight_automatik_gesperrt</code>, nur nötig für alte HA-Automationen)</label>`
              : ""
          }
          ${
            p.id !== "normal" && p.lock_automations
              ? `<div style="margin-top:10px;">
                  <div style="font-size:12px;font-weight:600;margin-bottom:6px;">Gesperrte Bereiche (nichts gewählt = ganzes Haus)</div>
                  <div class="chips">
                    ${cat.areas
                      .map(
                        (a) =>
                          `<button type="button" class="chip ${lockedAreas.has(a.area_id) ? "selected" : ""}" data-ed-area="${escapeHtml(a.area_id)}">${escapeHtml(a.name)}</button>`
                      )
                      .join("")}
                  </div>
                 </div>`
              : ""
          }
          <div style="margin-top:12px;">
            <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px;margin-bottom:6px;">
              <div style="font-size:12px;font-weight:600;">Zusätzliche Blocker-Helfer${
                this._state?.settings?.sync_blockers_enabled
                  ? ""
                  : ` <span class="item-meta">(wirkt erst bei aktiver Blocker-Synchronisation)</span>`
              }</div>
              ${
                cat.blockers.length > visibleBlockers.length || this._showAllBlockers
                  ? `<button type="button" class="btn btn-sm" id="ed-show-blockers">${this._showAllBlockers ? "Nur relevante zeigen" : `Alle ${cat.blockers.length} zeigen`}</button>`
                  : ""
              }
            </div>
            <div class="chips">
              ${
                visibleBlockers.length
                  ? visibleBlockers
                      .map(
                        (b) =>
                          `<button type="button" class="chip ${profileBlockers.has(b.entity_id) ? "selected" : ""}" data-ed-blocker="${escapeHtml(b.entity_id)}">${escapeHtml(b.name)}</button>`
                      )
                      .join("")
                  : `<span class="item-meta">Keine passenden Helfer gefunden.</span>`
              }
            </div>
          </div>
        </div>
      </details>

      <div class="section drawer-footer" style="margin-top:14px;">
        <button type="button" class="btn btn-primary" data-edit-save="1"><ha-icon icon="mdi:content-save"></ha-icon> Speichern</button>
        <span class="badge badge-lock" data-dirty-badge="ed" style="${this._editProfileDirty ? "" : "display:none;"}">Ungespeichert</span>
        <button type="button" class="btn" data-edit-back="1">Zurück</button>
      </div>
    `;
  }

  _renderSettingsTab() {
    if (!this._settingsDraft) {
      this._settingsDraft = JSON.parse(JSON.stringify(this._state?.settings || {}));
    }
    const s = this._settingsDraft;
    const blockers = this._catalog?.blockers || [];
    const selectedBlockers = new Set(s.global_sync_blockers || []);

    return `
      <div class="section">
        <h2>Globale Einstellungen (non-intrusiv)</h2>
        <div class="notice">
          IQLight greift von sich aus <b>nicht</b> in deine bestehenden Automatisierungen ein. Erst wenn du hier explizit die Blocker-Synchronisation aktivierst oder später Automationen auf <code>binary_sensor.iqlight_automatik_gesperrt</code> umstellst, werden Sperren weitergegeben.
        </div>
        <div class="form-grid">
          <label class="field">Standard-Übergangszeit (Sekunden)
            <input type="number" id="set-trans" min="0" max="60" step="0.5" value="${s.default_transition ?? 1}" />
          </label>
          <label class="field">Standard Auto-Reset (z. B. Im Bett)
            <select id="set-reset">
              <option value="">Aus</option>
              ${blockers
                .map(
                  (b) =>
                    `<option value="${escapeHtml(b.entity_id)}" ${s.default_auto_reset_entity === b.entity_id ? "selected" : ""}>${escapeHtml(b.name)} (${escapeHtml(b.entity_id)})</option>`
                )
                .join("")}
            </select>
          </label>
        </div>
        <div style="margin-top:10px;">
          <label class="check-row"><input type="checkbox" id="set-backup" ${s.auto_backup_before_activate !== false ? "checked" : ""} /> Vor jedem Moduswechsel automatisch Undo-Backup sichern</label>
          <label class="check-row"><input type="checkbox" id="set-sync-en" ${s.sync_blockers_enabled ? "checked" : ""} /> Optional: Externe Blocker-Helfer synchronisieren (Standard: AUS)</label>
        </div>
        ${
          s.sync_blockers_enabled
            ? `<div style="margin-top:10px;">
                <div style="font-size:12px;font-weight:600;margin-bottom:6px;">Welche <code>input_boolean</code>-Helfer sollen bei gesperrten Modi mitgeschaltet werden?</div>
                <div class="chips">
                  ${blockers
                    .filter((b) => /party|block|sperr|licht|besuch/i.test(b.entity_id + b.name))
                    .map(
                      (b) =>
                        `<button type="button" class="chip ${selectedBlockers.has(b.entity_id) ? "selected" : ""}" data-sync-blocker="${escapeHtml(b.entity_id)}">${escapeHtml(b.name)}</button>`
                    )
                    .join("")}
                </div>
               </div>`
            : ""
        }
        <div style="margin-top:14px;">
          <button class="btn btn-primary" id="btn-set-save"><ha-icon icon="mdi:content-save"></ha-icon> Einstellungen speichern</button>
        </div>
      </div>

      <div class="section">
        <h2>IQLight Entitäten in Home Assistant</h2>
        <div class="item-row"><div><b>select.iqlight_profil</b><div class="item-meta">Aktiven Modus per Dropdown oder Automation umschalten</div></div></div>
        <div class="item-row"><div><b>binary_sensor.iqlight_automatik_gesperrt</b><div class="item-meta">AN, wenn das aktive Profil Bewegungs-/Automatiklicht sperrt</div></div></div>
        <div class="item-row"><div><b>binary_sensor.iqlight_automatik_gesperrt_&lt;raum&gt;</b><div class="item-meta">Pro Bereich: AN, wenn das aktive Profil diesen Raum sperrt (gesperrte Bereiche leer = ganzes Haus)</div></div></div>
        <div class="item-row"><div><b>sensor.iqlight_aktives_profil</b><div class="item-meta">Status-Sensor mit Profilname, Elementanzahl &amp; gesperrten Bereichen</div></div></div>
        <div class="item-row"><div><b>sensor.iqlight_raum_&lt;raum&gt;</b><div class="item-meta">Pro IQLight-Raum: Bewegungsmelder aktiv, Pausiert, Fenster offen oder Modus-Licht – mit letztem Ereignis als Attribut</div></div></div>
        <div class="item-row"><div><b>switch.iqlight_hauptschalter</b><div class="item-meta">Hauptschalter für IQLight (AN/AUS) – ideal zum Konfigurieren &amp; Testen</div></div></div>
        <div class="item-row"><div><b>switch.iqlight_freies_design</b><div class="item-meta">1-Klick-Schalter für „Freies Design“ ohne Lichtänderung</div></div></div>
        <div class="item-row"><div><b>light.iqlight_&lt;name&gt;</b><div class="item-meta">Automatisch erkannte oder manuell angelegte Kombi-Leuchten (Warmweiß + Kaltweiß → Helligkeit &amp; Kelvin)</div></div></div>
      </div>
    `;
  }

  _render() {
    const st = this._state;
    if (!st) {
      this._contentRoot().innerHTML = `<style>${PANEL_CSS}</style><div class="wrap"><div class="section">IQLight wird geladen…</div></div>`;
      return;
    }

    const keepSelector = this._keepInPlace || null;
    this._keepInPlace = null;
    const keepTop = keepSelector
      ? (this.shadowRoot.querySelector(keepSelector)?.getBoundingClientRect().top ?? null)
      : null;

    const enabled = st.enabled !== false;
    const rooms = st.rooms || [];
    const activeRoomCount = rooms.filter((rm) => Boolean(st.room_status?.[rm.id]?.room_switch)).length;
    const partialActive = !enabled && activeRoomCount > 0;
    const bannerAccent = enabled
      ? st.active_profile_color || "#10b981"
      : partialActive
        ? "#f59e0b"
        : "#ef4444";
    const bannerIcon = enabled
      ? st.active_profile_icon || "mdi:brightness-auto"
      : partialActive
        ? "mdi:home-lightning-bolt-outline"
        : "mdi:power-off";
    const bannerTitle = enabled
      ? `Aktiv: ${escapeHtml(st.active_profile_name)}`
      : partialActive
        ? `Teilbetrieb: ${activeRoomCount} von ${rooms.length} Räumen aktiv (${escapeHtml(st.active_profile_name)})`
        : `Pausiert (gewählt: ${escapeHtml(st.active_profile_name)})`;
    const candCount = (this._catalog?.combined_candidates || []).length;
    const bodyHtml =
      this._tab === "profiles"
        ? this._renderProfilesTab()
        : this._tab === "rooms"
          ? renderRoomsTab(this)
          : this._tab === "combined"
            ? renderCombinedTab(this)
            : this._tab === "snapshot"
              ? this._renderSnapshotTab()
              : this._tab === "editor"
                ? this._renderEditorTab()
                : this._renderSettingsTab();

    this._contentRoot().innerHTML = `
      <style>${PANEL_CSS}</style>
      <div class="wrap">
        <div class="topbar">
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            <button class="master-btn ${enabled ? "on" : "off"}" id="btn-master-toggle" title="IQLight Hauptschalter">
              <ha-icon icon="${enabled ? "mdi:power" : "mdi:power-off"}" style="--mdc-icon-size:18px;"></ha-icon>
              Hauptschalter: ${enabled ? "AN" : "AUS"}
            </button>
            ${
              st.undo_available
                ? `<button class="btn" id="btn-undo" ${enabled ? "" : "disabled"}><ha-icon icon="mdi:undo"></ha-icon> Rückgängig</button>`
                : ""
            }
            ${
              st.active_profile_id !== "normal"
                ? `<button class="btn btn-primary" id="btn-normal" ${enabled ? "" : "disabled"}><ha-icon icon="mdi:white-balance-sunny"></ha-icon> Zurück zu ${escapeHtml(st.profiles.find((x) => x.id === "normal")?.name || "Normal")}</button>`
                : ""
            }
          </div>
        </div>

        ${
          enabled
            ? ""
            : `<div class="master-off-banner">
                <div>${
                  activeRoomCount > 0
                    ? `<b>Hauptschalter ist AUS</b> – Teilbetrieb: <b>${activeRoomCount} von ${rooms.length}</b> Räumen per Raumschalter aktiv.`
                    : `<b>Hauptschalter ist AUS</b> – IQLight pausiert in allen Räumen. Aktiviere einzelne Räume zum Testen oder schalte alles ein.`
                }</div>
                <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                  <button class="btn btn-primary" id="btn-master-enable"><ha-icon icon="mdi:power"></ha-icon> Alles einschalten</button>
                  ${
                    rooms.length
                      ? `<button type="button" class="btn" id="btn-master-rooms-toggle">Raumschalter (${activeRoomCount}/${rooms.length}) ${this._masterRoomsOpen ? "▴" : "▾"}</button>`
                      : ""
                  }
                </div>
                ${this._masterRoomsOpen ? this._renderRoomSwitches() : ""}
              </div>`
        }

        <div class="status-banner" style="--accent:${escapeHtml(bannerAccent)}">
          <div class="status-main">
            <div class="pill-icon" style="background:${escapeHtml(enabled ? st.active_profile_color || "#10b981" : partialActive ? "#f59e0b" : "#6b7280")}">
              <ha-icon icon="${escapeHtml(bannerIcon)}"></ha-icon>
            </div>
            <div>
              <div class="status-title">${bannerTitle}</div>
              <div class="status-sub">Zuletzt geschaltet: ${formatTimestamp(st.last_applied_at)}</div>
            </div>
          </div>
          <span class="badge ${st.automations_locked ? "badge-lock" : "badge-open"}">
            <ha-icon icon="${st.automations_locked ? "mdi:lock" : "mdi:lock-open-variant-outline"}" style="--mdc-icon-size:14px;"></ha-icon>
            ${st.automations_locked ? "Externe Automatik gesperrt" : "Externe Automatik frei"}
          </span>
        </div>

        <div class="tabs">
          <button class="tab ${this._tab === "profiles" ? "active" : ""}" data-tab="profiles"><ha-icon icon="mdi:view-grid-outline"></ha-icon> Modi (${st.profiles.length})</button>
          <button class="tab ${this._tab === "rooms" ? "active" : ""}" data-tab="rooms"><ha-icon icon="mdi:floor-plan"></ha-icon> Räume (${(st.rooms || []).length})</button>
          <button class="tab ${this._tab === "combined" ? "active" : ""}" data-tab="combined"><ha-icon icon="mdi:lightbulb-multiple-outline"></ha-icon> Kombi-Leuchten (${(st.combined_lights || []).length})${candCount ? ` <span class="badge badge-open" style="padding:1px 6px;">+${candCount}</span>` : ""}</button>
          <button class="tab ${this._tab === "snapshot" ? "active" : ""}" data-tab="snapshot"><ha-icon icon="mdi:camera-outline"></ha-icon> Live-Snapshot</button>
          <button class="tab ${this._tab === "editor" ? "active" : ""}" data-tab="editor"><ha-icon icon="mdi:tune"></ha-icon> Editor</button>
          <button class="tab ${this._tab === "settings" ? "active" : ""}" data-tab="settings"><ha-icon icon="mdi:cog-outline"></ha-icon> Einstellungen</button>
        </div>

        ${bodyHtml}
      </div>
      ${this._toast ? `<div class="toast ${this._toast.isErr ? "err" : ""}">${escapeHtml(this._toast.message)}</div>` : ""}
    `;

    this._bindEvents();
    this._applyKeepInPlace(keepSelector, keepTop);
    this._applyPendingScroll();
  }

  // Nearest scrolling ancestor, crossing shadow roots (HA nests the panel).
  _scrollParent(el) {
    let node = el;
    while (node) {
      node = node.parentElement || node.getRootNode()?.host || null;
      if (!node || node === document.documentElement) break;
      const style = getComputedStyle(node);
      if (/(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight) {
        return node;
      }
    }
    return document.scrollingElement || document.documentElement;
  }

  // Keep one element at the same screen position across a full re-render, so
  // content opening or closing above it does not make the page jump.
  _applyKeepInPlace(selector, oldTop) {
    if (!selector || oldTop == null) return;
    const el = this.shadowRoot.querySelector(selector);
    if (!el) return;
    const delta = el.getBoundingClientRect().top - oldTop;
    if (Math.abs(delta) < 1) return;
    // "instant": HA/WebView may set smooth scrolling, which made the
    // correction glide visibly for seconds.
    const sp = this._scrollParent(el);
    const target = sp.scrollTop + delta;
    if (sp === document.scrollingElement || sp === document.documentElement) {
      window.scrollTo({ top: target, behavior: "instant" });
    } else {
      sp.scrollTo({ top: target, behavior: "instant" });
    }
  }

  // The panel is re-rendered from scratch, so the browser keeps the old scroll
  // offset. When an editor opens above the list (or a tab changes) the user
  // would land somewhere in the middle of new content – especially on phones.
  // Scroll the element that was just opened into view instead.
  _applyPendingScroll() {
    const req = this._scrollTo;
    if (!req) return;
    this._scrollTo = null;
    const { selector, behavior = "instant", force = false } =
      typeof req === "string" ? { selector: req } : req;
    if (!selector) return;
    requestAnimationFrame(() => {
      const el = this.shadowRoot.querySelector(selector);
      if (!el) return;
      const navRect = this.shadowRoot.getElementById("iq-nav")?.getBoundingClientRect();
      const headerBottom = navRect && navRect.bottom > 0 ? navRect.bottom : 58;
      const desiredTop = headerBottom + 10;
      const elTop = el.getBoundingClientRect().top;
      const delta = elTop - desiredTop;
      if (!force && elTop >= headerBottom && elTop <= window.innerHeight * 0.4) return;
      if (Math.abs(delta) < 8) return;
      const sp = this._scrollParent(el);
      const target = Math.max(0, sp.scrollTop + delta);
      if (sp === document.scrollingElement || sp === document.documentElement) {
        window.scrollTo({ top: target, behavior });
      } else {
        sp.scrollTo({ top: target, behavior });
      }
    });
  }

  _bindEvents() {
    const r = this.shadowRoot;
    r.querySelectorAll("[data-tab]").forEach((el) =>
      el.addEventListener("click", () => {
        const nextTab = el.dataset.tab;
        if (nextTab === this._tab) return;
        if (!this._confirmDiscard(nextTab)) return;
        if (nextTab === "settings") {
          this._settingsDraft = JSON.parse(JSON.stringify(this._state?.settings || {}));
        }
        this._tab = nextTab;
        this._scrollTo = ".tabs";
        this._render();
      })
    );

    r.getElementById("btn-master-toggle")?.addEventListener("click", () =>
      this._setEnabled(this._state?.enabled === false)
    );
    r.getElementById("btn-master-enable")?.addEventListener("click", () => this._setEnabled(true));
    r.getElementById("btn-master-rooms-toggle")?.addEventListener("click", () => {
      this._masterRoomsOpen = !this._masterRoomsOpen;
      this._render();
    });
    r.querySelectorAll("[data-room-switch]").forEach((el) =>
      el.addEventListener("click", () =>
        this._setRoomEnabled(el.dataset.roomSwitch, el.dataset.on !== "1")
      )
    );
    r.getElementById("btn-undo")?.addEventListener("click", () => this._undo());
    r.getElementById("btn-new-mode")?.addEventListener("click", () => this._newMode());
    if (this._tab === "rooms") bindRoomsTab(this);
    if (this._tab === "combined") bindCombinedTab(this);
    r.getElementById("btn-normal")?.addEventListener("click", () => this._activate("normal"));

    r.querySelectorAll("[data-act='activate']").forEach((el) =>
      el.addEventListener("click", () => this._activate(el.dataset.id))
    );
    r.querySelectorAll("[data-act='edit']").forEach((el) =>
      el.addEventListener("click", () => this._openEditor(el.dataset.id))
    );
    r.querySelectorAll("[data-act='duplicate']").forEach((el) =>
      el.addEventListener("click", () => this._duplicateProfile(el.dataset.id))
    );
    r.querySelectorAll("[data-act='delete']").forEach((el) =>
      el.addEventListener("click", () => this._deleteProfile(el.dataset.id))
    );

    // Snapshot tab bindings
    r.getElementById("snap-name")?.addEventListener("input", (e) => {
      this._snapName = e.target.value;
    });
    r.getElementById("snap-desc")?.addEventListener("input", (e) => {
      this._snapDesc = e.target.value;
    });
    r.getElementById("snap-icon")?.addEventListener("change", (e) => {
      this._snapIcon = e.target.value;
    });
    r.querySelectorAll("[data-snap-color]").forEach((el) =>
      el.addEventListener("click", () => {
        this._snapColor = el.dataset.snapColor;
        this._render();
      })
    );
    r.querySelectorAll("[data-snap-area]").forEach((el) =>
      el.addEventListener("click", () => {
        const aid = el.dataset.snapArea;
        if (this._snapAreas.has(aid)) this._snapAreas.delete(aid);
        else this._snapAreas.add(aid);
        this._render();
      })
    );
    r.getElementById("snap-lock")?.addEventListener("change", (e) => {
      this._snapLock = e.target.checked;
    });
    r.getElementById("snap-presets")?.addEventListener("change", (e) => {
      this._snapIncludePresets = e.target.checked;
    });
    r.getElementById("snap-off")?.addEventListener("change", (e) => {
      this._snapIncludeOff = e.target.checked;
    });
    r.getElementById("snap-skip-groups")?.addEventListener("change", (e) => {
      this._snapSkipGroups = e.target.checked;
    });
    r.getElementById("btn-snap-preview")?.addEventListener("click", () => this._loadPreview());
    r.getElementById("btn-snap-save")?.addEventListener("click", () => this._saveSnapshot());

    // Editor tab bindings
    if (this._editProfile && this._tab === "editor") {
      r.getElementById("ed-advanced")?.addEventListener("toggle", (e) => {
        this._editAdvancedOpen = e.target.open;
      });
      r.getElementById("ed-name")?.addEventListener("input", (e) => {
        this._editProfile.name = e.target.value;
        this._markEditDirty();
      });
      r.getElementById("ed-desc")?.addEventListener("input", (e) => {
        this._editProfile.description = e.target.value;
        this._markEditDirty();
      });
      r.getElementById("ed-icon")?.addEventListener("change", (e) => {
        this._editProfile.icon = e.target.value;
        this._markEditDirty();
      });
      r.querySelectorAll("[data-ed-color]").forEach((el) =>
        el.addEventListener("click", () => {
          this._editProfile.color = el.dataset.edColor;
          this._editProfileDirty = true;
          this._render();
        })
      );
      bindModeRooms(this, { onDirty: () => this._markEditDirty() });
      r.getElementById("ed-trans")?.addEventListener("input", (e) => {
        this._editProfile.transition = Number(e.target.value || 0);
        this._markEditDirty();
      });
      r.getElementById("ed-repeat")?.addEventListener("input", (e) => {
        this._editProfile.repeat_count = Math.max(1, Math.min(3, Number(e.target.value || 1)));
        this._markEditDirty();
      });
      r.getElementById("ed-reset")?.addEventListener("change", (e) => {
        this._editProfile.auto_reset_entity = e.target.value || null;
        this._markEditDirty();
      });
      r.getElementById("ed-reset-state")?.addEventListener("input", (e) => {
        this._editProfile.auto_reset_state = e.target.value.trim() || "on";
        this._markEditDirty();
      });
      r.getElementById("ed-lock")?.addEventListener("change", (e) => {
        this._editProfile.lock_automations = e.target.checked;
        this._editProfileDirty = true;
        this._render();
      });
      const toggleIn = (key, value) => {
        const set = new Set(this._editProfile[key] || []);
        if (set.has(value)) set.delete(value);
        else set.add(value);
        this._editProfile[key] = Array.from(set);
        this._editProfileDirty = true;
        this._render();
      };
      r.querySelectorAll("[data-ed-area]").forEach((el) =>
        el.addEventListener("click", () => toggleIn("locked_areas", el.dataset.edArea))
      );
      r.querySelectorAll("[data-ed-blocker]").forEach((el) =>
        el.addEventListener("click", () => toggleIn("sync_blockers", el.dataset.edBlocker))
      );
      r.getElementById("ed-show-blockers")?.addEventListener("click", () => {
        this._showAllBlockers = !this._showAllBlockers;
        this._render();
      });
      const backFromEditor = () => {
        if (!this._confirmDiscard("profiles")) return;
        this._tab = "profiles";
        this._scrollTo = ".tabs";
        this._render();
      };
      r.getElementById("btn-edit-save")?.addEventListener("click", () => this._saveEditor());
      r.querySelectorAll("[data-edit-save]").forEach((el) =>
        el.addEventListener("click", () => this._saveEditor())
      );
      r.getElementById("btn-edit-back")?.addEventListener("click", backFromEditor);
      r.querySelectorAll("[data-edit-back]").forEach((el) =>
        el.addEventListener("click", backFromEditor)
      );
      r.getElementById("btn-ed-add")?.addEventListener("click", () => {
        const sel = r.getElementById("ed-add-select");
        const eid = sel?.value;
        if (!eid) return;
        const dom = eid.split(".")[0];
        const newItem = { entity_id: eid, state: dom === "scene" ? "activate" : dom.includes("select") ? "option" : "on" };
        if (dom === "light") newItem.brightness = 200;
        if (dom.includes("select")) {
          const meta = this._catalog?.presets?.find((x) => x.entity_id === eid);
          if (meta?.options?.length) newItem.option = meta.options[0];
        }
        this._editProfile.items.push(newItem);
        this._editProfileDirty = true;
        this._render();
      });
      r.querySelectorAll("[data-ed-toggle]").forEach((el) =>
        el.addEventListener("click", () => {
          const i = Number(el.dataset.edToggle);
          const item = this._editProfile.items[i];
          if (item) {
            item.state = item.state === "on" ? "off" : "on";
            this._editProfileDirty = true;
            this._render();
          }
        })
      );
      r.querySelectorAll("[data-ed-bri]").forEach((el) => {
        const updateBri = () => {
          const i = Number(el.dataset.edBri);
          const item = this._editProfile.items[i];
          if (item) {
            item.brightness = percentToBrightness(el.value);
            this._markEditDirty();
          }
        };
        el.addEventListener("input", updateBri);
        el.addEventListener("change", updateBri);
      });
      r.querySelectorAll("[data-ed-color-item]").forEach((el) =>
        el.addEventListener("change", () => {
          const i = Number(el.dataset.edColorItem);
          const item = this._editProfile.items[i];
          const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(el.value || "");
          if (item && m) {
            item.rgb_color = [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
            for (const k of ["color_temp_kelvin", "hs_color", "xy_color", "rgbw_color", "rgbww_color"]) {
              delete item[k];
            }
            this._editProfileDirty = true;
            this._render();
          }
        })
      );
      r.querySelectorAll("[data-ed-kelvin]").forEach((el) => {
        const applyKelvin = (shouldRerender) => {
          const i = Number(el.dataset.edKelvin);
          const item = this._editProfile.items[i];
          if (!item) return;
          if (el.value === "") delete item.color_temp_kelvin;
          else {
            item.color_temp_kelvin = Math.max(1500, Math.min(10000, Math.round(Number(el.value))));
            for (const k of ["rgb_color", "hs_color", "xy_color", "rgbw_color", "rgbww_color"]) {
              delete item[k];
            }
          }
          this._markEditDirty();
          if (shouldRerender) this._render();
        };
        el.addEventListener("input", () => applyKelvin(false));
        el.addEventListener("change", () => applyKelvin(true));
      });
      r.querySelectorAll("[data-ed-kpreset]").forEach((el) =>
        el.addEventListener("click", () => {
          const [iText, kText] = el.dataset.edKpreset.split("|");
          const item = this._editProfile.items[Number(iText)];
          if (!item) return;
          item.color_temp_kelvin = Number(kText);
          for (const k of ["rgb_color", "hs_color", "xy_color", "rgbw_color", "rgbww_color"]) {
            delete item[k];
          }
          this._editProfileDirty = true;
          this._render();
        })
      );
      r.querySelectorAll("[data-ed-opt]").forEach((el) =>
        el.addEventListener("change", () => {
          const i = Number(el.dataset.edOpt);
          const item = this._editProfile.items[i];
          if (item) {
            item.option = el.value;
            this._markEditDirty();
          }
        })
      );
      r.querySelectorAll("[data-ed-del]").forEach((el) =>
        el.addEventListener("click", () => {
          const i = Number(el.dataset.edDel);
          this._editProfile.items.splice(i, 1);
          this._editProfileDirty = true;
          this._render();
        })
      );
    }

    // Settings tab bindings
    if (this._tab === "settings") {
      if (!this._settingsDraft) {
        this._settingsDraft = JSON.parse(JSON.stringify(this._state?.settings || {}));
      }
      const s = this._settingsDraft;
      r.getElementById("set-trans")?.addEventListener("input", (e) => {
        s.default_transition = Number(e.target.value || 0);
      });
      r.getElementById("set-reset")?.addEventListener("change", (e) => {
        s.default_auto_reset_entity = e.target.value || null;
      });
      r.getElementById("set-backup")?.addEventListener("change", (e) => {
        s.auto_backup_before_activate = e.target.checked;
      });
      r.getElementById("set-sync-en")?.addEventListener("change", (e) => {
        s.sync_blockers_enabled = e.target.checked;
        this._render();
      });
      r.querySelectorAll("[data-sync-blocker]").forEach((el) =>
        el.addEventListener("click", () => {
          const eid = el.dataset.syncBlocker;
          const list = new Set(s.global_sync_blockers || []);
          if (list.has(eid)) list.delete(eid);
          else list.add(eid);
          s.global_sync_blockers = Array.from(list);
          this._render();
        })
      );
      r.getElementById("btn-set-save")?.addEventListener("click", () => {
        const next = {
          default_transition: Number(r.getElementById("set-trans")?.value || 1),
          auto_backup_before_activate: Boolean(r.getElementById("set-backup")?.checked),
          sync_blockers_enabled: Boolean(r.getElementById("set-sync-en")?.checked),
          global_sync_blockers: s.global_sync_blockers || [],
          default_auto_reset_entity: r.getElementById("set-reset")?.value || null,
        };
        this._saveSettings(next);
      });
    }
  }
}

if (!customElements.get(PANEL_TAG)) {
  customElements.define(PANEL_TAG, IQLightPanel);
}
if (!customElements.get("iqlight-panel")) {
  customElements.define("iqlight-panel", class extends IQLightPanel {});
}
