/* IQLight 0.65.0 · Protokoll tab: what IQLight switched in the last 7 days */
import { escapeHtml, formatTimestamp } from "./iqlight-utils.js?v=0.65.0";
import { entityName } from "./iqlight-overview.js?v=0.65.0";

const PAGE = 100;
const POLL_MS = 5000;
const SHOWN_LIGHTS = 4;

const SOURCE = {
  motion: { label: "Bewegungsmelder", icon: "mdi:motion-sensor" },
  switch: { label: "Lichtschalter", icon: "mdi:light-switch" },
  window: { label: "Fenster / Tür", icon: "mdi:window-open-variant" },
  mode: { label: "Modus", icon: "mdi:palette-outline" },
  base: { label: "Grundlicht", icon: "mdi:weather-night" },
  device: { label: "Gerätelicht", icon: "mdi:stove" },
  daylight: { label: "Tagesverlauf", icon: "mdi:weather-sunset" },
  power: { label: "Vorschalt-Strom", icon: "mdi:power-plug-outline" },
  manual: { label: "Von Hand im Panel", icon: "mdi:gesture-tap" },
  system: { label: "Haupt- und Raumschalter", icon: "mdi:power" },
  external: { label: "Kombi-Leuchte von außen", icon: "mdi:lightbulb-outline" },
};

function startOfDay(date, offset = 0) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + offset);
}

/** "Heute", "Gestern" or "Sa., 19.12." for a local calendar day. */
export function dayLabel(date, now = new Date()) {
  const day = startOfDay(date).getTime();
  if (day === startOfDay(now).getTime()) return "Heute";
  if (day === startOfDay(now, -1).getTime()) return "Gestern";
  return date.toLocaleDateString("de-DE", { weekday: "short", day: "2-digit", month: "2-digit" });
}

/** The WebSocket request for the chosen filters. `day` is "" or days back from today. */
export function logRequest(filter, now = new Date()) {
  const req = { type: "iqlight/log/get", limit: filter.limit || PAGE };
  if (filter.room) req.room_id = filter.room;
  if (filter.source) req.source = filter.source;
  if (filter.text) req.text = filter.text;
  if (filter.day !== "" && filter.day != null) {
    const back = Number(filter.day);
    req.since = startOfDay(now, -back).getTime() / 1000;
    req.until = startOfDay(now, 1 - back).getTime() / 1000;
  }
  return req;
}

function itemHtml(item, nameOf) {
  const name = escapeHtml(nameOf(item.entity_id));
  const parts = [];
  if (item.action === "off") parts.push("aus");
  else if (item.action === "on") parts.push("an");
  if (item.brightness_pct != null) parts.push(`${Number(item.brightness_pct)} %`);
  if (item.kelvin != null) parts.push(`${Number(item.kelvin)} K`);
  if (item.option) parts.push(escapeHtml(item.option));
  if (item.note) parts.push(escapeHtml(item.note));
  const icon = item.error ? "alert-circle-outline"
    : item.action === "off" ? "lightbulb-off-outline"
      : item.action === "scene" ? "palette" : "lightbulb-on";
  const mark = item.rgb && !item.error
    ? `<span class="swatch" style="background:rgb(${item.rgb.map(Number).join(",")})"></span>`
    : `<ha-icon icon="mdi:${icon}"></ha-icon>`;
  return `<div class="log-item ${item.error ? "err" : item.action === "off" ? "" : "on"}">${mark}
    <span>${name}</span>
    <span class="item-meta">${parts.join(" · ")}${item.error ? `${parts.length ? " · " : ""}Fehler: ${escapeHtml(item.error)}` : ""}</span></div>`;
}

