/* IQLight 0.54.0 · Gerätelicht: lamps that are bright while a device is running or open */
import { clone, escapeHtml } from "./iqlight-utils.js?v=0.54.0";
import {
  automationOptionsHtml,
  findEntry,
  isRelayTarget,
  isSubPanelOpen,
  isSwitchedOff,
  kelvinLabel,
  nameOf,
  options,
  renderFoldCard,
  renderKelvinSlider,
  setSubPanelOpen,
  targetLights,
} from "./iqlight-rooms.js?v=0.54.0";

/** Not a flag like those of the other cards: there is no global Gerätelicht. */
export const DEVICE_LIGHTS = "device_lights";

// The same defaults as DeviceLight in room_models.py.
export const EMPTY_DEVICE_LIGHT = {
  name: "",
  enabled: true,
  triggers: [],
  lights: [],
  brightness_pct: 100,
  kelvin: 6500,
  follow_seconds: 2,
  max_minutes: null,
  after: "room",
  time_from: null,
  time_to: null,
};

const KINDS = [
  ["contact", "Tür oder Kontakt"],
  ["state", "Gerätestatus"],
  ["power", "Stromverbrauch"],
];
const AFTER = [
  ["room", "Aktuelles Raumlicht"],
  ["before", "Vorheriger Zustand"],
];
const COLORS = [
  ["kelvin", "Weißton"],
  ["", "Farbe unverändert"],
];
const STATES = {
  running: ["badge-open", "läuft"],
  follow: ["badge-open", "Nachlauf"],
  blocked: ["badge-lock", "gesperrt, bis das Gerät aus war"],
  outside: ["badge-info", "gerade nicht in der Uhrzeit"],
};

/** The room's devices with every field filled in; a copy, safe to edit. */
export function deviceLights(rs) {
  return clone(rs?.device_lights || []).map((rule) => ({ ...EMPTY_DEVICE_LIGHT, ...rule }));
}

/** What is still missing before this device can switch anything; "" if nothing is. */
export function missingIn(rule) {
  if (!rule.triggers.length) return rule.lights.length ? "Auslöser fehlt" : "Auslöser und Leuchte fehlen";
  return rule.lights.length ? "" : "Leuchte fehlt";
}

/** The devices that count in this room and mode. */
export function activeDevices(rs) {
  if (isSwitchedOff(rs, DEVICE_LIGHTS)) return [];
  return deviceLights(rs).filter((rule) => rule.enabled && !missingIn(rule));
}

const deviceName = (rule) => rule.name || "Gerät";

/** Badges on the room card: devices that have their light on, or must be off once first. */
export function renderDeviceStatus(status) {
  const names = (states) =>
    (status?.devices || [])
      .filter((device) => states.includes(device.state))
      .map((device) => escapeHtml(deviceName(device)))
      .join(", ");
  const badge = (cls, text) =>
    `<span class="badge ${cls}"><ha-icon icon="mdi:lightbulb-on-outline" style="--mdc-icon-size:14px;"></ha-icon> ${text}</span>`;
  const on = names(["running", "follow"]);
  const blocked = names(["blocked"]);
  return (on ? badge("badge-open", `Gerätelicht: ${on}`) : "") + (blocked ? badge("badge-lock", `Gerätelicht gesperrt: ${blocked}`) : "");
}

/** Entities that can tell what a device does, for one kind of trigger. */
export function triggerEntities(cat, kind) {
  if (kind === "power") return cat?.power_sensors || [];
  const all = cat?.condition_entities || [];
  if (kind === "state") {
    const own = cat?.device_states || [];
    const known = new Set(own.map((e) => e.entity_id));
    return [...own, ...all.filter((e) => !known.has(e.entity_id))];
  }
  const doors = cat?.windows || [];
  const known = new Set(doors.map((e) => e.entity_id));
  return [...doors, ...all.filter((e) => /^(binary_sensor|input_boolean)\./.test(e.entity_id) && !known.has(e.entity_id))];
}

const triggerEntry = (cat, trigger) =>
  triggerEntities(cat, trigger.kind).find((e) => e.entity_id === trigger.entity_id) || findEntry(cat, trigger.entity_id);

