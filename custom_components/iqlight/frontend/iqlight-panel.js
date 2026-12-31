/* IQLight 0.57.0 · native ES module sidebar panel · zero build step */
import { NAV_CSS, renderAppSwitch } from "./iqlight-navigation.js?v=0.57.0";
import { DESIGN_CSS, LOGO, masterSwitch } from "./iqlight-design.js?v=0.57.0";
import {
  PRESET_COLORS,
  PRESET_ICONS,
  PRESET_ICON_LABELS,
  bindIconPicker,
  brightnessToPercent,
  callSave,
  draftBase,
  escapeHtml,
  itemSummary,
  itemSwatchColor,
  liveSubscription,
  openDraft,
  percentToBrightness,
  profileStatsText,
  renderIconPicker,
} from "./iqlight-utils.js?v=0.57.0";
import { bindCombinedTab, renderCombinedTab } from "./iqlight-combined.js?v=0.57.0";
import {
  bindModeRooms,
  bindRoomsTab,
  closeRoomEditor,
  closeRoomCalibration,
  globalStartText,
  powerRuleError,
  renderModeRooms,
  renderRoomsTab,
  roomEditorDirty,
  roomCalibrationDirty,
  setDaylightContext,
} from "./iqlight-rooms.js?v=0.57.0";
import { bindCardDrag } from "./iqlight-sort.js?v=0.57.0";
import { bindDaylightTab, renderDaylightTab } from "./iqlight-daylight.js?v=0.57.0";
import {
  OVERVIEW_CSS,
  bindOverviewTab,
  lightSignature,
  lightTotals,
  litRooms,
  renderOverviewTab,
  tickOverview,
} from "./iqlight-overview.js?v=0.57.0";
import { LOG_CSS, bindLogTab, renderLogTab, tickLog } from "./iqlight-log.js?v=0.57.0";

const FRONTEND_VERSION = "0.57.0";
const PANEL_TAG = "iqlight-panel-0-57-0";

// Lamps report their new state a moment after the command (Hue up to a few seconds).
const LIGHTS_SETTLE_MS = 5000;