function entryHtml(entry, nameOf, open) {
  const src = SOURCE[entry.source] || SOURCE.system;
  const items = entry.items || [];
  const failed = items.filter((i) => i.error).length;
  const meta = [entry.room || "Ganzes Haus"];
  if (entry.trigger) meta.push(`Auslöser: ${nameOf(entry.trigger)}`);
  else if (entry.source !== "mode") meta.push(src.label);
  if (entry.mode) meta.push(`Modus ${entry.mode}`);
  const list = items.map((i) => itemHtml(i, nameOf)).join("");
  return `<article class="log-entry">
    <time>${formatTimestamp(entry.ts)}</time>
    <ha-icon class="log-icon" icon="${src.icon}"></ha-icon>
    <div class="log-body">
      <div class="log-text">${escapeHtml(entry.text || src.label)}${failed ? ` <span class="log-failed">${failed} nicht geschaltet</span>` : ""}</div>
      <div class="item-meta">${meta.map(escapeHtml).join(" · ")}</div>
      ${items.length > SHOWN_LIGHTS
        ? `<details data-log-id="${Number(entry.id)}" ${open ? "open" : ""}><summary>${items.length} Geräte anzeigen</summary><div class="log-items">${list}</div></details>`
        : list ? `<div class="log-items">${list}</div>` : ""}
    </div>
  </article>`;
}

/** The entries grouped by day (pure, testable). */
export function renderLogList(data, { nameOf, filtered = false, open = new Set(), now = new Date() }) {
  if (!data) return '<div class="item-meta" role="status">Protokoll wird geladen…</div>';
  if (data.error) return `<div class="log-item err" role="status">Protokoll nicht verfügbar: ${escapeHtml(data.error)}</div>`;
  if (!data.entries.length) {
    return `<div class="empty-state"><ha-icon icon="mdi:history"></ha-icon>
      <strong>${filtered ? "Keine passenden Einträge" : "Noch keine Einträge"}</strong>
      <span>${filtered ? "Ändere die Filter, um mehr zu sehen." : "Sobald IQLight etwas schaltet, steht es hier."}</span></div>`;
  }
  let day = "";
  const rows = data.entries.map((entry) => {
    const label = dayLabel(new Date(entry.ts * 1000), now);
    const head = label === day ? "" : `<h3 class="log-day">${label}</h3>`;
    day = label;
    return head + entryHtml(entry, nameOf, open.has(entry.id));
  });
  const rest = data.matches - data.entries.length;
  return `${rows.join("")}
    ${rest > 0 ? `<button class="btn" id="log-more">Ältere laden (noch ${rest})</button>` : ""}`;
}

function logState(panel) {
  panel._log ??= {
    filter: { room: "", source: "", day: "", text: "", limit: PAGE },
    data: null,
    open: new Set(),
    seq: 0,
    polledAt: 0,
  };
  return panel._log;
}

function listHtml(panel) {
  const log = logState(panel);
  const { room, source, day, text } = log.filter;
  return renderLogList(log.data, {
    nameOf: (id) => entityName(id, panel._hass, panel._catalog),
    filtered: Boolean(room || source || day !== "" || text),
    open: log.open,
  });
}

function option(value, label, current) {
  return `<option value="${escapeHtml(value)}" ${String(value) === String(current) ? "selected" : ""}>${escapeHtml(label)}</option>`;
}

export function renderLogTab(panel) {
  const { filter } = logState(panel);
  const now = new Date();
  // 7 x 24 hours reach back into an eighth calendar day.
  const days = Array.from({ length: 8 }, (_, i) => [i, dayLabel(startOfDay(now, -i), now)]);
  return `<section class="section">
    <div class="page-head"><h2>Protokoll</h2>
      <label class="search"><ha-icon icon="mdi:magnify"></ha-icon>
        <input id="log-search" type="search" placeholder="Lampe, Melder, Raum…" aria-label="Protokoll durchsuchen" value="${escapeHtml(filter.text)}"></label>
    </div>
    <div class="log-filters">
      <select data-log-filter="room" aria-label="Raum">${option("", "Alle Räume", filter.room)}${(panel._state.rooms || []).map((r) => option(r.id, r.name, filter.room)).join("")}</select>
      <select data-log-filter="source" aria-label="Auslöser">${option("", "Alle Auslöser", filter.source)}${Object.entries(SOURCE).map(([id, s]) => option(id, s.label, filter.source)).join("")}</select>
      <select data-log-filter="day" aria-label="Tag">${option("", "Letzte 7 Tage", filter.day)}${days.map(([i, l]) => option(i, l, filter.day)).join("")}</select>
    </div>
    <div id="log-list">${listHtml(panel)}</div>
    <div class="item-meta log-foot">IQLight speichert jede Schaltaktion 7 Tage lang, danach wird sie automatisch gelöscht.</div>
  </section>`;
}