/** What Home Assistant calls this state, e.g. "Bereit" for "ready". */
function stateLabel(hass, eid, state) {
  const st = hass?.states?.[eid];
  return String((st && hass.formatEntityState?.(st, state)) || state);
}

/** "Bereit (ready)": with what counts in the rule. */
function stateText(hass, eid, state) {
  const label = stateLabel(hass, eid, state);
  return label === String(state) ? label : `${label} (${state})`;
}

const watt = (value) => `${String(value).replace(".", ",")} W`;

/** "Backofentür offen", "Kaffeemaschine: Bereit" or "Kochfeld ab 15 W". */
function triggerText(trigger, cat, hass) {
  const name = triggerEntry(cat, trigger)?.name || trigger.entity_id;
  if (trigger.kind === "power") return `${name} ab ${watt(trigger.on_watt)}`;
  if (trigger.kind !== "state") return `${name} offen`;
  return `${name}: ${splitStates(trigger.state).map((s) => stateLabel(hass, trigger.entity_id, s)).join(", ")}`;
}

/** One line about a folded device, e.g. "Backofentür offen → Spot links · 100 %, Kaltweiß 6500 K". */
export function deviceSummary(rule, cat, hass = null) {
  const missing = missingIn(rule);
  if (missing) return missing;
  const relays = rule.lights.every((id) => isRelayTarget(cat, id));
  const color = rule.kelvin ? `, ${kelvinLabel(rule.kelvin)}` : "";
  const time = rule.time_from && rule.time_to ? ` · ${rule.time_from} bis ${rule.time_to}` : "";
  return `${rule.triggers.map((t) => triggerText(t, cat, hass)).join(" oder ")} → ${rule.lights
    .map((id) => nameOf(cat, id))
    .join(", ")} · ${relays ? "an" : `${rule.brightness_pct}\u00a0%${color}`}${time}`;
}

const splitStates = (text) => String(text || "").split(",").map((s) => s.trim()).filter(Boolean);

/** Add a state to "ready, run" or take it out. */
export function toggleState(text, state) {
  const all = splitStates(text);
  const same = (s) => s.toLowerCase() === state.toLowerCase();
  return (all.some(same) ? all.filter((s) => !same(s)) : [...all, state]).join(", ");
}

/** The room's lamps and what its groups consist of, then lamps chosen from elsewhere. */
export function lampChoices(room, cat, chosen = []) {
  const out = new Map();
  const add = (id, group = false) => out.has(id) || out.set(id, { id, group, name: nameOf(cat, id) });
  for (const id of targetLights(room)) {
    const members = (cat?.lights || []).find((l) => l.entity_id === id)?.members || [];
    add(id, members.length > 1);
    members.forEach((member) => add(member));
  }
  chosen.forEach((id) => add(id));
  return [...out.values()];
}

const pickerOptions = {
  trigger: (rule, cat, query, kind) => {
    const used = new Set(rule.triggers.filter((t) => t.kind === kind).map((t) => t.entity_id));
    return automationOptionsHtml(triggerEntities(cat, kind).filter((e) => !used.has(e.entity_id)), query, "Auswählen");
  },
  lamp: (rule, cat, query, _kind, room) => {
    const shown = new Set(lampChoices(room, cat, rule.lights).map((lamp) => lamp.id));
    return automationOptionsHtml((cat?.lights || []).filter((l) => !shown.has(l.entity_id)), query, "Leuchte auswählen");
  },
};

function picker(ref, part, label, optionsHtml, query) {
  return `<div class="device-picker" style="margin-top:8px;">
      <label class="search">
        <ha-icon icon="mdi:magnify"></ha-icon>
        <input type="search" data-dv-search="${ref}|${part}" value="${escapeHtml(query)}" aria-label="${label} suchen" placeholder="Name oder Entität suchen" />
      </label>
      <select data-dv-sel="${ref}|${part}" aria-label="${label} auswählen">${optionsHtml}</select>
      <button disabled type="button" class="btn btn-primary" data-dv-add="${ref}|${part}" aria-label="${label} hinzufügen"><ha-icon icon="mdi:plus"></ha-icon></button>
    </div>`;
}

