/* IQLight 0.66.0 · Grundlicht: weak light instead of "off", per room and mode */
import { escapeHtml } from "./iqlight-utils.js?v=0.66.0";
import {
  CONDITION_STATES,
  automationOptionsHtml,
  buildSlotSelectOptionsHtml,
  effectiveActivate,
  effectiveRoomBehavior,
  exceptionCount,
  findEntry,
  hexToRgb,
  isRelayTarget,
  isSubPanelOpen,
  isSwitchedOff,
  kelvinLabel,
  nameOf,
  options,
  renderColorField,
  renderFoldCard,
  renderKelvinSlider,
  renderSegToggle,
  roomOnlyRelays,
  scenesOfLamp,
  setSubPanelOpen,
  slotOptionsScenes,
  switchedOffHint,
  targetLights,
} from "./iqlight-rooms.js?v=0.66.0";
import { renderColorWay } from "./iqlight-match.js?v=0.66.0";

export const EMPTY_BASE_LIGHT = {
  enabled: false,
  always: false,
  start: { type: "sunset", time: "17:00", offset_minutes: 0 },
  end: { type: "sunrise", time: "08:00", offset_minutes: 0 },
  light: { mode: "light", brightness_pct: 1, kelvin: 2200, rgb: null, scenes: [] },
  lights: [],
  own: {},
  motion: { mode: "rule", brightness_pct: 100, kelvin: null, rgb: null, scenes: [] },
  conditions: [],
  pause_conditions: [],
  stay_off: false,
  after_switch: "quiet_timer",
  wake_sensors: [],
};

const DAY_POINTS = [
  ["sunset", "Sonnenuntergang"],
  ["sunrise", "Sonnenaufgang"],
  ["time", "Uhrzeit"],
];

const COLORS = [
  ["", "Farbe unverändert"],
  ["kelvin", "Weißton"],
  ["rgb", "Farbe"],
];
// „Ausnahme für eine Leuchte“: without a colour of its own it gets the one of the other lamps.
const EXCEPTION_COLORS = [["", "Wie die anderen Lampen"], ...COLORS.slice(1)];
const OWN_LOOKS = [
  ["light", "Eigene Helligkeit und Farbe"],
  ["scene", "Eigene Szene"],
];
const BASE_OWN_LOOKS = [...OWN_LOOKS, ["preset", "WLED-Preset"]];
// Per card: where the exceptions are stored in the room's settings, and what they are called.
const EXCEPTIONS = {
  motion: {
    field: "motion_light_overrides",
    label: "Bei Bewegung",
    modes: [...OWN_LOOKS, ["off", "Aus lassen"]],
    off: "Bewegung schaltet diese Leuchte nicht ein.",
  },
  base: {
    field: "base_light_overrides",
    label: "Grundlicht",
    modes: [["off", "Kein Grundlicht"], ...BASE_OWN_LOOKS],
    off: "Wenn die anderen Grundlicht haben, ist diese Leuchte aus.",
  },
  // Nothing to choose: the lamp has the exception or not, stored as ALWAYS_ON.
  bright: {
    field: "brightness_overrides",
    effect: "Geht bei Bewegung immer an und bleibt an, egal wie hell es ist.",
  },
};
const ALWAYS_ON = "always";

/** The room's base light with every field filled in; a copy, safe to edit. */
export function baseLight(rs) {
  const own = rs?.base_light || {};
  const base = { ...EMPTY_BASE_LIGHT, ...own };
  for (const key of ["start", "end", "light", "motion"]) {
    base[key] = { ...EMPTY_BASE_LIGHT[key], ...(own[key] || {}) };
  }
  return JSON.parse(JSON.stringify(base));
}

/** Does the room follow the mode's global Grundlicht? */
export function usesGlobalBase(rs) {
  return typeof rs?.use_global_base_light === "boolean" ? rs.use_global_base_light : !rs?.base_light?.enabled;
}

/** The mode's global Grundlicht or the room's own one. `profile`: the mode. */
export function effectiveBaseLight(profile, rs) {
  const base = baseLight(usesGlobalBase(rs) ? profile : rs);
  if (isSwitchedOff(rs, "use_global_base_light")) base.enabled = false;
  return base;
}

const modeSetsLight = (defaults, rs) =>
  ["light", "scene", "items"].includes(effectiveActivate(defaults, rs).action);

/** The base light if it works in this room; a light the mode itself sets goes first.
 *  The global one never switches relays, they would be fully on. */
export function activeBaseLight(profile, rs, relay = false) {
  const base = effectiveBaseLight(profile, rs);
  if (!base.enabled || (relay && usesGlobalBase(rs)) || modeSetsLight(profile?.room_defaults, rs)) return null;
  return base;
}

/** What motion switches on instead of the normal motion rule, or null. Rooms only. */
export function baseMotionLight(defaults, rs) {
  if (usesGlobalBase(rs) || modeSetsLight(defaults, rs)) return null;
  const { enabled, motion } = effectiveBaseLight(null, rs);
  if (!enabled) return null;
  return motion.mode === "rule" ? null : motion;
}

/** Rooms with a Grundlicht of their own or none, they do not follow the global one. */
export function roomsWithOwnBase(profile, rooms) {
  return (rooms || []).filter((room) => {
    const rs = (profile?.rooms || {})[room.id];
    return rs && !room.automation_room && (!usesGlobalBase(rs) || isSwitchedOff(rs, "use_global_base_light"));
  });
}

/** One line, e.g. "1 %, Warmweiß 2200 K · Sonnenuntergang bis Sonnenaufgang"; "Aus" if unused. */
export function baseSummary(base, cat) {
  if (!base.enabled) return "Aus";
  const time = base.always ? "immer" : `${dayPointText(base.start)} bis ${dayPointText(base.end)}`;
  const count = base.conditions.length;
  return [choiceSummary(base.light, cat), time, count ? `${count} ${count === 1 ? "Bedingung" : "Bedingungen"}` : ""]
    .filter(Boolean)
    .join(" · ");
}

/** "20 %, Warmweiß 2700 K" or the names of the scenes. */
export function choiceSummary(choice, cat, relay = false) {
  if (choice.mode === "scene") {
    return choice.scenes.length ? choice.scenes.map((id) => nameOf(cat, id)).join(" + ") : "Szene wählen";
  }
  if (relay) return "an";
  const parts = [`${choice.brightness_pct} %`];
  if (choice.rgb) parts.push("Farbe");
  else if (choice.kelvin) parts.push(kelvinLabel(choice.kelvin));
  return parts.join(", ");
}

/** "Sonnenuntergang", "30 min nach Sonnenaufgang" or "23:00". */
export function dayPointText(point) {
  if (point.type === "time") return point.time;
  const name = DAY_POINTS.find(([k]) => k === point.type)?.[1] || point.type;
  const minutes = Number(point.offset_minutes) || 0;
  return minutes ? `${Math.abs(minutes)} min ${minutes < 0 ? "vor" : "nach"} ${name}` : name;
}

