/* IQLight 0.66.0 · Gerätelicht: lamps that are bright while a device is running or open */
import { clone, escapeHtml } from "./iqlight-utils.js?v=0.66.0";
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
  targetChoice,
  targetLights,
} from "./iqlight-rooms.js?v=0.66.0";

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
  preset: null,
  follow_seconds: 2,
  max_minutes: null,
  after: "room",
  time_from: null,
  time_to: null,
  sun: null,
};

const KINDS = [
  ["contact", "Tür oder Kontakt"],
  ["state", "Gerätestatus"],
  ["power", "Stromverbrauch"],
];
const AFTER = [
  ["room", "Aktuelles Raumlicht"],
  ["before", "Vorheriger Zustand"],
  ["off", "Ausschalten"],
];
const AFTER_HINT = {
  room: "Die Leuchten zeigen danach, was im Raum inzwischen gilt, zum Beispiel Grundlicht, Licht durch Bewegung oder aus.",
  before: "Die Leuchten zeigen danach wieder, was sie vor dem Gerät gezeigt haben.",
  off: "Die Leuchten gehen danach aus, auch wenn im Raum Grundlicht gilt. Sie bleiben aus, bis Bewegung oder der Lichtschalter das Licht im Raum wieder einschaltet.",
};
const SUN = [
  ["down", "Sonne ist untergegangen"],
  ["up", "Sonne ist aufgegangen"],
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

/** Why the device gets no light right now although it may be running. */
const outsideText = (rule) =>
  rule.sun ? `wartet auf ${rule.sun === "up" ? "Sonnenaufgang" : "Sonnenuntergang"}` : STATES.outside[1];

/** A device without a selection is idle. Only an explicit "all" follows new room lamps. */
function assignedLamps(room, id, rs) {
  const selected = rs?.device_targets?.[id] ?? room.device_targets?.[id] ?? [];
  if (selected === "all") return targetLights(room);
  return selected.filter((eid) => /^(light|switch|wled_device)\./.test(eid) && !room.power_switches?.includes(eid));
}

/** Combine the room's inputs with this mode's conditions by identity, never by position. */
export function deviceLights(rs, room) {
  const rules = rs?.device_lights || [];
  if (!room?.light_devices) return clone(rules).map((rule) => ({ ...EMPTY_DEVICE_LIGHT, ...rule }));
  return room.light_devices.map(({ id, name, triggers }) => {
    const saved = rules.find((r) => r.id === id);
    return {
      ...EMPTY_DEVICE_LIGHT, enabled: false, ...saved, id, name,
      lights: assignedLamps(room, id, rs),
      triggers: triggers.map(({ kind, entity_id }) => ({
        state: kind === "state" && !/^(binary_sensor|switch|input_boolean|light)\./.test(entity_id) ? "" : "on",
        on_watt: 15, off_watt: 10,
        ...saved?.triggers?.find((t) => t.kind === kind && t.entity_id === entity_id),
        kind, entity_id,
      })),
    };
  });
}

/** What is still missing before this device can switch anything; "" if nothing is. */
export function missingIn(rule) {
  if (!rule.triggers.length) return rule.lights.length ? "Auslöser fehlt" : "Auslöser und Leuchte fehlen";
  if (!rule.lights.length) return "Leuchte fehlt";
  return rule.triggers.every((t) => t.kind === "state" && !splitStates(t.state).length) ? "Zustand fehlt" : "";
}

/** The devices that count in this room and mode. */
export function activeDevices(rs, room) {
  if (isSwitchedOff(rs, DEVICE_LIGHTS)) return [];
  return deviceLights(rs, room).filter((rule) => rule.enabled && !missingIn(rule));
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
  if (!trigger.state) return `${name} (kein Zustand gewählt)`;
  return `${name}: ${splitStates(trigger.state).map((s) => stateLabel(hass, trigger.entity_id, s)).join(", ")}`;
}

/** One line about a folded device, e.g. "Backofentür offen → Spot links · 100 %, Kaltweiß 6500 K". */
export function deviceSummary(rule, cat, hass = null) {
  const missing = missingIn(rule);
  if (missing) return missing;
  const { strips, others } = splitStrips(cat, rule.lights);
  const preset = rule.preset && strips.length ? `Preset ${rule.preset}` : "";
  const color = rule.kelvin ? `, ${kelvinLabel(rule.kelvin)}` : "";
  const light = needsValues(cat, strips, others, preset) ? `${rule.brightness_pct}\u00a0%${color}` : "an";
  const time = rule.sun
    ? ` · nur ${rule.sun === "up" ? "nach Sonnenaufgang" : "nach Sonnenuntergang"}`
    : rule.time_from && rule.time_to ? ` · ${rule.time_from} bis ${rule.time_to}` : "";
  return `${rule.triggers.map((t) => triggerText(t, cat, hass)).join(" oder ")} → ${rule.lights
    .map((id) => nameOf(cat, id))
    .join(", ")} · ${preset && !others.length ? preset : [preset, light].filter(Boolean).join(", sonst ")}${time}`;
}

const splitStates = (text) => String(text || "").split(",").map((s) => s.trim()).filter(Boolean);

/** Add a state to "ready, run" or take it out. */
export function toggleState(text, state) {
  const all = splitStates(text);
  const same = (s) => s.toLowerCase() === state.toLowerCase();
  return (all.some(same) ? all.filter((s) => !same(s)) : [...all, state]).join(", ");
}

/** Follow nested groups just like single_lamps on the server. Guard against cycles. */
function lampTree(cat, roots, excluded = []) {
  const groups = new Map((cat?.lights || []).filter((l) => l.members?.length).map((l) => [l.entity_id, l.members]));
  const lamps = new Map();
  const add = (id) => {
    if (lamps.has(id) || excluded.includes(id) || !/^(light|switch|wled_device)\./.test(id)) return;
    const members = groups.get(id) || [];
    lamps.set(id, members.length > 0);
    members.forEach(add);
  };
  roots.forEach(add);
  return lamps;
}

const isPartOf = (strip, id) =>
  id === strip.entity_id || id === strip.light_entity_id || Boolean(strip.light_entity_ids?.includes(id));

/** The WLED strips with presets among these lights, also those in groups, and all other lamps. */
export function splitStrips(cat, lights) {
  const lamps = [...lampTree(cat, lights)].filter(([, group]) => !group).map(([id]) => id);
  const strips = (cat?.wled_devices || []).filter((d) => d.preset_entity_id && lamps.some((id) => isPartOf(d, id)));
  return { strips, others: lamps.filter((id) => !strips.some((strip) => isPartOf(strip, id))) };
}

/** Brightness and colour count for every lamp that is neither a relay nor shows the preset. */
const needsValues = (cat, strips, others, preset) =>
  others.some((id) => !isRelayTarget(cat, id)) || (strips.length > 0 && !preset);

/** The room's lamps and individual members, then lamps chosen from elsewhere. */
export function lampChoices(room, cat, chosen = []) {
  const lamps = lampTree(cat, [...targetLights(room), ...chosen], room.power_switches);
  return [...lamps].map(([id, group]) => ({ id, group, name: nameOf(cat, id) }));
}

const pickerOptions = {
  trigger: (rule, cat, query, kind) => {
    const used = new Set(rule.triggers.filter((t) => t.kind === kind).map((t) => t.entity_id));
    return automationOptionsHtml(triggerEntities(cat, kind).filter((e) => !used.has(e.entity_id)), query, "Auswählen");
  },
  lamp: (rule, cat, query, _kind, room) => {
    const shown = new Set([...lampChoices(room, cat, rule.lights).map((lamp) => lamp.id), ...(room.power_switches || [])]);
    return automationOptionsHtml((cat?.lights || []).filter((l) => /^(light|switch|wled_device)\./.test(l.entity_id) && !shown.has(l.entity_id)), query, "Leuchte auswählen");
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

function renderTrigger(ref, trigger, index, cat, hass, assigning = false) {
  const known = triggerEntry(cat, trigger);
  const name = known?.name || trigger.entity_id;
  const now = hass?.states?.[trigger.entity_id]?.state ?? known?.state;
  const attr = `data-dv="${ref}|triggers|${index}`;
  let current = "";
  let fields = "";
  if (trigger.kind === "contact") {
    current = { on: "offen", off: "geschlossen" }[now] || now;
    fields = `<div class="item-meta">Das Licht geht beim Öffnen an. Beim Schließen beginnt der Nachlauf.</div>`;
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
        <input type="text" value="${escapeHtml(trigger.state)}" ${attr}|state" placeholder="Zustand wählen oder eingeben" title="Mehrere mit Komma, z. B. ready, run" />
      </label>`;
  }
  return `<div class="room-box dl-trigger">
      <div class="exception-head"><span><b>${escapeHtml(name)}</b><span class="item-meta" title="${escapeHtml(trigger.entity_id)}">${KINDS.find(([k]) => k === trigger.kind)?.[1] || ""}${current ? ` · gerade: ${escapeHtml(current)}` : ""}</span></span>
        ${assigning ? `<button type="button" class="device-remove" aria-label="Auslöser ${escapeHtml(name)} entfernen" data-dv-rm="${ref}|${index}"><ha-icon icon="mdi:close"></ha-icon></button>` : ""}
      </div>
      ${assigning ? "" : fields}
    </div>`;
}

function renderTriggers(ref, scope, rule, cat, { openSubPanels, queries, hass }) {
  const key = `${scope}:trigger`;
  const adding = isSubPanelOpen(openSubPanels, key, !rule.triggers.length);
  const kind = queries[`${key}-kind`] || "contact";
  const query = queries[key] || "";
  return `<h4>Sensoren und Kontakte</h4>
    ${rule.triggers.map((t, i) => renderTrigger(ref, t, i, cat, hass, true)).join("")}
    ${
      rule.triggers.length >= 10 ? "" : adding
        ? `<label class="field" style="margin-top:8px;">Signal des Geräts
            <select data-dv-kind="${ref}">${options(KINDS, kind)}</select>
          </label>
          ${picker(ref, "trigger", "Auslöser", pickerOptions.trigger(rule, cat, query, kind), query)}`
        : moreButton(key, "Weiteren Sensor hinzufügen")
    }`;
}

const moreButton = (key, label) =>
  `<button type="button" class="btn btn-sm" style="margin-top:8px;" data-subpanel="${escapeHtml(key)}" data-default-open="0"><ha-icon icon="mdi:plus"></ha-icon> ${label}</button>`;

/** Sensors are room equipment. Adding one does not enable any mode. */
export function renderRoomDevices(room, cat, panel) {
  const rid = escapeHtml(room.id || "neu");
  const devices = room.light_devices || [];
  const ctx = { openSubPanels: panel._openSubPanels, queries: panel._baseQuery || {}, hass: panel._hass };
  return `<div class="room-device-list">
    ${devices.map((device, index) => {
      const ref = `${rid}|${index}`;
      const scope = `room-device:${rid}:${device.id}`;
      const open = isSubPanelOpen(ctx.openSubPanels, scope, false);
      const inputs = device.triggers.map((t) => triggerEntry(cat, t)?.name || t.entity_id);
      return `<div class="room-box dl-device">
        <button type="button" class="fold-toggle" data-subpanel="${escapeHtml(scope)}" data-default-open="0" aria-expanded="${open}">
          <span class="fold-title">${escapeHtml(device.name || "Neues Gerät")}</span>
          <ha-icon icon="mdi:chevron-${open ? "up" : "down"}" style="margin-left:auto;"></ha-icon>
        </button>
        ${open ? `<div class="dl-config">
          <label class="field">Bezeichnung
            <input type="text" maxlength="60" value="${escapeHtml(device.name)}" placeholder="z. B. Kühlschrank" data-dv="${ref}|name" />
          </label>
          <div class="dl-sensors">${renderTriggers(ref, scope, device, cat, ctx)}</div>
          <button type="button" class="btn btn-sm" data-dv-del="${ref}"><ha-icon icon="mdi:delete-outline"></ha-icon> Gerät entfernen</button>
        </div>` : `<div class="item-meta">${escapeHtml(inputs.join(", ") || "Kein Sensor")}</div>`}
      </div>`;
    }).join("")}
    <button type="button" class="btn btn-sm" data-dv-new="${rid}"><ha-icon icon="mdi:plus"></ha-icon> Gerät anlegen</button>
  </div>`;
}

/** Keep a group and its individual members mutually exclusive for the same device. */
export function toggleDeviceTarget(owner, id, target, cat) {
  const map = owner.device_targets ||= {};
  if (!target) {
    delete map[id];
  } else if (target === "*") {
    map[id] = "all";
  } else if (target === "-") {
    map[id] = [];
  } else {
    const picked = Array.isArray(map[id]) ? map[id] : [];
    const group = lampTree(cat, [target]);
    map[id] = picked.includes(target)
      ? picked.filter((eid) => eid !== target)
      : [...picked.filter((eid) => !group.has(eid) && !lampTree(cat, [eid]).has(target)), target];
  }
}

/** Parallel to motion sensors and switches, with access to single spots of a Hue group. */
export function renderDeviceTargets(room, cat, rs, { openSubPanels, queries } = {}) {
  if (!room.light_devices?.length) return "";
  return `<h4><ha-icon icon="mdi:stove"></ha-icon> Gerätelicht</h4>
    ${room.light_devices.map((device, index) => {
      const { id } = device;
      const source = escapeHtml(device.name || "Neues Gerät");
      const inherit = rs.device_targets?.[id] === undefined;
      const selected = rs.device_targets?.[id] ?? [];
      const lights = assignedLamps(room, id, rs);
      const lamps = lampChoices(room, cat, [...assignedLamps(room, id), ...lights]);
      const summary = lights.map((eid) => nameOf(cat, eid)).join(", ") || "Keine Leuchte";
      const ref = `${escapeHtml(room.id || "neu")}|${index}`;
      const key = `mode-device-target:${room.id}:${id}`;
      const query = queries?.[key] || "";
      const option = (target, active, icon, name) => targetChoice(
        `data-dv-target="${escapeHtml(room.id)}|${escapeHtml(id)}|${escapeHtml(target)}"`, target, active, icon, escapeHtml(name)
      );
      return `<div class="target-row" role="group" id="device-target-${escapeHtml(id)}" aria-label="${source}">
        <div class="target-source">${source}<span class="item-meta">${inherit ? "Standard: " : ""}${escapeHtml(summary)}</span></div>
        <div>
          <div class="chips">
            ${option("", inherit, "home-outline", "Standard")}
            ${option("-", !inherit && !selected.length, "lightbulb-off-outline", "Keine Leuchte")}
            ${targetLights(room).length ? option("*", selected === "all", "lightbulb-group-outline", "Alle im Raum") : ""}
            ${lamps.map(({ id: eid, group, name }) => option(eid, Array.isArray(selected) && selected.includes(eid), group ? "lightbulb-group-outline" : "", group ? `${name} (alle)` : name)).join("")}
          </div>
          ${isSubPanelOpen(openSubPanels, key, false)
            ? picker(ref, "lamp", "Leuchte", pickerOptions.lamp({ lights: lamps.map((l) => l.id) }, cat, query, "", room), query)
            : moreButton(key, "Andere Leuchte")}
        </div>
      </div>`;
    }).join("")}`;
}

/** When the device may have light at all: a time window or the sun. */
function renderWindow(ref, rule) {
  const attr = `data-dv="${ref}`;
  const choice = (value, label) => {
    const chosen = Boolean(rule.sun) === Boolean(value);
    return `<button type="button" class="seg-btn${chosen ? " active" : ""}" aria-pressed="${chosen}" data-dv-sun="${ref}|${value}">${label}</button>`;
  };
  return `<h4>Nur zu bestimmten Zeiten</h4>
    <div class="seg-toggle" role="group" aria-label="Zeitraum oder Sonne">${choice("", "Zeitraum")}${choice("down", "Sonne")}</div>
    ${
      rule.sun
        ? `<div class="form-grid compact" style="margin-top:8px;">
            <label class="field">Nur wenn
              <select ${attr}|sun">${options(SUN, rule.sun)}</select>
            </label>
          </div>
          <div class="item-meta" style="margin-top:4px;">${
            rule.sun === "up" ? "Von Sonnenaufgang bis Sonnenuntergang." : "Von Sonnenuntergang bis Sonnenaufgang."
          }</div>`
        : `<div class="form-grid compact" style="margin-top:8px;">
            <label class="field">Nur von (leer = immer)
              <input type="time" value="${escapeHtml(rule.time_from || "")}" ${attr}|time_from" />
            </label>
            <label class="field">bis
              <input type="time" value="${escapeHtml(rule.time_to || "")}" ${attr}|time_to" />
            </label>
          </div>`
    }`;
}

/** „Licht“: a preset for WLED strips, brightness and colour for everything else. */
function renderLight(ref, rule, cat) {
  const attr = `data-dv="${ref}`;
  const { strips, others } = splitStrips(cat, rule.lights);
  const preset = strips.length ? rule.preset || "" : "";
  const dimmable = !rule.lights.length || needsValues(cat, strips, others, preset);
  if (!dimmable && !strips.length) return "";
  // With several strips only the presets that all of them have.
  const known = (strips[0]?.options || []).filter((name) => strips.every((strip) => strip.options?.includes(name)));
  const choices = [["", "Helligkeit und Farbe"], ...known.map((name) => [name, `Preset ${name}`])];
  if (preset && !known.includes(preset)) choices.push([preset, `Preset ${preset} (gerade nicht gefunden)`]);
  return `<h4>Licht</h4>
    ${strips.length
      ? `<label class="field">${strips.length > 1 ? "WLED-Streifen zeigen" : "WLED-Streifen zeigt"}
          <select ${attr}|preset">${options(choices, preset)}</select>
        </label>
        ${preset
          ? `<div class="item-meta" style="margin-top:4px;">IQLight lädt das Preset einmal, wenn das Gerät startet, und rührt den Streifen dann nicht mehr an, bis das Gerät fertig ist. Eine Automatisierung darf ihn in dieser Zeit also verändern.</div>`
          : ""}`
      : ""}
    ${dimmable
      ? `${preset ? `<div class="item-meta" style="margin-top:8px;">Für die übrigen Leuchten:</div>` : ""}
        <div class="form-grid compact">
          <label class="field">Helligkeit (%)
            <input type="number" min="1" max="100" step="1" value="${rule.brightness_pct}" ${attr}|brightness_pct" />
          </label>
          <label class="field">Lichtfarbe
            <select ${attr}|color">${options(COLORS, rule.kelvin ? "kelvin" : "")}</select>
          </label>
          ${rule.kelvin ? `<div class="field kelvin-field" style="grid-column:1 / -1;">${renderKelvinSlider(ref, "kelvin", rule.kelvin, "data-dv")}</div>` : ""}
        </div>`
      : ""}`;
}

function renderEditor(ref, rule, cat, ctx) {
  const attr = `data-dv="${ref}`;
  const power = rule.triggers.some((t) => t.kind === "power");
  const missing = missingIn(rule);
  return `<label class="check-row" style="margin-top:8px;"><input type="checkbox" ${attr}|enabled" ${rule.enabled ? "checked" : ""} /> Aktiv in diesem Modus</label>
    ${rule.lights.length ? `<div class="dl-assignment item-meta"><ha-icon icon="mdi:lightbulb-outline"></ha-icon> ${escapeHtml(rule.lights.map((eid) => nameOf(cat, eid)).join(", "))}</div>` : ""}
    ${missing ? `<p>${missing === "Zustand fehlt" ? "Wähle mindestens einen Gerätestatus." : `${missing}. Bitte im Raum ergänzen.`}</p>` : ""}
    ${rule.triggers.length ? `<h4>Wann soll das Licht angehen?</h4>` : ""}
    ${rule.triggers.length > 1 ? `<div class="item-meta">Eine der Bedingungen reicht aus.</div>` : ""}
    ${rule.triggers.map((t, i) => renderTrigger(ref, t, i, cat, ctx.hass)).join("")}
    ${renderLight(ref, rule, cat)}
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
    <div class="item-meta" style="margin-top:4px;">${AFTER_HINT[rule.after] || AFTER_HINT.room}${power ? " Macht das Gerät zwischendurch Pausen, zum Beispiel ein Kochfeld, hilft eine Nachlaufzeit von 60 Sekunden." : ""}</div>
    ${renderWindow(ref, rule)}
    <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:12px;">
      <button type="button" class="btn btn-sm" data-dv-test="${ref}" ${rule.lights.length ? "" : "disabled"}><ha-icon icon="mdi:play"></ha-icon> Licht 10 Sekunden testen</button>
    </div>`;
}

function renderDevice(room, rule, index, cat, ctx) {
  const ref = `${escapeHtml(room.id)}|${index}`;
  const scope = `device:${room.id}:${rule.id}`;
  const open = isSubPanelOpen(ctx.openSubPanels, scope, false);
  const live = ctx.devices.find((device) => device.id === rule.id);
  const [cls, text] = !rule.enabled ? ["badge-lock", "nicht aktiv"] : missingIn(rule) ? ["badge-lock", "unvollständig"] : live?.state === "outside" ? [STATES.outside[0], outsideText(rule)] : STATES[live?.state] || [];
  return `<div class="room-box dl-device">
      <button type="button" class="fold-toggle" data-subpanel="${escapeHtml(scope)}" data-default-open="0" aria-expanded="${open}">
        <span class="fold-title">${escapeHtml(rule.name || "Neues Gerät")}${text ? `<span class="badge ${cls}">${text}</span>` : ""}</span>
        <ha-icon icon="mdi:chevron-${open ? "up" : "down"}" style="margin-left:auto;"></ha-icon>
      </button>
      ${open ? renderEditor(ref, rule, cat, ctx) : `<div class="item-meta">${escapeHtml(deviceSummary(rule, cat, ctx.hass))}</div>`}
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
export function renderDeviceLights(room, rs, cat, openSubPanels = null, { live = {} } = {}) {
  if (!targetLights(room).length && !room.light_devices?.length) return "";
  const rid = escapeHtml(room.id);
  const rules = deviceLights(rs, room);
  const off = isSwitchedOff(rs, DEVICE_LIGHTS);
  const ctx = { openSubPanels, hass: live.hass, devices: off ? [] : live.devices || [] };
  const running = ctx.devices.filter((d) => ["running", "follow"].includes(d.state)).map(deviceName);
  const active = rules.filter((r) => r.enabled && !missingIn(r)).length;
  const count = active < rules.length
    ? `${active} von ${rules.length} aktiv`
    : rules.length === 1 ? "1 Gerät" : `${rules.length} Geräte`;
  const badge = running.length
    ? `<span class="badge badge-open">${escapeHtml(running.join(", "))}</span>`
    : `<span class="badge badge-info">${rules.length ? count : "Kein Gerät"}</span>`;
  const edit = live.canCopy
    ? `<button type="button" class="btn btn-sm" data-room-edit="${rid}" data-edit-devices><ha-icon icon="mdi:pencil-outline"></ha-icon> Geräte im Raum bearbeiten</button>`
    : "";
  const body = off
    ? `<div class="global-hint" style="flex-direction:column;align-items:flex-start;gap:2px;"><span>Das Gerätelicht ist in diesem Modus ausgeschaltet.</span><span>Deine Geräte bleiben gespeichert.</span></div>${edit}`
    : `<div class="item-meta">${rules.length
        ? "Lege fest, wann das Gerätelicht in diesem Modus angeht. Es hat Vorrang vor Grundlicht, Bewegung und Lichtschaltern. Änderst du die Leuchte danach selbst, zum Beispiel in der Hue-App, bleibt es dabei."
        : "Lege zuerst unter „Raum bearbeiten → Gerätelicht“ ein Gerät mit Sensor an und wähle unter „Leuchten zuweisen“ seine Leuchten."}</div>
      ${rules.map((rule, index) => renderDevice(room, rule, index, cat, ctx)).join("")}
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px;">
        ${edit}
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
      right: active || off ? renderSwitch(rid, off) : "",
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
    if (detail === "state") trigger.state = el.value.trim();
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
  else if (["time_from", "time_to", "preset"].includes(field)) rule[field] = el.value || null;
  else rule[field] = el.value;
}

function listen(root, attr, event, handler) {
  root.querySelectorAll(`[${attr}]`).forEach((el) =>
    el.addEventListener(event, () => handler(el, el.getAttribute(attr).split("|")))
  );
}

const findControl = (root, attr, key) => root.querySelector(`[${attr}="${CSS.escape(key)}"]`);

/** Edit the device and sensor inventory of the room. */
export function bindRoomDevices(root, panel, room) {
  const on = (attr, event, handler) => listen(root, attr, event, handler);
  const byKey = (attr, key) => findControl(root, attr, key);
  const device = (index) => room.light_devices[Number(index)];
  const scopeOf = (rid, index) => `room-device:${rid}:${device(index).id}`;
  const remember = (key, value) => {
    panel._baseQuery = { ...(panel._baseQuery || {}), [key]: value };
  };
  const kindOf = (scope) => panel._baseQuery?.[`${scope}:trigger-kind`] || "contact";
  on("data-dv", "input", (el, [, index]) => {
    const entry = device(index);
    entry.name = el.value;
    const label = entry.name || "Neues Gerät";
    const title = el.closest?.(".dl-device")?.querySelector(".fold-title");
    if (title) title.textContent = label;
  });
  on("data-dv-new", "click", (_el, [rid]) => {
    const id = `geraet_${Date.now().toString(36)}`;
    (room.light_devices ||= []).push({ id, name: "", triggers: [] });
    setSubPanelOpen(panel, `room-device:${rid}:${id}`, true);
    panel._render();
  });
  on("data-dv-del", "click", (_el, [, index]) => {
    const entry = device(index);
    const saved = panel._state?.rooms?.find((r) => r.id === room.id)?.light_devices;
    if (saved?.some((d) => d.id === entry.id) &&
        !window.confirm(`„${deviceName(entry)}“ mit Zuordnungen und Regeln in allen Modi löschen?`)) return;
    room.light_devices.splice(Number(index), 1);
    delete room.device_targets?.[entry.id];
    panel._render();
  });
  on("data-dv-rm", "click", (_el, [, index, trigger]) => {
    device(index).triggers.splice(Number(trigger), 1);
    panel._render();
  });
  on("data-dv-kind", "change", (el, [rid, index]) => {
    remember(`${scopeOf(rid, index)}:trigger-kind`, el.value);
    panel._render();
  });
  on("data-dv-search", "input", (el, [rid, index, part]) => {
    const scope = scopeOf(rid, index);
    const ref = `${rid}|${index}|${part}`;
    const entry = device(index);
    remember(`${scope}:${part}`, el.value);
    byKey("data-dv-sel", ref).innerHTML = pickerOptions.trigger(entry, panel._catalog || {}, el.value, kindOf(scope), room);
    byKey("data-dv-add", ref).disabled = true;
  });
  on("data-dv-sel", "change", (el, [rid, index, part]) => {
    byKey("data-dv-add", `${rid}|${index}|${part}`).disabled = !el.value;
  });
  on("data-dv-add", "click", (_el, [rid, index, part]) => {
    const id = byKey("data-dv-sel", `${rid}|${index}|${part}`)?.value;
    if (!id) return;
    const scope = scopeOf(rid, index);
    const entry = device(index);
    const kind = kindOf(scope);
    if (entry.triggers.some((t) => t.kind === kind && t.entity_id === id)) return;
    entry.triggers.push({ kind, entity_id: id });
    if (!entry.name.trim()) entry.name = (triggerEntry(panel._catalog || {}, { kind, entity_id: id })?.name || id).slice(0, 60);
    remember(`${scope}:${part}`, "");
    setSubPanelOpen(panel, `${scope}:${part}`, false);
    panel._render();
  });
}

/** Change target lamps in this mode, including individual spots and external lamps. */
export function bindDeviceTargets(root, panel, settingsFor, markDirty) {
  const cat = panel._catalog || {};
  const roomOf = (rid) => panel._state?.rooms?.find((r) => r.id === rid);
  const assign = (rid, id, target) => {
    toggleDeviceTarget(settingsFor(rid), id, target, cat);
    markDirty();
    panel._render();
  };
  listen(root, "data-dv-target", "click", (_el, [rid, id, target]) => assign(rid, id, target));
  const controls = (attr, rid, index) => findControl(root, attr, `${rid}|${index}|lamp`);
  listen(root, "data-dv-search", "input", (el, [rid, index, part]) => {
    if (part !== "lamp") return;
    const room = roomOf(rid);
    const id = room?.light_devices?.[Number(index)]?.id;
    if (!id) return;
    const key = `mode-device-target:${rid}:${id}`;
    (panel._baseQuery ||= {})[key] = el.value;
    const lights = [...assignedLamps(room, id), ...assignedLamps(room, id, settingsFor(rid))];
    const existing = lampChoices(room, cat, lights).map((choice) => choice.id);
    controls("data-dv-sel", rid, index).innerHTML = pickerOptions.lamp({ lights: existing }, cat, el.value, "", room);
    controls("data-dv-add", rid, index).disabled = true;
  });
  listen(root, "data-dv-sel", "change", (el, [rid, index, part]) => {
    if (part === "lamp") controls("data-dv-add", rid, index).disabled = !el.value;
  });
  listen(root, "data-dv-add", "click", (_el, [rid, index, part]) => {
    if (part !== "lamp") return;
    const id = roomOf(rid)?.light_devices?.[Number(index)]?.id;
    const target = controls("data-dv-sel", rid, index)?.value;
    if (!id || !target) return;
    const key = `mode-device-target:${rid}:${id}`;
    (panel._baseQuery ||= {})[key] = "";
    setSubPanelOpen(panel, key, false);
    assign(rid, id, target);
  });
}

/** Only an edited device gets a rule. The room always owns inputs and lamps. */
export function bindDeviceLights(root, panel, { settingsFor, markDirty }) {
  const on = (attr, event, handler) => listen(root, attr, event, handler);
  const byKey = (attr, key) => findControl(root, attr, key);
  const roomOf = (rid) => panel._state?.rooms?.find((r) => r.id === rid);
  const read = (rid, index) => deviceLights(settingsFor(rid), roomOf(rid))[Number(index)];
  const edit = (rid, index, change) => {
    const rs = settingsFor(rid);
    const rule = read(rid, index);
    change(rule);
    if (roomOf(rid)?.light_devices) {
      rule.room_device = true;
      delete rule.lights;
    }
    const rules = rs.device_lights ||= [];
    const pos = rules.findIndex((r) => r.id === rule.id);
    if (pos < 0) rules.push(rule);
    else rules[pos] = rule;
    markDirty();
  };

  // Typed values count at once and draw nothing anew, see `bindBaseLight`.
  root.querySelectorAll("[data-dv]").forEach((el) => {
    const [rid, index, ...path] = el.dataset.dv.split("|");
    const typed = ["text", "number", "time"].includes(el.type);
    const apply = () => edit(rid, index, (rule) => setDeviceField(rule, path, el));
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
  on("data-dv-state", "click", (_el, [rid, index, trigger, ...state]) => {
    edit(rid, index, (rule) => {
      const own = rule.triggers[Number(trigger)];
      own.state = toggleState(own.state, state.join("|"));
    });
    panel._render();
  });
  on("data-dv-sun", "click", (_el, [rid, index, value]) => {
    // A tap on what is already chosen must not turn "aufgegangen" into "untergegangen".
    if (Boolean(read(rid, index).sun) === Boolean(value)) return;
    edit(rid, index, (rule) => {
      rule.sun = value || null;
    });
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