function renderTrigger(ref, trigger, index, cat, hass) {
  const known = triggerEntry(cat, trigger);
  const name = known?.name || trigger.entity_id;
  const now = hass?.states?.[trigger.entity_id]?.state ?? known?.state;
  const attr = `data-dv="${ref}|triggers|${index}`;
  let current = "";
  let fields = "";
  if (trigger.kind === "contact") {
    current = { on: "offen", off: "geschlossen" }[now] || now;
    fields = `<div class="item-meta">Licht an, solange offen ist.</div>`;
  } else if (trigger.kind === "power") {
    current = now == null ? "" : `${now} ${known?.unit || "W"}`;
    fields = `<div class="form-grid compact">
        <label class="field">Läuft ab (W)
          <input type="number" min="0.1" max="100000" step="any" value="${trigger.on_watt}" ${attr}|on_watt" />
        </label>
        <label class="field">Fertig unter (W)
          <input type="number" min="0" max="100000" step="any" value="${trigger.off_watt}" ${attr}|off_watt" />
        </label>
      </div>`;
  } else {
    current = now == null ? "" : stateText(hass, trigger.entity_id, now);
    const chosen = splitStates(trigger.state).map((s) => s.toLowerCase());
    const states = [...new Set([...(known?.options || []), ...(now ? [now] : [])])].filter(
      (s) => !s.includes(",") && !["unavailable", "unknown"].includes(s)
    );
    fields = `${
      states.length
        ? `<div class="chips" style="margin-top:6px;" role="group" aria-label="Zustände von ${escapeHtml(name)}">${states
            .map(
              (s) => `<button type="button" class="target-choice" data-dv-state="${ref}|${index}|${escapeHtml(s)}" aria-pressed="${chosen.includes(s.toLowerCase())}">
                <ha-icon icon="mdi:check"></ha-icon><ha-icon icon="mdi:plus"></ha-icon> ${escapeHtml(stateText(hass, trigger.entity_id, s))}
              </button>`
            )
            .join("")}</div>`
        : ""
    }
      <label class="field" style="margin-top:8px;">Licht an bei Zustand
        <input type="text" value="${escapeHtml(trigger.state)}" ${attr}|state" title="Mehrere mit Komma, z. B. ready, run" />
      </label>`;
  }
  return `<div class="room-box dl-trigger">
      <div class="exception-head"><span><b>${escapeHtml(name)}</b><span class="item-meta" title="${escapeHtml(trigger.entity_id)}">${KINDS.find(([k]) => k === trigger.kind)?.[1] || ""}${current ? ` · gerade: ${escapeHtml(current)}` : ""}</span></span>
        <button type="button" class="device-remove" aria-label="Auslöser ${escapeHtml(name)} entfernen" data-dv-rm="${ref}|${index}"><ha-icon icon="mdi:close"></ha-icon></button>
      </div>
      ${fields}
    </div>`;
}

function renderTriggers(ref, scope, rule, cat, { openSubPanels, queries, hass }) {
  const key = `${scope}:trigger`;
  const adding = isSubPanelOpen(openSubPanels, key, !rule.triggers.length);
  const kind = queries[`${key}-kind`] || "contact";
  const query = queries[key] || "";
  return `<h4>Auslöser</h4>
    <div class="item-meta">${rule.triggers.length > 1 ? "Es reicht, wenn einer davon zutrifft." : "Woran erkennt IQLight, dass das Gerät gerade Licht braucht?"}</div>
    ${rule.triggers.map((t, i) => renderTrigger(ref, t, i, cat, hass)).join("")}
    ${
      adding
        ? `<label class="field" style="margin-top:8px;">Art des Auslösers
            <select data-dv-kind="${ref}">${options(KINDS, kind)}</select>
          </label>
          ${picker(ref, "trigger", "Auslöser", pickerOptions.trigger(rule, cat, query, kind), query)}`
        : moreButton(key, "Weiterer Auslöser")
    }`;
}

const moreButton = (key, label) =>
  `<button type="button" class="btn btn-sm" style="margin-top:8px;" data-subpanel="${escapeHtml(key)}" data-default-open="0"><ha-icon icon="mdi:plus"></ha-icon> ${label}</button>`;