const PANEL_CSS = `
${DESIGN_CSS}
${OVERVIEW_CSS}
${LOG_CSS}
${NAV_CSS}
:host {
  display: block;
  container: panel / inline-size;
  overflow-anchor: none;
  min-height: 100vh;
  background: color-mix(in srgb, var(--primary-background-color, #fafafa) 95%, #719aca);
  font: 14px/1.45 var(--paper-font-body1_-_font-family, system-ui, sans-serif);
  accent-color: var(--iq-primary);
}
.wrap {
  max-width: 1200px;
  margin: 0 auto;
  padding-inline: clamp(14px, 3.5cqi, 40px);
}
.wrap { padding-block: 24px calc(48px + env(safe-area-inset-bottom, 0px)); }
/* The page scrolls behind the phone's status bar. HA's own padding only keeps
   the bar clear of it at the very top, so it has to stop there as well. */
#iq-nav {
  position: sticky;
  top: var(--safe-area-inset-top, 0px);
  z-index: 10;
  background: var(--iq-surface);
  border-bottom: 1px solid var(--iq-line);
}
#iq-nav::before {
  content: "";
  position: absolute;
  inset: auto 0 100%;
  height: var(--safe-area-inset-top, 0px);
  background: inherit;
}
.more summary {
  border: none;
  background: transparent;
  border-radius: 10px;
  justify-content: center;
  width: 40px;
  height: 40px;
  color: var(--iq-muted);
}
.more summary:hover, .more[open] summary { background: var(--iq-soft); color: var(--iq-ink); }
@container iq-nav (min-width: 880px) {
  .ha-nav .master-btn { border-right: 1px solid var(--iq-line); padding-right: 16px; border-radius: 0; }
}
@container iq-nav (max-width: 879px) {
  .ha-nav .master-btn span { display: none; }
}
@container iq-nav (max-width: 319px) {
  .ha-nav .master-btn { min-height: 40px; }
}
.status-banner {
  position: relative;
  isolation: isolate;
  overflow: hidden;
  border-radius: 22px;
  background: #101222;
  color: white;
  padding: 28px 36px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  min-height: clamp(174px, 17cqi, 210px);
}
.status-banner::before {
  content: "";
  position: absolute;
  inset: 0 0 0 auto;
  width: 78%;
  z-index: -1;
  background: var(--shade, linear-gradient(90deg, #101222, #101222aa 15%, transparent 46%)),
    url("${new URL("./lounge.webp", import.meta.url)}") center 48% / cover no-repeat;
}
.status-banner.paused::before { filter: saturate(.35); opacity: .7; }
.status-label, .status-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.status-label {
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 1.65px;
  text-transform: uppercase;
  color: #e2e8f4;
}
.status-label::before {
  content: "";
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #59e4bc;
  box-shadow: 0 0 0 4px #59e4bc21;
  margin: 0 4px;
}
.paused .status-label::before { background: #ffd78c; box-shadow: 0 0 0 4px #ffd78c21; }
.status-title {
  max-width: 56%;
  font-size: clamp(28px, 3.5cqi, 40px);
  line-height: 1.14;
  letter-spacing: -.035em;
  font-weight: 600;
  margin: 10px 0 16px;
  text-shadow: 0 1px 8px #11152688;
}
.status-actions { margin-top: 16px; }
.status-actions .btn { color: white; background: #17192dcc; border-color: #ffffff52; }
.status-actions .btn:hover { background: #32364c; }
.status-banner .room-switches { margin-top: 14px; }
.all-lights {
  position: absolute;
  top: 24px;
  right: 28px;
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 52px;
  padding: 7px 14px;
  border: 1px solid #ffffff52;
  border-radius: 16px;
  background: #17192dd9;
  color: white;
  text-align: left;
}
.all-lights:hover { background: #32364c; }
.all-lights:disabled { opacity: .85; cursor: progress; }
.all-lights > ha-icon { --mdc-icon-size: 25px; color: #aab3c7; }
.all-lights[aria-checked="true"] > ha-icon { color: #ffd262; }
.all-lights-text { display: grid; line-height: 1.3; font-weight: 600; }
.all-lights-text small { font-size: 12px; font-weight: 500; color: #cbd3e3; }
.all-lights::after {
  content: "";
  flex: none;
  width: 44px;
  height: 26px;
  margin-left: auto;
  border-radius: 30px;
  background: radial-gradient(circle at 13px 50%, white 9px, transparent 10px), #77828f;
}
.all-lights[aria-checked="true"]::after {
  background: radial-gradient(circle at 31px 50%, white 9px, transparent 10px), #d98e04;
}
.compact-status .all-lights { top: 18px; right: 20px; }
.compact-status { padding: 18px 24px; min-height: 88px; border-radius: 16px; }
.compact-status .status-title { font-size: 22px; margin: 4px 0; }
.compact-status .status-label { font-size: 10px; }
.compact-status::before { width: 55%; }
.tabs {
  display: flex;
  align-items: stretch;
  gap: clamp(12px, 2.3cqi, 30px);
  margin: 8px 0 26px;
  border-bottom: 1px solid var(--iq-line);
}
.tab {
  appearance: none;
  border: none;
  border-bottom: 3px solid transparent;
  background: transparent;
  color: var(--iq-muted);
  padding: 16px 3px 14px;
  margin-bottom: -1px;
  font-size: 14px;
  font-weight: 500;
  white-space: nowrap;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
}
.tab:hover { color: var(--iq-ink); }
.tab.active { color: var(--iq-link); border-color: currentColor; font-weight: 600; }
.tab-short { display: none; }
.tab-count {
  padding: 1px 6px;
  background: color-mix(in srgb, currentColor 9%, transparent);
  font-size: 12px;
  font-weight: 600;
  border-radius: 6px;
}
.page-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 18px;
}
.page-head h2 { font-size: 24px; letter-spacing: -.025em; margin: 0 auto 0 0; }
.search {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 12px;
  height: 40px;
  border-radius: 11px;
  border: 1px solid var(--iq-line);
  background: var(--iq-surface);
  color: var(--iq-muted);
}
.search input { background: none; border: 0; padding: 0; width: 158px; color: var(--iq-ink); }
.search input::placeholder { color: var(--iq-muted); }
.search:focus-within { outline: 2px solid var(--iq-link); }
.search input:focus { outline: none; }
.mode-card[hidden] { display: none; }
.mode-card.active-card {
  border-color: var(--iq-link);
  box-shadow: 0 0 0 .5px var(--iq-link);
  background: color-mix(in srgb, var(--iq-tint) 42%, var(--iq-surface));
}
.mode-card .card-title-row { gap: 13px; }
.mode-card .card-name { font-size: 17px; letter-spacing: -.015em; }
.mode-card .item-meta { margin-top: 2px; }
.mode-selected { color: var(--iq-link); font-weight: 600; }
.mode-foot {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: space-between;
  margin-top: auto;
  gap: 8px;
  padding-top: 13px;
  border-top: 1px solid var(--iq-line);
}
.motion-state { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; color: var(--iq-muted); }
.motion-state.on { color: var(--iq-link); }
.mode-foot .btn { min-height: 36px; padding: 6px 12px; }
.mode-foot .btn:not(:disabled):hover { background: var(--iq-tint); color: var(--iq-link); border-color: currentColor; }
.more { position: relative; margin: -4px -8px 0 0; flex: none; }
.more summary { list-style: none; display: flex; align-items: center; height: 36px; width: 36px; }
.more summary::-webkit-details-marker { display:none; }
.more summary ha-icon { --mdc-icon-size: 23px; }
.more-actions {
  display: grid;
  position: absolute;
  z-index: 3;
  top: 100%;
  right: 0;
  min-width: 164px;
  padding: 5px;
  border: 1px solid var(--iq-line);
  border-radius: 14px;
  box-shadow: 0 10px 30px #04182726;
  background: var(--iq-surface);
}
.more-actions .btn { border: none; justify-content: flex-start; }
@container panel (max-width: 980px) {
  .tab { flex-direction: column; gap: 4px; padding: 12px 0; font-size: 13px; }
  .tab-count { display: none; }
  .tabs { justify-content: space-around; gap: 0; }
  .status-banner::before { width: 85%; --shade: linear-gradient(90deg, #101222, #101222da 45%, transparent 78%); }
}
@container panel (max-width: 680px) {
  .wrap { padding-top: 14px; }
  .status-banner { padding: 20px; border-radius: 16px; }
  .status-banner::before { width: 100%; background-position: 10% center; --shade: linear-gradient(90deg, #101222f5, #101222bd 45%, #10122222 96%); }
  .status-title { font-size: 26px; max-width: 92%; margin-block: 8px 12px; }
  .status-label { font-size: 10px; }
  .all-lights, .compact-status .all-lights { position: static; margin-top: 14px; width: 100%; }
  .compact-status { padding: 14px 18px; min-height: auto; }
  .compact-status .status-title { font-size: 19px; }
  .tabs { margin: 6px 0 18px; }
  .tab { flex: 1; font-size: 11px; }
  .tab ha-icon { --mdc-icon-size: 21px; }
  .tab-long { display: none; }
  .tab-short { display: inline; }
  .page-head { gap: 10px; margin-bottom: 14px; }
  .page-head h2 { font-size: 21px; }
  .search { order: 3; width: 100%; }
  .search input { flex: 1; }
}
@container panel (max-width: 360px) {
  .tab { font-size: 10px; }
  .mode-foot .motion-state { font-size: 12px; }
}
.badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
}
.badge-lock { background: rgba(245, 158, 11, 0.18); color: color-mix(in srgb, #f59e0b 45%, var(--iq-ink)); }
.badge-open { background: rgba(16, 185, 129, 0.18); color: var(--iq-link); }
.badge-info { background: rgba(59, 130, 246, 0.16); color: color-mix(in srgb,#3b82f6 50%,var(--iq-ink)); }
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
  border: 2px solid var(--iq-primary);
  box-shadow: 0 1px 4px rgba(0,0,0,0.35);
}
.kelvin-range::-moz-range-thumb {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #fff;
  border: 2px solid var(--iq-primary);
}
.room-rules-slot { grid-column: 1 / -1; }
.room-rules-slot > .section { margin-bottom: 0; }
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 315px), 1fr));
  gap: 18px;
}
.card {
  min-width: 0;
  box-shadow: var(--iq-shadow);
  background: var(--iq-surface);
  border: 1px solid var(--iq-line);
  border-radius: 18px;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  position: relative;
}
.card-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}
.card-title-row {
  min-width: 0;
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
  font-size: 14px;
  color: var(--iq-muted);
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
  border: 1px solid var(--iq-line);
  background: transparent;
  color: var(--iq-ink);
  padding: 8px 14px;
  min-height: 40px;
  justify-content: center;
  border-radius: 11px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.btn:hover { background: var(--iq-soft); }
.btn-primary {
  background: var(--iq-primary);
  border-color: transparent;
  color: #fff;
}
.btn-primary:hover { filter: brightness(1.08); background: var(--iq-primary); }
.btn-danger { color: var(--iq-danger); border-color: rgba(239,68,68,0.35); }
.btn-danger:hover { background: rgba(239,68,68,0.12); }
.btn-sm { padding: 6px 10px; min-height: 35px; font-size: 13px; }
.section {
  box-shadow: var(--iq-shadow);
  background: var(--iq-surface);
  border: 1px solid var(--iq-line);
  border-radius: 18px;
  padding: 20px;
  margin-bottom: 14px;
}
.section h2 {
  margin: 0 0 12px;
  font-size: 18px;
  font-weight: 600;
}
.form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
  gap: 12px;
}
label.field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 13px;
  font-weight: 500;
  color: var(--iq-muted);
}
input[type="text"], input[type="number"], input[type="time"], select, textarea {
  max-width: 100%;
  min-height: 40px;
  font-weight: 400;
  width: 100%;
  padding: 9px 11px;
  border-radius: 9px;
  border: 1px solid var(--iq-line);
  background: var(--iq-soft);
  color: var(--iq-ink);
  font-size: 14px;
}
input[type="color"] {
  width: 36px;
  height: 32px;
  padding: 2px;
  border-radius: 7px;
  border: 1px solid var(--iq-line);
  background: var(--iq-soft);
  cursor: pointer;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.chip {
  min-height: 34px;
  border: 1px solid var(--iq-line);
  background: transparent;
  color: var(--iq-ink);
  border-radius: 999px;
  padding: 5px 11px;
  font-size: 12px;
  cursor: pointer;
}
.chip.selected {
  background: var(--iq-primary);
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
  border-bottom: 1px solid var(--iq-line);
  flex-wrap: wrap;
}
.item-row:last-child { border-bottom: none; }
.item-left {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: min(100%, 180px);
  flex: 1;
}
.swatch {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  border: 1px solid rgba(255,255,255,0.28);
  flex-shrink: 0;
}
.item-meta { font-size: 13px; color: var(--iq-muted); }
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
  background: var(--iq-tint);
  color: var(--iq-ink);
  font-size: 14px;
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
  margin-top: 4px;
}
.room-slot {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  padding: 8px;
  border-radius: 8px;
  background: rgba(128,128,128,0.08);
}
.room-slot b { margin-left: auto; }
.room-rule-sources { margin-top: 8px; container: room-rules / inline-size; }
.rule-slot { flex-wrap: wrap; row-gap: 2px; }
.rule-slot .rule-val { white-space: nowrap; }
@container room-rules (max-width: 320px) {
  .rule-slot { padding-inline: 6px; column-gap: 4px; }
}
@container room-rules (max-width: 292px) {
  .rule-slot ha-icon { display: none; }
}
.rule-slot .rule-val.rule-glo { color: var(--iq-muted); font-weight: 600; }
.rule-slot .rule-val.rule-eig { color: var(--iq-link); }
.rule-slot .rule-val.rule-aus { color: color-mix(in srgb, #f59e0b 45%, var(--iq-ink)); }
.field-label {
  font-size: 13px;
  font-weight: 500;
  color: var(--iq-muted);
}
.icon-picker { position: relative; }
.icon-picker-trigger {
  list-style: none;
  display: inline-flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 76px;
  min-height: 40px;
  padding: 6px 12px;
  border-radius: 9px;
  border: 1px solid var(--iq-line);
  background: var(--iq-soft);
  color: var(--iq-ink);
  cursor: pointer;
}
.icon-picker-trigger::-webkit-details-marker { display: none; }
.icon-picker-arrow { --mdc-icon-size: 18px; color: var(--iq-muted); }
.icon-picker[open] .icon-picker-arrow { transform: rotate(180deg); }
.icon-picker-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(40px, 1fr));
  gap: 6px;
  margin-top: 8px;
  padding: 10px;
  border-radius: 12px;
  border: 1px solid var(--iq-line);
  background: var(--iq-surface);
  box-shadow: var(--iq-shadow);
}
.icon-choice {
  appearance: none;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  padding: 0;
  border-radius: 9px;
  border: 1px solid var(--iq-line);
  background: var(--iq-soft);
  color: var(--iq-ink);
  cursor: pointer;
}
.icon-choice:hover { border-color: var(--iq-link); }
.icon-choice.active {
  background: var(--iq-primary);
  border-color: transparent;
  color: #fff;
}
.motion-head-row {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 10px 14px;
  margin-bottom: 8px;
}
.motion-head-row .check-row { margin: 0 0 8px; flex: 1 1 220px; }
.motion-head-row .field { flex: 0 1 160px; min-width: 130px; }
.off-time-row {
  display: grid;
  grid-template-columns: auto minmax(180px, 1fr);
  align-items: end;
  gap: 12px;
}
.off-time-row > .field { display: flex; flex-direction: column; gap: 5px; }
@container panel (max-width: 520px) {
  .off-time-row { grid-template-columns: minmax(0, 1fr); }
}
.base-after-toggle {
  display: flex;
  flex-wrap: wrap;
  border-radius: 12px;
  max-width: 100%;
}
.base-after-toggle .seg-btn {
  flex: 1 1 200px;
  padding: 8px 12px;
  white-space: normal;
  text-align: center;
  line-height: 1.3;
}
@container panel (max-width: 360px) {
  .room-slot { padding: 6px; gap: 4px; }
  .room-area-field { flex-wrap: wrap; }
}
@container panel (min-width: 760px) {
  #room-editor > .form-grid { grid-template-columns: repeat(6, minmax(0, 1fr)); }
  #room-editor > .form-grid > .field { grid-column: span 2; }
  #room-editor > .form-grid > .field:nth-child(n+4) { grid-column: span 3; }
}
.room-area-field { display: flex; gap: 6px; }
.room-area-field .btn { flex: none; }
.targets {
  margin-top: 24px;
  padding-top: 20px;
  border-top: 1px solid var(--iq-line);
}
.targets h3 { font-size: 18px; margin: 0; }
.targets p { color: var(--iq-muted); margin: 6px 0 14px; }
.targets h4 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 20px 0 8px;
  color: var(--iq-link);
  font-size: 14px;
}
.target-row {
  display: grid;
  grid-template-columns: minmax(175px, 24%) 1fr;
  align-items: center;
  gap: 14px;
  padding: 14px;
  border-radius: 12px;
  background: var(--iq-soft);
  margin-bottom: 8px;
}
.target-source { font-weight: 600; }
.target-source span { display: block; font-weight: 400; }
.target-choice {
  display: inline-flex;
  align-items: center;
  text-align: left;
  gap: 6px;
  padding: 7px 11px;
  border-radius: 10px;
  border: 1px solid var(--iq-line);
  min-height: 38px;
  background: var(--iq-surface);
  font-size: 13px;
}
.target-choice ha-icon { --mdc-icon-size: 17px; }
.target-choice:hover { border-color: var(--iq-link); }
.target-choice[aria-pressed="true"] { background: var(--iq-primary); color: white; }
.target-choice[aria-pressed="false"] ha-icon[icon="mdi:check"],
.target-choice[aria-pressed="true"] ha-icon[icon="mdi:plus"] { display: none; }
.target-summary { display: grid; gap: 6px; padding: 14px; background: var(--iq-tint); border-radius: 12px; margin-bottom: 12px; }
.target-summary ha-icon { color: var(--iq-link); }
@container panel (max-width: 700px) {
  .target-row { grid-template-columns: minmax(0, 1fr); gap: 10px; padding: 12px; }
  .target-choice { min-height: 42px; }
}
.room-editor-slots {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 360px), 1fr));
  gap: 16px;
  margin-top: 24px;
}
.room-box.device-group {
  padding: clamp(12px, 1.6cqi, 18px);
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-radius: 16px;
}
.device-heading, .device-entry {
  display: flex;
  align-items: center;
  gap: 8px;
}
.device-heading { font-size: 15px; font-weight: 600; }
.device-heading ha-icon { color: var(--iq-link); --mdc-icon-size: 21px; }
.device-count {
  margin-left: auto;
  padding: 2px 8px;
  font-size: 13px;
  border-radius: 8px;
  color: var(--iq-link);
  background: var(--iq-tint);
}
.device-list { display: grid; gap: 4px; padding-block: 4px; }
.device-entry {
  font-size: 13px;
  padding: 4px 4px 4px 10px;
  background: var(--iq-soft);
  border-radius: 10px;
}
.device-entry .kind-tag { font-size: 11px; }
.device-remove {
  border: none;
  background: transparent;
  color: var(--iq-muted);
  margin-left: auto;
  border-radius: 8px;
  padding: 0;
  display: grid;
  place-items: center;
  flex: 0 0 34px;
  height: 34px;
}
.device-level {
  border: 1px solid var(--iq-line);
  background: var(--iq-surface);
  color: var(--iq-muted);
  margin-left: auto;
  border-radius: 999px;
  padding: 3px 10px 3px 7px;
  min-height: 32px;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex: none;
  font-size: 12px;
  font-weight: 600;
  --mdc-icon-size: 16px;
}
.device-level:hover, .device-level.own { color: var(--iq-link); border-color: currentColor; }
.device-level + .device-remove { margin-left: 0; }
.lamp-match { margin: 0; }
.lamp-match > summary > ha-icon:first-child { color: var(--iq-link); }
.lamp-match-arrow { margin-left: auto; color: var(--iq-muted); }
.lamp-match[open] .lamp-match-arrow { transform: rotate(180deg); }
.lamp-match .room-box-body { display: grid; gap: 10px; }
.lamp-match .cal-slider-row { grid-template-columns: 66px 1fr 54px; }
.lamp-match-test { display: grid; gap: 8px; font-size: 13px; }
.lamp-match-test .item-meta:empty { display: none; }
.lamp-match .btn[hidden], .lamp-match .card-actions:not(:has(.btn:not([hidden]))) { display: none; }
.cal-name { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 13px; font-weight: 600; }
.cal-name .seg-toggle { margin-left: auto; }
.cal-name .seg-btn { padding: 8px 12px; }
.device-remove:hover { color: var(--iq-danger); background: var(--iq-surface); }
.device-group .filter-row { margin: auto 0 0; gap: 6px; }
.device-group .chip { font-size: 12px; min-height: 31px; padding: 4px 10px; }
.device-picker {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 42px;
  gap: 8px;
}
.device-picker .search { grid-column: 1 / -1; order: 0; width: auto; }
.device-picker input { flex: 1; }
.device-picker select { background: var(--iq-surface); border-radius: 11px; }
.device-picker .btn { padding: 0; }
.device-picker .btn:disabled { background: var(--iq-soft); color: var(--iq-muted); opacity: 1; }
.device-picker .btn ha-icon { --mdc-icon-size: 22px; }
.room-box {
  border: 1px solid var(--iq-line);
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
.room-editor-slots:has(.power-rule) { align-items: start; }
.power-rule { margin: 8px 0 0; }
.power-rule h4 { margin: 18px 0 6px; font-size: 14px; color: var(--iq-link); }
.power-rule h4:first-child { margin-top: 0; }
[data-base-card] h4, [data-device-card] h4 { margin: 16px 0 6px; font-size: 14px; color: var(--iq-link); }
.power-rule .chips { margin-top: 8px; }
#room-devices .dl-device + [data-dv-new] { margin-top: 12px; }
@container panel (min-width: 820px) {
  .dl-config { display: grid; grid-template-columns: minmax(0, 42%) minmax(0, 1fr); grid-template-rows: auto 1fr; column-gap: 24px; }
  .dl-sensors { grid-column: 2; grid-row: 1 / 3; }
  .dl-sensors h4 { margin-top: 0; }
}
.dl-assignment { display: flex; align-items: center; gap: 6px; margin-top: 12px; }
.dl-assignment ha-icon { color: var(--iq-link); --mdc-icon-size: 17px; }
.dl-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.dl-device, .dl-trigger, .target-source, .target-choice { overflow-wrap: anywhere; min-width: 0; }
.target-row > div { min-width: 0; }
.target-choice { max-width: 100%; }
.dl-device { margin: 10px 0 0; padding: 4px 12px 12px; background: var(--iq-surface); }
.dl-device .fold-toggle { width: 100%; font-size: 14px; }
.dl-device .fold-toggle > ha-icon { display: block; color: var(--iq-muted); }
.dl-trigger { margin: 8px 0 0; padding: 8px 12px 10px; }
.dl-trigger .exception-head .item-meta { display: block; }
.power-cond {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 170px), 1fr));
  align-items: end;
  gap: 8px;
  margin-top: 8px;
}
.form-grid.compact { margin-top: 8px; }
.pill-icon.sm { width: 28px; height: 28px; border-radius: 8px; }
.room-mode-box { background: rgba(128,128,128,0.04); }
.pill-badges { display: inline-flex; flex-wrap: wrap; gap: 5px; margin-left: auto; }
.sub-card {
  background: rgba(128,128,128,0.06);
  border: 1px solid var(--iq-line);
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
.fold-head { display: flex; align-items: center; gap: 6px; }
.fold-head + * { margin-top: 8px; }
.fold-toggle, .fold-arrow {
  appearance: none;
  border: 0;
  background: none;
  padding: 0;
  min-height: 40px;
  border-radius: 8px;
}
.fold-toggle {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 700;
  text-align: left;
}
.fold-title { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 6px; min-width: 0; }
.fold-title .badge { font-size: 11px; padding: 2px 8px; border-radius: 10px; }
.fold-arrow { display: grid; place-items: center; width: 30px; margin-right: -7px; color: var(--iq-muted); }
.sub-card.fold-card { padding-block: 6px; }
.sub-card.fold-card:has([aria-expanded="true"]) { padding-bottom: 12px; }
@container panel (max-width: 440px) {
  .fold-toggle > ha-icon { display: none; }
  .fold-head .seg-btn { padding-inline: 7px; }
}
@container panel (max-width: 380px) {
  /* Global | Eigene | Aus get a line of their own. */
  .fold-head { flex-wrap: wrap; row-gap: 0; }
  .fold-arrow { order: 1; }
  .fold-head .seg-toggle { order: 2; flex: 1 0 100%; margin-bottom: 4px; }
  .fold-head .seg-btn { flex: 1; padding-block: 7px; }
}
.override-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding: 7px 0;
  border-bottom: 1px solid var(--iq-line);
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
.unit-field { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--iq-muted); }
.unit-field input { width: 74px; }
.kind-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.01em;
  background: color-mix(in srgb, var(--kc, #6b7280) 22%, transparent);
  color: color-mix(in srgb, var(--kc, #64748b) 38%, var(--iq-ink));
  border: 1px solid color-mix(in srgb, var(--kc, #6b7280) 45%, transparent);
  white-space: nowrap;
}
.filter-row { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 6px; }
.chip.chip-sm { padding: 3px 8px; font-size: 11px; }
.mode-pills { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.mode-pills .chip { display: inline-flex; align-items: center; gap: 5px; }
.kelvin-btns { display: inline-flex; gap: 3px; }
.kelvin-btns .btn-sm { padding: 4px 6px; font-size: 10px; }
.room-switches { display: flex; flex-wrap: wrap; gap: 6px; width: 100%; }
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
.motion-flow .arrow { color: var(--iq-primary); font-weight: 700; }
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
  border: 1px solid var(--iq-line);
  border-radius: 999px;
  overflow: hidden;
  background: rgba(128, 128, 128, 0.08);
  flex-shrink: 0;
}
.seg-btn {
  appearance: none;
  border: none;
  background: transparent;
  color: var(--iq-muted);
  font-size: 11px;
  font-weight: 700;
  padding: 4px 10px;
  cursor: pointer;
  line-height: 1.2;
}
.seg-btn.active {
  background: var(--iq-primary);
  color: #fff;
}
.seg-btn.seg-off.active { background: var(--iq-muted); color: var(--iq-surface); }
.exception-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.global-hint {
  font-size: 12px;
  color: var(--iq-muted);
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
  border: 1px dashed var(--iq-line);
  background: rgba(128, 128, 128, 0.06);
  color: var(--iq-ink);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  text-align: left;
}
.subpanel-toggle:hover { background: rgba(128, 128, 128, 0.14); }
.room-inventory-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.motion-sensors { display: grid; gap: 6px; }
.motion-sensor {
  min-width: 0;
  border: 1px solid var(--divider-color, rgba(0, 0, 0, .12));
  border-radius: 12px;
}
.motion-sensor-toggle.subpanel-toggle, .motion-shared.subpanel-toggle {
  width: 100%;
  justify-content: space-between;
  min-height: 44px;
}
.motion-sensor-toggle.subpanel-toggle { border: 0; border-radius: 11px; flex-wrap: nowrap; font-size: 13px; }
.motion-sensor-name { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.motion-sensor-settings { display: grid; gap: 10px; padding: 8px 10px 12px; }
.motion-sensor-settings > .btn { justify-self: start; }
.motion-shared.subpanel-toggle { margin-top: 8px; }
.sensor-color { width: 10px; height: 10px; border-radius: 50%; background: var(--sensor-color); flex: none; }
.sensor-badge { background: var(--secondary-background-color, #eee); color: var(--secondary-text-color); }
.sensor-badge[data-sensor-status="Eigene"] { background: var(--iq-tint); color: var(--iq-link); }
.sensor-badge[data-sensor-status="Aus"] { color: var(--error-color, #b42318); }

.warn-hint {
  font-size: 12px;
  color: color-mix(in srgb, #f59e0b 45%, var(--iq-ink));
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
  border-top: 1px solid var(--iq-line);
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
  border: 1px solid var(--iq-line);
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

.mode-card .card-head, .room-card .card-head { flex-wrap: nowrap; }
.room-overview { margin: 24px 0 16px; }
.sort-list { display: grid; gap: 6px; margin-top: 16px; }
.sort-room { display: flex; align-items: center; gap: 12px; width: 100%; padding: 12px; min-height: 52px; border: 1px solid var(--iq-line); border-radius: 12px; background: var(--iq-soft); color: var(--iq-ink); text-align: left; font-weight: 600; }
.sort-room.selected { border-color: var(--iq-link); background: var(--iq-tint); }
.sort-number { color: var(--iq-muted); min-width: 24px; text-align: center; }
.sort-grip { margin-left: auto; color: var(--iq-muted); }
.sort-insert { min-height: 40px; border: 1px dashed var(--iq-link); border-radius: 10px; background: var(--iq-tint); color: var(--iq-link); font-weight: 600; }
.room-overview h2 { font-size: 22px; letter-spacing: -.025em; }
.room-status { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.room-card .iq-icon.lit { --accent: #ec9700; }
.device-integration { color: var(--iq-muted); font-weight: 500; font-size: 11px; margin-left: 4px; }
.cl-name-row { display: flex; align-items: center; gap: 4px; }
.cl-rename-btn { border: 0; background: transparent; color: var(--iq-muted); padding: 4px; border-radius: 8px; cursor: pointer; --mdc-icon-size: 18px; line-height: 0; }
.cl-rename-btn:hover { color: var(--iq-link); background: var(--iq-tint); }
.cl-rename { display: flex; gap: 6px; align-items: center; }
.cl-rename input { min-width: 0; flex: 1; font-size: 16px; font-weight: 600; padding: 6px 8px; }
.card-drag { cursor: grab; touch-action: none; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
.card-drag:active { cursor: grabbing; }
.card.dragging { opacity: .35; outline: 2px dashed var(--iq-link); outline-offset: -2px; }
.card-ghost { position: fixed; left: 0; top: 0; margin: 0; z-index: 50; pointer-events: none; opacity: .92; box-shadow: 0 18px 40px rgba(0,0,0,.28); transform-origin: 0 0; }
.room-card .card-actions { justify-content: space-between; }
.room-rule-sources b { color: var(--iq-link); }
.empty-state {
  margin-top: 20px;
  padding: 30px 16px;
  display: grid;
  justify-items: center;
  text-align: center;
  gap: 8px;
  color: var(--iq-muted);
  background: var(--iq-soft);
  border-radius: 14px;
}
.empty-state ha-icon { --mdc-icon-size: 36px; color: var(--iq-link); }
.empty-state strong { color: var(--iq-ink); font-size: 16px; }
.check-row input { flex: none; width: 18px; height: 18px; }
.check-row { min-height: 32px; }
.color-dot.selected { outline: 2px solid var(--iq-ink); outline-offset: 1px; }
.mode-card .btn { font-size: 13px; }
.card:not(.mode-card) .card-head { align-items: center; }
.card:not(.mode-card) .card-name { font-size: 17px; }
.form-grid > *, .room-editor-slots > *, .room-rules-slot, .cal-slider-row > * { min-width: 0; }
.toast { max-width: calc(100% - 32px); bottom: calc(16px + env(safe-area-inset-bottom, 0px)); }
@container panel (max-width: 680px) {
  .grid { gap: 14px; }
  .card, .section { padding: 16px; }
  .section h2 { font-size: 17px; }
  .room-overview .btn { font-size: 13px; }
  .mode-foot .btn { font-size: 12px; padding-inline: 9px; }
  input[type="text"], select, textarea, .search input { font-size: 16px; }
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
    this._modeFilter = "";
    this._tab = "overview";
    this._toast = null;
    this._toastTimer = null;
    this._closeMenu = (event) => {
      const open = this.shadowRoot.querySelector(".more[open]");
      if (!open || event.composedPath().includes(open)) return;
      open.open = false;
    };
    this.shadowRoot.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      const menu = this.shadowRoot.querySelector(".more[open]");
      if (menu) {
        menu.open = false;
        menu.querySelector("summary").focus();
      }
    });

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
    this._roomSort = null;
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
    this._deferredRender = false;
    // Licht-Hauptschalter: wanted state until the lamps report it (null = nothing pending)
    this._lightsTarget = null;
    this._lightsTimer = null;
  }

  set hass(hass) {
    const first = !this._hass && hass;
    const panelsChanged = this._hass?.panels !== hass?.panels;
    this._hass = hass;
    if (first) {
      if (this.isConnected) this._connect(); // otherwise connectedCallback does it
      return;
    }
    if (panelsChanged && this.isConnected) this._renderNav();
    // The live overview shows the lights' real values: follow HA state changes.
    if (this._tab === "overview" && this._state) {
      const sig = lightSignature(this._state, hass);
      if (sig !== this._overviewSig) {
        this._overviewSig = sig;
        this._renderUnlessTyping();
      }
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
      this.shadowRoot.innerHTML = `<style>${PANEL_CSS}</style><div id="iq-nav"></div><div id="iq-content"></div>`;
      content = this.shadowRoot.getElementById("iq-content");
    }
    this._renderNav();
    return content;
  }

  _renderAppSwitch(nav) {
    renderAppSwitch(
      nav.querySelector("#iq-app-switch"), "iqlight",
      this._hass?.panels, this._state?.companion_paths, (path) => this._navigatePath(path)
    );
  }

  _renderNav() {
    const nav = this.shadowRoot.getElementById("iq-nav");
    if (!nav) return;
    const enabled = this._state?.enabled !== false;
    if (nav.dataset.ready) {
      const master = nav.querySelector("#btn-master-toggle");
      master.setAttribute("aria-checked", String(enabled));
      master.disabled = !this._state;
      this._renderAppSwitch(nav);
      return;
    }
    nav.dataset.ready = "1";
    nav.innerHTML = `
      <header class="ha-nav">
        <div class="ha-nav-start">
          <button class="ha-nav-btn" id="btn-ha-menu" title="Seitenmenü öffnen" aria-label="Seitenmenü öffnen">
            <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
              <line x1="3" y1="6" x2="21" y2="6"></line>
              <line x1="3" y1="12" x2="21" y2="12"></line>
              <line x1="3" y1="18" x2="21" y2="18"></line>
            </svg>
          </button>
          ${LOGO}<span class="ha-nav-title" title="IQLight v${FRONTEND_VERSION}">IQLight</span>
        </div>
        <nav id="iq-app-switch" class="iq-app-switch" aria-label="IQ-Apps"></nav>
        <div class="ha-nav-end">
          ${masterSwitch("btn-master-toggle", enabled)}
          <button class="ha-nav-btn" id="btn-ha-home" title="Zur Startseite" aria-label="Zur Startseite">
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M3 10.5L12 3l9 7.5"></path>
              <path d="M5 9.5V20h14V9.5"></path>
            </svg>
          </button>
        </div>
      </header>`;
    const master = nav.querySelector("#btn-master-toggle");
    master.disabled = !this._state;
    master.addEventListener("click", () => this._setEnabled(this._state?.enabled === false));
    nav.querySelector("#btn-ha-menu").addEventListener("click", () => this._toggleHaMenu());
    nav.querySelector("#btn-ha-home").addEventListener("click", () => this._navigateHome());
    this._renderAppSwitch(nav);
  }

  _navigatePath(path) {
    if (path !== "/" && !this._confirmDiscard(null)) return;
    window.history.pushState(null, "", path);
    const ev = new Event("location-changed", { bubbles: true, composed: true });
    ev.detail = { replace: false };
    window.dispatchEvent(ev);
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
    document.addEventListener("pointerdown", this._closeMenu, true);
    document.addEventListener("focusin", this._closeMenu, true);
    this._renderNav();
    clearInterval(this._ticker);
    this._ticker = setInterval(() => {
      if (this._tab === "overview") tickOverview(this.shadowRoot);
      if (this._tab === "log" && this._hass && this._state) tickLog(this);
    }, 1000);
    // Lovelace views and HA panels detach and re-attach elements; resubscribe so
    // live updates keep working after the element comes back.
    if (this._hass && !this._unsub) {
      this._connect();
    }
  }

  disconnectedCallback() {
    document.removeEventListener("pointerdown", this._closeMenu, true);
    document.removeEventListener("focusin", this._closeMenu, true);
    clearInterval(this._ticker);
    this._ticker = null;
    if (this._unsub) {
      this._unsub();
      this._unsub = null;
    }
  }

  _connect() {
    if (!this._state) this._render();
    this._unsub = liveSubscription(this._hass.connection, {
      onState: (msg) => {
        this._state = msg;
        this._settleLightSwitch();
        this._renderUnlessTyping();
      },
      onOpen: async () => {
        this._catalog = await this._hass.callWS({ type: "iqlight/catalog" });
        this._renderUnlessTyping();
      },
      onError: (err) => this._showToast(`Verbindungsfehler: ${err?.message || err}`, true),
    });
  }

  // Live pushes (e.g. motion in a room) must not steal focus while typing.
  _renderUnlessTyping() {
    if (this._cardDrag) return; // a drop renders with the new state anyway
    const active = this.shadowRoot.activeElement;
    if (active && active.id !== "mode-search" && ["INPUT", "SELECT", "TEXTAREA"].includes(active.tagName)) {
      this._renderNav();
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
    this._modeFilter = "";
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
        switch_quiet_minutes: 0,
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
    if (this._roomSort && targetTab !== "rooms") {
      if (this._roomSort.saving) return false;
      if (!window.confirm("Raumsortierung verwerfen?")) return false;
      this._roomSort = null;
    }
    const leavingRooms =
      this._tab === "rooms" &&
      targetTab !== "rooms" &&
      (this._roomRulesDirty || this._roomsGlobalDirty || roomEditorDirty(this) || roomCalibrationDirty(this));
    const leavingEditor =
      this._tab === "editor" && targetTab !== "editor" && this._editProfileDirty;
    if (targetTab === null) {
      if (
        !this._editProfileDirty &&
        !this._roomRulesDirty &&
        !this._roomsGlobalDirty &&
        !roomEditorDirty(this) &&
        !roomCalibrationDirty(this)
      ) {
        return true;
      }
      return window.confirm("Du hast ungespeicherte Änderungen. Wirklich verwerfen?");
    }
    if (!leavingRooms && !leavingEditor) return true;
    if (!window.confirm("Du hast ungespeicherte Änderungen. Wirklich verwerfen?")) return false;
    if (leavingRooms) {
      closeRoomCalibration(this);
      this._roomRulesDirty = false;
      this._roomRulesDraft = null;
      this._roomRulesId = null;
      this._roomsGlobalDirty = false;
      this._roomsGlobalOpen = false;
      this._roomsGlobalDraft = null;
      closeRoomEditor(this);
    }
    if (leavingEditor) {
      this._editProfileDirty = false;
      const saved = this._editProfile?.id
        ? (this._state?.profiles || []).find((x) => x.id === this._editProfile.id)
        : null;
      this._editProfile = saved ? openDraft(saved) : null;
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
      this.shadowRoot.querySelector(".toast")?.remove();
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

  async _duplicateProfile(profileId) {
    try {
      const res = await this._hass.callWS({
        type: "iqlight/profile/duplicate",
        profile_id: profileId,
      });
      this._state = res.state;
      this._editProfile = openDraft(res.profile);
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
    const alsoSwitch =
      profileId === "free_design"
        ? " Damit verschwindet auch der Schalter „Freies Design“ in Home Assistant."
        : "";
    if (!window.confirm(`Modus „${prof.name}“ wirklich löschen?${alsoSwitch}`)) return;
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
    this._editProfile = openDraft(prof);
    this._editProfileDirty = false;
    this._tab = "editor";
    this._scrollTo = ".tabs";
    this._render();
  }

  async _saveEditor() {
    if (!this._editProfile) return;
    for (const room of this._state.rooms || []) {
      const error = powerRuleError(room, this._catalog, this._editProfile.rooms?.[room.id]);
      if (error) return this._showToast(error, true);
    }
    try {
      const res = await callSave(this._hass, {
        type: "iqlight/profile/save",
        profile: this._editProfile,
        base: draftBase(this._editProfile),
      });
      this._state = res.state;
      this._editProfile = openDraft(res.profile);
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

  _renderLightSwitch() {
    const { on, total } = lightTotals(this._state);
    if (!total) return "";
    const target = this._lightsTarget;
    const checked = target ?? on > 0;
    let text = on ? `${on} von ${total} an` : "Alle aus";
    if (target !== null) text = target ? "Wird eingeschaltet …" : "Wird ausgeschaltet …";
    return `<button class="all-lights" id="btn-all-lights" role="switch" aria-checked="${checked}" aria-label="Alle Leuchten" title="Alle Leuchten ${checked ? "ausschalten" : "einschalten"}" ${target !== null ? "disabled" : ""}>
      <ha-icon icon="mdi:${checked ? "lightbulb-group" : "lightbulb-group-outline"}"></ha-icon>
      <span class="all-lights-text">Alle Leuchten<small>${text}</small></span>
    </button>`;
  }

  async _switchAllLights() {
    if (this._lightsTarget !== null) return;
    const on = lightTotals(this._state).on === 0;
    this._lightsTarget = on;
    this._render();
    try {
      const res = await this._hass.callWS({ type: "iqlight/lights/switch_all", on });
      this._state = res.state;
      this._lightsTimer = setTimeout(() => this._endLightSwitch(), LIGHTS_SETTLE_MS);
      this._settleLightSwitch();
      const failed = res.result.errors?.length;
      this._showToast(
        `Alle Leuchten ${on ? "an" : "aus"}${failed ? ` (${failed} Fehler, siehe Protokoll)` : ""}`,
        Boolean(failed)
      );
    } catch (err) {
      this._lightsTarget = null;
      this._showToast(`Fehler: ${err?.message || err}`, true);
    }
  }

  // The switch shows the wanted state until the lamps have reported it.
  _settleLightSwitch() {
    if (this._lightsTimer === null) return; // nothing pending, or command still running
    if ((lightTotals(this._state).on > 0) !== this._lightsTarget) return;
    clearTimeout(this._lightsTimer);
    this._lightsTimer = null;
    this._lightsTarget = null;
  }

  _endLightSwitch() {
    this._lightsTimer = null;
    this._lightsTarget = null;
    this._renderUnlessTyping();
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
        return `<button class="room-switch ${on ? "on" : "off"}" data-room-switch="${escapeHtml(room.id)}" data-on="${on ? "1" : "0"}" aria-pressed="${on}" title="Raumschalter ${escapeHtml(room.name)}">
          <ha-icon icon="${escapeHtml(room.icon || "mdi:sofa-outline")}" style="--mdc-icon-size:14px;"></ha-icon>
          ${escapeHtml(room.name)}: ${on ? "AN" : "AUS"}
        </button>`;
      })
      .join("")}</div>`;
  }

  _renderProfilesTab() {
    const { profiles, active_profile_id: activeId, enabled = true } = this._state;
    // Partial mode: master off, but modes still act in rooms with their room switch on.
    const canActivate = this._state.can_activate ?? enabled;
    return `
      <div class="page-head">
        <h2>Lichtmodi</h2>
        <label class="search">
          <ha-icon icon="mdi:magnify"></ha-icon>
          <input id="mode-search" type="search" placeholder="Modi suchen" aria-label="Modi suchen" value="${escapeHtml(this._modeFilter)}" />
        </label>
        <button class="btn btn-primary" id="btn-new-mode"><ha-icon icon="mdi:plus"></ha-icon> Neuer Modus</button>
      </div>
      <div class="grid">
        ${profiles.map((p) => {
          const selected = p.id === activeId;
          const motion = p.room_defaults?.motion_enabled;
          const id = escapeHtml(p.id);
          const name = escapeHtml(p.name);
          const action = selected && canActivate ? "Erneut anwenden" : "Aktivieren";
          return `
            <article class="card mode-card ${selected ? "active-card" : ""}" data-mode-card="${id}" style="--accent:${escapeHtml(p.color)}">
              <div class="card-head">
                <div class="card-title-row">
                  <div class="iq-icon card-drag" title="Zum Verschieben ziehen" aria-label="${name} verschieben"><ha-icon icon="${escapeHtml(p.icon)}"></ha-icon></div>
                  <div>
                    <div class="card-name">${name}</div>
                    <div class="item-meta">
                      ${selected ? `<span class="mode-selected">${canActivate ? "Aktiv" : "Gewählt"}</span> · ` : ""}${escapeHtml(profileStatsText(p, globalStartText(p, this._state)))}
                    </div>
                  </div>
                </div>
                <details class="more" data-menu-id="${id}">
                  <summary aria-label="Aktionen für ${name}" title="Modus verwalten"><ha-icon icon="mdi:dots-horizontal"></ha-icon></summary>
                  <div class="more-actions">
                    <button class="btn" data-act="edit" data-id="${id}"><ha-icon icon="mdi:pencil-outline"></ha-icon> Bearbeiten</button>
                    <button class="btn" data-act="duplicate" data-id="${id}"><ha-icon icon="mdi:content-copy"></ha-icon> Duplizieren</button>
                    ${p.builtin ? "" : `<button class="btn btn-danger" data-act="delete" data-id="${id}"><ha-icon icon="mdi:delete-outline"></ha-icon> Löschen</button>`}
                  </div>
                </details>
              </div>
              ${p.description ? `<div class="card-desc">${escapeHtml(p.description)}</div>` : ""}
              <div class="mode-foot">
                <span class="motion-state ${motion ? "on" : ""}" title="Globale Vorgabe für Bewegungsmelder">
                  <ha-icon icon="mdi:motion-sensor${motion ? "" : "-off"}"></ha-icon> Bewegung ${motion ? "an" : "aus"}
                </span>
                <button class="btn ${selected ? "btn-primary" : ""}" data-act="activate" data-id="${id}"
                  aria-pressed="${selected}" aria-label="${name} – ${action}" ${canActivate ? (enabled ? "" : 'title="Teilbetrieb: wirkt nur in Räumen mit Raumschalter AN"') : 'disabled title="Hauptschalter und alle Raumschalter sind aus"'}>
                  <ha-icon icon="mdi:${selected && canActivate ? "refresh" : "power"}"></ha-icon> ${action}
                </button>
              </div>
            </article>`;
        }).join("")}
      </div>
      <div id="no-modes" class="section" role="status" hidden>Keine passenden Modi gefunden.</div>
    `;
  }

  _filterModes() {
    const query = this._modeFilter.trim().toLowerCase();
    let matches = 0;
    this.shadowRoot.querySelectorAll("[data-mode-card]").forEach((card) => {
      const mode = this._state.profiles.find((p) => p.id === card.dataset.modeCard);
      if (!mode) return;
      card.hidden = !`${mode.name} ${mode.description || ""}`.toLowerCase().includes(query);
      if (!card.hidden) matches++;
    });
    this.shadowRoot.getElementById("no-modes").hidden = matches > 0;
  }

  _renderEditorTab() {
    if (!this._editProfile) {
      return `
        <div class="section">
          <h2>Modus-Editor</h2>
          <p class="card-desc">Wähle einen Modus zum Bearbeiten oder erstelle einen neuen.</p>
          <div class="mode-pills">
            ${this._state.profiles.map((profile) => `
              <button class="chip" data-act="edit" data-id="${escapeHtml(profile.id)}">
                <ha-icon icon="${escapeHtml(profile.icon)}"></ha-icon> ${escapeHtml(profile.name)}
              </button>`).join("")}
          </div>
          <div class="drawer-footer"><button class="btn btn-primary" id="btn-new-mode"><ha-icon icon="mdi:plus"></ha-icon> Neuer Modus</button></div>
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
                  `<button type="button" class="color-dot ${p.color === c ? "selected" : ""}" style="background:${c}" aria-label="Farbe ${c}" data-ed-color="${c}"></button>`
              ).join("")}
            </div>
          </label>
          <div class="field"><span class="field-label">Symbol</span>
            ${renderIconPicker("ed-icon", PRESET_ICONS, p.icon || "mdi:lightbulb-group", PRESET_ICON_LABELS)}
          </div>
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
          ${
            this._state?.settings?.sync_blockers_enabled // without it they have no effect
              ? `<div style="margin-top:12px;">
            <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px;margin-bottom:6px;">
              <div style="font-size:12px;font-weight:600;">Zusätzliche Blocker-Helfer</div>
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
          </div>`
              : ""
          }
        </div>
      </details>

      <div class="section drawer-footer" style="margin-top:14px;">
        <button type="button" class="btn btn-primary" data-edit-save="1"><ha-icon icon="mdi:content-save"></ha-icon> Speichern</button>
        <span class="badge badge-lock" data-dirty-badge="ed" style="${this._editProfileDirty ? "" : "display:none;"}">Ungespeichert</span>
        <button type="button" class="btn" data-edit-back="1">Zurück</button>
      </div>
    `;
  }

  _render() {
    this._deferredRender = false; // everything is up to date after this
    const st = this._state;
    if (!st) {
      this._contentRoot().innerHTML = `<div class="wrap"><div class="section" role="status">${this._toast?.isErr ? escapeHtml(this._toast.message) : "IQLight wird geladen…"}</div></div>`;
      return;
    }

    const openMenu = this.shadowRoot.querySelector(".more[open]");
    const focused = this.shadowRoot.activeElement;
    const search = focused?.id === "mode-search" ? focused : null;
    const keepSelector = this._keepInPlace || null;
    this._keepInPlace = null;
    const keepTop = keepSelector
      ? (this.shadowRoot.querySelector(keepSelector)?.getBoundingClientRect().top ?? null)
      : null;

    const enabled = st.enabled !== false;
    const rooms = st.rooms || [];
    const activeRoomCount = rooms.filter((rm) => Boolean(st.room_status?.[rm.id]?.room_switch)).length;
    const partialActive = !enabled && activeRoomCount > 0;
    const status = enabled ? "Aktiver Modus" : partialActive ? "Teilbetrieb" : "Pausiert";
    const tabs = [
      ["overview", "pulse", "Übersicht", "Live", litRooms(st).length],
      ["profiles", "view-grid-outline", "Modi", "Modi", st.profiles.length],
      ["rooms", "floor-plan", "Räume", "Räume", rooms.length],
      ["daylight", "weather-sunset", "Tagesverlauf", "Tag"],
      ["combined", "lightbulb-multiple-outline", "Kombi-Leuchten", "Kombi", st.combined_lights?.length],
      ["log", "history", "Protokoll", "Protokoll"],
    ];
    const candidates = this._catalog?.combined_candidates?.length;
    setDaylightContext(st.daylight, st.daylight_status);
    const bodyHtml =
      this._tab === "overview"
        ? renderOverviewTab(this)
        : this._tab === "profiles"
        ? this._renderProfilesTab()
        : this._tab === "rooms"
          ? renderRoomsTab(this)
          : this._tab === "daylight"
            ? renderDaylightTab(this)
          : this._tab === "combined"
            ? renderCombinedTab(this)
          : this._tab === "log"
            ? renderLogTab(this)
            : this._renderEditorTab();

    this._contentRoot().innerHTML = `
      <div class="wrap">
        <section class="status-banner ${enabled ? "" : "paused"} ${this._tab === "overview" ? "" : "compact-status"}">
          <div class="status-label">${status}</div>
          <h1 class="status-title">${escapeHtml(st.active_profile_name)}</h1>
          ${this._renderLightSwitch()}
          ${!enabled ? `
            <div class="status-actions">
              ${rooms.length ? `<button class="btn" id="btn-master-rooms-toggle" aria-expanded="${this._masterRoomsOpen}">
                Raumschalter · ${activeRoomCount}/${rooms.length} aktiv
                <ha-icon icon="mdi:chevron-${this._masterRoomsOpen ? "up" : "down"}"></ha-icon>
              </button>` : ""}
              ${partialActive && st.active_profile_id !== "normal" ? `<button class="btn" id="btn-normal"><ha-icon icon="mdi:white-balance-sunny"></ha-icon> Zurück zu ${escapeHtml(st.profiles.find((x) => x.id === "normal")?.name || "Normal")}</button>` : ""}
              <button class="btn" id="btn-master-enable"><ha-icon icon="mdi:power"></ha-icon> IQLight einschalten</button>
            </div>
            ${this._masterRoomsOpen ? this._renderRoomSwitches() : ""}` :
            st.active_profile_id !== "normal" ? `
            <div class="status-actions">
              <button class="btn" id="btn-normal"><ha-icon icon="mdi:white-balance-sunny"></ha-icon> Zurück zu ${escapeHtml(st.profiles.find((x) => x.id === "normal")?.name || "Normal")}</button>
            </div>` : ""}
        </section>

        <nav class="tabs" aria-label="IQLight">
          ${tabs.map(([id, icon, label, short, count]) => `
            <button class="tab ${this._tab === id ? "active" : ""}" data-tab="${id}" aria-label="${label}" ${this._tab === id ? 'aria-current="page"' : ""}>
              <ha-icon icon="mdi:${icon}"></ha-icon>
              <span class="tab-long">${label}</span><span class="tab-short">${short}</span>
              ${count ? `<span class="tab-count">${count}</span>` : ""}
              ${id === "combined" && candidates ? `<span class="tab-count">+${candidates}</span>` : ""}
            </button>`).join("")}
        </nav>

        ${bodyHtml}
      </div>
      ${this._toast ? `<div role="status" class="toast ${this._toast.isErr ? "err" : ""}">${escapeHtml(this._toast.message)}</div>` : ""}
    `;

    this._bindEvents();
    if (openMenu) {
      const menu = this.shadowRoot.querySelector(`.more[data-menu-id="${CSS.escape(openMenu.dataset.menuId)}"]`);
      if (menu) {
        menu.open = true;
        const idx = [...openMenu.querySelectorAll("summary, button")].indexOf(focused);
        menu.querySelectorAll("summary, button")[idx]?.focus({ preventScroll: true });
      }
    }
    if (search && this._tab === "profiles") {
      const input = this.shadowRoot.getElementById("mode-search");
      input.focus({ preventScroll: true });
      input.setSelectionRange(search.selectionStart, search.selectionEnd);
    }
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
        this._modeFilter = "";
        this._tab = nextTab;
        this._scrollTo = ".tabs";
        this._render();
      })
    );

    r.getElementById("btn-all-lights")?.addEventListener("click", () => this._switchAllLights());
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
    const search = r.getElementById("mode-search");
    if (search) {
      this._filterModes();
      search.addEventListener("input", () => {
        this._modeFilter = search.value;
        this._filterModes();
      });
    }
    r.getElementById("btn-new-mode")?.addEventListener("click", () => this._newMode());
    if (this._tab === "profiles") {
      bindCardDrag(this, {
        attr: "data-mode-card",
        message: (ids, expected) => ({ type: "iqlight/profile/reorder", profile_ids: ids, expected }),
        okText: "Reihenfolge der Modi gespeichert",
      });
    }
    if (this._tab === "rooms") bindRoomsTab(this);
    if (this._tab === "combined") bindCombinedTab(this);
    if (this._tab === "daylight") bindDaylightTab(this);
    if (this._tab === "overview") bindOverviewTab(this);
    if (this._tab === "log") bindLogTab(this);
    r.getElementById("btn-normal")?.addEventListener("click", () => this._activate("normal"));

    r.querySelectorAll(".more-actions button").forEach((el) =>
      el.addEventListener("click", () => { el.closest("details").open = false; })
    );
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
      bindIconPicker(r, "ed-icon", (ic) => {
        this._editProfile.icon = ic;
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

  }
}

if (!customElements.get(PANEL_TAG)) {
  customElements.define(PANEL_TAG, IQLightPanel);
}
if (!customElements.get("iqlight-panel")) {
  customElements.define("iqlight-panel", class extends IQLightPanel {});
}