function minuteOf(point, sun) {
  const [h, m] = String((point.type === "time" ? point.time : sun?.[point.type]) || "").split(":").map(Number);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
  const offset = point.type === "time" ? 0 : Number(point.offset_minutes) || 0;
  return Math.max(0, Math.min(1439, h * 60 + m + offset));
}

const hm = (min) => `${String(Math.floor(min / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`;

/** Today's times, e.g. "Heute 16:12 bis 08:24"; "" while the sun times are unknown. */
export function todayText(base, sun) {
  if (base.always) return "";
  const from = minuteOf(base.start, sun);
  const until = minuteOf(base.end, sun);
  if (from == null || until == null) return "";
  return from === until ? "Beginn und Ende sind gleich" : `Heute ${hm(from)} bis ${hm(until)} Uhr`;
}

/** Badge on the room card: is the base light on, and what is it waiting for? */
export function renderBaseStatus(status) {
  const base = status?.base;
  if (!base) return "";
  const until = base.until ? ` bis ${base.until}` : "";
  const text = {
    on: `Grundlicht${until}`,
    back: `Danach Grundlicht${until}`,
    paused: "Grundlicht pausiert",
    off: "Grundlicht ausgeschaltet",
    conditions: "Grundlicht aus (Bedingung)",
    waiting: base.from ? `Grundlicht ab ${base.from}` : "Grundlicht wartet",
  }[base.state];
  if (!text) return "";
  return `<span class="badge ${base.state === "on" ? "badge-open" : "badge-info"}"><ha-icon icon="mdi:weather-night" style="--mdc-icon-size:14px;"></ha-icon> ${escapeHtml(text)}</span>`;
}

const entry = (label, title, attr) => `<div class="device-entry" title="${escapeHtml(title)}">
    <span>${escapeHtml(label)}</span>
    <button type="button" class="device-remove" aria-label="${escapeHtml(label)} entfernen" ${attr}><ha-icon icon="mdi:close"></ha-icon></button>
  </div>`;

function picker(key, optionsHtml, label, query = "") {
  const attr = escapeHtml(key);
  return `<div class="device-picker" style="margin-top:8px;">
      <label class="search">
        <ha-icon icon="mdi:magnify"></ha-icon>
        <input type="search" data-bl-search="${attr}" value="${escapeHtml(query)}" aria-label="${label} suchen" placeholder="Name oder Entität suchen" />
      </label>
      <select data-bl-sel="${attr}" aria-label="${label} auswählen">${optionsHtml}</select>
      <button disabled type="button" class="btn btn-primary" data-bl-add="${attr}" aria-label="${label} hinzufügen"><ha-icon icon="mdi:plus"></ha-icon></button>
    </div>`;
}

/** Options of one picker: scenes of the room first, conditions or motion sensors. */
export function basePickerOptions(kind, room, base, cat, query = "") {
  if (kind === "wake_sensors") {
    return buildSlotSelectOptionsHtml(cat, "motion_sensors", null, base.wake_sensors, { query });
  }
  if (kind === "conditions" || kind === "pause_conditions") {
    const used = new Set(base[kind].map((c) => c.entity_id));
    const free = (cat.condition_entities || []).filter((e) => !used.has(e.entity_id));
    return automationOptionsHtml(free, query, "Bedingung auswählen");
  }
  const chosen = base[kind].scenes;
  const all = slotOptionsScenes(cat, room).filter((s) => !chosen.includes(s.entity_id));
  // The room's own scenes; while searching, or without any, all of them.
  const own = all.filter((s) => s._match);
  return automationOptionsHtml(own.length && !query.trim() ? own : all, query, "Szene auswählen");
}