function renderLamps(ref, scope, rule, room, cat, { openSubPanels, queries }) {
  const key = `${scope}:lamp`;
  const query = queries[key] || "";
  return `<h4>Leuchten</h4>
    <div class="chips" role="group" aria-label="Leuchten für ${escapeHtml(deviceName(rule))}">${lampChoices(room, cat, rule.lights)
      .map(
        ({ id, group, name }) => `<button type="button" class="target-choice" data-dv-lamp="${ref}|${escapeHtml(id)}" aria-pressed="${rule.lights.includes(id)}" title="${escapeHtml(id)}">
          ${group ? `<ha-icon icon="mdi:lightbulb-group-outline"></ha-icon>` : `<ha-icon icon="mdi:check"></ha-icon><ha-icon icon="mdi:plus"></ha-icon>`} ${escapeHtml(name)}${group ? " (alle)" : ""}
        </button>`
      )
      .join("")}</div>
    ${
      isSubPanelOpen(openSubPanels, key, false)
        ? picker(ref, "lamp", "Leuchte", pickerOptions.lamp(rule, cat, query, "", room), query)
        : moreButton(key, "Andere Leuchte")
    }`;
}

function renderEditor(ref, scope, rule, room, cat, ctx) {
  const attr = `data-dv="${ref}`;
  const dimmable = !rule.lights.length || rule.lights.some((id) => !isRelayTarget(cat, id));
  const power = rule.triggers.some((t) => t.kind === "power");
  return `<div class="form-grid compact">
      <label class="field">Bezeichnung
        <input type="text" maxlength="60" value="${escapeHtml(rule.name)}" placeholder="z. B. Backofen" ${attr}|name" />
      </label>
    </div>
    <label class="check-row" style="margin-top:8px;"><input type="checkbox" ${attr}|enabled" ${rule.enabled ? "checked" : ""} /> Aktiv</label>
    ${renderTriggers(ref, scope, rule, cat, ctx)}
    ${renderLamps(ref, scope, rule, room, cat, ctx)}
    ${
      dimmable
        ? `<h4>Licht</h4>
          <div class="form-grid compact">
            <label class="field">Helligkeit (%)
              <input type="number" min="1" max="100" step="1" value="${rule.brightness_pct}" ${attr}|brightness_pct" />
            </label>
            <label class="field">Lichtfarbe
              <select ${attr}|color">${options(COLORS, rule.kelvin ? "kelvin" : "")}</select>
            </label>
            ${rule.kelvin ? `<div class="field kelvin-field" style="grid-column:1 / -1;">${renderKelvinSlider(ref, "kelvin", rule.kelvin, "data-dv")}</div>` : ""}
          </div>`
        : ""
    }
    <h4>Dauer</h4>
    <div class="form-grid compact">
      <label class="field">Nachlaufzeit (Sekunden)
        <input type="number" min="0" max="3600" step="1" value="${rule.follow_seconds}" ${attr}|follow_seconds" />
      </label>
      <label class="field">Maximale Laufzeit (Minuten, leer = keine)
        <input type="number" min="0.5" max="1440" step="any" value="${rule.max_minutes ?? ""}" placeholder="keine" ${attr}|max_minutes" />
      </label>
      <label class="field">Danach
        <select ${attr}|after">${options(AFTER, rule.after)}</select>
      </label>
    </div>
    <div class="item-meta" style="margin-top:4px;">${
      rule.after === "before"
        ? "Die Leuchten zeigen danach wieder, was sie vor dem Gerät gezeigt haben."
        : "Die Leuchten zeigen danach, was im Raum inzwischen gilt, zum Beispiel Grundlicht, Licht durch Bewegung oder aus."
    }${power ? " Macht das Gerät zwischendurch Pausen, zum Beispiel ein Kochfeld, hilft eine Nachlaufzeit von 60 Sekunden." : ""}</div>
    <div class="form-grid compact">
      <label class="field">Nur von (leer = immer)
        <input type="time" value="${escapeHtml(rule.time_from || "")}" ${attr}|time_from" />
      </label>
      <label class="field">bis
        <input type="time" value="${escapeHtml(rule.time_to || "")}" ${attr}|time_to" />
      </label>
    </div>
    <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:12px;">
      <button type="button" class="btn btn-sm" data-dv-test="${ref}" ${rule.lights.length ? "" : "disabled"}><ha-icon icon="mdi:play"></ha-icon> Licht 10 Sekunden testen</button>
      <button type="button" class="btn btn-sm" data-dv-del="${ref}"><ha-icon icon="mdi:delete-outline"></ha-icon> Gerät löschen</button>
    </div>`;
}