/** Only the list is replaced, so filters and the search field keep their focus. */
function updateList(panel) {
  const list = panel.shadowRoot.getElementById("log-list");
  if (!list) return;
  list.innerHTML = listHtml(panel);
  bindList(panel);
}

function bindList(panel) {
  const log = logState(panel);
  panel.shadowRoot.getElementById("log-more")?.addEventListener("click", () => {
    log.filter.limit += PAGE;
    loadLog(panel);
  });
  panel.shadowRoot.querySelectorAll("[data-log-id]").forEach((el) =>
    // "click" fires before a live re-render can replace the element, "toggle" does not.
    el.querySelector("summary").addEventListener("click", () => {
      const id = Number(el.dataset.logId);
      if (el.open) log.open.delete(id);
      else log.open.add(id);
    })
  );
}

async function loadLog(panel, { poll = false } = {}) {
  const log = logState(panel);
  const seq = ++log.seq;
  log.polledAt = Date.now();
  const req = logRequest(log.filter);
  if (poll && log.data?.revision != null) req.revision = log.data.revision;
  let data;
  try {
    data = await panel._hass.callWS(req);
  } catch (err) {
    data = { error: err?.message || String(err), entries: [] };
  }
  if (seq !== log.seq || data.unchanged) return; // a newer request is on its way
  log.data = data;
  updateList(panel);
}

/** Called every second by the panel while the tab is open. */
export function tickLog(panel) {
  if (Date.now() - logState(panel).polledAt >= POLL_MS) loadLog(panel, { poll: true });
}

export function bindLogTab(panel) {
  const log = logState(panel);
  const root = panel.shadowRoot;
  root.querySelectorAll("[data-log-filter]").forEach((el) =>
    el.addEventListener("change", () => {
      log.filter[el.dataset.logFilter] = el.value;
      log.filter.limit = PAGE;
      loadLog(panel);
    })
  );
  const search = root.getElementById("log-search");
  search?.addEventListener("input", () => {
    log.filter.text = search.value.trim();
    log.filter.limit = PAGE;
    clearTimeout(log.searchTimer);
    log.searchTimer = setTimeout(() => loadLog(panel), 300);
  });
  bindList(panel);
  if (Date.now() - log.polledAt >= POLL_MS) loadLog(panel, { poll: true });
}

export const LOG_CSS = `
.section .page-head h2 { margin: 0 auto 0 0; }
.log-filters { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 135px), 1fr)); gap: 10px; margin-bottom: 8px; }
.log-day { font-size: 14px; margin: 20px 0 4px; color: var(--iq-muted); }
.log-entry { display: grid; grid-template-columns: auto auto minmax(0, 1fr); gap: 10px; padding: 11px 0; border-top: 1px solid var(--iq-line); }
.log-entry time { font-variant-numeric: tabular-nums; font-size: 13px; color: var(--iq-muted); line-height: 21px; }
.log-icon { color: var(--iq-link); }
.log-text { font-weight: 600; }
.log-failed { color: var(--iq-danger); font-size: 12px; margin-left: 4px; }
.log-items { display: grid; gap: 3px; margin-top: 6px; }
.log-item { display: flex; align-items: center; flex-wrap: wrap; column-gap: 7px; font-size: 13px; }
.log-item ha-icon { --mdc-icon-size: 16px; opacity: .7; }
.log-item.on ha-icon { color: #f59e0b; opacity: 1; }
.log-item.err, .log-item.err .item-meta { color: var(--iq-danger); }
.log-body details { margin-top: 5px; font-size: 13px; }
.log-body summary { color: var(--iq-link); }
#log-more { margin-top: 14px; width: 100%; }
.log-foot { margin-top: 16px; }
`;