function renderDayPoint(rid, key, label, point) {
  const attr = `data-bl="${rid}|${key}`;
  return `<label class="field">${label}
      <select ${attr}|type">${options(DAY_POINTS, point.type)}</select>
    </label>
    ${
      point.type === "time"
        ? `<label class="field">Uhrzeit <input type="time" value="${escapeHtml(point.time)}" ${attr}|time" /></label>`
        : `<label class="field">Minuten davor (−) oder danach
            <input type="number" min="-720" max="720" step="5" value="${Number(point.offset_minutes) || 0}" ${attr}|offset_minutes" />
          </label>`
    }`;
}

/** The colours to choose from for one lamp: what it can do, and what is set already. */
function lampColors(cat, id, look, colors) {
  const modes = findEntry(cat, id)?.supported_color_modes || [];
  if (!modes.length) return colors;
  const color = modes.some((m) => ["hs", "xy", "rgb", "rgbw", "rgbww"].includes(m));
  return colors.filter(
    ([key]) =>
      !key ||
      (key === "rgb" ? color || look.rgb : color || modes.includes("color_temp") || look.kelvin)
  );
}

/** Brightness and colour of one light; `path` leads to it inside the base light,
 *  `colorWay`: what belongs to the colour besides, see renderColorWay(). */
function renderLook(rid, path, look, { colors = COLORS, attribute = "data-bl", colorWay = "" } = {}) {
  const attr = `${attribute}="${escapeHtml(rid)}|${escapeHtml(path)}`;
  const color = look.rgb ? "rgb" : look.kelvin ? "kelvin" : "";
  return `<label class="field">Helligkeit (%)
      <input type="number" min="1" max="100" step="1" value="${look.brightness_pct}" ${attr}|brightness_pct" />
    </label>
    ${
      colors.length > 1
        ? `<label class="field">Lichtfarbe
      <select ${attr}|color">${options(colors, color)}</select>
    </label>`
        : ""
    }
    ${color === "rgb" ? renderColorField("Farbe wählen", look.rgb, `${attr}|rgb"`, colorWay) : ""}
    ${color === "kelvin" ? `<div class="field kelvin-field" style="grid-column:1 / -1;">${renderKelvinSlider(rid, `${path}|kelvin`, look.kelvin, attribute)}</div>` : ""}`;
}

/** One light: brightness and colour, or one scene per zone. */
function renderChoice(room, cat, key, choice, modes, label, { relay, query }) {
  const rid = escapeHtml(room.id);
  return `<div class="form-grid compact">
      ${modes.length > 1 ? `<label class="field">${label}
        <select data-bl="${rid}|${key}|mode">${options(modes, choice.mode)}</select>
      </label>` : ""}
      ${choice.mode !== "light" || relay ? "" : renderLook(room.id, key, choice, { colorWay: renderColorWay(cat, targetLights(room)) })}
    </div>
    ${
      choice.mode === "scene"
        ? `<div class="device-list" style="margin-top:8px;">${choice.scenes
            .map((id) => entry(nameOf(cat, id), id, `data-bl-rm="${rid}|${key}|${escapeHtml(id)}"`))
            .join("")}</div>
          ${picker(`${room.id}|${key}`, basePickerOptions(key, room, { [key]: choice }, cat, query), "Szene", query)}
          <div class="item-meta" style="margin-top:4px;">Mehrere Szenen sind möglich, zum Beispiel eine je Hue-Zone.</div>`
        : ""
    }`;
}

/** The lamps of a light group (a Hue room or zone) that the room does not have on their own as well.
 *  The same rule as `inside` in room_engine.py. */
export function groupLamps(room, cat, id) {
  const members = findEntry(cat, id)?.members || [];
  const known = [...(room?.lights || []), ...(room?.power_switches || [])];
  return members.length > 1 ? members.filter((lamp) => lamp.startsWith("light.") && !known.includes(lamp)) : [];
}

/** `lamps`, each light group followed by its lamps. */
export const withGroupLamps = (room, cat, lamps) => [
  ...new Set(lamps.flatMap((id) => [id, ...groupLamps(room, cat, id)])),
];

/** "aus „Ankleide“" for a lamp the room only has as part of a light group, else "". */
function groupNote(room, cat, id) {
  if (!id.startsWith("light.") || room.lights.includes(id)) return "";
  const group = room.lights.find((other) => groupLamps(room, cat, other).includes(id));
  return group ? `<span class="item-meta">aus „${escapeHtml(nameOf(cat, group))}“</span>` : "";
}

/** The folded lamps of a light group inside the box of the group. */
function renderGroupFold(room, cat, id, part, own, openSubPanels, box) {
  const lamps = groupLamps(room, cat, id);
  if (!lamps.length) return "";
  const count = lamps.filter((lamp) => own[lamp]).length;
  const key = groupKey(room.id, part, id);
  const open = isSubPanelOpen(openSubPanels, key, count > 0);
  return `<button type="button" class="subpanel-toggle" style="margin-top:8px;" data-subpanel="${escapeHtml(key)}" data-default-open="${count ? "1" : "0"}" aria-expanded="${open}">
        <span>Leuchten der Gruppe einzeln (${lamps.length})</span>
        ${count ? `<span class="badge badge-info">${count} abweichend</span>` : ""}
        <span style="margin-left:auto;">${open ? "▴" : "▾"}</span>
      </button>
      ${open ? `<div class="group-lamps">${lamps.map(box).join("")}</div>` : ""}`;
}

const groupKey = (rid, part, id) => `group-lamps:${rid}|${part}|${id}`;

/** Lamps with a light or a scene of their own in the room's own Grundlicht. */
function renderOwnLooks(room, cat, own, lamps, openSubPanels) {
  const all = withGroupLamps(room, cat, lamps);
  const count = all.filter((id) => own[id]).length;
  const key = `base-own:${room.id}`;
  const open = isSubPanelOpen(openSubPanels, key, count > 0);
  // A lamp of the room is chosen above. For one inside a light group „Kein Grundlicht“ says it.
  const modes = (id) =>
    !lamps.includes(id) || groupLamps(room, cat, id).length ? [EXCEPTIONS.base.modes[0], ...BASE_OWN_LOOKS] : BASE_OWN_LOOKS;
  const box = (id) => `<div class="room-box" style="margin-top:8px;padding:10px 12px;">
                  <label class="check-row" style="margin:0;"><input type="checkbox" data-bl-own="${escapeHtml(room.id)}|${escapeHtml(id)}" ${own[id] ? "checked" : ""} /> <b>${escapeHtml(nameOf(cat, id))}</b></label>
                  ${own[id] ? `<div style="margin-top:8px;">${renderLampLook(room, cat, id, own[id], { path: `own|${id}`, label: "Grundlicht", modes: modes(id), colors: COLORS })}</div>` : ""}
                  ${lamps.includes(id) ? renderGroupFold(room, cat, id, "own", own, openSubPanels, box) : ""}
                </div>`;
  return `<div style="margin-top:10px;">
      <button type="button" class="subpanel-toggle" data-subpanel="${escapeHtml(key)}" data-default-open="${count ? "1" : "0"}">
        <span>Einzelne Lampen abweichend einstellen (${lamps.length})</span>
        ${count ? `<span class="badge badge-info">${count} abweichend</span>` : ""}
        <span style="margin-left:auto;">${open ? "▴" : "▾"}</span>
      </button>
      ${open ? lamps.map(box).join("") : ""}
    </div>`;
}

/** The lamps motion switches on in this room and mode. */
export function motionLamps(room, rs) {
  const sources = (room.motion_sensors || []).map((id) => {
    const own = rs?.motion_targets?.[id];
    return own === undefined ? room.motion_targets?.[id] : own;
  });
  return targetLights(room).filter((id) => sources.some((ids) => !Array.isArray(ids) || ids.includes(id)));
}

/** Lamps that do something else on motion than the others of the room. */
export function motionExceptions(room, rs, cat) {
  return withGroupLamps(room, cat, motionLamps(room, rs)).filter((id) => rs?.motion_light_overrides?.[id]);
}

/** Lamps the brightness has no say about, when motion switches them. */
export function brightnessExceptions(room, rs, cat) {
  return withGroupLamps(room, cat, motionLamps(room, rs)).filter((id) => rs?.brightness_overrides?.[id]);
}

/** Lamps that have no Grundlicht or another one, in a room that follows the mode's. */
export function baseExceptions(profile, room, rs, cat) {
  const counts = usesGlobalBase(rs) && activeBaseLight(profile, rs, roomOnlyRelays(room, cat));
  const lamps = counts ? withGroupLamps(room, cat, dimmableLamps(room, cat)) : [];
  return lamps.filter((id) => rs?.base_light_overrides?.[id]);
}

const dimmableLamps = (room, cat) => targetLights(room || {}).filter((id) => !isRelayTarget(cat || {}, id));

function findWledPresetDevice(cat, id) {
  return (cat.wled_devices || []).find((device) =>
    device.preset_entity_id && (device.entity_id === id || device.light_entity_id === id)
  );
}

/** Name of a lamp. Two of `lamps` with the same name also say where they come from. */
function lampName(cat, id, lamps) {
  const name = nameOf(cat, id);
  const same = lamps.filter((other) => nameOf(cat, other) === name);
  if (same.length < 2) return name;
  const origin = (eid) => (isRelayTarget(cat, eid) ? "Relais" : findEntry(cat, eid)?.integration || "Leuchte");
  const unique = same.filter((other) => origin(other) === origin(id)).length === 1;
  return `${name} (${unique ? origin(id) : id})`;
}

/** The light, scene or preset for an individual lamp. */
function renderLampLook(room, cat, id, look, {
  path, label, modes, colors, attribute = "data-bl", scenes = scenesOfLamp(cat, id),
}) {
  const attr = `${attribute}="${escapeHtml(room.id)}|${escapeHtml(path)}`;
  const mode = look.mode || "light";
  const relay = isRelayTarget(cat, id);
  const wled = findWledPresetDevice(cat, id);
  const scene = look.scenes?.[0] || "";
  if (scene && !scenes.some((s) => s.entity_id === scene)) {
    scenes.push({ entity_id: scene, name: `${nameOf(cat, scene)} (passt nicht mehr)` });
  }
  const possible = modes.filter(([key]) => {
    if (key === mode || key === "off" || key === "inherit") return true;
    if (key === "preset") return Boolean(wled);
    if (key === "scene") return !relay && scenes.length;
    return !relay;
  });
  const fields = {
    light: () => renderLook(room.id, path, look, {
      colors: lampColors(cat, id, look, colors), attribute, colorWay: renderColorWay(cat, [id]),
    }),
    scene: () => `<label class="field">Szene
        <select ${attr}|scene">${options([["", "Szene wählen…"], ...scenes.map((s) => [s.entity_id, s.name])], scene)}</select>
      </label>`,
    preset: () => {
      const saved = look.preset || "";
      const presets = [...new Set([...(wled?.options || []), saved])].filter(Boolean);
      return `<label class="field">Preset
        <select ${attr}|preset">${options([["", "Preset auswählen"], ...presets.map((preset) => [preset, preset])], saved)}</select>
      </label>`;
    },
    off: () => "",
    inherit: () => "",
  };
  return `<div class="form-grid compact">
        ${
          possible.length > 1 || mode !== "light"
            ? `<label class="field">${label}
          <select ${attr}|mode">${options(possible, mode)}</select>
        </label>`
            : ""
        }
        ${fields[mode]()}
      </div>`;
}