function renderDevice(room, rule, index, cat, ctx) {
  const ref = `${escapeHtml(room.id)}|${index}`;
  const scope = `device:${room.id}:${rule.id}`;
  const open = isSubPanelOpen(ctx.openSubPanels, scope, false);
  const live = ctx.devices.find((device) => device.id === rule.id);
  const [cls, text] = !rule.enabled ? ["badge-lock", "nicht aktiv"] : missingIn(rule) ? ["badge-lock", "unvollständig"] : STATES[live?.state] || [];
  return `<div class="room-box dl-device">
      <button type="button" class="fold-toggle" data-subpanel="${escapeHtml(scope)}" data-default-open="0" aria-expanded="${open}">
        <span class="fold-title">${escapeHtml(rule.name || "Neues Gerät")}${text ? `<span class="badge ${cls}">${text}</span>` : ""}</span>
        <ha-icon icon="mdi:chevron-${open ? "up" : "down"}" style="margin-left:auto;"></ha-icon>
      </button>
      ${open ? renderEditor(ref, scope, rule, room, cat, ctx) : `<div class="item-meta">${escapeHtml(deviceSummary(rule, cat, ctx.hass))}</div>`}
    </div>`;
}

/** An | Aus for this mode. The same attribute as Global | Eigene | Aus of the other cards. */
const renderSwitch = (rid, off) =>
  `<div class="seg-toggle" role="group">${[
    ["1", "An"],
    ["off", "Aus"],
  ]
    .map(([value, label]) => {
      const chosen = off === (value === "off");
      return `<button type="button" class="seg-btn${value === "off" ? " seg-off" : ""}${chosen ? " active" : ""}" aria-pressed="${chosen}" data-mrcat="${rid}|${DEVICE_LIGHTS}|${value}">${label}</button>`;
    })
    .join("")}</div>`;

/** The card „Gerätelicht“ in a room's mode rules. `live`: `devices` is the status of these
 *  devices if this mode is active, `canCopy` whether the page can copy to other modes. */
export function renderDeviceLights(room, rs, cat, openSubPanels = null, { queries = {}, live = {} } = {}) {
  if (!targetLights(room).length) return "";
  const rid = escapeHtml(room.id);
  const rules = deviceLights(rs);
  const off = isSwitchedOff(rs, DEVICE_LIGHTS);
  const ctx = { openSubPanels, queries: queries || {}, hass: live.hass, devices: off ? [] : live.devices || [] };
  const running = ctx.devices.filter((d) => ["running", "follow"].includes(d.state)).map(deviceName);
  const count = rules.length === 1 ? "1 Gerät" : `${rules.length} Geräte`;
  const badge = running.length
    ? `<span class="badge badge-open">${escapeHtml(running.join(", "))}</span>`
    : `<span class="badge badge-info">${rules.length ? count : "Kein Gerät"}</span>`;
  const body = off
    ? `<div class="global-hint" style="flex-direction:column;align-items:flex-start;gap:2px;"><span>In diesem Modus macht kein Gerät in diesem Raum Licht an.</span><span>Deine Geräte bleiben gespeichert.</span></div>`
    : `<div class="item-meta">Die gewählten Leuchten sind hell, solange ein Gerät läuft oder seine Tür offen ist. Das geht vor Grundlicht, Bewegung und Lichtschalter. Alle anderen Leuchten im Raum schalten normal weiter.</div>
      ${rules.map((rule, index) => renderDevice(room, rule, index, cat, ctx)).join("")}
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px;">
        <button type="button" class="btn btn-sm" data-dv-new="${rid}"><ha-icon icon="mdi:plus"></ha-icon> Gerät anlegen</button>
        ${live.canCopy && rules.length ? `<button type="button" class="btn btn-sm" data-dv-copy="${rid}"><ha-icon icon="mdi:content-copy"></ha-icon> In andere Modi kopieren</button>` : ""}
      </div>
      ${rules.length ? `<div class="item-meta" style="margin-top:8px;">Gilt nur in diesem Modus. „Alle Leuchten“ aus schaltet auch das Gerätelicht aus, bis das Gerät einmal aus war.</div>` : ""}`;
  return renderFoldCard(
    {
      scope: room.id,
      part: DEVICE_LIGHTS,
      openSubPanels,
      icon: "mdi:stove",
      label: "Gerätelicht",
      badges: off ? "" : badge,
      right: rules.length || off ? renderSwitch(rid, off) : "",
      attrs: `data-device-card="${rid}"`,
    },
    body
  );
}