export function renderSensorLamps(room, cat, sensor, lamps, own, global, scenesForLamp, openSubPanels = null) {
  const ref = `${escapeHtml(room.id)}|${escapeHtml(sensor)}`;
  const all = withGroupLamps(room, cat, lamps);
  const modes = (id) => [
    ...(!global ? [["inherit", lamps.includes(id) ? "Wie im Raum" : "Wie die Gruppe"]] : []),
    ...BASE_OWN_LOOKS.filter(([key]) => key !== "scene"),
    ["scene", "Szene"],
    ["off", "Aus lassen"],
  ];
  const shown = global ? all.filter((id) => own[id]) : lamps;
  const choice = (id, label = lampName(cat, id, all)) =>
    own[id] ? "" : `<option value="${escapeHtml(id)}">${escapeHtml(label)}</option>`;
  const free = !global ? "" : lamps.map((id) => {
    const inside = groupLamps(room, cat, id);
    if (!inside.length) return choice(id);
    const entries = choice(id, "Ganze Gruppe") + inside.map((lamp) => choice(lamp)).join("");
    return entries ? `<optgroup label="${escapeHtml(lampName(cat, id, all))}">${entries}</optgroup>` : "";
  }).join("");
  if (!lamps.length) return "";
  const box = (id) => `<div class="room-box" style="margin-top:8px;padding:10px 12px;">
      <div class="exception-head"><span><b>${escapeHtml(lampName(cat, id, all))}</b> ${global ? groupNote(room, cat, id) : ""}</span>
        ${global ? `<button type="button" class="device-remove" aria-label="Ausnahme entfernen" data-sensor-lamp-remove="${ref}|${escapeHtml(id)}"><ha-icon icon="mdi:close"></ha-icon></button>` : ""}
      </div>
      ${renderLampLook(room, cat, id, own[id] || { mode: "inherit" }, {
        path: `${sensor}|${id}`, label: "Bei Bewegung", modes: modes(id), colors: EXCEPTION_COLORS,
        attribute: "data-sensor-lamp", scenes: scenesForLamp(id),
      })}
      ${!global && lamps.includes(id) ? renderGroupFold(room, cat, id, sensor, own, openSubPanels, box) : ""}
    </div>`;
  return `<div class="sensor-lamps">
    ${shown.map(box).join("")}
    ${free ? `<label class="field" style="margin-top:8px;">Ausnahme für eine Leuchte
      <select data-sensor-lamp-add="${ref}">
        <option value="">Welche Leuchte?</option>${free}
      </select>
    </label>` : ""}
  </div>`;
}

/** The part „Ausnahme für eine Leuchte“ of a card, `part`: key of EXCEPTIONS. `lamps`: those the
 *  card switches, `free`: those that can still get an exception, `rest`: what holds besides,
 *  `test`: a button that is always there. */
function renderExceptions(room, rs, cat, part, openSubPanels, { lamps, free, rest, test = "" }) {
  const { field, label, modes, off, effect } = EXCEPTIONS[part];
  const own = rs[field] || {};
  const all = withGroupLamps(room, cat, lamps);
  const chosen = all.filter((id) => own[id]);
  const freeInside = (id) => groupLamps(room, cat, id).filter((lamp) => !own[lamp]);
  const choices = lamps.filter((id) => free.includes(id) || freeInside(id).length);
  const rid = escapeHtml(room.id);
  const key = exceptionKey(room.id, part);
  const adding = choices.length > 0 && isSubPanelOpen(openSubPanels, key, false);
  const toggle = (text) =>
    `<button type="button" class="btn btn-sm" data-subpanel="${escapeHtml(key)}" data-default-open="0">${text}</button>`;
  const box = (id) => {
    const name = escapeHtml(lampName(cat, id, all));
    const look = own[id];
    let hint = effect || "";
    if (!effect && look.mode === "off") hint = off;
    else if (!effect && look.mode === "light" && !scenesOfLamp(cat, id).length && !isRelayTarget(cat, id)) {
      hint = "Eigene Szenen gibt es für diese Leuchte nicht.";
    }
    return `<div class="room-box" style="margin-top:8px;padding:10px 12px;">
      <div class="exception-head"><span><b>${name}</b> ${groupNote(room, cat, id)}</span>
        <button type="button" class="device-remove" aria-label="Ausnahme für ${name} entfernen" data-bl-exc-rm="${rid}|${part}|${escapeHtml(id)}"><ha-icon icon="mdi:close"></ha-icon></button>
      </div>
      ${modes ? renderLampLook(room, cat, id, look, { path: `${part}_own|${id}`, label, modes, colors: EXCEPTION_COLORS }) : ""}
      ${hint ? `<div class="item-meta" style="margin-top:4px;">${hint}</div>` : ""}
    </div>`;
  };
  const add = (id, label = lampName(cat, id, all)) =>
    `<button type="button" class="target-choice" data-bl-exc-add="${rid}|${part}|${escapeHtml(id)}" title="${escapeHtml(id)}"><ha-icon icon="mdi:plus"></ha-icon> ${escapeHtml(label)}</button>`;
  // A light group opens first: it is either the whole group or some of its lamps.
  const choice = (id) => {
    const inside = groupLamps(room, cat, id);
    if (!inside.length) return add(id);
    const name = escapeHtml(lampName(cat, id, all));
    const ref = groupKey(room.id, part, id);
    const open = isSubPanelOpen(openSubPanels, ref, false);
    return `<button type="button" class="target-choice" data-subpanel="${escapeHtml(ref)}" data-default-open="0" aria-expanded="${open}" title="${escapeHtml(id)}"><ha-icon icon="mdi:lightbulb-group-outline"></ha-icon> ${name} (${inside.length}) <ha-icon icon="mdi:chevron-${open ? "up" : "down"}"></ha-icon></button>
      ${
        open
          ? `<div class="group-choices chips" role="group" aria-label="Leuchten in ${name}">
              ${free.includes(id) ? add(id, "Ganze Gruppe") : ""}
              ${freeInside(id).map((lamp) => add(lamp)).join("")}
            </div>`
          : ""
      }`;
  };
  const buttons = [
    choices.length && !adding ? toggle(`<ha-icon icon="mdi:plus"></ha-icon> Ausnahme für eine Leuchte`) : "",
    test,
  ].join("");
  return `<div style="margin-top:10px;">
      ${chosen.map(box).join("")}
      ${chosen.length ? `<div class="item-meta" style="margin-top:6px;">${rest}</div>` : ""}
      ${
        adding
          ? `<div class="item-meta" style="margin-top:8px;">Für welche Leuchte?</div>
            <div class="chips" style="margin-top:6px;" role="group" aria-label="Leuchte für die Ausnahme">
              ${choices.map(choice).join("")}
              ${toggle("Abbrechen")}
            </div>`
          : ""
      }
      ${buttons ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">${buttons}</div>` : ""}
    </div>`;
}

const exceptionKey = (rid, part) => (part === "motion" ? `exception:${rid}` : `exception-${part}:${rid}`);

/** „Ausnahme für eine Leuchte“ in the card „Bewegungsmelder“ of a room, on "Global" too.
 *  `scene`: motion switches a scene, `daylight`: it follows the Tagesverlauf. */
export function renderMotionLamps(room, rs, cat, openSubPanels = null, { scene = false, daylight = false, global = false } = {}) {
  const lamps = motionLamps(room, rs);
  const own = rs.motion_light_overrides || {};
  const chosen = motionExceptions(room, rs, cat);
  if (!lamps.length) return "";
  if (scene) {
    return chosen.length
      ? `<div class="item-meta" style="margin-top:10px;">Ausnahmen für einzelne Leuchten gelten nicht, solange bei Bewegung eine Szene geschaltet wird.</div>`
      : "";
  }
  const day =
    daylight && !global && chosen.some((id) => own[id].mode !== "off")
      ? " Feste Werte und Szenen einer Tagesphase gehen vor."
      : "";
  return renderExceptions(room, rs, cat, "motion", openSubPanels, {
    lamps,
    // The only relay of a room has nothing to differ from.
    free: lamps.filter((id) => !own[id] && (lamps.length > 1 || !isRelayTarget(cat, id))),
    rest: `${global ? "Zeit und alles andere kommen weiter aus „Global“." : "Alles andere gilt wie für den ganzen Raum."}${day}`,
    test: chosen.length ? testButton(escapeHtml(room.id), "motion", "Licht bei Bewegung testen") : "",
  });
}

/** „Ausnahme für eine Leuchte“ in the card „Helligkeit“ of a room, on "Global" too.
 *  `limit`: does anything there depend on the brightness? */
export function renderBrightnessLamps(room, rs, cat, openSubPanels = null, { limit = true, global = false } = {}) {
  const lamps = motionLamps(room, rs);
  const chosen = brightnessExceptions(room, rs, cat);
  if (!limit) {
    return chosen.length
      ? `<div class="item-meta" style="margin-top:10px;">Ausnahmen für einzelne Leuchten gelten erst wieder, wenn hier eine Helligkeitsgrenze eingestellt ist.</div>`
      : "";
  }
  // For the only lamp of a room „Aus“ says the same.
  if (!chosen.length && withGroupLamps(room, cat, lamps).length < 2) return "";
  return renderExceptions(room, rs, cat, "bright", openSubPanels, {
    lamps,
    free: lamps.filter((id) => !rs.brightness_overrides?.[id]),
    rest: `Alle anderen Leuchten richten sich weiter nach ${global ? "„Global“" : "der Helligkeit"}.`,
  });
}

function renderConditions(scope, cat, key, list, query) {
  const rid = escapeHtml(scope);
  return `${list
    .map((c, i) => {
      const known = (cat.condition_entities || []).find((e) => e.entity_id === c.entity_id);
      return `<div class="power-cond">
        ${entry(known?.name || c.entity_id, c.entity_id, `data-bl-rm="${rid}|${key}|${i}"`)}
        <label class="field">Zustand${known ? ` (gerade: ${escapeHtml(known.state)})` : ""}
          <input type="text" list="iq-bl-states" value="${escapeHtml(c.state)}" data-bl-cond="${rid}|${key}|${i}" title="Mehrere mit Komma, z. B. armed_night, armed_away" />
        </label>
      </div>`;
    })
    .join("")}
    ${picker(`${scope}|${key}`, basePickerOptions(key, null, { [key]: list }, cat, query), "Bedingung", query)}`;
}

const EXPLAIN = `<div class="item-meta" style="margin-top:4px;">Für IQLight zählt es als aus: Bewegung und Lichtschalter machen das Licht an wie immer, danach kommt das Grundlicht zurück.</div>`;

/** The folding card around a Grundlicht, `scope`: room id or "default". */
const baseCard = (scope, openSubPanels, label, badges, right, body) =>
  renderFoldCard(
    {
      scope,
      part: "use_global_base_light",
      openSubPanels,
      icon: "mdi:weather-night",
      label,
      badges,
      right,
      attrs: `data-base-card="${escapeHtml(scope)}"`,
    },
    body
  );

const enableRow = (scope, on) =>
  `<label class="check-row"><input type="checkbox" data-bl="${scope}|enabled" ${on ? "checked" : ""} /> Grundlicht nutzen: schwaches Licht statt ganz aus</label>`;

const testButton = (rid, part, label) =>
  `<button type="button" class="btn btn-sm" data-bl-test="${rid}|${part}"><ha-icon icon="mdi:play"></ha-icon> ${label}</button>`;

/** „Zeit“ of a room or of the global default (`scope`). */
function renderTimes(scope, base, sun) {
  return `<h4>Zeit</h4>
      <label class="check-row"><input type="checkbox" data-bl="${scope}|always" ${base.always ? "checked" : ""} /> Immer, auch am Tag</label>
      ${
        base.always
          ? ""
          : `<div class="form-grid compact" style="margin-top:6px;">
              ${renderDayPoint(scope, "start", "Von", base.start)}
              ${renderDayPoint(scope, "end", "Bis", base.end)}
            </div>
            <div class="item-meta" style="margin-top:4px;" data-bl-today="${scope}">${escapeHtml(todayText(base, sun))}</div>`
      }`;
}

/** The folded part „Erweitert“; `room` is null for the global default. */
function renderMore(scope, room, cat, base, openSubPanels, ctx) {
  const count = base.conditions.length + (ctx.ownMotion ? 1 : 0);
  const key = `base:${scope}`;
  const open = isSubPanelOpen(openSubPanels, key, count > 0);
  return `<div style="margin-top:10px;">
      <button type="button" class="subpanel-toggle" data-subpanel="${escapeHtml(key)}" data-default-open="${count ? "1" : "0"}">
        <span>Erweitert: Bedingungen und Ausnahmen</span>
        ${count ? `<span class="badge badge-info">${count}</span>` : ""}
        <span style="margin-left:auto;">${open ? "▴" : "▾"}</span>
      </button>
      ${open ? renderExtras(scope, room, cat, base, ctx) : ""}
    </div>`;
}

function renderExtras(scope, room, cat, base, { relay = false, hasMotion = false, modes = [], query }) {
  const sid = escapeHtml(scope);
  const after = base.after_switch === "return" ? "return" : "quiet_timer";
  return `<datalist id="iq-bl-states">${CONDITION_STATES.map(([k, label]) => `<option value="${k}">${label}</option>`).join("")}</datalist>
    <h4>Nur an, wenn</h4>
    <div class="item-meta">Zum Beispiel nur, wenn jemand zu Hause ist. Es müssen alle Bedingungen zutreffen, sonst geht das Grundlicht aus.</div>
    ${renderConditions(scope, cat, "conditions", base.conditions, query("conditions"))}
    ${
      hasMotion && !relay
        ? `<h4>Bei Bewegung</h4>
          ${renderChoice(room, cat, "motion", base.motion, [["rule", "Wie bei „Bewegungsmelder“ eingestellt"], ...modes], "Licht bei Bewegung", { relay, query: query("motion") })}`
        : ""
    }
    <h4>Nach dem Ausschalten am Lichtschalter</h4>
    <div class="seg-toggle base-after-toggle" role="group" aria-label="Nach dem Ausschalten am Lichtschalter">
      <button type="button" class="seg-btn ${after === "return" ? "active" : ""}" aria-pressed="${after === "return"}" data-bl-after="${sid}|return">Zurück zum Grundlicht</button>
      <button type="button" class="seg-btn ${after === "quiet_timer" ? "active" : ""}" aria-pressed="${after === "quiet_timer"}" data-bl-after="${sid}|quiet_timer">Ausschalten und nach Ablauf des (Bewegungsmelder deaktiviert) Timers wieder Grundlicht einschalten</button>
    </div>`;
}

/** The card „Grundlicht“ in a room's mode rules: follow the mode ("Global") or "Eigene". */
export function renderBaseLight(room, rs, profile, cat, openSubPanels = null, { sun = null, queries = {} } = {}) {
  const lamps = targetLights(room);
  if (!lamps.length) return "";
  const rid = escapeHtml(room.id);
  const base = effectiveBaseLight(profile, rs);
  const relay = roomOnlyRelays(room, cat);
  const global = usesGlobalBase(rs);
  const off = isSwitchedOff(rs, "use_global_base_light");
  const active = activeBaseLight(profile, rs, relay);
  const [cls, text] = !base.enabled
    ? ["badge-lock", "Aus"]
    : active
      ? ["badge-open", choiceSummary(base.light, cat, relay)]
      : ["badge-lock", "Inaktiv"];
  const exceptions = exceptionCount(baseExceptions(profile, room, rs, cat).length);
  const badge = off
    ? ""
    : `<span class="badge ${cls}"${active && !global ? ` data-bl-summary="${rid}"` : ""}>${escapeHtml(text)}</span>
      ${exceptions ? `<span class="badge badge-info">${exceptions}</span>` : ""}`;
  const card = (body) =>
    baseCard(room.id, openSubPanels, "Grundlicht", badge, renderSegToggle(room.id, "use_global_base_light", global, off), body);
  if (off) return card(switchedOffHint("In diesem Raum gibt es in diesem Modus kein Grundlicht."));
  const blocked =
    base.enabled && modeSetsLight(profile?.room_defaults, rs)
      ? `<div class="warn-hint" style="margin-top:8px;">Dieser Modus setzt beim Start schon ein eigenes Licht in diesem Raum. Deshalb bleibt das Grundlicht hier aus.</div>`
      : "";
  if (global) {
    return card(`<div class="global-hint"><span><b>Global</b> („${escapeHtml(profile?.name || "")}“): ${escapeHtml(baseSummary(base, cat))}</span></div>
      ${base.enabled && relay ? `<div class="item-meta" style="margin-top:6px;">Die globale Vorgabe gilt nur für dimmbare Lampen. Relais bleiben aus, unter „Eigene“ kannst du sie einschalten lassen.</div>` : blocked}
      ${
        active
          ? renderExceptions(room, rs, cat, "base", openSubPanels, {
              lamps: dimmableLamps(room, cat),
              free: dimmableLamps(room, cat).filter((id) => !rs.base_light_overrides?.[id]),
              rest: "Zeit und alles andere kommen weiter aus „Global“.",
              test: testButton(rid, "light", "Grundlicht testen"),
            })
          : ""
      }`);
  }
  const head = enableRow(rid, base.enabled);
  if (!base.enabled) return card(head);

  const query = (key) => queries[`${room.id}|${key}`] || "";
  const hasMotion = (room.motion_sensors || []).length > 0;
  const chosen = lamps.filter((id) => !base.lights.length || base.lights.includes(id));
  const dimmable = chosen.filter((id) => !isRelayTarget(cat, id));
  const ownMotion = hasMotion && !relay && base.motion.mode !== "rule";
  const modes = relay ? [["light", "Einschalten"]] : [["light", "Helligkeit und Farbe"], ["scene", "Szene"]];
  return card(`${head}
      ${EXPLAIN}
      ${blocked}
      <h4>Licht</h4>
      ${renderChoice(room, cat, "light", base.light, modes, "Grundlicht", { relay, query: query("light") })}
      ${
        base.light.mode === "scene" || lamps.length < 2
          ? ""
          : `<div class="chips" style="margin-top:8px;" role="group" aria-label="Leuchten für das Grundlicht">
              <button type="button" class="target-choice" data-bl-lamp="${rid}|" aria-pressed="${!base.lights.length}"><ha-icon icon="mdi:lightbulb-group-outline"></ha-icon> Alle im Raum</button>
              ${lamps
                .map(
                  (eid) => `<button type="button" class="target-choice" data-bl-lamp="${rid}|${escapeHtml(eid)}" aria-pressed="${base.lights.includes(eid)}" title="${escapeHtml(eid)}">
                    <ha-icon icon="mdi:check"></ha-icon><ha-icon icon="mdi:plus"></ha-icon> ${escapeHtml(lampName(cat, eid, lamps))}
                  </button>`
                )
                .join("")}
            </div>`
      }
      ${base.light.mode !== "scene" && (dimmable.length > 1 ||
        dimmable.some((id) => base.own[id] || findWledPresetDevice(cat, id) || groupLamps(room, cat, id).length))
        ? renderOwnLooks(room, cat, base.own, dimmable, openSubPanels)
        : ""}
      ${renderTimes(rid, base, sun)}
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px;">
        ${testButton(rid, "light", "Grundlicht testen")}
        ${ownMotion ? testButton(rid, "motion", "Licht bei Bewegung testen") : ""}
      </div>
      ${renderMore(room.id, room, cat, base, openSubPanels, { relay, hasMotion, ownMotion, modes, query })}`);
}

/** The card „Grundlicht“ in the Globale Vorgaben of a mode. */
export function renderGlobalBaseLight(profile, rooms, cat, openSubPanels = null, { sun = null, queries = {} } = {}) {
  const base = baseLight(profile);
  const badge = base.enabled
    ? `<span class="badge badge-open" data-bl-summary="default">${escapeHtml(choiceSummary(base.light, cat))}</span>`
    : `<span class="badge badge-lock">Aus</span>`;
  const own = roomsWithOwnBase(profile, rooms);
  const query = (key) => queries[`default|${key}`] || "";
  return baseCard("default", openSubPanels, "Grundlicht (Global)", badge, "", `${enableRow("default", base.enabled)}
      ${
        base.enabled
          ? `${EXPLAIN}
            <div class="item-meta" style="margin-top:4px;">Gilt für alle dimmbaren Lampen in den Räumen auf „Global“. Relais bleiben aus.</div>
            <h4>Licht</h4>
            <div class="form-grid compact">${renderLook("default", "light", base.light)}</div>
            ${renderTimes("default", base, sun)}
            ${renderMore("default", null, cat, base, openSubPanels, { query })}`
          : ""
      }
      ${
        own.length
          ? `<div class="item-meta" style="margin-top:6px;">Eigene Einstellung, folgt dieser Vorgabe nicht: ${own.map((r) => escapeHtml(r.name)).join(", ")}</div>`
          : ""
      }`);
}

/** Write one form field into the base light. */
export function setBaseField(base, path, el) {
  const [part, ...rest] = path;
  if (["enabled", "always", "stay_off"].includes(part)) {
    base[part] = el.checked;
    return;
  }
  const field = rest.pop();
  const target = part === "own" ? base.own[rest[0]] : base[part];
  if (!target) return;
  if (["offset_minutes", "time"].includes(field)) {
    target[field] =
      field === "time"
        ? el.value || EMPTY_BASE_LIGHT[part].time
        : Math.max(-720, Math.min(720, Math.round(Number(el.value)) || 0));
  } else setLookField(target, field, el);
}

/** Write one form field into a light: brightness, colour or what kind of light it is. */
export function setLookField(target, field, el) {
  if (field === "color") {
    // Weißton and Farbe exclude each other.
    target.kelvin = el.value === "kelvin" ? (target.kelvin ?? EMPTY_BASE_LIGHT.light.kelvin) : null;
    target.rgb = el.value === "rgb" ? (target.rgb ?? [255, 160, 60]) : null;
  } else if (field === "rgb") target.rgb = hexToRgb(el.value);
  else if (field === "kelvin") target.kelvin = Number(el.value);
  else if (field === "scene") target.scenes = el.value ? [el.value] : [];
  else if (field === "preset") target.preset = el.value || null;
  else if (field === "brightness_pct") {
    target.brightness_pct = Math.max(1, Math.min(100, Math.round(Number(el.value)) || 1));
  } else target[field] = el.value;
}

/** The mode's Grundlicht as it is in this room, with the exceptions of its lamps. */
function globalBaseInRoom(profile, rs, room, cat) {
  const base = baseLight(profile);
  base.lights = dimmableLamps(room, cat);
  base.own = {};
  const lamps = withGroupLamps(room, cat, base.lights);
  for (const [id, look] of Object.entries(rs?.base_light_overrides || {})) {
    if (!lamps.includes(id)) continue;
    const { kelvin, rgb } = look.kelvin || look.rgb ? look : base.light;
    base.own[id] = { ...look, kelvin, rgb };
  }
  return base;
}

/** What „Eigene“ starts with: the room's stored values, the first time the global ones. */
export function ownBaseLight(profile, rs, room, cat) {
  const own = baseLight(rs);
  if (JSON.stringify(own) !== JSON.stringify(baseLight(null))) return own;
  const base = globalBaseInRoom(profile, rs, room, cat);
  // Relays do not follow the global one, so they must not come on just by choosing „Eigene“.
  // There a lamp without Grundlicht is one that is not chosen, except in a light group.
  const isOff = (id) =>
    base.own[id]?.mode === "off" && base.lights.includes(id) && !groupLamps(room, cat, id).some((lamp) => base.own[lamp]);
  const gone = base.lights.filter(isOff);
  base.lights = base.lights.filter((id) => !gone.includes(id));
  base.own = Object.fromEntries(Object.entries(base.own).filter(([id]) => !gone.includes(id)));
  if (!base.lights.length) base.enabled = false;
  else if (base.lights.length === targetLights(room || {}).length) base.lights = [];
  return base;
}

/** What a lamp starts with as an exception from the Grundlicht: without, else the light of now. */
export function newBaseLook(profile) {
  const { brightness_pct } = baseLight(profile).light;
  return { ...EMPTY_BASE_LIGHT.light, mode: "off", brightness_pct, kelvin: null };
}

/** What a lamp starts with as an exception on motion: what motion gives now. A relay can only stay off. */
export function newMotionLook(profile, rs, daylight = null, relay = false) {
  if (relay) return { ...EMPTY_BASE_LIGHT.light, mode: "off", brightness_pct: 100, kelvin: null };
  const light = baseMotionLight(profile?.room_defaults, rs);
  const pct = light?.mode === "light" ? light.brightness_pct : (daylight?.brightness_pct ?? 100);
  return { ...EMPTY_BASE_LIGHT.light, brightness_pct: Math.round(pct), kelvin: null };
}

/** Bind the cards in `root`. `settingsFor(scope)` returns the object that holds `base_light`:
 *  a room's settings, or for the scope "default" the mode itself. The exceptions of the cards
 *  (parts "motion_own" and "base_own", without fields „Helligkeit“) are stored next to it,
 *  see EXCEPTIONS. */
export function bindBaseLight(root, panel, { settingsFor, markDirty, profile = null }) {
  const edit = (rid, change) => {
    const rs = settingsFor(rid);
    const base = baseLight(rs);
    change(base);
    rs.base_light = base;
    markDirty();
  };
  const editExceptions = (rid, part, change) => {
    const rs = settingsFor(rid);
    const { field } = EXCEPTIONS[part];
    const own = { ...(rs[field] || {}) };
    change(own, rs);
    rs[field] = own;
    markDirty();
  };
  const on = (attr, event, handler) =>
    root.querySelectorAll(`[${attr}]`).forEach((el) =>
      el.addEventListener(event, () => handler(el, el.getAttribute(attr).split("|")))
    );
  const byKey = (attr, key) => root.querySelector(`[${attr}="${CSS.escape(key)}"]`);

  // Typed values count at once and draw nothing anew: the next click may be "Speichern",
  // and it would get lost if leaving the field replaced the button.
  const refreshTexts = (rid) => {
    const base = baseLight(settingsFor(rid));
    const room = (panel._state?.rooms || []).find((x) => x.id === rid);
    const summary = byKey("data-bl-summary", rid);
    const cat = panel._catalog || {};
    if (summary) {
      summary.textContent = choiceSummary(base.light, cat, Boolean(room) && roomOnlyRelays(room, cat));
    }
    const today = byKey("data-bl-today", rid);
    if (today) today.textContent = todayText(base, panel._state?.daylight_status);
  };

  root.querySelectorAll("[data-bl]").forEach((el) => {
    const [rid, ...path] = el.dataset.bl.split("|");
    const typed = ["number", "time", "color"].includes(el.type);
    const [part, lamp] = path;
    const card = part.endsWith("_own") ? part.slice(0, -"_own".length) : "";
    const apply = () =>
      card
        ? editExceptions(rid, card, (own) => {
            own[lamp] = { ...own[lamp] };
            setLookField(own[lamp], path.at(-1), el);
          })
        : edit(rid, (base) => setBaseField(base, path, el));
    if (typed) {
      el.addEventListener("input", () => {
        if (el.value === "" || el.value === "-") return;
        apply();
        refreshTexts(rid);
      });
    }
    el.addEventListener("change", () => {
      apply();
      if (!typed) {
        panel._render();
        return;
      }
      // Show what counts, e.g. 100 after typing 500.
      if (el.type === "number") {
        const rs = settingsFor(rid);
        const base = baseLight(rs);
        const own = card ? rs[EXCEPTIONS[card].field] : part === "own" ? base.own : null;
        el.value = (own ? own[lamp] : base[part])[path.at(-1)];
      }
      refreshTexts(rid);
    });
  });
  on("data-bl-after", "click", (_el, [rid, value]) => {
    edit(rid, (base) => {
      base.after_switch = value === "return" ? "return" : "quiet_timer";
    });
    panel._render();
  });
  on("data-bl-cond", "input", (el, [rid, key, index]) => {
    edit(rid, (base) => {
      base[key][Number(index)].state = el.value.trim() || "on";
    });
  });
  on("data-bl-lamp", "click", (_el, [rid, eid]) => {
    edit(rid, (base) => {
      if (!eid) base.lights = [];
      else if (base.lights.includes(eid)) base.lights = base.lights.filter((x) => x !== eid);
      else base.lights.push(eid);
    });
    panel._render();
  });
  on("data-bl-own", "change", (el, [rid, eid]) => {
    edit(rid, (base) => {
      if (el.checked) {
        const { brightness_pct, kelvin, rgb } = base.light;
        base.own[eid] = { ...EMPTY_BASE_LIGHT.light, brightness_pct, kelvin, rgb };
      } else delete base.own[eid];
    });
    panel._render();
  });
  on("data-bl-exc-add", "click", (_el, [rid, part, eid]) => {
    editExceptions(rid, part, (own, rs) => {
      if (part === "bright") {
        own[eid] = ALWAYS_ON;
        return;
      }
      if (part === "base") {
        own[eid] = newBaseLook(profile);
        return;
      }
      const follows = effectiveRoomBehavior(profile?.room_defaults, rs).motion_daylight;
      const now = follows ? panel._state?.daylight_status : null;
      own[eid] = newMotionLook(profile, rs, now, isRelayTarget(panel._catalog || {}, eid));
    });
    setSubPanelOpen(panel, exceptionKey(rid, part), false);
    panel._render();
  });
  on("data-bl-exc-rm", "click", (_el, [rid, part, eid]) => {
    editExceptions(rid, part, (own) => delete own[eid]);
    panel._render();
  });
  on("data-bl-rm", "click", (_el, [rid, key, id]) => {
    edit(rid, (base) => {
      if (key === "light" || key === "motion") base[key].scenes = base[key].scenes.filter((x) => x !== id);
      else if (key === "wake_sensors") base[key] = base[key].filter((x) => x !== id);
      else base[key].splice(Number(id), 1);
    });
    panel._render();
  });
  on("data-bl-search", "input", (el, [rid, kind]) => {
    const key = `${rid}|${kind}`;
    const room = (panel._state?.rooms || []).find((x) => x.id === rid);
    panel._baseQuery = { ...(panel._baseQuery || {}), [key]: el.value };
    byKey("data-bl-sel", key).innerHTML = basePickerOptions(
      kind, room, baseLight(settingsFor(rid)), panel._catalog || {}, el.value
    );
    byKey("data-bl-add", key).disabled = true;
  });
  on("data-bl-sel", "change", (el, [rid, kind]) => {
    byKey("data-bl-add", `${rid}|${kind}`).disabled = !el.value;
  });
  on("data-bl-add", "click", (_el, [rid, kind]) => {
    const key = `${rid}|${kind}`;
    const id = byKey("data-bl-sel", key)?.value;
    if (!id) return;
    panel._baseQuery = { ...(panel._baseQuery || {}), [key]: "" };
    const state = id.startsWith("alarm_control_panel.") ? "armed_night" : id.startsWith("person.") ? "home" : "on";
    edit(rid, (base) => {
      if (kind === "light" || kind === "motion") base[kind].scenes.push(id);
      else base[kind].push(kind === "wake_sensors" ? id : { entity_id: id, state });
    });
    panel._render();
  });
  on("data-bl-test", "click", async (_el, [rid, part]) => {
    const settings = { ...settingsFor(rid) };
    if (part === "motion" && settings.use_global_motion !== false) {
      // The test does not know the global values of this page, so they go along.
      Object.assign(settings, {
        behavior: effectiveRoomBehavior(profile?.room_defaults, settings),
        use_global_motion: false,
        daylight_phases: {},
        daylight_scale: 100,
      });
    }
    if (usesGlobalBase(settings)) {
      const room = (panel._state?.rooms || []).find((x) => x.id === rid);
      const base = globalBaseInRoom(profile, settings, room, panel._catalog || {});
      Object.assign(settings, { use_global_base_light: false, base_light: base });
    }
    try {
      const res = await panel._hass.callWS({
        type: "iqlight/room/preview",
        room_id: rid,
        settings,
        base_part: part,
      });
      if (res.state) panel._state = res.state;
      const failed = res.result?.errors?.length ? ` (${res.result.errors.length} Hinweise)` : "";
      panel._showToast(`Test läuft 30 Sekunden · ${res.result?.applied || 0} geschaltet${failed}`);
    } catch (err) {
      panel._showToast(`Test fehlgeschlagen: ${err?.message || err}`, true);
    }
  });
}