const limit = (value, min, max, fallback) => (Number.isFinite(value) ? Math.min(max, Math.max(min, value)) : fallback);

/** Write one form field into a device. */
export function setDeviceField(rule, path, el) {
  const [field, index, detail] = path;
  if (field === "triggers") {
    const trigger = rule.triggers[Number(index)];
    if (detail === "state") trigger.state = el.value.trim() || "on";
    else if (detail === "on_watt") {
      trigger.on_watt = limit(parseFloat(el.value), 0.1, 100000, 15);
      trigger.off_watt = Math.min(trigger.off_watt, trigger.on_watt);
    } else trigger.off_watt = limit(parseFloat(el.value), 0, trigger.on_watt, Math.min(10, trigger.on_watt));
  } else if (field === "enabled") rule.enabled = el.checked;
  else if (field === "color") rule.kelvin = el.value ? (rule.kelvin ?? EMPTY_DEVICE_LIGHT.kelvin) : null;
  else if (field === "kelvin") rule.kelvin = Number(el.value);
  else if (field === "brightness_pct") rule.brightness_pct = limit(Math.round(parseFloat(el.value)), 1, 100, 100);
  else if (field === "follow_seconds") rule.follow_seconds = limit(parseFloat(el.value), 0, 3600, 2);
  else if (field === "max_minutes") rule.max_minutes = limit(parseFloat(el.value), 0.5, 1440, null);
  else if (field === "time_from" || field === "time_to") rule[field] = el.value || null;
  else rule[field] = el.value;
}

/** Bind the cards in `root`. `settingsFor(roomId)`: the room's settings in the open mode. */
export function bindDeviceLights(root, panel, { settingsFor, markDirty }) {
  const read = (rid, index) => deviceLights(settingsFor(rid))[Number(index)];
  const edit = (rid, change) => {
    const rs = settingsFor(rid);
    const rules = deviceLights(rs);
    change(rules);
    rs.device_lights = rules;
    markDirty();
  };
  const on = (attr, event, handler) =>
    root.querySelectorAll(`[${attr}]`).forEach((el) =>
      el.addEventListener(event, () => handler(el, el.getAttribute(attr).split("|")))
    );
  const byKey = (attr, key) => root.querySelector(`[${attr}="${CSS.escape(key)}"]`);
  const scopeOf = (rid, index) => `device:${rid}:${read(rid, index).id}`;
  const roomOf = (rid) => (panel._state?.rooms || []).find((x) => x.id === rid);
  const remember = (key, value) => {
    panel._baseQuery = { ...(panel._baseQuery || {}), [key]: value };
  };
  const kindOf = (scope) => panel._baseQuery?.[`${scope}:trigger-kind`] || "contact";

  // Typed values count at once and draw nothing anew, see `bindBaseLight`.
  root.querySelectorAll("[data-dv]").forEach((el) => {
    const [rid, index, ...path] = el.dataset.dv.split("|");
    const typed = ["text", "number", "time"].includes(el.type);
    const apply = () => edit(rid, (rules) => setDeviceField(rules[Number(index)], path, el));
    if (typed) el.addEventListener("input", apply);
    el.addEventListener("change", () => {
      apply();
      if (!typed) {
        panel._render();
        return;
      }
      if (el.type !== "number") return;
      // Show what counts, e.g. 100 after typing 500.
      const rule = read(rid, index);
      if (path[0] !== "triggers") el.value = rule[path[0]] ?? "";
      else {
        for (const field of ["on_watt", "off_watt"]) {
          const input = byKey("data-dv", `${rid}|${index}|triggers|${path[1]}|${field}`);
          if (input) input.value = rule.triggers[Number(path[1])][field];
        }
      }
    });
  });
  on("data-dv-new", "click", (_el, [rid]) => {
    const id = `geraet_${Date.now().toString(36)}`;
    edit(rid, (rules) => rules.push({ id, ...clone(EMPTY_DEVICE_LIGHT) }));
    setSubPanelOpen(panel, `device:${rid}:${id}`, true);
    panel._render();
  });
  on("data-dv-del", "click", (_el, [rid, index]) => {
    edit(rid, (rules) => rules.splice(Number(index), 1));
    panel._render();
  });
  on("data-dv-rm", "click", (_el, [rid, index, trigger]) => {
    edit(rid, (rules) => rules[Number(index)].triggers.splice(Number(trigger), 1));
    panel._render();
  });
  on("data-dv-state", "click", (_el, [rid, index, trigger, ...state]) => {
    edit(rid, (rules) => {
      const own = rules[Number(index)].triggers[Number(trigger)];
      own.state = toggleState(own.state, state.join("|")) || "on";
    });
    panel._render();
  });
  on("data-dv-lamp", "click", (_el, [rid, index, id]) => {
    edit(rid, (rules) => {
      const rule = rules[Number(index)];
      rule.lights = rule.lights.includes(id) ? rule.lights.filter((x) => x !== id) : [...rule.lights, id];
    });
    panel._render();
  });
  on("data-dv-kind", "change", (el, [rid, index]) => {
    remember(`${scopeOf(rid, index)}:trigger-kind`, el.value);
    panel._render();
  });
  on("data-dv-search", "input", (el, [rid, index, part]) => {
    const scope = scopeOf(rid, index);
    const ref = `${rid}|${index}|${part}`;
    remember(`${scope}:${part}`, el.value);
    byKey("data-dv-sel", ref).innerHTML = pickerOptions[part](
      read(rid, index), panel._catalog || {}, el.value, kindOf(scope), roomOf(rid)
    );
    byKey("data-dv-add", ref).disabled = true;
  });
  on("data-dv-sel", "change", (el, [rid, index, part]) => {
    byKey("data-dv-add", `${rid}|${index}|${part}`).disabled = !el.value;
  });
  on("data-dv-add", "click", (_el, [rid, index, part]) => {
    const id = byKey("data-dv-sel", `${rid}|${index}|${part}`)?.value;
    if (!id) return;
    const scope = scopeOf(rid, index);
    const kind = kindOf(scope);
    edit(rid, (rules) => {
      const rule = rules[Number(index)];
      if (part === "lamp") {
        rule.lights.push(id);
        return;
      }
      // What the device reports right now is the best guess for a state in words.
      const now = triggerEntry(panel._catalog || {}, { kind, entity_id: id })?.state;
      const words = kind === "state" && !/^(binary_sensor|switch|input_boolean)\./.test(id);
      const state = words && !["unavailable", "unknown", "off"].includes(now) ? String(now ?? "on") : "on";
      rule.triggers.push({ kind, entity_id: id, state, on_watt: 15, off_watt: 10 });
    });
    remember(`${scope}:${part}`, "");
    setSubPanelOpen(panel, `${scope}:${part}`, false);
    panel._render();
  });
  on("data-dv-copy", "click", () => {
    panel._rrCopy = { targets: [], scope: "devices" };
    panel._scrollTo = "#rr-copy-box";
    panel._render();
  });
  on("data-dv-test", "click", async (_el, [rid, index]) => {
    try {
      const res = await panel._hass.callWS({ type: "iqlight/device_light/test", room_id: rid, rule: read(rid, index) });
      if (res.state) panel._state = res.state;
      panel._showToast(`Test für 10 Sekunden · ${res.lamps} ${res.lamps === 1 ? "Leuchte" : "Leuchten"}`);
    } catch (err) {
      panel._showToast(`Test fehlgeschlagen: ${err?.message || err}`, true);
    }
  });
}
