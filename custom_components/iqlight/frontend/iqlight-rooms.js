/* IQLight 0.55.0 · rooms tab and per-mode room rules · zero dependencies */
import {
  LIGHT_KIND_META,
  bindIconPicker,
  brightnessToPercent,
  callSave,
  clone,
  draftBase,
  escapeHtml,
  formatTimestamp,
  itemSummary,
  itemSwatchColor,
  moveDraft,
  openDraft,
  percentToBrightness,
  renderIconPicker,
  roomKindMeta,
} from "./iqlight-utils.js?v=0.55.0";
import {
  bindLampMatch,
  dropLampMatch,
  lampMatchChanged,
  renderLampLevel,
  renderLampMatch,
  saveLampMatch,
} from "./iqlight-match.js?v=0.55.0";
import { bindCardDrag } from "./iqlight-sort.js?v=0.55.0";
import {
  EMPTY_BASE_LIGHT,
  activeBaseLight,
  baseExceptions,
  baseLight,
  baseMotionLight,
  baseSummary,
  bindBaseLight,
  choiceSummary,
  ownBaseLight,
  renderBaseLight,
  renderBaseStatus,
  renderGlobalBaseLight,
  motionExceptions,
  renderMotionLamps,
  usesGlobalBase,
} from "./iqlight-base.js?v=0.55.0";
import {
  DEVICE_LIGHTS,
  activeDevices,
  bindDeviceLights,
  deviceLights,
  renderDeviceLights,
  renderDeviceStatus,
} from "./iqlight-device.js?v=0.55.0";

export const SWITCH_ACTIONS = [
  ["ignore", "Nichts tun (Schalter gesperrt)"],
  ["toggle", "Hell / Aus umschalten (Licht an = aus, Licht aus = hell)"],
  ["bright", "Immer erst hell (nochmal drücken = aus)"],
  ["bright_normal", "Hell / zurück auf normal (nochmal drücken = normales Licht)"],
  ["on", "Einschalten"],
  ["off", "Licht ausschalten"],
  ["max_on", "Max Hell (100 %, 4.000 K)"],
  ["scene", "Szene schalten (nochmal drücken = aus)"],
  ["scene_on", "Hue-Szene aktivieren"],
];

export const GLOBAL_SWITCH_ACTIONS = SWITCH_ACTIONS.filter(
  ([k]) => !["scene", "scene_on"].includes(k)
);

export const LEGACY_SWITCH_ACTIONS = [
  ["instant", "Hell / Aus sofort (wie umschalten, aber 0 Fade)"],
  ["max_toggle", "Aus / Max Hell umschalten"],
  ["restore", "Licht des Modus wiederherstellen"],
];

function switchActionOptions(list, current) {
  if (!current || list.some(([k]) => k === current)) return list;
  const legacy = LEGACY_SWITCH_ACTIONS.find(([k]) => k === current) || [current, current];
  return [...list, legacy];
}

// Actions that switch on with the button's own brightness and colour temperature.
const BRIGHT_ACTIONS = ["bright", "bright_normal", "toggle", "instant"];
// Actions whose press can switch the light off.
const OFF_ACTIONS = ["toggle", "instant", "bright", "max_toggle", "off", "scene"];

/** What motion does after a press, for the summaries: [] if there is nothing to say. */
function switchPauseParts(b) {
  if (!b.motion_enabled || b.switch_action === "ignore") return [];
  const parts = [];
  if (b.switch_action !== "off" && b.switch_pause_minutes > 0) {
    parts.push(`Pause ${b.switch_pause_minutes} min`);
  }
  if (OFF_ACTIONS.includes(b.switch_action) && b.switch_quiet_minutes > 0) {
    parts.push(`nach „Aus“ ${b.switch_quiet_minutes} min ohne Bewegung`);
  }
  return parts;
}

const QUIET_HINT = `<span class="item-meta">Jede Bewegung startet die Zeit neu. 0 = keine Sperre.</span>`;

/** How long motion waits after a press: a fixed time after "on", after "off" until nobody
 *  was seen. `attrs(field)`: attributes of the input incl. its value. */
function renderSwitchPauseFields(action, attrs, { on = action !== "off", off = OFF_ACTIONS.includes(action) } = {}) {
  const input = (field) => `<input type="number" min="0" max="720" step="1" ${attrs(field)} />`;
  return `${
    on ? `<label class="field">Nach „Licht an“: Bewegungsmelder pausieren (Minuten)${input("pause_minutes")}</label>` : ""
  }${
    off
      ? `<label class="field">Nach „Licht aus“: gesperrt, bis so viele Minuten niemand gesehen wurde${input("quiet_minutes")}${QUIET_HINT}</label>`
      : ""
  }`;
}

/** The same for the rules of a room or the mode ("default"). */
function renderRoomSwitchPause(scope, b, show) {
  if (!b.motion_enabled || b.switch_action === "ignore") return "";
  return renderSwitchPauseFields(
    b.switch_action,
    (field) => `value="${b[`switch_${field}`]}" data-rb="${escapeHtml(scope)}|switch_${field}"`,
    show
  );
}

export const WINDOW_ACTIONS = [
  ["normal", "Keine Auswirkung"],
  ["block_motion", "Bewegungsmelder ignorieren"],
  ["lights_off", "Licht ausschalten"],
  ["lights_off_and_block", "Licht aus & Bewegung sperren"],
  ["light_while_open", "Auf: Licht an, Zu: Licht aus"],
  ["light_on", "Auf: Licht an, aus nach Zeit"],
];

// Actions that switch the light on, so the contact can have its own scene.
const WINDOW_LIGHT_ACTIONS = ["light_while_open", "light_on"];

/** What the two "Licht an" actions do exactly, "" for the others. */
export function windowActionHint(action, b) {
  if (action === "light_while_open") {
    return "Das Licht bleibt an, bis wieder geschlossen ist. Nachlaufzeit, Uhrzeit und Helligkeit aus den Bewegungsregeln gelten hier nicht.";
  }
  if (action === "light_on") {
    const min = Number(b.motion_off_minutes || 0);
    if (b.motion_off_auto && b.motion_off_action !== "keep") {
      return "Wie eine kurze Bewegung: Das Licht geht automatisch wieder aus, auch wenn noch offen ist.";
    }
    return min > 0 && b.motion_off_action !== "keep"
      ? `Wie eine kurze Bewegung: Das Licht geht nach ${String(min).replace(".", ",")} Min. aus, auch wenn noch offen ist.`
      : "Wie eine kurze Bewegung: Es gelten die Regeln für Bewegungsmelder.";
  }
  return "";
}

function windowHintHtml(action, b) {
  const text = windowActionHint(action, b);
  return text ? `<div class="item-meta window-hint" style="flex-basis:100%;">${escapeHtml(text)}</div>` : "";
}

export const ACTIVATE_ACTIONS = [
  ["keep", "Nichts ändern"],
  ["off", "Licht ausschalten"],
  ["light", "Licht einschalten"],
  ["scene", "Szene aktivieren"],
  ["items", "Feste Lichtstimmung"],
];

// Mode-wide: only what makes sense for every room (scenes and fixed lights belong to one room).
export const GLOBAL_ACTIVATE_ACTIONS = ACTIVATE_ACTIONS.filter(([k]) => ["keep", "off", "light"].includes(k));

const ACTIVATE_COLORS = [
  ["", "Nicht ändern (letzte Farbe der Lampen)"],
  ["kelvin", "Weißton"],
  ["rgb", "Farbe"],
];

export const MOTION_OFF_ACTIONS = [
  ["off", "Lichter ausschalten"],
  ["scene", "Szene aktivieren"],
  ["restore", "Modus-Licht wiederherstellen"],
  ["keep", "An lassen (nichts ändern)"],
];

export const ROOM_ICONS = [
  "mdi:sofa-outline",
  "mdi:sofa",
  "mdi:television",
  "mdi:silverware-fork-knife",
  "mdi:stove",
  "mdi:table-chair",
  "mdi:bed-outline",
  "mdi:shower",
  "mdi:bathtub-outline",
  "mdi:toilet",
  "mdi:desk",
  "mdi:monitor",
  "mdi:door",
  "mdi:door-open",
  "mdi:stairs",
  "mdi:hanger",
  "mdi:wardrobe-outline",
  "mdi:human-child",
  "mdi:teddy-bear",
  "mdi:dumbbell",
  "mdi:washing-machine",
  "mdi:home-roof",
  "mdi:warehouse",
  "mdi:package-variant-closed",
  "mdi:garage-variant",
  "mdi:car-multiple",
  "mdi:toolbox-outline",
  "mdi:flower-outline",
  "mdi:balcony",
  "mdi:tree-outline",
  "mdi:grill-outline",
  "mdi:outdoor-lamp",
  "mdi:home-outline",
  "mdi:lamp-outline",
  "mdi:robot",
  "mdi:home-assistant",
];

export const ROOM_ICON_LABELS = {
  "mdi:sofa-outline": "Wohnzimmer",
  "mdi:sofa": "Couch / Lounge",
  "mdi:television": "Wohnzimmer TV / Kino",
  "mdi:silverware-fork-knife": "Küche / Essen",
  "mdi:stove": "Küche / Herd",
  "mdi:table-chair": "Esszimmer",
  "mdi:bed-outline": "Schlafzimmer",
  "mdi:shower": "Bad / Dusche",
  "mdi:bathtub-outline": "Badewanne",
  "mdi:toilet": "Gäste WC",
  "mdi:desk": "Büro",
  "mdi:monitor": "Arbeitsplatz",
  "mdi:door": "Flur / Diele",
  "mdi:door-open": "Eingang / Haustür",
  "mdi:stairs": "Treppe",
  "mdi:hanger": "Garderobe",
  "mdi:wardrobe-outline": "Ankleide",
  "mdi:human-child": "Kinderzimmer",
  "mdi:teddy-bear": "Spielzimmer",
  "mdi:dumbbell": "Fitnessraum",
  "mdi:washing-machine": "HWR / Waschen",
  "mdi:home-roof": "Dachboden",
  "mdi:warehouse": "Lagerplatz / Abstellraum",
  "mdi:package-variant-closed": "Lager / Kartons",
  "mdi:garage-variant": "Garage",
  "mdi:car-multiple": "Garagenhof / Einfahrt",
  "mdi:toolbox-outline": "Werkstatt / Keller",
  "mdi:flower-outline": "Garten / Draußen",
  "mdi:balcony": "Terrasse / Balkon",
  "mdi:tree-outline": "Garten / Bäume",
  "mdi:grill-outline": "Terrasse / Grill",
  "mdi:outdoor-lamp": "Außenlicht",
  "mdi:home-outline": "Haus",
  "mdi:lamp-outline": "Lampe",
  "mdi:robot": "Automatisierungen",
  "mdi:home-assistant": "Home Assistant",
};

export const ROOM_COLORS = [
  "#10b981",
  "#3b82f6",
  "#8b5cf6",
  "#ec4899",
  "#f97316",
  "#eab308",
  "#ef4444",
  "#14b8a6",
];

const LIGHT_FILTER_CHIPS = [
  ["all", "Alle"],
  ["hue_group", "Hue-Gruppe"],
  ["hue", "Hue"],
  ["wled_device", "WLED-Geräte"],
  ["wled", "WLED-Entitäten"],
  ["shelly", "Shelly"],
  ["iqlight_cct", "Kombi-CCT"],
  ["matter", "Matter"],
  ["wled_preset", "Preset"],
  ["switch", "Schalter"],
];

const SWITCH_FILTER_CHIPS = [
  ["all", "Alle"],
  ["device_trigger", "Geräte-Events"],
  ["entity", "Entitäten"],
];

export const ROOM_SLOTS = [
  {
    key: "lights",
    label: "Lichter, WLED & Presets",
    shortLabel: "Lichter",
    hint: "Hue-Gruppen, Hue, WLED (+ Presets), Shelly, Matter, andere Lampen",
    icon: "mdi:lightbulb-outline",
  },
  {
    key: "power_switches",
    label: "Vorschalt-Schalter (Strom vor Licht)",
    shortLabel: "Vorschalt",
    hint: "Relais / Steckdosen vor Lampen oder LED-Controllern – gehen vor dem Licht an und bleiben an, wenn du unten kein „Strom aus nach“ einstellst",
    icon: "mdi:power-plug-outline",
  },
  {
    key: "switches",
    label: "Lichtschalter / Taster",
    shortLabel: "Lichtschalter",
    hint: "Hue-Dimmer, Taster, Zigbee2MQTT / MQTT Geräte-Events, Shelly, Homematic …",
    icon: "mdi:light-switch",
  },
  {
    key: "motion_sensors",
    label: "Bewegungsmelder",
    shortLabel: "Bewegungsmelder",
    hint: "Bewegung, Präsenz, Belegung, Gruppen",
    icon: "mdi:motion-sensor",
  },
  {
    key: "windows",
    label: "Fenster / Türen",
    shortLabel: "Fenster",
    hint: "Kontakte, die das Verhalten ändern können",
    icon: "mdi:window-open-variant",
  },
];

export const DEFAULT_BEHAVIOR = {
  motion_enabled: true,
  motion_off_minutes: 5,
  motion_off_auto: false,
  motion_off_action: "off",
  motion_lux_sensor: null,
  motion_max_lux: null,
  motion_bright_off_seconds: null,
  motion_only_when_dark: false,
  motion_time_from: null,
  motion_time_to: null,
  motion_daylight: false,
  motion_brightness_pct: null,
  motion_kelvin: null,
  motion_rgb: null,
  motion_dim_before_off: false,
  motion_dim_percent: 50,
  motion_dim_seconds: 30,
  switch_action: "bright",
  switch_brightness_pct: 100,
  switch_pause_minutes: 10,
  switch_quiet_minutes: 10,
  switch_kelvin: null,
  window_action: "normal",
  window_delay_seconds: 0,
  relay_motion_enabled: true,
  relay_motion_off_minutes: 5,
  relay_switch_action: "toggle",
  activate_action: "keep",
  activate_brightness_pct: 100,
  activate_kelvin: null,
  activate_rgb: null,
};

export const RELAY_SWITCH_ACTIONS = [
  ["toggle", "An / Aus umschalten"],
  ["on", "Einschalten"],
  ["off", "Ausschalten"],
  ["ignore", "Nichts tun (Schalter gesperrt)"],
];

/** Mode defaults as they apply to a relay-only room (see LightProfile.room_behavior). */
export function relayDefaults(defaults) {
  const d = { ...DEFAULT_BEHAVIOR, ...(defaults || {}) };
  return {
    ...d,
    motion_enabled: d.relay_motion_enabled,
    motion_off_minutes: d.relay_motion_off_minutes,
    motion_off_action: "off",
    motion_daylight: false,
    motion_dim_before_off: false,
    switch_action: d.relay_switch_action,
  };
}

let GLOBAL_TAB = "lights";

const CATEGORY_FIELDS = {
  use_global_motion: [
    "motion_enabled",
    "motion_off_minutes",
    "motion_off_auto",
    "motion_off_action",
    "motion_time_from",
    "motion_time_to",
    "motion_daylight",
    "motion_brightness_pct",
    "motion_kelvin",
    "motion_rgb",
    "motion_dim_before_off",
    "motion_dim_percent",
    "motion_dim_seconds",
  ],
  use_global_brightness: [
    "motion_lux_sensor", "motion_max_lux", "motion_bright_off_seconds", "motion_only_when_dark",
  ],
  use_global_switch: ["switch_action", "switch_brightness_pct", "switch_pause_minutes", "switch_quiet_minutes", "switch_kelvin"],
  use_global_window: ["window_action", "window_delay_seconds"],
  // Plus the room's own `on_activate`, see effectiveActivate().
  use_global_activate: ["activate_brightness_pct", "activate_kelvin", "activate_rgb"],
};

function categoryFlag(rs, flag) {
  if (flag === "use_global_activate" && typeof rs?.[flag] !== "boolean") {
    return !rs?.on_activate || rs.on_activate === "keep";
  }
  if (flag === "use_global_base_light") return usesGlobalBase(rs);
  return typeof rs?.[flag] === "boolean" ? rs[flag] : rs?.use_defaults !== false;
}

/** „Aus“: this rule does nothing in the room, whatever "Global" or the own values say. */
export const isSwitchedOff = (rs, flag) => Boolean(rs?.off?.includes(flag));

/** Text of a card that is on „Aus“. */
export const switchedOffHint = (text) =>
  `<div class="global-hint" style="flex-direction:column;align-items:flex-start;gap:2px;"><span>${escapeHtml(text)}</span><span>Deine Werte unter „Eigene“ bleiben gespeichert.</span></div>`;

// What „Aus“ means, the same as OFF_BEHAVIOR in room_models.py.
const OFF_BEHAVIOR = {
  use_global_motion: { motion_enabled: false },
  use_global_brightness: { motion_max_lux: null, motion_bright_off_seconds: null, motion_only_when_dark: false },
  use_global_switch: { switch_action: "ignore" },
  use_global_window: { window_action: "normal", window_delay_seconds: 0 },
};

const counted = (n, one, many) => (n ? `${n} ${n === 1 ? one : many}` : "");
export const exceptionCount = (n) => counted(n, "Ausnahme", "Ausnahmen");
const variantCount = (n) => counted(n, "Variante", "Varianten");

/** Does one scene decide about all lamps on motion? Then exceptions of single lamps rest. */
function motionByScene(defaults, rs, b, relay) {
  const base = relay ? null : baseMotionLight(defaults, rs);
  return base ? base.mode === "scene" : (!b.motion_daylight || relay) && Boolean(rs?.motion_scene);
}

/** What applies in the card „Bewegungsmelder“ on top of "Global". */
function motionNotes({ room, rs, defaults, b, relay, global }) {
  const own = global && rs?.motion_time_from && rs.motion_time_to;
  return [
    b.motion_enabled && !motionByScene(defaults, rs, b, relay) ? exceptionCount(motionExceptions(room, rs).length) : "",
    variantCount((rs?.variants || []).length),
    b.motion_enabled && own ? `nur ${rs.motion_time_from}–${rs.motion_time_to} Uhr` : "",
  ].filter(Boolean).join(", ");
}

const baseNotes = ({ profile, room, rs, cat }) => exceptionCount(baseExceptions(profile, room, rs, cat).length);

/** Every card with Global | Eigene | Aus in the mode rules of a room, in their order. The room
 *  card names them from here, so a new card needs its line too (a test compares both).
 *  `used`: does the room have the card? `note`: what differs although the card is on "Global".
 *  `source`: for a card without "Global", what stands there instead. */
const ROOM_RULES = [
  { flag: "use_global_activate", label: "Modus-Start", shortLabel: "Modus-Start", icon: "mdi:lightbulb-on-outline" },
  {
    flag: "use_global_base_light",
    label: "Grundlicht",
    shortLabel: "Grundlicht",
    icon: "mdi:weather-night",
    used: ({ room }) => targetLights(room).length > 0,
    note: baseNotes,
  },
  {
    flag: DEVICE_LIGHTS,
    label: "Gerätelicht",
    shortLabel: "Gerätelicht",
    icon: "mdi:stove",
    used: ({ room, rs }) => targetLights(room).length > 0 && rs?.device_lights?.length > 0,
    source: ({ rs }) => counted(deviceLights(rs).length, "Gerät", "Geräte"),
  },
  {
    flag: "use_global_motion",
    label: "Bewegungsmelder",
    shortLabel: "Bewegung",
    icon: "mdi:motion-sensor",
    used: ({ room }) => room.motion_sensors?.length > 0,
    note: motionNotes,
  },
  {
    flag: "use_global_brightness",
    label: "Helligkeit",
    shortLabel: "Helligkeit",
    icon: "mdi:brightness-6",
    used: ({ room, b }) => room.motion_sensors?.length > 0 && b.motion_enabled,
  },
  { flag: "use_global_switch", label: "Lichtschalter", shortLabel: "Lichtschalter", icon: "mdi:light-switch", used: ({ room }) => room.switches?.length > 0 },
  { flag: "use_global_window", label: "Fenster", shortLabel: "Fenster", icon: "mdi:window-open-variant", used: ({ room }) => room.windows?.length > 0 },
];

/** Per card the room has: does it follow the mode's defaults, its own rules or none („Aus“)? */
export function roomRuleSources(profile, room, cat) {
  const rs = (profile?.rooms || {})[room.id];
  const relay = roomOnlyRelays(room, cat);
  const defaults = relay ? relayDefaults(profile?.room_defaults) : profile?.room_defaults;
  const ctx = { profile, room, rs, cat, defaults, relay, b: effectiveRoomBehavior(defaults, rs) };
  return ROOM_RULES.filter(({ used }) => !used || used(ctx)).map(({ flag, label, shortLabel, icon, note, source }) => {
    if (isSwitchedOff(rs, flag)) return { flag, label, shortLabel, icon, source: "Aus", note: "" };
    if (source) return { flag, label, shortLabel, icon, source: source(ctx), note: "" };
    const global = categoryFlag(rs, flag);
    return { flag, label, shortLabel, icon, source: global ? "Global" : "Eigene", note: note?.({ ...ctx, global }) || "" };
  });
}

const RULE_SHORT = { Global: "Glo", Eigene: "Eig", Aus: "Aus" };
const RULE_CLASS = { Global: "glo", Eigene: "eig", Aus: "aus" };

/** Compact 2-column tile table for the room card: left what it is, right Glo / Eig / Aus. */
export function renderRoomRuleSources(profile, room, cat) {
  if (!profile) return "";
  const rules = roomRuleSources(profile, room, cat);
  const text = (r) => `${r.label}: ${[r.source, r.note].filter(Boolean).join(", ")}`;
  const tiles = rules.map((r) => {
    const base = RULE_SHORT[r.source] || r.source;
    const val = r.note ? `${base}*` : base;
    const cls = RULE_CLASS[r.source] || "eig";
    return `<div class="room-slot rule-slot" title="${escapeHtml(text(r))}">
      <ha-icon icon="${escapeHtml(r.icon)}" style="--mdc-icon-size:15px;"></ha-icon>
      <span>${escapeHtml(r.shortLabel || r.label)}</span>
      <b class="rule-val rule-${cls}">${escapeHtml(val)}</b>
    </div>`;
  });
  if (ownTargetCount(room, (profile.rooms || {})[room.id])) {
    tiles.unshift(`<div class="room-slot rule-slot" title="Leuchtenzuordnung: angepasst">
      <ha-icon icon="mdi:target" style="--mdc-icon-size:15px;"></ha-icon>
      <span>Leuchten</span>
      <b class="rule-val rule-eig">Eig</b>
    </div>`);
  }
  const title = `Modus „${profile.name}“ · ${rules.map(text).join(" · ")}`;
  return `<div class="room-slots room-rule-sources" title="${escapeHtml(title)}">${tiles.join("")}</div>`;
}

/** What a room does when the mode starts: the mode's global default or its own choice. */
export function effectiveActivate(defaults, rs) {
  const d = { ...DEFAULT_BEHAVIOR, ...(defaults || {}) };
  const global = categoryFlag(rs, "use_global_activate");
  const b = global ? d : { ...d, ...(rs?.behavior || {}) };
  return {
    global,
    action: (!isSwitchedOff(rs, "use_global_activate") && (global ? d.activate_action : rs?.on_activate)) || "keep",
    activate_brightness_pct: b.activate_brightness_pct,
    activate_kelvin: b.activate_kelvin,
    activate_rgb: b.activate_rgb,
  };
}

/** Short text, e.g. "Licht einschalten (40 %, Warmweiß 2700 K)"; no `values` for relays. */
export function activateSummary(action, values = {}) {
  const label = ACTIVATE_ACTIONS.find(([k]) => k === action)?.[1] || ACTIVATE_ACTIONS[0][1];
  if (action !== "light" || !values) return label;
  const parts = [`${values.activate_brightness_pct ?? 100} %`];
  if (values.activate_rgb) parts.push("Farbe");
  else if (values.activate_kelvin != null) parts.push(kelvinLabel(values.activate_kelvin));
  return `${label} (${parts.join(", ")})`;
}

/** Rooms whose own start light, or „Aus“, keeps them out of the mode's global default. */
export function roomsWithOwnActivate(profile, rooms) {
  return (rooms || []).filter((room) => {
    const rs = (profile?.rooms || {})[room.id];
    return (
      rs &&
      !room.automation_room &&
      (!categoryFlag(rs, "use_global_activate") || isSwitchedOff(rs, "use_global_activate"))
    );
  });
}

/** Rooms that do not learn their off time, because they have a fixed one of their own. */
export function roomsWithFixedTime(profile, rooms) {
  return (rooms || []).filter((room) => {
    const rs = (profile?.rooms || {})[room.id];
    if (!rs || !room.motion_sensors?.length || categoryFlag(rs, "use_global_motion")) return false;
    const b = effectiveRoomBehavior(profile.room_defaults, rs);
    return b.motion_enabled && !b.motion_off_auto && !staysOn(b);
  });
}

/** What the mode's global default does to the lights, for the mode card; "" = nothing.
 *  Counts the rooms it really reaches: rooms with their own start light may differ, and with
 *  the master switch off only rooms with their room switch on take part. */
export function globalStartText(profile, state) {
  const action = profile?.room_defaults?.activate_action;
  if (action !== "off" && action !== "light") return "";
  const lit = (state?.rooms || []).filter((room) => (room.lights || []).length);
  const on = new Set(state?.settings?.enabled_rooms || []);
  const partial = state?.enabled === false && lit.some((room) => on.has(room.id));
  const reached = lit.filter(
    (room) =>
      (!partial || on.has(room.id)) &&
      effectiveActivate(profile.room_defaults, (profile.rooms || {})[room.id]).action === action
  );
  const verb = action === "off" ? "aus" : "an";
  const values = action === "light" ? ` (${profile.room_defaults.activate_brightness_pct ?? 100} %)` : "";
  return reached.length === lit.length
    ? `Alle Lichter ${verb}${values}`
    : `Licht ${verb} in ${reached.length} von ${lit.length} Räumen${values}`;
}

/** Merge mode defaults and per-room behavior independently per category; „Aus“ goes first. */
export function effectiveRoomBehavior(defaults, rs) {
  const d = { ...DEFAULT_BEHAVIOR, ...(defaults || {}) };
  const b = { ...d, ...(rs?.behavior || {}) };
  const gMotion = categoryFlag(rs, "use_global_motion");
  const gBright = categoryFlag(rs, "use_global_brightness");
  const gSwitch = categoryFlag(rs, "use_global_switch");
  const gWindow = categoryFlag(rs, "use_global_window");
  const merged = {
    motion_enabled: gMotion ? d.motion_enabled : b.motion_enabled,
    motion_off_minutes: gMotion ? d.motion_off_minutes : b.motion_off_minutes,
    motion_off_auto: Boolean(gMotion ? d.motion_off_auto : b.motion_off_auto),
    motion_off_action: gMotion ? d.motion_off_action : b.motion_off_action,
    motion_lux_sensor: gBright ? d.motion_lux_sensor : b.motion_lux_sensor,
    motion_max_lux: gBright ? d.motion_max_lux : b.motion_max_lux,
    motion_bright_off_seconds: gBright ? d.motion_bright_off_seconds : b.motion_bright_off_seconds,
    motion_only_when_dark: gBright ? d.motion_only_when_dark : b.motion_only_when_dark,
    // Room time window wins; otherwise the global one applies (only under "Global").
    motion_time_from: rs?.motion_time_from ? rs.motion_time_from : gMotion ? d.motion_time_from : null,
    motion_time_to: rs?.motion_time_from ? rs.motion_time_to : gMotion ? d.motion_time_to : null,
    // With an own light for motion in the Grundlicht the Tagesverlauf does not apply.
    motion_daylight: Boolean(gMotion ? d.motion_daylight : b.motion_daylight) && !baseMotionLight(d, rs),
    motion_brightness_pct: (gMotion ? d.motion_brightness_pct : b.motion_brightness_pct) ?? null,
    motion_kelvin: (gMotion ? d.motion_kelvin : b.motion_kelvin) ?? null,
    motion_rgb: (gMotion ? d.motion_rgb : b.motion_rgb) ?? null,
    motion_dim_before_off: Boolean(gMotion ? d.motion_dim_before_off : b.motion_dim_before_off),
    motion_dim_percent: gMotion ? d.motion_dim_percent : b.motion_dim_percent,
    motion_dim_seconds: gMotion ? d.motion_dim_seconds : b.motion_dim_seconds,
    switch_action: gSwitch ? d.switch_action : b.switch_action,
    switch_brightness_pct: gSwitch ? d.switch_brightness_pct : b.switch_brightness_pct,
    switch_pause_minutes: gSwitch ? d.switch_pause_minutes : b.switch_pause_minutes,
    switch_quiet_minutes: gSwitch ? d.switch_quiet_minutes : b.switch_quiet_minutes,
    switch_kelvin: gSwitch ? d.switch_kelvin : b.switch_kelvin,
    window_action: gWindow ? d.window_action : b.window_action,
    window_delay_seconds: Number((gWindow ? d.window_delay_seconds : b.window_delay_seconds) || 0),
  };
  return Object.assign(merged, ...(rs?.off || []).map((flag) => OFF_BEHAVIOR[flag]));
}

export const ROOM_STATUS = {
  disabled: { label: "Raumschalter aus", cls: "badge-lock", icon: "mdi:power-off" },
  motion: { label: "Bewegungsmelder aktiv", cls: "badge-open", icon: "mdi:motion-sensor" },
  paused: { label: "Pausiert", cls: "badge-lock", icon: "mdi:pause-circle-outline" },
  window: { label: "Fenster offen", cls: "badge-lock", icon: "mdi:window-open-variant" },
  manual: { label: "Modus-Licht", cls: "badge-info", icon: "mdi:palette-outline" },
};

/** "Pausiert bis 18:42"; after "Licht aus" the end is open while somebody is seen. */
export function pausedLabel(s) {
  const until = s.paused_until
    ? ` bis ${new Date(s.paused_until * 1000).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}`
    : "";
  if (s.quiet_minutes == null) return `Pausiert${until}`;
  return `Nach „Aus“ gesperrt${until || ", noch Bewegung"}`;
}

const LABEL_CSS = "font-size:12px;font-weight:700;margin-bottom:6px;display:flex;align-items:center;gap:6px;flex-wrap:wrap;";

export function guessRoomColor(index = 0) {
  return ROOM_COLORS[Math.abs(Number(index) || 0) % ROOM_COLORS.length];
}

export function guessRoomIcon(name) {
  const n = String(name || "").toLowerCase();
  if (/automatisierung|homeassistant|robot/.test(n)) return "mdi:robot";
  if (/tv|fernseh|kino/.test(n)) return "mdi:television";
  if (/fitness|sport|gym/.test(n)) return "mdi:dumbbell";
  if (/wc|toilet/.test(n)) return "mdi:toilet";
  if (/bad|dusche/.test(n)) return "mdi:shower";
  if (/k[üu]che|essz|essen/.test(n)) return "mdi:silverware-fork-knife";
  if (/schlaf|bett|eltern/.test(n)) return "mdi:bed-outline";
  if (/ankleide|kleider/.test(n)) return "mdi:wardrobe-outline";
  if (/garderob/.test(n)) return "mdi:hanger";
  if (/dachboden|speicher/.test(n)) return "mdi:home-roof";
  if (/lager|abstell|schuppen/.test(n)) return "mdi:warehouse";
  if (/garagenhof|einfahrt|park|hof/.test(n)) return "mdi:car-multiple";
  if (/garage|carport/.test(n)) return "mdi:garage-variant";
  if (/werkstatt|keller/.test(n)) return "mdi:toolbox-outline";
  if (/b[üu]ro|arbeit|office|pc/.test(n)) return "mdi:desk";
  if (/treppe|stiege/.test(n)) return "mdi:stairs";
  if (/haus.?vorne|eingang|haust[üu]r/.test(n)) return "mdi:door-open";
  if (/flur|diele/.test(n)) return "mdi:door";
  if (/sophie|kind|spiel/.test(n)) return "mdi:human-child";
  if (/terrasse|balkon|loggia/.test(n)) return "mdi:balcony";
  if (/garten|drau[ßs]|beet/.test(n)) return "mdi:flower-outline";
  if (/hwr|wasch|hauswirt|technik/.test(n)) return "mdi:washing-machine";
  return "mdi:sofa-outline";
}

function inferKindKey(entry) {
  if (!entry) return "other";
  if (entry.kind && LIGHT_KIND_META[entry.kind]) return entry.kind;
  const eid = entry.entity_id || "";
  if (eid.startsWith("select.") || eid.startsWith("input_select.")) return "wled_preset";
  if (eid.startsWith("switch.")) return "switch";
  if (eid.startsWith("scene.")) return "scene_select";
  if (entry.is_group) return "hue_group";
  return "other";
}

function isWledPresetEntry(p) {
  if (!p) return false;
  if (p.kind === "wled_preset") return true;
  if (p.kind === "scene_select") return false;
  return /wled|_voreinstellung|_preset/i.test(p.entity_id || "");
}

/** Options for one room slot: catalog entries, entities in the room's area first. */
export function slotOptions(catalog, slot, areaId) {
  const cat = catalog || {};
  let list;
  if (slot === "lights") {
    const wledPresets = (cat.presets || []).filter(isWledPresetEntry);
    list = [...(cat.wled_devices || []), ...(cat.lights || []), ...wledPresets, ...(cat.switches || [])];
  } else if (slot === "power_switches") {
    list = (cat.switches || []).filter(
      (e) => e.platform !== "iqlight" && !(e.entity_id || "").startsWith("switch.iqlight_")
    );
  } else if (slot === "switches") list = cat.buttons || [];
  else if (slot === "motion_sensors") list = cat.motion || [];
  else if (slot === "windows") list = cat.windows || [];
  else if (slot === "lux_sensor") list = cat.lux || [];
  else list = [];
  const seen = new Set();
  const out = [];
  for (const e of list) {
    if (seen.has(e.entity_id)) continue;
    seen.add(e.entity_id);
    out.push(e);
  }
  return out.sort((a, b) => {
    const aa = areaId && a.area_id === areaId ? 0 : 1;
    const bb = areaId && b.area_id === areaId ? 0 : 1;
    if (aa !== bb) return aa - bb;
    const as = a.secondary ? 1 : 0;
    const bs = b.secondary ? 1 : 0;
    if (as !== bs) return as - bs;
    return String(a.name).localeCompare(String(b.name), "de");
  });
}

function encTrigPart(val) {
  return encodeURIComponent(String(val ?? "").trim()).replace(
    /[!~*'()]/g,
    (ch) => `%${ch.charCodeAt(0).toString(16).toUpperCase()}`
  );
}

export function encodeDeviceTrigger(domain, deviceId, trigType, subtype = "") {
  const dom = String(domain || "").trim();
  const dev = String(deviceId || "").trim();
  const ttype = String(trigType || "").trim();
  if (!dom || !dev || !ttype) return "";
  return `device_trigger.${encTrigPart(dom)}:${encTrigPart(dev)}:${encTrigPart(ttype)}:${encTrigPart(subtype)}`;
}

export function parseDeviceTriggerInput(rawText) {
  const text = String(rawText || "").trim();
  if (!text) return { error: "Bitte ein Geräte-Event oder YAML einfügen." };
  if (text.startsWith("device_trigger.")) {
    const parts = text.slice("device_trigger.".length).split(":");
    if (parts.length !== 4) return { error: "Ungültige Geräte-Event-ID." };
    try {
      const [domain, device_id, type, subtype] = parts.map((p) => decodeURIComponent(p).trim());
      if (!domain || !device_id || !type) return { error: "Ungültige Geräte-Event-ID." };
      return { id: text, domain, device_id, type, subtype };
    } catch {
      return { error: "Ungültige Geräte-Event-ID." };
    }
  }
  const fields = {};
  for (const line of text.split(/\r?\n/)) {
    const m = line.match(/^\s*(?:-\s*)?([A-Za-z0-9_]+)\s*:\s*(.*)$/);
    if (!m) continue;
    const key = m[1].trim();
    let val = m[2].trim();
    if (
      (val.startsWith('"') && val.endsWith('"')) ||
      (val.startsWith("'") && val.endsWith("'"))
    ) {
      val = val.slice(1, -1);
    }
    if (["device_id", "domain", "type", "subtype"].includes(key) && val && val !== "{}") {
      fields[key] = val;
    }
  }
  const missing = ["device_id", "domain", "type"].filter((k) => !fields[k]);
  if (missing.length) {
    return { error: `Fehlende Felder im YAML: ${missing.join(", ")}` };
  }
  const subtype = fields.subtype || "";
  return {
    id: encodeDeviceTrigger(fields.domain, fields.device_id, fields.type, subtype),
    domain: fields.domain,
    device_id: fields.device_id,
    type: fields.type,
    subtype,
  };
}

export function formatDeviceTriggerFallback(eid, catalog) {
  const s = String(eid || "");
  if (!s.startsWith("device_trigger.")) return s;
  const parts = s.slice("device_trigger.".length).split(":");
  if (parts.length !== 4) return s;
  try {
    const [, devId, trigType, subtype] = parts.map((p) => decodeURIComponent(p).trim());
    const dev = (catalog?.devices || []).find((d) => d.device_id === devId);
    const devName = dev?.name || devId;
    const suffix = subtype || trigType;
    return suffix ? `${devName} · ${suffix}` : devName;
  } catch {
    return s;
  }
}

/** Filter slot options by live search query, device kind and area toggle. */
export function filterSlotOptions(
  catalog,
  slot,
  areaId,
  { query = "", kind = "all", onlyArea = false } = {}
) {
  const q = String(query || "").trim().toLowerCase();
  return slotOptions(catalog, slot, areaId).filter((e) => {
    if (onlyArea && areaId && e.area_id !== areaId) return false;
    if (slot === "lights" && kind && kind !== "all" && inferKindKey(e) !== kind) return false;
    if (slot === "switches" && kind && kind !== "all") {
      const isEv = e.kind === "device_trigger" || String(e.entity_id || "").startsWith("device_trigger.");
      if (kind === "device_trigger" && !isEv) return false;
      if (kind === "entity" && isEv) return false;
    }
    if (q) {
      const hay = `${e.name || ""} ${e.entity_id || ""} ${e.integration || ""} ${e.platform || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

/** Fill a room's entity slots from a Home Assistant area (keeps existing entries). */
export function fillRoomFromArea(room, catalog, areaId) {
  const areaName = (catalog?.areas || []).find((a) => a.area_id === areaId)?.name || "";
  const next = {
    ...room,
    area_id: areaId,
    icon:
      !room.icon || room.icon === "mdi:sofa-outline"
        ? guessRoomIcon(room.name || areaName)
        : room.icon,
    color: room.color || ROOM_COLORS[0],
  };
  const areaWled = new Set((catalog?.wled_devices || [])
    .filter((device) => device.area_id === areaId).map((device) => device.device_id));
  for (const slot of ["lights", "switches", "motion_sensors", "windows"]) {
    const current = new Set(next[slot] || []);
    for (const e of slotOptions(catalog, slot, areaId)) {
      if (e.area_id !== areaId || e.secondary || e.kind === "device_trigger") continue;
      if (slot === "lights" && e.kind !== "wled_device" && areaWled.has(e.device_id)) continue;
      current.add(e.entity_id);
    }
    next[slot] = Array.from(current);
  }
  const groups = (catalog?.lights || []).filter((l) => l.area_id === areaId && l.is_group);
  if (groups.length) {
    // Only drop individual Hue bulbs when a Hue/light group exists; keep WLED, Shelly and Matter.
    const hueSingles = new Set(
      (catalog?.lights || [])
        .filter(
          (l) => l.area_id === areaId && !l.is_group && (!l.kind || l.kind === "hue")
        )
        .map((l) => l.entity_id)
    );
    const keep = new Set(room.lights || []);
    next.lights = next.lights.filter((eid) => !hueSingles.has(eid) || keep.has(eid));
  }
  if (!next.lux_sensor) {
    const lux = (catalog?.lux || []).find((l) => l.area_id === areaId);
    if (lux) next.lux_sensor = lux.entity_id;
  }
  return next;
}

export function emptyRoomSettings(defaults) {
  return {
    use_defaults: true,
    use_global_motion: true,
    use_global_brightness: true,
    use_global_switch: true,
    use_global_window: true,
    use_global_activate: true,
    use_global_base_light: true,
    off: [],
    behavior: { ...DEFAULT_BEHAVIOR, ...(defaults || {}) },
    on_activate: "keep",
    activate_scene: null,
    items: [],
    motion_scene: null,
    motion_off_action: null,
    motion_off_scene: null,
    switch_scene: null,
    motion_time_from: null,
    motion_time_to: null,
    sensor_overrides: {},
    motion_light_overrides: {},
    switch_overrides: {},
    window_overrides: {},
    daylight_scale: 100,
    daylight_phases: {},
    motion_targets: {},
    switch_targets: {},
    base_light: clone(EMPTY_BASE_LIGHT),
    device_lights: [],
    base_light_overrides: {},
  };
}

// Global day plan (Tagesverlauf), set by the panel before rendering.
let DAYLIGHT = { plan: null, status: null };
export function setDaylightContext(plan, status) {
  DAYLIGHT = { plan: plan || null, status: status || null };
}

/** Plan values of a phase now: sun phases follow the sun height (0 horizon … 1 highest). */
export function planPhaseValues(phase, sunFactor = null) {
  if (phase.source === "sun") {
    const f = Math.max(0, Math.min(1, Number(sunFactor) || 0));
    const lo = Number(phase.horizon_brightness_pct ?? 80);
    const kLo = Number(phase.horizon_kelvin ?? 3100);
    const mired = 1e6 / kLo + (1e6 / Number(phase.kelvin) - 1e6 / kLo) * f;
    return { bri: lo + (Number(phase.brightness_pct) - lo) * f, kelvin: Math.round(1e6 / mired) };
  }
  return { bri: Number(phase.brightness_pct), kelvin: Number(phase.kelvin) };
}

/** (brightness %, kelvin) of a phase in a room: own values win, else plan × scale. */
export function phaseRoomValues(phase, roomPhase, scale = 100, sunFactor = null) {
  const plan = planPhaseValues(phase, sunFactor);
  const bri =
    roomPhase?.brightness_pct != null
      ? Number(roomPhase.brightness_pct)
      : Math.max(1, Math.min(100, Math.round((plan.bri * Number(scale || 100)) / 100)));
  const kelvin = roomPhase?.kelvin != null ? Number(roomPhase.kelvin) : plan.kelvin;
  return { bri, kelvin };
}

function renderRoomDaylight(room, rs, cat, openSubPanels) {
  const plan = DAYLIGHT.plan;
  const rid = escapeHtml(room.id);
  if (!plan?.phases?.length) return "";
  const activeId = DAYLIGHT.status?.phase_id;
  const scale = rs.daylight_scale ?? 100;
  const phases = rs.daylight_phases || {};
  const tuned = plan.phases.filter((ph) => {
    const rp = phases[ph.id];
    return rp && (rp.brightness_pct != null || rp.kelvin != null || rp.scene || (rp.items || []).length);
  }).length;
  const key = `daylight:${room.id}`;
  const isOpen = isSubPanelOpen(openSubPanels, key, false);
  const rows = plan.phases
    .map((ph) => {
      const rp = phases[ph.id] || {};
      const v = phaseRoomValues(ph, rp, scale, DAYLIGHT.status?.sun_factor);
      const pkey = `${room.id}~${ph.id}`;
      const hasItems = (rp.items || []).length > 0;
      const itemsOpen = isSubPanelOpen(openSubPanels, `dlitems:${pkey}`, hasItems);
      return `<div class="item-row" style="flex-direction:column;align-items:stretch;gap:6px;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <b style="min-width:92px;">${escapeHtml(ph.name)}</b>
            ${ph.id === activeId ? '<span class="badge badge-open">jetzt</span>' : ""}
            <span class="item-meta">${ph.source === "sun" ? "☀ jetzt " : ""}${v.bri} % · ${v.kelvin} K${rp.scene ? ` · ${escapeHtml(nameOf(cat, rp.scene))}` : ""}</span>
            <button type="button" class="btn btn-sm" style="margin-left:auto;" data-dl-test="${rid}|${escapeHtml(ph.id)}"><ha-icon icon="mdi:play"></ha-icon> Testen</button>
          </div>
          <div class="form-grid compact">
            <label class="field">Helligkeit % (leer = ${ph.source === "sun" ? "nach Sonne" : Math.max(1, Math.round((ph.brightness_pct * scale) / 100))})
              <input type="number" min="1" max="100" value="${rp.brightness_pct ?? ""}" data-dl="${rid}|${escapeHtml(ph.id)}|brightness_pct" />
            </label>
            <label class="field">Kelvin (leer = ${ph.source === "sun" ? "nach Sonne" : ph.kelvin})
              <input type="number" min="1500" max="10000" step="100" value="${rp.kelvin ?? ""}" data-dl="${rid}|${escapeHtml(ph.id)}|kelvin" />
            </label>
            <label class="field">Eigene Szene (optional)
              ${sceneSelect(`data-dl="${rid}|${escapeHtml(ph.id)}|scene"`, cat, room, rp.scene || null, "Keine – IQLight steuert")}
            </label>
          </div>
          <button type="button" class="subpanel-toggle" data-subpanel="dlitems:${escapeHtml(pkey)}" data-default-open="${hasItems ? "1" : "0"}">
            <span>Feste Werte je Lampe (WLED-Preset, Farbe …) (${(rp.items || []).length})</span>
            <span style="margin-left:auto;">${itemsOpen ? "▴" : "▾"}</span>
          </button>
          ${itemsOpen ? renderRoomItems(room, { items: rp.items || [] }, cat, { key: pkey, capture: false, scenes: false }) : ""}
        </div>`;
    })
    .join("");
  const badge = [tuned ? `${tuned} Phase${tuned === 1 ? "" : "n"}` : "", scale !== 100 ? `${scale} %` : ""]
    .filter(Boolean)
    .join(" · ");
  return `<div style="margin-top:10px;">
      <button type="button" class="subpanel-toggle" data-subpanel="${escapeHtml(key)}" data-default-open="0">
        <span>Tagesverlauf für diesen Raum anpassen</span>
        ${badge ? `<span class="badge badge-info">${escapeHtml(badge)}</span>` : ""}
        <span style="margin-left:auto;">${isOpen ? "▴" : "▾"}</span>
      </button>
      ${
        isOpen
          ? `<div style="margin-top:6px;">
              <label class="field" style="max-width:260px;">Helligkeit gegenüber Tagesplan (%)
                <input type="number" min="10" max="200" step="5" value="${scale}" data-dl-scale="${rid}" />
              </label>
              <div class="item-meta" style="margin:4px 0 8px;">Leere Felder nutzen den Tagesplan. Lampen mit festem Wert oder in der Szene bekommen keine Tagesphase.</div>
              ${rows}
            </div>`
          : ""
      }
    </div>`;
}

/** Light that motion switched on is never switched off again. */
function staysOn(b) {
  return (b.motion_off_action || "off") === "keep" || (!b.motion_off_auto && !(b.motion_off_minutes > 0));
}

/** "3 min" or "automatisch", "" if the light stays on. */
function offTimeText(b) {
  if (staysOn(b)) return "";
  return b.motion_off_auto ? "automatisch" : `${b.motion_off_minutes} min`;
}

/** Short German sentence describing what a mode does in a room. */
export function behaviorSummary(behavior) {
  const b = { ...DEFAULT_BEHAVIOR, ...(behavior || {}) };
  const parts = [];
  if (b.motion_enabled) {
    const offAction = b.motion_off_action || "off";
    const after = b.motion_off_auto ? "automatischer Zeit" : `${b.motion_off_minutes} min`;
    let offLabel;
    if (staysOn(b)) offLabel = "bleibt an";
    else if (offAction === "scene") offLabel = `Szene nach ${after}`;
    else if (offAction === "restore") offLabel = `Modus-Licht nach ${after}`;
    else offLabel = `aus nach ${after}${b.motion_dim_before_off ? " (vorher abdunkeln)" : ""}`;
    const extras = [offLabel];
    if (b.motion_only_when_dark) extras.push("nur dunkel");
    if (b.motion_time_from && b.motion_time_to) {
      extras.push(`${b.motion_time_from}–${b.motion_time_to}`);
    }
    parts.push(`Bewegung an (${extras.join(", ")})`);
  } else {
    parts.push("Bewegung aus");
  }
  const sw = SWITCH_ACTIONS.find(([k]) => k === b.switch_action);
  parts.push(`Schalter: ${sw ? sw[1].split(" (")[0] : b.switch_action}`);
  parts.push(...switchPauseParts(b));
  if (b.window_action !== "normal") {
    const w = WINDOW_ACTIONS.find(([k]) => k === b.window_action);
    parts.push(`Fenster: ${w ? w[1] : b.window_action}`);
  }
  return parts.join(" · ");
}

export function findEntry(catalog, eid) {
  const cat = catalog || {};
  for (const key of ["lights", "wled_devices", "presets", "switches", "buttons", "motion", "windows", "lux", "scenes", "condition_entities", "device_states", "power_sensors"]) {
    const hit = (cat[key] || []).find((e) => e.entity_id === eid);
    if (hit) return hit;
  }
  return null;
}

export function nameOf(catalog, eid) {
  const hit = findEntry(catalog, eid)?.name;
  if (hit) return hit;
  if (String(eid || "").startsWith("device_trigger.")) {
    return formatDeviceTriggerFallback(eid, catalog);
  }
  return eid;
}

export function kindTagHtml(entryOrEid, catalog) {
  const entry = typeof entryOrEid === "string" ? findEntry(catalog, entryOrEid) || { entity_id: entryOrEid } : entryOrEid;
  const meta = roomKindMeta(entry);
  return `<span class="kind-tag" style="--kc:${meta.color}">${escapeHtml(meta.label)}</span>`;
}

function roomKindSummaryBadges(room, catalog) {
  const counts = new Map();
  for (const eid of room.lights || []) {
    const entry = findEntry(catalog, eid) || { entity_id: eid };
    const meta = roomKindMeta(entry);
    counts.set(meta.label, { color: meta.color, count: (counts.get(meta.label)?.count || 0) + 1 });
  }
  const powerCount = (room.power_switches || []).length;
  if (powerCount > 0) {
    const pm = LIGHT_KIND_META.power_switch;
    counts.set(pm.label, { color: pm.color, count: powerCount });
  }
  if (!counts.size) return "";
  return `<div class="chips">${Array.from(counts.entries())
    .map(
      ([label, info]) =>
        `<span class="kind-tag" style="--kc:${info.color}">${escapeHtml(label)} · ${info.count}</span>`
    )
    .join("")}</div>`;
}

export function options(list, value) {
  return list
    .map(
      ([k, label]) =>
        `<option value="${escapeHtml(k)}" ${value === k ? "selected" : ""}>${escapeHtml(label)}</option>`
    )
    .join("");
}

export function slotOptionsScenes(catalog, room) {
  const areaId = typeof room === "string" ? room : room?.area_id;
  const roomName = typeof room === "object" && room?.name ? room.name.trim().toLowerCase() : "";
  const isMatch = (s) =>
    Boolean(
      (areaId && s.area_id === areaId) ||
        (roomName && String(s.group_name || "").trim().toLowerCase() === roomName)
    );
  return [...(catalog?.scenes || [])]
    .map((s) => ({ ...s, _match: isMatch(s) }))
    .sort((a, b) => {
      if (a._match !== b._match) return a._match ? -1 : 1;
      return String(a.name).localeCompare(String(b.name), "de");
    });
}

/** Scenes that contain nothing but this lamp, so it can have one of its own. The same rule as
 *  `_scene_fits` in room_engine.py. Hue scenes only name their Hue room or zone. */
export function scenesOfLamp(catalog, id) {
  const clean = (name) => String(name || "").trim().toLowerCase();
  const lights = catalog?.lights || [];
  const lamp = lights.find((l) => l.entity_id === id);
  const inside = new Set([id, ...(lamp?.members || [])]);
  const fits = (members) => members?.length > 0 && members.every((m) => inside.has(m));
  const groups = new Set(
    lights
      .filter((l) => l.kind === "hue_group" && (l.entity_id === id || fits(l.members)))
      .map((l) => clean(l.name))
  );
  return slotOptionsScenes(catalog, null).filter((s) =>
    s.members?.length ? fits(s.members) : s.group_name && groups.has(clean(s.group_name))
  );
}

function sceneSelect(attr, catalog, room, value, emptyLabel) {
  // Only the room's own scenes (area or Hue room); all scenes only if none match.
  const all = slotOptionsScenes(catalog, room);
  const own = all.filter((s) => s._match);
  const scenes = own.length ? own : all;
  return `<select ${attr}>
    <option value="">${escapeHtml(emptyLabel)}</option>
    ${scenes
      .map(
        (s) =>
          `<option value="${escapeHtml(s.entity_id)}" ${value === s.entity_id ? "selected" : ""}>${escapeHtml(s.name)}</option>`
      )
      .join("")}
    ${
      value && !scenes.some((s) => s.entity_id === value)
        ? `<option value="${escapeHtml(value)}" selected>${escapeHtml(all.find((s) => s.entity_id === value)?.name || value)}</option>`
        : ""
    }
  </select>`;
}

function getSlotFilter(panel, slotKey) {
  panel._roomSlotFilters = panel._roomSlotFilters || {};
  if (!panel._roomSlotFilters[slotKey]) {
    panel._roomSlotFilters[slotKey] = { query: "", kind: "all", onlyArea: false };
  }
  return panel._roomSlotFilters[slotKey];
}

export function buildSlotSelectOptionsHtml(cat, slotKey, areaId, selected, filter) {
  const selectedSet = new Set(selected || []);
  const opts = filterSlotOptions(cat, slotKey, areaId, filter).filter(
    (e) => !selectedSet.has(e.entity_id)
  );
  const head = `<option value="">${opts.length ? "Gerät auswählen" : "Keine Treffer"}</option>`;
  const body = opts
    .slice(0, 300)
    .map((e) => {
      const prefix =
        slotKey === "lights" ? `[${roomKindMeta(e).label}] ` : "";
      const areaMark = areaId && e.area_id === areaId ? "★ " : "";
      const via = e.integration ? ` · ${e.integration}` : "";
      const entity = isWledDevice(e.entity_id) ? "" : ` (${escapeHtml(e.entity_id)})`;
      return `<option value="${escapeHtml(e.entity_id)}">${areaMark}${escapeHtml(prefix + e.name + via)}${entity}</option>`;
    })
    .join("");
  return head + body;
}

/* ------------------------------------------------------------------ rooms tab */

// After the editor or rules drawer closes, jump back to the room's card (or
// the top of the list for a room that has no card yet).
/** Room card body of an Automatisierungsraum: each automation with its modes. */
export function automationRoomSummary(room, cat, profiles = []) {
  const entries = Object.entries(room.automations || {});
  if (!entries.length) return `<div class="item-meta" style="margin-top:8px;">Noch keine Automatisierung verknüpft.</div>`;
  return `<div class="room-automation-list" style="display:flex;flex-direction:column;gap:4px;margin-top:8px;">
    ${entries
      .map(([eid, modes]) => {
        const st = (cat.automations || []).find((a) => a.entity_id === eid);
        const names = profiles.filter((p) => modes.includes(p.id)).map((p) => p.name);
        return `<div class="item-meta" title="${escapeHtml(eid)}"><ha-icon icon="mdi:robot-outline" style="--mdc-icon-size:14px;"></ha-icon>
          <b>${escapeHtml(st?.name || eid)}</b> · ${names.length ? escapeHtml(names.join(", ")) : "in keinem Modus"}</div>`;
      })
      .join("")}
  </div>`;
}

function roomCardSelector(roomId) {
  return roomId && /^[\w-]+$/.test(roomId) ? `[data-room-card="${roomId}"]` : "#rooms-list";
}

// Rules of single devices per category, they only exist under "Eigene". Not among them:
// `motion_light_overrides`, the exceptions for single lamps, they also work under "Global".
const OVERRIDE_KEYS = {
  use_global_motion: ["sensor_overrides"],
  use_global_switch: ["switch_overrides"],
  use_global_window: ["window_overrides"],
};

/** Number of device rules of one kind that actually change something. */
export function countActiveOverrides(key, rs) {
  const map = rs?.[key] || {};
  const check =
    key === "sensor_overrides"
      ? (ov) => hasActiveSensorOverride(ov, rs)
      : key === "switch_overrides"
        ? hasActiveSwitchOverride
        : hasActiveWindowOverride;
  return Object.values(map).filter(check).length;
}

export function hasActiveSensorOverride(ov, rs) {
  if (!ov || typeof ov !== "object") return false;
  return Boolean(
    ov.enabled === false ||
      (ov.scene && ov.scene !== rs?.motion_scene) ||
      ov.off_minutes != null ||
      ov.off_action != null ||
      ov.off_scene != null ||
      ov.max_lux != null ||
      ov.only_when_dark != null
  );
}

export function hasActiveSwitchOverride(ov) {
  if (!ov || typeof ov !== "object") return false;
  return Boolean(
    ov.enabled === false ||
      ov.action ||
      ov.relay_action ||
      Object.keys(ov.wled_actions || {}).length ||
      ov.scene ||
      ov.brightness_pct != null ||
      ov.pause_minutes != null ||
      ov.quiet_minutes != null ||
      ov.kelvin != null
  );
}

export function hasActiveWindowOverride(ov) {
  return Boolean(
    ov && typeof ov === "object" && (ov.action || ov.scene || (ov.delay_seconds ?? null) !== null)
  );
}

export function isSubPanelOpen(openSubPanels, key, defaultOpen = false) {
  if (!openSubPanels) return defaultOpen;
  if (openSubPanels.has(`${key}:open`)) return true;
  if (openSubPanels.has(`${key}:closed`)) return false;
  return defaultOpen;
}

/** Key of a settings card; `scope`: room id or "default", `part`: its Global/Eigene flag. */
const cardKey = (scope, part) => `card:${scope}:${part}`;

/** A settings card that is folded until it is opened, so a room fits on one screen. Folded it
 *  only shows its title line. `info`: short text for what is set, only while it is folded.
 *  `badges` always show, as HTML or `(open) => HTML`. Without `openSubPanels` everything is shown. */
export function renderFoldCard({ scope, part, openSubPanels, icon, label, badges = "", info = "", right = "", attrs = "" }, body) {
  const key = cardKey(scope, part);
  const open = !openSubPanels || isSubPanelOpen(openSubPanels, key);
  const toggle = `data-subpanel="${escapeHtml(key)}" data-default-open="0"`;
  return `<div class="sub-card fold-card" ${attrs}>
      <div class="fold-head">
        <button type="button" class="fold-toggle" ${toggle} aria-expanded="${open}">
          <ha-icon icon="${icon}" style="--mdc-icon-size:17px;"></ha-icon>
          <span class="fold-title">${label}${typeof badges === "function" ? badges(open) : badges}${open || !info ? "" : `<span class="badge badge-info">${escapeHtml(info)}</span>`}</span>
        </button>
        ${right}
        <button type="button" class="fold-arrow" ${toggle} tabindex="-1" aria-hidden="true"><ha-icon icon="mdi:chevron-${open ? "up" : "down"}"></ha-icon></button>
      </div>
      ${open ? body : ""}
    </div>`;
}

/** Badge of a card „Bewegungsmelder“, folded with the time until the light goes off. */
const motionBadge = (b) => (open) => {
  if (!b.motion_enabled) return `<span class="badge badge-lock">Aus</span>`;
  const time = open ? "" : ` · ${staysOn(b) ? "bleibt an" : offTimeText(b)}`;
  return `<span class="badge badge-open">Aktiv${escapeHtml(time)}</span>`;
};

/** Folded card „Helligkeit“: the lux limit, or darkness-only. */
function brightnessInfo(b, hasSensor = true) {
  if (b.motion_only_when_dark) return "Nur dunkel";
  if (b.motion_max_lux != null) return hasSensor ? `Unter ${b.motion_max_lux} lx` : "Sensor fehlt";
  return "Immer";
}

const confirmDiscard = () =>
  window.confirm("Du hast ungespeicherte Änderungen. Wirklich verwerfen?");

function confirmDiscardIfDirty(panel, flag) {
  return !panel[flag] || confirmDiscard();
}

/** Has the open room editor anything that is not saved yet? */
export function roomEditorDirty(panel) {
  const room = panel._editRoom;
  if (!room) return false;
  return (
    JSON.stringify(room) !== JSON.stringify(draftBase(room)) ||
    Object.values(panel._targetDrafts || {}).some((draft) => draft.changed) ||
    lampMatchChanged(panel, room)
  );
}

export function closeRoomEditor(panel) {
  if (!panel._editRoom) return;
  dropLampMatch(panel, panel._editRoom);
  panel._editRoom = null;
  panel._targetDrafts = null;
  panel._targetMode = null;
}

function showDirtyBadges(root, badgeKey) {
  root?.querySelectorAll(`[data-dirty-badge="${badgeKey}"]`).forEach((el) => {
    el.style.display = "";
  });
}

function brightOffSummary(b) {
  return b.motion_bright_off_seconds === 0
    ? `Aus sofort über ${b.motion_max_lux} lx`
    : `Aus nach ${b.motion_bright_off_seconds} s über ${b.motion_max_lux} lx`;
}

function renderBrightOffField(rid, b) {
  return `<label class="field">Über dem Lux-Grenzwert ausschalten nach (Sekunden)
    <input type="number" min="0" max="43200" step="1" value="${b.motion_bright_off_seconds ?? ""}"
      placeholder="Leer = deaktiviert" data-rb="${escapeHtml(rid)}|motion_bright_off_seconds" />
    <span class="item-meta">Nutzt denselben Sensor und Grenzwert. 0 = sofort.</span>
  </label>`;
}

function globalDefaultsSummary(defaults, cat, profile) {
  const d = { ...DEFAULT_BEHAVIOR, ...(defaults || {}) };
  const parts = [`Start: ${activateSummary(d.activate_action, d)}`, behaviorSummary(d)];
  const base = baseLight(profile);
  if (base.enabled) parts.push(`Grundlicht: ${baseSummary(base, cat)}`);
  if (d.motion_enabled) {
    if (d.motion_lux_sensor) {
      parts.push(`Sensor: ${nameOf(cat, d.motion_lux_sensor)}`);
    }
    if (d.motion_max_lux != null) {
      parts.push(`< ${d.motion_max_lux} lx`);
      if (d.motion_bright_off_seconds != null) parts.push(brightOffSummary(d));
    }
  }
  return parts.join(" · ");
}

function renderRoomsGlobalCard(panel) {
  const st = panel._state || {};
  const profiles = st.profiles || [];
  if (!profiles.length) return "";
  const cat = panel._catalog || {};
  const modeId = panel._roomsGlobalModeId || st.active_profile_id || profiles[0].id;
  const prof = profiles.find((x) => x.id === modeId) || profiles[0];
  panel._roomsGlobalModeId = prof.id;
  const isOpen = Boolean(panel._roomsGlobalOpen);
  if (isOpen && (!panel._roomsGlobalDraft || panel._roomsGlobalDraft.id !== prof.id)) {
    panel._roomsGlobalDraft = openDraft(prof);
  }
  const defaults = {
    ...DEFAULT_BEHAVIOR,
    ...((isOpen ? panel._roomsGlobalDraft?.room_defaults : prof.room_defaults) || {}),
  };
  const dirty = Boolean(panel._roomsGlobalDirty);
  return `
    <div class="section" id="rooms-global-defaults">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">
        <div>
          <h2 style="margin:0;display:flex;align-items:center;gap:6px;">
            <ha-icon icon="mdi:earth" style="--mdc-icon-size:18px;"></ha-icon>
            Globale Vorgaben je Lichtmodus
          </h2>
          <div class="item-meta" style="margin-top:2px;">Gelten für alle Räume, bei denen die jeweilige Kategorie auf „Global“ steht.</div>
        </div>
        <button type="button" class="btn ${isOpen ? "" : "btn-primary"}" id="btn-rg-toggle">
          <ha-icon icon="${isOpen ? "mdi:chevron-up" : "mdi:tune"}"></ha-icon>
          ${isOpen ? "Schließen" : "Vorgaben bearbeiten"}
        </button>
      </div>
      <div class="mode-pills">
        ${profiles
          .map(
            (p) =>
              `<button type="button" class="chip ${p.id === prof.id ? "selected" : ""}" aria-pressed="${p.id === prof.id}" data-rg-mode="${escapeHtml(p.id)}"><ha-icon icon="${escapeHtml(p.icon)}" style="--mdc-icon-size:15px;"></ha-icon> ${escapeHtml(p.name)}</button>`
          )
          .join("")}
      </div>
      ${
        isOpen
          ? `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:12px;">
              <button type="button" class="btn btn-primary" id="btn-rg-save"><ha-icon icon="mdi:content-save"></ha-icon> Globale Vorgaben speichern</button>
              <span class="badge badge-lock" data-dirty-badge="rg" style="${dirty ? "" : "display:none;"}">Ungespeichert</span>
              <button type="button" class="btn" id="btn-rg-close">Schließen</button>
            </div>
            <div id="rg-form" style="margin-top:8px;">
              ${renderGlobalDefaultsForm(defaults, cat, st.rooms || [], GLOBAL_TAB, roomsWithOwnActivate(prof, st.rooms), globalBaseCard(panel, panel._roomsGlobalDraft), roomsWithFixedTime(panel._roomsGlobalDraft, st.rooms), panel._openSubPanels)}
            </div>
            <div class="drawer-footer">
              <button type="button" class="btn btn-primary" data-rg-save="1"><ha-icon icon="mdi:content-save"></ha-icon> Globale Vorgaben speichern</button>
              <span class="badge badge-lock" data-dirty-badge="rg" style="${dirty ? "" : "display:none;"}">Ungespeichert</span>
              <button type="button" class="btn" data-rg-close="1">Schließen</button>
            </div>`
          : `<div class="global-hint" style="margin-top:10px;margin-bottom:0;">
              <span><b>${escapeHtml(prof.name)}:</b> ${escapeHtml(globalDefaultsSummary(defaults, cat, prof))}</span>
            </div>`
      }
    </div>`;
}

function displayRoomEditor(room, state, catalog) {
  return `<section class="targets">
    <h3>Anzeigeraum je Leuchte</h3>
    <p>Hier legst du fest, wo IQLight und die verbundenen Apps das Licht anzeigen.
      Die Steuerung bleibt in „${escapeHtml(room.name)}“. Jede Auswahl wird sofort gespeichert.</p>
    ${targetLights(room).map((light) => {
      const current = state.display_rooms?.[light] || "";
      return `<label class="field">${targetLabel(catalog, light)}
        <select data-display-light="${escapeHtml(light)}" data-expected="${escapeHtml(current)}">
          <option value="">Automatisch · ${escapeHtml(room.name)}</option>
          ${state.rooms.filter((dest) => dest.id !== room.id || dest.id === current)
            .map((dest) => `<option value="${escapeHtml(dest.id)}" ${dest.id === current ? "selected" : ""}>${escapeHtml(dest.name)}</option>`).join("")}
        </select>
      </label>`;
    }).join("")}
    <button class="btn btn-sm" type="button" data-display-edit="">Schließen</button>
  </section>`;
}

export function renderRoomsTab(panel) {
  const st = panel._state;
  const rooms = st.rooms || [];
  const status = st.room_status || {};
  const cat = panel._catalog || {};
  const areaName = (id) => (cat.areas || []).find((a) => a.area_id === id)?.name;
  const activeProfile = (st.profiles || []).find((p) => p.id === st.active_profile_id);

  const editor = panel._editRoom ? renderRoomEditor(panel) : "";
  const rulesDrawer = panel._roomRulesId ? renderRoomRulesDrawer(panel) : "";
  // Keep the global card while rules are open: removing content above the
  // list would shift the tapped room card (the "jumping" on phones).
  const globalCard = !panel._editRoom ? renderRoomsGlobalCard(panel) : "";
  const unusedAreas = (cat.areas || []).filter((a) => !rooms.some((r) => r.area_id === a.area_id));

  if (panel._roomSort) {
    const sort = panel._roomSort;
    const names = new Map(rooms.map((room) => [room.id, room]));
    const selected = names.get(sort.selected);
    return `<section class="section" id="rooms-sort">
      <h2>Räume sortieren</h2>
      <p class="card-desc">${selected ? `„${escapeHtml(selected.name)}“ ausgewählt. Tippe auf die gewünschte Position.` : "Tippe auf einen Raum und anschließend auf die gewünschte Position."}</p>
      <div class="sort-list">${sort.ids.map((id, i) => {
        const room = names.get(id);
        if (!room) return "";
        return `${selected && id !== sort.selected ? `<button class="sort-insert" data-sort-before="${escapeHtml(id)}" ${sort.saving ? "disabled" : ""}>Hier einfügen</button>` : ""}
          <button class="sort-room ${id === sort.selected ? "selected" : ""}" data-sort-select="${escapeHtml(id)}" aria-pressed="${id === sort.selected}" ${sort.saving ? "disabled" : ""}>
            <span class="sort-number">${i + 1}</span><ha-icon icon="${escapeHtml(room.icon || "mdi:sofa-outline")}"></ha-icon>
            <span>${escapeHtml(room.name)}</span><ha-icon class="sort-grip" icon="mdi:drag-vertical"></ha-icon>
          </button>`;
      }).join("")}${selected ? `<button class="sort-insert" data-sort-end ${sort.saving ? "disabled" : ""}>Am Ende einfügen</button>` : ""}</div>
      <div class="drawer-footer"><button class="btn btn-primary" id="sort-save" ${sort.saving ? "disabled" : ""}><ha-icon icon="mdi:content-save-outline"></ha-icon> Reihenfolge speichern</button>
      <button class="btn" id="sort-cancel" ${sort.saving ? "disabled" : ""}>Abbrechen</button></div>
    </section>`;
  }

  return `
    ${editor}
    ${globalCard}
    <div id="rooms-list" class="room-overview">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">
        <h2 style="margin:0;">Räume (${rooms.length})</h2>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          ${rooms.length > 1 ? '<button class="btn" id="btn-room-sort"><ha-icon icon="mdi:sort-variant"></ha-icon> Räume sortieren</button>' : ""}
          ${
            unusedAreas.length
              ? `<button class="btn" id="btn-room-import"><ha-icon icon="mdi:home-import-outline"></ha-icon> Aus HA-Bereichen anlegen (${unusedAreas.length})</button>`
              : ""
          }
          <button class="btn btn-primary" id="btn-room-new"><ha-icon icon="mdi:plus"></ha-icon> Raum hinzufügen</button>
        </div>
      </div>
      <div class="item-meta" style="margin-top:6px;">
        ${rooms.length ? "Über „Modus-Regeln“ legst du fest, wie ein Raum auf Bewegung, Schalter und Fenster reagiert. Zum Sortieren das Raumsymbol anfassen und an die neue Stelle ziehen." : "Lege deinen ersten Raum an und ordne ihm Lichter, Taster und Sensoren zu."}
      </div>
      ${
        (cat.combined_candidates || []).length
          ? `<div class="global-hint" style="margin-top:10px;margin-bottom:0;border:1px solid rgba(20,184,166,0.35);background:rgba(20,184,166,0.1);">
              <span><b>${cat.combined_candidates.length} Shelly-/Kanal-Paare</b> als Kombi-Leuchte (Helligkeit + Kelvin) erkannt.</span>
              <button type="button" class="btn btn-sm btn-primary" id="btn-goto-combined">Zu Kombi-Leuchten</button>
            </div>`
          : ""
      }
    </div>
    <div class="grid">
      ${rooms
        .map((room) => {
          const s = status[room.id] || {};
          const displayOn = s.display_lights_on?.length ?? s.lights_on;
          const meta = ROOM_STATUS[s.status] || ROOM_STATUS.motion;
          const color = room.color || "#3b82f6";
          const hideDisabledBadge = st.enabled === false && !s.room_switch && s.status === "disabled";
          return `
          <div class="card room-card" data-room-card="${escapeHtml(room.id)}" style="--accent:${escapeHtml(color)};">
            <div class="card-head">
              <div class="card-title-row">
                <div class="iq-icon card-drag ${displayOn ? "lit" : ""}" title="Zum Verschieben ziehen" aria-label="${escapeHtml(room.name)} verschieben">
                  <ha-icon icon="${escapeHtml(room.icon)}"></ha-icon>
                </div>
                <div>
                  <div class="card-name">${escapeHtml(room.name)}</div>
                  <div class="item-meta">${room.automation_room ? `Automatisierungsraum · ${Object.keys(room.automations || {}).length} Automatisierungen` : `${escapeHtml(areaName(room.area_id) || "kein HA-Bereich")}`}${!room.automation_room || s.display_groups ? ` · Licht ${displayOn ? "an" : "aus"}` : ""}${s.motion ? " · Bewegung" : ""}</div>
                </div>
              </div>
              <details class="more" data-menu-id="${escapeHtml(room.id)}">
                <summary aria-label="Aktionen für ${escapeHtml(room.name)}" title="Raum verwalten"><ha-icon icon="mdi:dots-horizontal"></ha-icon></summary>
                <div class="more-actions">
                  <button class="btn" data-room-edit="${escapeHtml(room.id)}"><ha-icon icon="mdi:pencil-outline"></ha-icon> Bearbeiten</button>
                  ${targetLights(room).length && panel._hass?.user?.is_admin
                    ? `<button class="btn" type="button" data-display-edit="${escapeHtml(room.id)}"><ha-icon icon="mdi:map-marker-outline"></ha-icon> Anzeigeraum je Leuchte</button>` : ""}
                  <button class="btn btn-danger" data-room-del="${escapeHtml(room.id)}"><ha-icon icon="mdi:delete-outline"></ha-icon> Löschen</button>
                </div>
              </details>
            </div>
            ${panel._displayEdit === room.id && panel._hass?.user?.is_admin ? displayRoomEditor(room, st, cat) : ""}
            <div class="room-status">
                ${
                  st.enabled === false
                    ? `<button class="room-switch ${s.room_switch ? "on" : "off"}" data-room-switch="${escapeHtml(room.id)}" data-on="${s.room_switch ? "1" : "0"}" aria-pressed="${Boolean(s.room_switch)}" title="Raumschalter (nur bei Hauptschalter AUS)">
                        <ha-icon icon="${s.room_switch ? "mdi:power" : "mdi:power-off"}" style="--mdc-icon-size:14px;"></ha-icon>
                        Raumschalter ${s.room_switch ? "AN" : "AUS"}
                      </button>`
                    : ""
                }
                ${
                  room.automation_room
                    ? st.enabled !== false || s.room_switch
                      ? `<span class="badge badge-open"><ha-icon icon="mdi:robot" style="--mdc-icon-size:14px;"></ha-icon> Automatisierungen schalten aktiv</span>`
                      : `<span class="badge badge-lock"><ha-icon icon="mdi:robot-off" style="--mdc-icon-size:14px;"></ha-icon> Automatisierungen schalten aus</span>`
                    : hideDisabledBadge
                    ? ""
                    : `<span class="badge ${meta.cls}"><ha-icon icon="${meta.icon}" style="--mdc-icon-size:14px;"></ha-icon> ${escapeHtml(s.status === "paused" ? pausedLabel(s) : meta.label)}</span>`
                }
                ${
                  (s.pending_entities || []).length
                    ? `<span class="badge badge-info" title="${escapeHtml(s.pending_entities.join(", "))}"><ha-icon icon="mdi:progress-clock" style="--mdc-icon-size:14px;"></ha-icon> Warte auf ${s.pending_entities.length} ${s.pending_entities.length === 1 ? "Gerät" : "Geräte"}</span>`
                    : ""
                }
              ${s.partially_paused ? '<span class="badge badge-lock">Teilweise pausiert</span>' : ""}
              ${renderBaseStatus(s)}
              ${renderDeviceStatus(s)}
              ${renderPowerStatus(room, s, cat)}
              ${room.automation_room ? "" : roomKindSummaryBadges(room, cat)}
            </div>
            ${room.automation_room ? automationRoomSummary(room, cat, st.profiles || []) : `<div class="room-slots">
              ${ROOM_SLOTS.map(
                (slot) => `
                <div class="room-slot">
                  <ha-icon icon="${slot.icon}" style="--mdc-icon-size:16px;"></ha-icon>
                  <span>${slot.key === "motion_sensors" ? "Bewegung" : slot.shortLabel}</span>
                  <b>${(room[slot.key] || []).length}</b>
                </div>`
              ).join("")}
              <div class="room-slot">
                <ha-icon icon="mdi:brightness-6" style="--mdc-icon-size:16px;"></ha-icon>
                <span>Helligkeit</span>
                <b>${room.lux_sensor ? 1 : 0}</b>
              </div>
            </div>`}
            ${
              s.last_event
                ? `<div class="item-meta" style="margin-top:8px;">${escapeHtml(s.last_event)} · ${formatTimestamp(s.last_event_at)}</div>`
                : ""
            }
            ${room.automation_room ? "" : renderRoomRuleSources(activeProfile, room, cat)}
            <div class="card-actions">
              ${room.automation_room
                ? `<button class="btn btn-sm btn-primary" data-room-edit="${escapeHtml(room.id)}"><ha-icon icon="mdi:robot"></ha-icon> Automatisierungen</button>`
                : `<button class="btn btn-sm btn-primary" data-room-rules="${escapeHtml(room.id)}"><ha-icon icon="mdi:tune"></ha-icon> Modus-Regeln</button>`}
              ${
                room.automation_room
                  ? ""
                  : s.status === "paused" || s.partially_paused
                  ? `<button class="btn btn-sm" data-room-resume="${escapeHtml(room.id)}"><ha-icon icon="mdi:play"></ha-icon> Fortsetzen</button>`
                  : s.status === "motion"
                    ? `<button class="btn btn-sm" title="Bewegungsmelder 30 Minuten pausieren" data-room-pause="${escapeHtml(room.id)}"><ha-icon icon="mdi:pause"></ha-icon> 30 min</button>`
                    : ""
              }
            </div>
          </div>${room.id === panel._roomRulesId ? `<div class="room-rules-slot">${rulesDrawer}</div>` : ""}`;
        })
        .join("")}
    </div>
  `;
}

const TARGET_INPUTS = [
  ["motion_sensors", "motion_targets", "Bewegungsmelder", "mdi:motion-sensor"],
  ["switches", "switch_targets", "Lichtschalter / Taster", "mdi:light-switch"],
];

/** Sensors and switches whose lamps this mode assigns differently than the room does. */
function ownTargetCount(room, rs) {
  if (!targetLights(room).length) return 0;
  return TARGET_INPUTS.reduce(
    (n, [slot, key]) => n + (room[slot] || []).filter((id) => rs?.[key]?.[id] !== undefined).length,
    0
  );
}

export function targetLights(room) {
  return (room.lights || []).filter(
    (id) => /^(light|switch|wled_device)\./.test(id) && !room.power_switches?.includes(id)
  );
}

export function isRelayTarget(cat, id) {
  return id.startsWith("switch.") ||
    (findEntry(cat, id)?.supported_color_modes || []).join() === "onoff";
}

const isWledDevice = (id) => id.startsWith("wled_device.");

/** True when every light of the room only switches on/off (relays, onoff lights). */
export function roomOnlyRelays(room, cat) {
  const ids = targetLights(room);
  return ids.length > 0 && ids.every((id) => isRelayTarget(cat || {}, id));
}

const RELAY_HINT = `<div class="item-meta" style="margin:4px 0 8px;"><ha-icon icon="mdi:electric-switch" style="--mdc-icon-size:15px;"></ha-icon> Nur Relais (an/aus) im Raum: Helligkeit, Farbe, Tagesverlauf und Abdunkeln entfallen.</div>`;

function targetLabel(cat, id) {
  const type = isWledDevice(id) ? "WLED-Gerät" : isRelayTarget(cat, id) ? "Relais" : "Leuchte";
  return escapeHtml(`${nameOf(cat, id)} · ${type}`);
}

// Leuchtenzuordnung je Modus: per input "Wie im Raum" (key missing), "all" or a list.
function modeTargetSelection(room, rs, key, id) {
  const own = rs?.[key]?.[id];
  if (own === undefined) return { own: false, selected: room[key]?.[id] };
  return { own: true, selected: own === "all" ? undefined : own };
}

/** Rows "Wie im Raum / Alle im Raum / einzelne Leuchten" for one mode's own assignment. */
function modeTargetRows(room, rs, cat, attr, refPrefix) {
  const lights = targetLights(room);
  const names = (selected) => {
    if (!selected) return "Alle im Raum";
    const picked = lights.filter((e) => selected.includes(e)).map((e) => nameOf(cat, e));
    return picked.join(", ") || "Keine Leuchte";
  };
  return TARGET_INPUTS.map(([slot, tkey, label, icon]) => {
    if (!room[slot]?.length) return "";
    return `<h4><ha-icon icon="${icon}"></ha-icon> ${label}</h4>
      ${room[slot].map((id) => {
        const { own, selected } = modeTargetSelection(room, rs, tkey, id);
        const source = escapeHtml(nameOf(cat, id));
        const ref = `${escapeHtml(refPrefix)}|${tkey}|${escapeHtml(id)}`;
        const count = lights.filter((e) => selected?.includes(e)).length;
        return `<div class="target-row" role="group" aria-label="${source}">
          <div class="target-source" title="${escapeHtml(id)}">${source}
            <span class="item-meta">${own ? targetCount(selected, count, lights.length) : `Wie im Raum: ${escapeHtml(names(room[tkey]?.[id]))}`}</span>
          </div>
          <div class="chips">
            <button type="button" class="target-choice" ${attr}="${ref}|" aria-pressed="${!own}">
              <ha-icon icon="mdi:home-outline"></ha-icon> Wie im Raum
            </button>
            <button type="button" class="target-choice" ${attr}="${ref}|*" aria-pressed="${own && !selected}">
              <ha-icon icon="mdi:lightbulb-group-outline"></ha-icon> Alle im Raum
            </button>
            ${lights.map((eid) => `<button type="button" class="target-choice" ${attr}="${ref}|${escapeHtml(eid)}"
                aria-pressed="${own && !!selected?.includes(eid)}" title="${escapeHtml(eid)}">
                <ha-icon icon="mdi:check"></ha-icon><ha-icon icon="mdi:plus"></ha-icon>
                ${targetLabel(cat, eid)}
              </button>`).join("")}
          </div>
        </div>`;
      }).join("")}`;
  }).join("");
}

export function renderModeTargets(room, rs, cat, openSubPanels = null) {
  const lights = targetLights(room);
  if (!lights.length || !TARGET_INPUTS.some(([slot]) => room[slot]?.length)) return "";
  const names = (selected) => {
    if (!selected) return "Alle im Raum";
    const picked = lights.filter((e) => selected.includes(e)).map((e) => nameOf(cat, e));
    return picked.join(", ") || "Keine Leuchte";
  };
  const ownCount = ownTargetCount(room, rs);
  const key = `targets:${room.id}`;
  const isOpen = isSubPanelOpen(openSubPanels, key, false);
  const summary = TARGET_INPUTS.flatMap(([slot, tkey, , icon]) =>
    (room[slot] || []).filter((id) => room[tkey]?.[id] || rs?.[tkey]?.[id] !== undefined).map((id) => {
      const { own, selected } = modeTargetSelection(room, rs, tkey, id);
      return `<div><ha-icon icon="${icon}"></ha-icon> <b>${escapeHtml(nameOf(cat, id))}</b>
        → ${escapeHtml(names(selected))}${own ? ` <span class="badge badge-info">nur in diesem Modus</span>` : ""}</div>`;
    })
  );
  const rows = modeTargetRows(room, rs, cat, "data-mrt", room.id);
  return `<div class="target-summary targets mode-targets">
    <button type="button" class="subpanel-toggle" data-subpanel="${escapeHtml(key)}" data-default-open="0">
      <span><strong>Leuchtenzuordnung</strong> · ${ownCount ? "in diesem Modus angepasst" : "wie im Raum (alle Modi)"}</span>
      ${ownCount ? `<span class="badge badge-info">${ownCount} abweichend</span>` : ""}
      <span style="margin-left:auto;">${isOpen ? "▴" : "▾"}</span>
    </button>
    ${isOpen
      ? `<p class="item-meta">Grundeinstellung kommt aus Räume → ⋯ → Bearbeiten und gilt für alle Modi.
          Hier kannst du sie nur für diesen Modus pro Melder oder Taste ändern. „Wie im Raum“ nimmt wieder die Grundeinstellung.</p>${rows}`
      : summary.join("")}
  </div>`;
}

/** Own assignment of `profile` for this room, as edited in the room editor (draft first). */
function targetModeDraft(panel, profile, roomId) {
  panel._targetDrafts = panel._targetDrafts || {};
  if (!panel._targetDrafts[profile.id]) {
    const rs = (profile.rooms || {})[roomId] || {};
    panel._targetDrafts[profile.id] = {
      motion_targets: { ...(rs.motion_targets || {}) },
      switch_targets: { ...(rs.switch_targets || {}) },
      changed: false,
    };
  }
  return panel._targetDrafts[profile.id];
}

export function renderTargets(room, cat, panel = null) {
  const lights = targetLights(room);
  if (!lights.length || !TARGET_INPUTS.some(([slot]) => room[slot]?.length)) return "";
  const profiles = panel?._state?.profiles || [];
  const modeId = profiles.some((x) => x.id === panel?._targetMode) ? panel._targetMode : null;
  const ownCount = (prof) => {
    const d = panel?._targetDrafts?.[prof.id];
    const rs = d || (prof.rooms || {})[room.id] || {};
    return Object.keys(rs.motion_targets || {}).length + Object.keys(rs.switch_targets || {}).length;
  };
  const pills = profiles.length
    ? `<div class="mode-pills" style="margin-bottom:10px;">
        <button type="button" class="chip ${modeId ? "" : "selected"}" aria-pressed="${!modeId}" data-target-mode="">
          <ha-icon icon="mdi:home-outline" style="--mdc-icon-size:15px;"></ha-icon> Grundeinstellung (alle Modi)</button>
        ${profiles.map((prof) => `<button type="button" class="chip ${prof.id === modeId ? "selected" : ""}" aria-pressed="${prof.id === modeId}" data-target-mode="${escapeHtml(prof.id)}">
          <ha-icon icon="${escapeHtml(prof.icon || "mdi:lightbulb")}" style="--mdc-icon-size:15px;"></ha-icon> ${escapeHtml(prof.name)}${ownCount(prof) ? ` <span class="badge badge-info">${ownCount(prof)}</span>` : ""}</button>`).join("")}
      </div>`
    : "";
  if (modeId) {
    const prof = profiles.find((x) => x.id === modeId);
    const draft = targetModeDraft(panel, prof, room.id);
    return `
    <section class="targets">
      <h3>Leuchten zuweisen</h3>
      ${pills}
      <p>Nur für den Modus „${escapeHtml(prof.name)}“. „Wie im Raum“ übernimmt die Grundeinstellung, alles andere gilt nur in diesem Modus.</p>
      ${modeTargetRows(room, draft, cat, "data-rtm", modeId)}
      <button class="btn btn-primary" type="button" data-save-targets><ha-icon icon="mdi:content-save-outline"></ha-icon> Raum speichern</button>
    </section>`;
  }
  return `
    <section class="targets">
      <h3>Leuchten zuweisen</h3>
      ${pills}
      <p>Wähle pro Melder und Taste eine oder mehrere Leuchten und Relais. Das ist die Grundeinstellung für alle Modi. Oben kannst du einen Modus wählen und dort abweichend zuweisen.
        „Alle im Raum“ schließt auch später hinzugefügte Leuchten ein.</p>
      ${TARGET_INPUTS.map(([slot, key, label, icon]) => {
        if (!room[slot]?.length) return "";
        return `<h4><ha-icon icon="${icon}"></ha-icon> ${label}</h4>
          ${room[slot].map((id) => {
            const selected = room[key]?.[id];
            const count = lights.filter((e) => selected?.includes(e)).length;
            const source = escapeHtml(nameOf(cat, id));
            return `<div class="target-row" role="group" aria-label="${source}" data-target-map="${key}" data-source="${escapeHtml(id)}">
              <div class="target-source" title="${escapeHtml(id)}">${source}
                <span class="item-meta">${targetCount(selected, count, lights.length)}</span>
              </div>
              <div class="chips">
                <button type="button" class="target-choice" data-target="" aria-pressed="${!selected}">
                  <ha-icon icon="mdi:lightbulb-group-outline"></ha-icon> Alle im Raum
                </button>
                ${lights.map((eid) => `<button type="button" class="target-choice" data-target="${escapeHtml(eid)}"
                    aria-pressed="${!!selected?.includes(eid)}" title="${escapeHtml(eid)}">
                    <ha-icon icon="mdi:check"></ha-icon><ha-icon icon="mdi:plus"></ha-icon>
                    ${targetLabel(cat, eid)}
                  </button>`).join("")}
              </div>
            </div>`;
          }).join("")}`;
      }).join("")}
      <p class="item-meta">Vorschalt-Schalter gelten für den ganzen Raum. Bei eigener Auswahl werden nur passende Szenen ausgeführt. Sonst schaltet IQLight die gewählten Leuchten direkt ein oder aus. Beim Wiederherstellen werden unpassende Szenen übersprungen.</p>
      <button class="btn btn-primary" type="button" data-save-targets><ha-icon icon="mdi:content-save-outline"></ha-icon> Raum speichern</button>
    </section>`;
}

/** Sonder-Automatisierungen: HA automations switched on/off per mode. */
export function renderRoomAutomations(room, cat, panel = null) {
  const profiles = panel?._state?.profiles || [];
  const linked = room.automations || {};
  const all = cat.automations || [];
  const free = all.filter((a) => !(a.entity_id in linked));
  const query = panel?._roomAutoQuery || "";
  const rows = Object.entries(linked).map(([eid, modes]) => {
    const st = all.find((a) => a.entity_id === eid);
    const label = escapeHtml(st?.name || eid);
    return `<div class="target-row" role="group" aria-label="${label}">
      <div class="target-source" title="${escapeHtml(eid)}">${label}
        <span class="item-meta">${st ? (st.state === "on" ? "gerade an" : "gerade aus") : "nicht gefunden"} ·
          an in: ${modes.length ? escapeHtml(profiles.filter((x) => modes.includes(x.id)).map((x) => x.name).join(", ") || "–") : "keinem Modus"}</span>
      </div>
      <div class="chips">
        ${profiles.map((prof) => `<button type="button" class="target-choice" data-ra="${escapeHtml(eid)}|${escapeHtml(prof.id)}"
            aria-pressed="${modes.includes(prof.id)}">
            <ha-icon icon="mdi:check"></ha-icon><ha-icon icon="mdi:plus"></ha-icon> ${escapeHtml(prof.name)}
          </button>`).join("")}
        <button type="button" class="btn btn-sm" data-ra-rm="${escapeHtml(eid)}" title="Entfernen"><ha-icon icon="mdi:close"></ha-icon></button>
      </div>
    </div>`;
  });
  return `
    <section class="targets room-automations">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
        <h3 style="margin:0;">Sonder-Automatisierungen</h3>
        <label class="check-row" style="margin:0;" title="Raum ohne Geräte, sammelt nur Automatisierungen je Modus">
          <input type="checkbox" id="room-automation-room" ${room.automation_room ? "checked" : ""} />
          <span><ha-icon icon="mdi:robot" style="--mdc-icon-size:16px;"></ha-icon> Automatisierungsraum</span>
        </label>
      </div>
      ${room.automation_room ? `<p class="item-meta">Dieser Raum hat keine Lichter, Melder oder Schalter. Er sammelt nur Automatisierungen, die je nach Modus laufen sollen.</p>` : ""}
      <p>Für Sonderfälle, die besser eine eigene Home-Assistant-Automatisierung bleiben. Wähle die Modi, in denen sie laufen soll:
        IQLight schaltet sie beim Moduswechsel dort ein und in allen anderen Modi aus. Das passiert nur, solange IQLight diesen Raum steuert.</p>
      ${rows.join("") || `<p class="item-meta">Noch keine Automatisierung verknüpft.</p>`}
      <div class="device-picker" style="margin-top:8px;">
        <label class="search">
          <ha-icon icon="mdi:magnify"></ha-icon>
          <input type="search" id="room-auto-search" value="${escapeHtml(query)}" aria-label="Automatisierungen durchsuchen" placeholder="Name oder Entität suchen" />
        </label>
        <select id="room-auto-add" aria-label="Automatisierung auswählen">${automationOptionsHtml(free, query)}</select>
        <button disabled class="btn btn-primary" type="button" id="btn-room-auto-add" aria-label="Automatisierung hinzufügen"><ha-icon icon="mdi:plus"></ha-icon></button>
      </div>
    </section>`;
}

/** Options for the automation or condition picker, filtered by the search text. */
export function automationOptionsHtml(automations, query = "", label = "Automatisierung auswählen") {
  const q = String(query || "").trim().toLowerCase();
  const opts = (automations || []).filter(
    (a) => !q || `${a.entity_id} ${a.name || ""}`.toLowerCase().includes(q)
  );
  const head = `<option value="">${opts.length ? label : "Keine Treffer"}</option>`;
  return head + opts
    .slice(0, 300)
    .map((a) => `<option value="${escapeHtml(a.entity_id)}">${escapeHtml(a.name || a.entity_id)} (${escapeHtml(a.entity_id)})</option>`)
    .join("");
}

/* ------------------------------------------- Vorschalt-Schalter: power rules */

const EMPTY_POWER_RULE = {
  warm_rooms: [],
  warm_sensors: [],
  block_match: "any",
  block_conditions: [],
  block_from: null,
  block_to: null,
  off_minutes: null,
};

export const CONDITION_STATES = [
  ["on", "an"],
  ["off", "aus"],
  ["armed_night", "Alarm: Nacht scharf"],
  ["armed_home", "Alarm: Zuhause scharf"],
  ["armed_away", "Alarm: Abwesend scharf"],
  ["disarmed", "Alarm: unscharf"],
  ["home", "Person: zu Hause"],
  ["not_home", "Person: unterwegs"],
];

function powerRule(room, eid) {
  return { ...EMPTY_POWER_RULE, ...(room.power_rules?.[eid] || {}) };
}

/** One line per Vorschalt-Schalter, e.g. "Vorwärmen: Schlafzimmer · aus nach 15 min". */
export function powerRuleSummary(rule, rooms, cat) {
  const warm = [
    ...(rule?.warm_rooms || []).map((id) => (rooms || []).find((r) => r.id === id)?.name),
    ...(rule?.warm_sensors || []).map((eid) => nameOf(cat, eid)),
  ].filter(Boolean);
  return [
    warm.length ? `Vorwärmen: ${warm.join(", ")}` : "kein Vorwärmen",
    rule?.off_minutes ? `aus nach ${rule.off_minutes} min` : "bleibt an",
  ].join(" · ");
}

/** Room card: is the power on, and until when? Only for switches with own rules. */
export function renderPowerStatus(room, status, cat) {
  const shown = (status?.power || []).filter((p) => room.power_rules?.[p.entity_id]);
  return shown
    .map((p) => {
      const until =
        p.on && p.off_at
          ? ` bis ${new Date(p.off_at * 1000).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}`
          : "";
      const name = shown.length > 1 ? `${nameOf(cat, p.entity_id)}: ` : "";
      return `<span class="badge badge-info" title="Vorschalt-Schalter ${escapeHtml(nameOf(cat, p.entity_id))}${until ? ", Zeit läuft nur ohne Licht im Raum" : ""}">
        <ha-icon icon="mdi:${p.on ? "power-plug-outline" : "power-plug-off-outline"}" style="--mdc-icon-size:14px;"></ha-icon>
        ${escapeHtml(name)}Strom ${p.on ? "an" : "aus"}${until}</span>`;
    })
    .join("");
}

function powerPicker(ref, kind, query, optionsHtml, label) {
  const attr = `${escapeHtml(ref)}|${kind}`;
  return `<div class="device-picker" style="margin-top:8px;">
      <label class="search">
        <ha-icon icon="mdi:magnify"></ha-icon>
        <input type="search" data-pw-search="${attr}" value="${escapeHtml(query)}" aria-label="${label} suchen" placeholder="Name oder Entität suchen" />
      </label>
      <select data-pw-sel="${attr}" aria-label="${label} auswählen">${optionsHtml}</select>
      <button disabled type="button" class="btn btn-primary" data-pw-add="${attr}" aria-label="${label} hinzufügen"><ha-icon icon="mdi:plus"></ha-icon></button>
    </div>`;
}

/** Options of the sensor ("sensor") or condition ("cond") picker of one rule. */
function powerPickerOptions(kind, room, rule, cat, query) {
  if (kind === "sensor") {
    return buildSlotSelectOptionsHtml(cat, "motion_sensors", null, rule.warm_sensors, { query });
  }
  const used = new Set(rule.block_conditions.map((c) => c.entity_id));
  const free = (cat.condition_entities || []).filter((e) => !used.has(e.entity_id));
  return automationOptionsHtml(free, query, "Bedingung auswählen");
}

/** Vorwärmen, Sperre and „Strom aus“ of one Vorschalt-Schalter in the room editor. */
export function renderPowerRule(panel, room, eid, cat) {
  const rule = powerRule(room, eid);
  const rooms = panel?._state?.rooms || [];
  const ref = escapeHtml(eid);
  const query = (kind) => panel?._powerQuery?.[`${eid}|${kind}`] || "";
  const sources = rooms.filter(
    (r) =>
      r.id !== room.id &&
      !r.automation_room &&
      ((r.motion_sensors || []).length || rule.warm_rooms.includes(r.id))
  );
  const shared = rooms.filter((r) => r.id !== room.id && r.power_switches?.includes(eid));
  const warms = rule.warm_rooms.length || rule.warm_sensors.length;
  const entry = (label, title, attr) => `<div class="device-entry" title="${escapeHtml(title)}">
      <span>${escapeHtml(label)}</span>
      <button type="button" class="device-remove" aria-label="${escapeHtml(label)} entfernen" ${attr}><ha-icon icon="mdi:close"></ha-icon></button>
    </div>`;
  const conditions = rule.block_conditions
    .map((c, i) => {
      const known = (cat.condition_entities || []).find((e) => e.entity_id === c.entity_id);
      return `<div class="power-cond">
        ${entry(known?.name || c.entity_id, c.entity_id, `data-pw-cond-rm="${ref}|${i}"`)}
        <label class="field">Zustand${known ? ` (gerade: ${escapeHtml(known.state)})` : ""}
          <input type="text" list="iq-pw-states" value="${escapeHtml(c.state)}" data-pw-cond="${ref}|${i}" title="Mehrere mit Komma, z. B. armed_night, armed_away" />
        </label>
      </div>`;
    })
    .join("");
  return `<details class="room-box power-rule" data-power-rule="${ref}" ${panel?._powerClosed?.has(eid) ? "" : "open"}>
      <summary>
        <ha-icon icon="mdi:power-plug-outline"></ha-icon>
        <span><b>${escapeHtml(nameOf(cat, eid))}</b><br /><span class="item-meta" data-pw-summary="${ref}">${escapeHtml(powerRuleSummary(rule, rooms, cat))}</span></span>
      </summary>
      <div class="room-box-body">
        <h4>Vorwärmen bei Bewegung in</h4>
        <div class="item-meta">Schaltet nur den Strom ein, kein Licht. So ist die Lampe schon bereit, wenn jemand den Raum betritt.</div>
        <div class="chips">
          ${sources
            .map(
              (r) => `<button type="button" class="target-choice" data-pw-room="${ref}|${escapeHtml(r.id)}" aria-pressed="${rule.warm_rooms.includes(r.id)}">
                <ha-icon icon="mdi:check"></ha-icon><ha-icon icon="mdi:plus"></ha-icon> ${escapeHtml(r.name)}
              </button>`
            )
            .join("") || `<span class="item-meta">Noch kein anderer Raum mit Bewegungsmelder.</span>`}
        </div>
        <div class="item-meta" style="margin-top:8px;">Oder einzelne Melder:</div>
        <div class="device-list">${rule.warm_sensors.map((id) => entry(nameOf(cat, id), id, `data-pw-sensor-rm="${ref}|${escapeHtml(id)}"`)).join("")}</div>
        ${powerPicker(eid, "sensor", query("sensor"), powerPickerOptions("sensor", room, rule, cat, query("sensor")), "Melder")}
        ${
          warms || rule.block_conditions.length || rule.block_from || rule.block_to
            ? `<h4>Nicht vorwärmen, wenn</h4>
        ${
          rule.block_conditions.length > 1
            ? `<label class="field">Bedingungen
                <select data-pw="${ref}|block_match">${options([["any", "eine trifft zu (ODER)"], ["all", "alle treffen zu (UND)"]], rule.block_match)}</select>
              </label>`
            : ""
        }
        ${conditions}
        ${powerPicker(eid, "cond", query("cond"), powerPickerOptions("cond", room, rule, cat, query("cond")), "Bedingung")}
        <div class="form-grid compact" style="margin-top:8px;">
          <label class="field">Uhrzeit von <input type="time" value="${escapeHtml(rule.block_from || "")}" data-pw="${ref}|block_from" /></label>
          <label class="field">bis <input type="time" value="${escapeHtml(rule.block_to || "")}" data-pw="${ref}|block_to" /></label>
        </div>
        <div class="item-meta" style="margin-top:4px;">Sind Bedingung und Uhrzeit eingetragen, müssen beide zutreffen. Bewegung oder ein Taster in diesem Raum schalten den Strom trotzdem ein.</div>`
            : ""
        }
        <h4>Strom aus</h4>
        <label class="field">Strom aus nach … Minuten ohne Licht im Raum (leer = bleibt an)
          <input type="number" min="1" max="1440" step="1" placeholder="bleibt an" value="${rule.off_minutes ?? ""}" data-pw="${ref}|off_minutes" />
        </label>
        ${shared.length ? `<div class="item-meta" style="margin-top:4px;">Versorgt auch ${escapeHtml(shared.map((r) => `„${r.name}“`).join(", "))}: Der Strom bleibt an, solange dort Licht brennt.</div>` : ""}
      </div>
    </details>`;
}

/** What is wrong with the power rules, or "" if the room can be saved. */
export function powerRuleError(room, cat) {
  for (const eid of room.power_switches || []) {
    const rule = powerRule(room, eid);
    if (Boolean(rule.block_from) !== Boolean(rule.block_to)) {
      return `${nameOf(cat, eid)}: Bitte bei „Nicht vorwärmen“ Beginn und Ende der Uhrzeit angeben`;
    }
    if (rule.block_conditions.some((c) => !String(c.state || "").trim())) {
      return `${nameOf(cat, eid)}: Bitte bei jeder Bedingung einen Zustand angeben`;
    }
  }
  return "";
}

function bindPowerRules(root, room, panel) {
  const edit = (eid, change) => {
    const rule = powerRule(room, eid);
    room.power_rules = { ...(room.power_rules || {}), [eid]: { ...rule, ...change(rule) } };
  };
  const toggled = (list, id) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  const on = (attr, event, handler) =>
    root.querySelectorAll(`[${attr}]`).forEach((el) =>
      el.addEventListener(event, () => handler(el, el.getAttribute(attr).split("|")))
    );

  root.querySelectorAll("[data-power-rule]").forEach((el) =>
    el.addEventListener("toggle", () => {
      panel._powerClosed = panel._powerClosed || new Set();
      if (el.open) panel._powerClosed.delete(el.dataset.powerRule);
      else panel._powerClosed.add(el.dataset.powerRule);
    })
  );
  on("data-pw", "change", (el, [eid, field]) => {
    const value = el.value.trim();
    edit(eid, () => ({
      [field]: field === "off_minutes" ? (Number(value) > 0 ? Number(value) : null) : value || null,
    }));
    const summary = root.querySelector(`[data-pw-summary="${CSS.escape(eid)}"]`);
    if (summary) {
      summary.textContent = powerRuleSummary(
        powerRule(room, eid), panel._state?.rooms, panel._catalog || {}
      );
    }
  });
  on("data-pw-room", "click", (_el, [eid, id]) => {
    edit(eid, (rule) => ({ warm_rooms: toggled(rule.warm_rooms, id) }));
    panel._render();
  });
  on("data-pw-sensor-rm", "click", (_el, [eid, id]) => {
    edit(eid, (rule) => ({ warm_sensors: rule.warm_sensors.filter((x) => x !== id) }));
    panel._render();
  });
  on("data-pw-cond-rm", "click", (_el, [eid, index]) => {
    edit(eid, (rule) => ({
      block_conditions: rule.block_conditions.filter((_c, i) => i !== Number(index)),
    }));
    panel._render();
  });
  on("data-pw-cond", "change", (el, [eid, index]) =>
    edit(eid, (rule) => ({
      block_conditions: rule.block_conditions.map((c, i) =>
        i === Number(index) ? { ...c, state: el.value.trim() } : c
      ),
    }))
  );
  const picker = (attr, key) => root.querySelector(`[${attr}="${CSS.escape(key)}"]`);
  on("data-pw-search", "input", (el, [eid, kind]) => {
    const key = `${eid}|${kind}`;
    panel._powerQuery = { ...(panel._powerQuery || {}), [key]: el.value };
    picker("data-pw-sel", key).innerHTML = powerPickerOptions(
      kind, room, powerRule(room, eid), panel._catalog || {}, el.value
    );
    picker("data-pw-add", key).disabled = true;
  });
  on("data-pw-sel", "change", (el, [eid, kind]) => {
    picker("data-pw-add", `${eid}|${kind}`).disabled = !el.value;
  });
  on("data-pw-add", "click", (_el, [eid, kind]) => {
    const key = `${eid}|${kind}`;
    const id = picker("data-pw-sel", key)?.value;
    if (!id) return;
    panel._powerQuery = { ...(panel._powerQuery || {}), [key]: "" };
    const state = id.startsWith("alarm_control_panel.") ? "armed_night" : id.startsWith("person.") ? "home" : "on";
    edit(eid, (rule) =>
      kind === "sensor"
        ? { warm_sensors: [...rule.warm_sensors, id] }
        : { block_conditions: [...rule.block_conditions, { entity_id: id, state }] }
    );
    panel._render();
  });
}

function targetCount(selected, count, total) {
  if (!selected) return "Alle im Raum";
  return count ? `${count} von ${total} gewählt` : "Keine Leuchte";
}

function bindTargets(root, room, panel = null) {
  const autoSel = root.getElementById?.("room-auto-add");
  const autoBtn = root.getElementById?.("btn-room-auto-add");
  root.getElementById?.("room-auto-search")?.addEventListener("input", (ev) => {
    if (panel) panel._roomAutoQuery = ev.target.value;
    const linked = room.automations || {};
    const free = (panel?._catalog?.automations || []).filter((a) => !(a.entity_id in linked));
    if (autoSel) autoSel.innerHTML = automationOptionsHtml(free, ev.target.value);
    if (autoBtn) autoBtn.disabled = true;
  });
  autoSel?.addEventListener("change", () => {
    if (autoBtn) autoBtn.disabled = !autoSel.value;
  });
  autoBtn?.addEventListener("click", () => {
    const eid = autoSel?.value;
    if (!eid) return;
    if (panel) panel._roomAutoQuery = "";
    const active = panel?._state?.active_profile_id;
    room.automations = { ...(room.automations || {}), [eid]: active ? [active] : [] };
    panel._render();
  });
  root.querySelectorAll("[data-ra]").forEach((el) =>
    el.addEventListener("click", () => {
      const [eid, modeId] = el.dataset.ra.split("|");
      const modes = new Set(room.automations?.[eid] || []);
      if (modes.has(modeId)) modes.delete(modeId);
      else modes.add(modeId);
      room.automations = { ...(room.automations || {}), [eid]: [...modes] };
      panel._render();
    })
  );
  root.querySelectorAll("[data-ra-rm]").forEach((el) =>
    el.addEventListener("click", () => {
      const automations = { ...(room.automations || {}) };
      delete automations[el.dataset.raRm];
      room.automations = automations;
      panel._render();
    })
  );
  root.querySelectorAll("[data-target-mode]").forEach((el) =>
    el.addEventListener("click", () => {
      panel._targetMode = el.dataset.targetMode || null;
      panel._render();
    })
  );
  root.querySelectorAll("[data-rtm]").forEach((el) =>
    el.addEventListener("click", () => {
      const [modeId, key, source, target] = el.dataset.rtm.split("|");
      const prof = (panel._state?.profiles || []).find((x) => x.id === modeId);
      if (!prof) return;
      const draft = targetModeDraft(panel, prof, room.id);
      const map = (draft[key] = { ...(draft[key] || {}) });
      if (!target) {
        delete map[source];
      } else if (target === "*") {
        map[source] = "all";
      } else {
        const lights = targetLights(room);
        const ids = new Set(Array.isArray(map[source]) ? map[source] : []);
        if (ids.has(target)) ids.delete(target);
        else ids.add(target);
        map[source] = lights.filter((eid) => ids.has(eid));
      }
      draft.changed = true;
      panel._render();
    })
  );
  root.querySelectorAll(".target-row").forEach((row) => {
    const { targetMap, source } = row.dataset;
    const buttons = row.querySelectorAll("[data-target]");
    buttons.forEach((button) => button.addEventListener("click", () => {
      const id = button.dataset.target;
      const map = room[targetMap] ||= {};
      if (!id) {
        delete map[source];
      } else {
        const ids = new Set(map[source]);
        if (ids.has(id)) ids.delete(id);
        else ids.add(id);
        map[source] = targetLights(room).filter((eid) => ids.has(eid));
      }
      const selected = map[source];
      for (const option of buttons) {
        const eid = option.dataset.target;
        option.setAttribute("aria-pressed", String(eid ? !!selected?.includes(eid) : !selected));
      }
      row.querySelector(".item-meta").textContent = targetCount(selected, selected?.length, buttons.length - 1);
    }));
  });
}

function renderRoomEditor(panel) {
  const room = panel._editRoom;
  const cat = panel._catalog || {};
  const isNew = !room.id || !(panel._state.rooms || []).some((r) => r.id === room.id);
  const color = room.color || ROOM_COLORS[0];
  return `
    <div class="section" id="room-editor" style="--accent:${escapeHtml(color)};">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:12px;">
        <div class="card-title-row">
          <div class="iq-icon"><ha-icon icon="${escapeHtml(room.icon || "mdi:sofa-outline")}"></ha-icon></div>
          <h2 style="margin:0;">${isNew ? "Neuer Raum" : `Raum bearbeiten · ${escapeHtml(room.name)}`}</h2>
        </div>
        <div style="display:flex;gap:8px;">
          <button class="btn btn-primary" id="btn-room-save"><ha-icon icon="mdi:content-save"></ha-icon> Speichern</button>
          <button class="btn" id="btn-room-cancel">Abbrechen</button>
        </div>
      </div>
      <div class="form-grid">
        <label class="field">Name
          <input type="text" id="room-name" value="${escapeHtml(room.name || "")}" placeholder="z. B. Küche" />
        </label>
        <div class="field"><span class="field-label">Symbol</span>
          ${renderIconPicker("room-icon", ROOM_ICONS, room.icon || "mdi:sofa-outline", ROOM_ICON_LABELS)}
        </div>
        <label class="field">Raum-Farbe
          <div class="swatch-picker">
            ${ROOM_COLORS.map(
              (c) =>
                `<button type="button" class="color-dot ${color === c ? "selected" : ""}" style="background:${c}" aria-label="Farbe ${c}" data-room-color="${c}"></button>`
            ).join("")}
          </div>
        </label>
        ${room.automation_room ? "" : `<label class="field">Home-Assistant-Bereich
          <div class="room-area-field">
            <select id="room-area">
              <option value="">Kein Bereich</option>
              ${(cat.areas || [])
                .map((a) => `<option value="${escapeHtml(a.area_id)}" ${room.area_id === a.area_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`)
                .join("")}
            </select>
            <button class="btn btn-sm" id="btn-room-fill" title="Lichter, Melder und Fenster aus dem Bereich übernehmen"><ha-icon icon="mdi:auto-fix"></ha-icon> Übernehmen</button>
          </div>
        </label>
        <label class="field">Helligkeitssensor des Raums
          <select id="room-lux">
            <option value="">Keiner (Modus-Vorgabe nutzen)</option>
            ${slotOptions(cat, "lux_sensor", room.area_id)
              .map((e) => `<option value="${escapeHtml(e.entity_id)}" ${room.lux_sensor === e.entity_id ? "selected" : ""}>${escapeHtml(e.name)}</option>`)
              .join("")}
          </select>
        </label>`}
      </div>
      ${room.automation_room ? "" : renderTargets(room, cat, panel)}
      ${renderRoomAutomations(room, cat, panel)}
      ${room.automation_room ? "" : `<div class="room-editor-slots">
        ${ROOM_SLOTS.map((slot) => {
          const selected = room[slot.key] || [];
          const filter = getSlotFilter(panel, slot.key);
          const filteredCount = filterSlotOptions(cat, slot.key, room.area_id, filter).filter(
            (e) => !selected.includes(e.entity_id)
          ).length;
          return `
          <div class="room-box device-group">
            <div class="device-heading">
              <ha-icon icon="${slot.icon}"></ha-icon> ${slot.label}
              <span class="device-count">${selected.length}</span>
            </div>
            <div class="item-meta">${slot.hint}</div>
            <div class="device-list">
              ${
                selected.length
                  ? selected
                      .map(
                        (eid) =>
                          `<div class="device-entry" title="${escapeHtml(eid)}">${
                            slot.key === "lights"
                              ? kindTagHtml(eid, cat)
                              : slot.key === "power_switches"
                                ? kindTagHtml({ entity_id: eid, kind: "power_switch" }, cat)
                                : String(eid).startsWith("device_trigger.")
                                  ? kindTagHtml(eid, cat)
                                  : ""
                          }
                            <span>${escapeHtml(nameOf(cat, eid))}${
                              findEntry(cat, eid)?.integration
                                ? ` <small class="device-integration">${escapeHtml(findEntry(cat, eid).integration)}</small>`
                                : ""
                            }</span>
                            ${slot.key === "lights" && !isNew ? renderLampLevel(panel, eid, cat) : ""}
                            <button class="device-remove" aria-label="${escapeHtml(nameOf(cat, eid))} entfernen" data-room-rm="${slot.key}|${escapeHtml(eid)}">
                              <ha-icon icon="mdi:close"></ha-icon>
                            </button>
                          </div>`
                      )
                      .join("")
                  : `<span class="item-meta">Noch nichts zugeordnet</span>`
              }
            </div>
            ${slot.key === "lights" && !isNew ? renderLampMatch(panel, room, cat) : ""}
            <div class="filter-row">
              ${
                room.area_id
                  ? `<button type="button" class="chip chip-sm ${filter.onlyArea ? "selected" : ""}" aria-pressed="${filter.onlyArea}" data-room-filter-area="${slot.key}">Nur Bereich</button>`
                  : ""
              }
              ${
                slot.key === "lights"
                  ? LIGHT_FILTER_CHIPS.map(
                      ([k, lbl]) =>
                        `<button type="button" class="chip chip-sm ${filter.kind === k ? "selected" : ""}" aria-pressed="${filter.kind === k}" data-room-filter-kind="${slot.key}|${k}">${lbl}</button>`
                    ).join("")
                  : slot.key === "switches"
                    ? SWITCH_FILTER_CHIPS.map(
                        ([k, lbl]) =>
                          `<button type="button" class="chip chip-sm ${filter.kind === k ? "selected" : ""}" aria-pressed="${filter.kind === k}" data-room-filter-kind="${slot.key}|${k}">${lbl}</button>`
                      ).join("")
                    : ""
              }
            </div>
            <div class="device-picker">
              <label class="search">
                <ha-icon icon="mdi:magnify"></ha-icon>
                <input type="search" data-room-search="${slot.key}" value="${escapeHtml(filter.query)}" aria-label="${slot.label} durchsuchen" placeholder="Name, Entität oder Integration suchen" />
              </label>
              <select data-room-add-sel="${slot.key}" aria-label="${slot.label} auswählen">
                ${buildSlotSelectOptionsHtml(cat, slot.key, room.area_id, selected, filter)}
              </select>
              <button disabled class="btn btn-primary" data-room-add="${slot.key}" aria-label="${slot.label} hinzufügen"><ha-icon icon="mdi:plus"></ha-icon></button>
            </div>
            <div class="item-meta" data-room-count="${slot.key}" style="margin-top:4px;">${filteredCount} passende Einträge${filteredCount > 300 ? " (erste 300 angezeigt – Suche nutzen)" : ""}</div>
            ${
              slot.key === "switches"
                ? `<details class="room-box" style="margin-top:8px;">
                    <summary style="cursor:pointer;font-size:12px;font-weight:700;">+ Lichtschalter-Event manuell / als YAML eintragen</summary>
                    <div class="room-box-body" style="display:flex;flex-direction:column;gap:8px;margin-top:8px;">
                      <div class="item-meta">Für Geräte ohne eigene Button-Entität (z. B. Zigbee2MQTT / MQTT). Einfach den Trigger-Block aus einer HA-Automatisierung hier einfügen:</div>
                      <textarea id="room-sw-event-yaml" rows="4" placeholder="device_id: b0eb94aa21d9a68a8099fb9fd302f966&#10;domain: mqtt&#10;type: action&#10;subtype: single_up"></textarea>
                      <div>
                        <button type="button" class="btn btn-sm btn-primary" id="btn-room-sw-event-add"><ha-icon icon="mdi:plus"></ha-icon> Event hinzufügen</button>
                      </div>
                    </div>
                  </details>`
                : slot.key === "power_switches"
                  ? `<datalist id="iq-pw-states">${CONDITION_STATES.map(([k, label]) => `<option value="${k}">${label}</option>`).join("")}</datalist>
                    ${selected.map((eid) => renderPowerRule(panel, room, eid, cat)).join("")}`
                  : ""
            }
          </div>`;
        }).join("")}
      </div>`}
    </div>`;
}

/** Build the iqlight/profile/copy_rules message for the copy box state. */
export function buildCopyRulesMsg(copy, sourceId, roomId) {
  const targets = (copy?.targets || []).filter((t) => t && t !== sourceId);
  const all = copy?.scope === "all";
  return {
    type: "iqlight/profile/copy_rules",
    source_id: sourceId,
    target_ids: targets,
    room_ids: all ? null : [roomId],
    include_defaults: all,
    ...(copy?.scope === "devices" ? { part: DEVICE_LIGHTS } : {}),
  };
}

function renderCopyRulesBox(copy, draft, room, profiles, dirty) {
  const others = profiles.filter((p) => p.id !== draft.id);
  const targets = new Set(copy.targets || []);
  const allSelected = others.length > 0 && others.every((p) => targets.has(p.id));
  const scope = ["all", "devices"].includes(copy.scope) ? copy.scope : "room";
  return `
    <div class="sub-panel" id="rr-copy-box" style="margin-top:12px;padding:12px;border:1px dashed var(--divider-color,#ccc);border-radius:12px;">
      <div style="font-weight:600;margin-bottom:6px;"><ha-icon icon="mdi:content-copy" style="--mdc-icon-size:18px;"></ha-icon> Einstellungen von „${escapeHtml(draft.name)}“ kopieren nach …</div>
      <div class="mode-pills">
        ${others
          .map(
            (p) =>
              `<button type="button" class="chip ${targets.has(p.id) ? "selected" : ""}" data-rr-copy-target="${escapeHtml(p.id)}"><ha-icon icon="${escapeHtml(p.icon)}" style="--mdc-icon-size:15px;"></ha-icon> ${escapeHtml(p.name)}</button>`
          )
          .join("")}
        <button type="button" class="chip chip-sm" data-rr-copy-all-targets="1">${allSelected ? "Keine" : "Alle Modi"}</button>
      </div>
      <div style="margin-top:10px;display:flex;flex-direction:column;gap:6px;">
        <label style="display:flex;gap:8px;align-items:center;"><input type="radio" name="rr-copy-scope" value="room" ${scope === "room" ? "checked" : ""} /> Nur „${escapeHtml(room.name)}“</label>
        <label style="display:flex;gap:8px;align-items:center;"><input type="radio" name="rr-copy-scope" value="all" ${scope === "all" ? "checked" : ""} /> Alle Räume + Globale Vorgaben</label>
        <label style="display:flex;gap:8px;align-items:center;"><input type="radio" name="rr-copy-scope" value="devices" ${scope === "devices" ? "checked" : ""} /> Nur das Gerätelicht von „${escapeHtml(room.name)}“</label>
      </div>
      <div class="item-meta" style="margin-top:8px;">Die Regeln im Ziel-Modus werden überschrieben. Szenen und Lichter des Modus selbst bleiben unverändert.${dirty ? " Ungespeicherte Änderungen werden vorher für diesen Modus gespeichert." : ""}</div>
      <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;">
        <button type="button" class="btn btn-primary" id="btn-rr-copy-run" ${targets.size ? "" : "disabled"}><ha-icon icon="mdi:content-copy"></ha-icon> Kopieren${targets.size ? ` (${targets.size})` : ""}</button>
        <button type="button" class="btn" id="btn-rr-copy-cancel">Abbrechen</button>
      </div>
    </div>`;
}

function renderRoomRulesDrawer(panel) {
  const room = (panel._state.rooms || []).find((r) => r.id === panel._roomRulesId);
  const draft = panel._roomRulesDraft;
  if (!room || !draft) return "";
  const profiles = panel._state.profiles || [];
  const cat = panel._catalog || {};
  const color = room.color || "#3b82f6";
  const dirty = Boolean(panel._roomRulesDirty);
  return `
    <div class="section" id="room-rules" style="border-left:4px solid ${escapeHtml(color)};">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <div style="display:flex;align-items:center;gap:10px;">
          <div class="pill-icon" style="background:${escapeHtml(color)}"><ha-icon icon="${escapeHtml(room.icon)}"></ha-icon></div>
          <div>
            <h2 style="margin:0;">Modus-Regeln für „${escapeHtml(room.name)}“</h2>
            <div class="item-meta">Wähle einen Modus und stelle ein, wie Licht, Bewegungsmelder, Schalter und Fenster reagieren.</div>
          </div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <button class="btn btn-primary" id="btn-rr-save"><ha-icon icon="mdi:content-save"></ha-icon> Für Modus speichern</button>
          <span class="badge badge-lock" data-dirty-badge="rr" style="${dirty ? "" : "display:none;"}">Ungespeichert</span>
          <button class="btn" id="btn-rr-globals"><ha-icon icon="mdi:earth"></ha-icon> Globale Vorgaben</button>
          <button class="btn ${panel._rrCopy ? "btn-primary" : ""}" id="btn-rr-copy"><ha-icon icon="mdi:content-copy"></ha-icon> In andere Modi kopieren</button>
          <button class="btn" id="btn-rr-close">Schließen</button>
        </div>
      </div>
      <div class="mode-pills">
        ${profiles
          .map(
            (p) =>
              `<button type="button" class="chip ${p.id === draft.id ? "selected" : ""}" aria-pressed="${p.id === draft.id}" data-rr-mode="${escapeHtml(p.id)}"><ha-icon icon="${escapeHtml(p.icon)}" style="--mdc-icon-size:15px;"></ha-icon> ${escapeHtml(p.name)}</button>`
          )
          .join("")}
      </div>
      ${panel._rrCopy ? renderCopyRulesBox(panel._rrCopy, draft, room, profiles, dirty) : ""}
      <div style="margin-top:12px;">
        ${renderSingleRoomModeBody(draft, room, cat, panel._openSubPanels, panel._baseQuery, panel._state.room_status?.[room.id]?.learned, liveDevices(panel, draft, room, true))}
      </div>
      <div class="drawer-footer">
        <button type="button" class="btn btn-primary" data-rr-save="1"><ha-icon icon="mdi:content-save"></ha-icon> Für Modus speichern</button>
        <span class="badge badge-lock" data-dirty-badge="rr" style="${dirty ? "" : "display:none;"}">Ungespeichert</span>
        <button type="button" class="btn" data-rr-close="1">Schließen</button>
      </div>
    </div>`;
}

export function bindRoomsTab(panel) {
  const r = panel.shadowRoot;
  bindCardDrag(panel, {
    attr: "data-room-card",
    message: (ids, expected) => ({ type: "iqlight/room/reorder", room_ids: ids, expected }),
    okText: "Raumreihenfolge gespeichert",
  });
  const call = async (msg, okText) => {
    try {
      const res = await callSave(panel._hass, msg);
      panel._state = res.state;
      if (okText) panel._showToast(okText);
      else panel._render();
      return res;
    } catch (err) {
      panel._showToast(`Fehler: ${err?.message || err}`, true);
      return null;
    }
  };

  const guardOpenForms = () => {
    if (!confirmDiscardIfDirty(panel, "_roomRulesDirty")) return false;
    if (!confirmDiscardIfDirty(panel, "_roomsGlobalDirty")) return false;
    return !roomEditorDirty(panel) || confirmDiscard();
  };

  r.querySelectorAll("[data-display-edit]").forEach((el) =>
    el.addEventListener("click", () => {
      el.closest("details")?.removeAttribute("open");
      panel._displayEdit = el.dataset.displayEdit;
      panel._render();
    }));
  r.querySelectorAll("[data-display-light]").forEach((el) =>
    el.addEventListener("change", async () => {
      el.disabled = true;
      await call({
        type: "iqlight/display_room/set", light: el.dataset.displayLight,
        room_id: el.value, expected: el.dataset.expected,
      }, "Anzeigeraum gespeichert");
    }));

  r.getElementById("btn-room-sort")?.addEventListener("click", () => {
    if (!guardOpenForms()) return;
    if (panel._editRoom) { panel._showToast("Bitte zuerst den Raumeditor schließen.", true); return; }
    const ids = (panel._state.rooms || []).map((room) => room.id);
    panel._roomSort = { ids: [...ids], expected: ids, selected: null, saving: false };
    panel._scrollTo = "#rooms-sort";
    panel._render();
  });
  r.querySelectorAll("[data-sort-select]").forEach((el) => el.addEventListener("click", () => {
    const sort = panel._roomSort;
    sort.selected = sort.selected === el.dataset.sortSelect ? null : el.dataset.sortSelect;
    panel._render();
  }));
  const insertRoom = (before) => {
    const sort = panel._roomSort;
    if (!sort?.selected) return;
    const next = sort.ids.filter((id) => id !== sort.selected);
    const index = before ? next.indexOf(before) : next.length;
    if (index < 0) return;
    next.splice(index, 0, sort.selected);
    sort.ids = next;
    sort.selected = null;
    panel._render();
  };
  r.querySelectorAll("[data-sort-before]").forEach((el) => el.addEventListener("click", () => insertRoom(el.dataset.sortBefore)));
  r.querySelector("[data-sort-end]")?.addEventListener("click", () => insertRoom(null));
  r.getElementById("sort-cancel")?.addEventListener("click", () => { panel._roomSort = null; panel._render(); });
  r.getElementById("sort-save")?.addEventListener("click", async () => {
    const sort = panel._roomSort;
    if (!sort || sort.saving) return;
    sort.saving = true;
    panel._render();
    try {
      const res = await panel._hass.callWS({ type: "iqlight/room/reorder", room_ids: sort.ids, expected: sort.expected });
      panel._state = res.state;
      panel._roomSort = null;
      panel._showToast("Raumreihenfolge gespeichert");
    } catch (err) {
      sort.saving = false;
      panel._showToast(`Sortieren fehlgeschlagen: ${err?.message || err}`, true);
    }
  });

  r.getElementById("btn-goto-combined")?.addEventListener("click", () => {
    if (!guardOpenForms()) return;
    panel._tab = "combined";
    panel._scrollTo = ".tabs";
    panel._render();
  });
  r.getElementById("btn-room-new")?.addEventListener("click", () => {
    if (!guardOpenForms()) return;
    panel._roomRulesId = null;
    panel._roomRulesDraft = null;
    panel._roomRulesDirty = false;
    panel._roomsGlobalOpen = false;
    panel._roomsGlobalDirty = false;
    const idx = (panel._state.rooms || []).length;
    closeRoomEditor(panel);
    panel._editRoom = openDraft({
      name: "",
      icon: "mdi:sofa-outline",
      color: guessRoomColor(idx),
      lights: [],
      power_switches: [],
      switches: [],
      motion_sensors: [],
      windows: [],
    });
    panel._roomSlotFilters = {};
    panel._scrollTo = "#room-editor";
    panel._render();
  });
  r.getElementById("btn-room-import")?.addEventListener("click", async () => {
    const rooms = panel._state.rooms || [];
    const areas = (panel._catalog?.areas || []).filter((a) => !rooms.some((x) => x.area_id === a.area_id));
    let created = 0;
    for (const area of areas) {
      const room = fillRoomFromArea(
        {
          name: area.name,
          icon: guessRoomIcon(area.name),
          color: guessRoomColor(rooms.length + created),
          lights: [],
          power_switches: [],
          switches: [],
          motion_sensors: [],
          windows: [],
        },
        panel._catalog,
        area.area_id
      );
      if (!room.lights.length && !room.motion_sensors.length) continue;
      const res = await call({ type: "iqlight/room/save", room });
      if (res) created += 1;
    }
    panel._showToast(
      created ? `${created} Räume angelegt` : "Keine Bereiche mit Lichtern oder Bewegungsmeldern gefunden"
    );
  });
  r.querySelectorAll("[data-room-edit]").forEach((el) =>
    el.addEventListener("click", () => {
      if (!guardOpenForms()) return;
      const room = (panel._state.rooms || []).find((x) => x.id === el.dataset.roomEdit);
      panel._roomRulesId = null;
      panel._roomRulesDraft = null;
      panel._roomRulesDirty = false;
      panel._roomsGlobalOpen = false;
      panel._roomsGlobalDirty = false;
      closeRoomEditor(panel);
      panel._editRoom = openDraft(room);
      panel._roomTest = null;
      panel._roomSlotFilters = {};
      panel._scrollTo = "#room-editor";
      panel._render();
    })
  );
  r.querySelectorAll("[data-room-rules]").forEach((el) =>
    el.addEventListener("click", () => {
      if (!guardOpenForms()) return;
      const rid = el.dataset.roomRules;
      const modeId = panel._roomRulesModeId || panel._state.active_profile_id || "normal";
      const prof =
        (panel._state.profiles || []).find((x) => x.id === modeId) ||
        (panel._state.profiles || [])[0];
      if (!prof) return;
      closeRoomEditor(panel);
      panel._roomsGlobalOpen = false;
      panel._roomsGlobalDirty = false;
      panel._roomRulesId = rid;
      panel._roomRulesModeId = prof.id;
      panel._roomRulesDraft = openDraft(prof);
      panel._roomRulesDirty = false;
      panel._rrCopy = null;
      // The rules open right below the card; keep the card where the finger was,
      // then smoothly glide the drawer up under the sticky header.
      panel._keepInPlace = roomCardSelector(rid);
      panel._scrollTo = { selector: "#room-rules", behavior: "smooth", force: true };
      panel._render();
    })
  );
  r.querySelectorAll("[data-room-del]").forEach((el) =>
    el.addEventListener("click", () => {
      const room = (panel._state.rooms || []).find((x) => x.id === el.dataset.roomDel);
      if (
        !room ||
        !window.confirm(
          `Raum „${room.name}“ wirklich löschen? Die Raum-Einstellungen in allen Modi gehen verloren.`
        )
      ) {
        return;
      }
      if (panel._editRoom?.id === room.id) closeRoomEditor(panel);
      if (panel._roomRulesId === room.id) {
        panel._roomRulesId = null;
        panel._roomRulesDraft = null;
      }
      call({ type: "iqlight/room/delete", room_id: room.id }, `Raum „${room.name}“ gelöscht`);
    })
  );
  r.querySelectorAll("[data-room-pause]").forEach((el) =>
    el.addEventListener("click", () =>
      call(
        { type: "iqlight/room/pause", room_id: el.dataset.roomPause, minutes: 30 },
        "Bewegungsmelder 30 Minuten pausiert"
      )
    )
  );
  r.querySelectorAll("[data-room-resume]").forEach((el) =>
    el.addEventListener("click", () =>
      call({ type: "iqlight/room/resume", room_id: el.dataset.roomResume }, "Bewegungsmelder wieder aktiv")
    )
  );

  // Global defaults card bindings (top of Rooms tab)
  r.getElementById("btn-rg-toggle")?.addEventListener("click", () => {
    if (panel._roomsGlobalOpen) {
      if (!confirmDiscardIfDirty(panel, "_roomsGlobalDirty")) return;
      panel._roomsGlobalOpen = false;
      panel._roomsGlobalDirty = false;
      panel._roomsGlobalDraft = null;
      panel._scrollTo = "#rooms-global-defaults";
      panel._render();
      return;
    }
    if (!confirmDiscardIfDirty(panel, "_roomRulesDirty")) return;
    const profiles = panel._state.profiles || [];
    const modeId = panel._roomsGlobalModeId || panel._state.active_profile_id || profiles[0]?.id;
    const prof = profiles.find((x) => x.id === modeId) || profiles[0];
    if (!prof) return;
    panel._roomRulesId = null;
    panel._roomRulesDraft = null;
    panel._roomRulesDirty = false;
    closeRoomEditor(panel);
    panel._roomsGlobalModeId = prof.id;
    panel._roomsGlobalDraft = openDraft(prof);
    panel._roomsGlobalOpen = true;
    panel._roomsGlobalDirty = false;
    panel._scrollTo = "#rooms-global-defaults";
    panel._render();
  });

  const closeGlobalCard = () => {
    if (!confirmDiscardIfDirty(panel, "_roomsGlobalDirty")) return;
    panel._roomsGlobalOpen = false;
    panel._roomsGlobalDirty = false;
    panel._roomsGlobalDraft = null;
    panel._scrollTo = "#rooms-global-defaults";
    panel._render();
  };
  r.getElementById("btn-rg-close")?.addEventListener("click", closeGlobalCard);
  r.querySelectorAll("[data-rg-close]").forEach((el) =>
    el.addEventListener("click", closeGlobalCard)
  );

  r.querySelectorAll("[data-rg-mode]").forEach((el) =>
    el.addEventListener("click", () => {
      if (panel._roomsGlobalOpen && !confirmDiscardIfDirty(panel, "_roomsGlobalDirty")) return;
      const prof = (panel._state.profiles || []).find((x) => x.id === el.dataset.rgMode);
      if (!prof) return;
      panel._roomsGlobalModeId = prof.id;
      panel._roomsGlobalDraft = panel._roomsGlobalOpen ? openDraft(prof) : null;
      panel._roomsGlobalDirty = false;
      panel._render();
    })
  );

  const saveGlobalCard = async () => {
    const draft = panel._roomsGlobalDraft;
    if (!draft) return;
    const base = draftBase(draft);
    const merged = clone(base);
    merged.room_defaults = { ...DEFAULT_BEHAVIOR, ...(draft.room_defaults || {}) };
    merged.base_light = draft.base_light;
    merged.rooms = draft.rooms; // see bindAutoRooms
    const res = await call(
      { type: "iqlight/profile/save", profile: merged, base },
      `Globale Vorgaben für „${merged.name}“ gespeichert`
    );
    if (res?.profile) {
      panel._roomsGlobalDirty = false;
      panel._roomsGlobalDraft = openDraft(res.profile);
      if (panel._roomRulesDraft?.id === res.profile.id) {
        panel._roomRulesDraft.room_defaults = clone(res.profile.room_defaults);
        panel._roomRulesDraft.base_light = baseLight(res.profile);
      }
      if (panel._editProfile?.id === res.profile.id && !panel._editProfileDirty) {
        panel._editProfile = openDraft(res.profile);
      }
      panel._render();
    }
  };
  r.getElementById("btn-rg-save")?.addEventListener("click", saveGlobalCard);
  r.querySelectorAll("[data-rg-save]").forEach((el) =>
    el.addEventListener("click", saveGlobalCard)
  );

  bindAdoptLux(r.getElementById("rg-form"));
  bindAutoRooms(r.getElementById("rg-form"), panel._roomsGlobalDraft, () => {
    panel._roomsGlobalDirty = true;
    panel._render();
  });
  bindKelvinPresets(r.getElementById("rg-form"));
  const rgForm = r.getElementById("rg-form");
  rgForm?.querySelectorAll("[data-gd-tab]").forEach((el) =>
    el.addEventListener("click", () => {
      GLOBAL_TAB = el.dataset.gdTab === "relays" ? "relays" : "lights";
      panel._render();
    })
  );
  if (panel._roomsGlobalOpen && panel._roomsGlobalDraft && rgForm) {
    const rerenderOnChange = new Set([
      "relay_motion_enabled",
      "motion_enabled",
      "motion_daylight",
      "motion_off_action",
      "motion_off_auto",
      "motion_dim_before_off",
      "switch_action",
      "motion_only_when_dark",
      "motion_lux_sensor",
      "motion_max_lux",
      "switch_kelvin",
      "activate_kelvin",
    ]);
    rgForm.querySelectorAll("[data-rb]").forEach((el) => {
      const applyGlobalField = (shouldRerender) => {
        const [, field] = el.dataset.rb.split("|");
        panel._roomsGlobalDraft.room_defaults = {
          ...DEFAULT_BEHAVIOR,
          ...(panel._roomsGlobalDraft.room_defaults || {}),
        };
        setBehaviorField(panel._roomsGlobalDraft.room_defaults, field, el);
        panel._roomsGlobalDirty = true;
        if (shouldRerender) panel._render();
        else showDirtyBadges(r, "rg");
      };
      if (el.tagName === "INPUT" && el.type !== "checkbox") {
        el.addEventListener("input", () => applyGlobalField(false));
      }
      el.addEventListener("change", () =>
        applyGlobalField(rerenderOnChange.has(el.dataset.rb.split("|")[1]) || el.tagName === "SELECT")
      );
    });
    bindSubPanels(rgForm, panel);
    bindBaseLight(rgForm, panel, {
      settingsFor: () => panel._roomsGlobalDraft,
      markDirty: () => {
        panel._roomsGlobalDirty = true;
        showDirtyBadges(r, "rg");
      },
    });
  }

  // Room-centric mode rules drawer bindings
  if (panel._roomRulesId && panel._roomRulesDraft) {
    const closeRoomRules = () => {
      if (!confirmDiscardIfDirty(panel, "_roomRulesDirty")) return;
      panel._scrollTo = {
        selector: roomCardSelector(panel._roomRulesId),
        behavior: "smooth",
        force: false,
      };
      panel._roomRulesId = null;
      panel._roomRulesDraft = null;
      panel._roomRulesDirty = false;
      panel._rrCopy = null;
      panel._render();
    };
    r.getElementById("btn-rr-close")?.addEventListener("click", closeRoomRules);
    r.querySelectorAll("[data-rr-close]").forEach((el) =>
      el.addEventListener("click", closeRoomRules)
    );
    r.getElementById("btn-rr-globals")?.addEventListener("click", () => {
      if (!confirmDiscardIfDirty(panel, "_roomRulesDirty")) return;
      const prof =
        (panel._state.profiles || []).find((x) => x.id === panel._roomRulesDraft.id) ||
        panel._roomRulesDraft;
      panel._roomsGlobalModeId = prof.id;
      panel._roomsGlobalDraft = openDraft(prof);
      panel._roomsGlobalOpen = true;
      panel._roomsGlobalDirty = false;
      panel._roomRulesId = null;
      panel._roomRulesDraft = null;
      panel._roomRulesDirty = false;
      panel._scrollTo = "#rooms-global-defaults";
      panel._render();
    });
    r.querySelectorAll("[data-rr-mode]").forEach((el) =>
      el.addEventListener("click", () => {
        if (!confirmDiscardIfDirty(panel, "_roomRulesDirty")) return;
        const prof = (panel._state.profiles || []).find((x) => x.id === el.dataset.rrMode);
        if (!prof) return;
        panel._roomRulesModeId = prof.id;
        panel._roomRulesDraft = openDraft(prof);
        panel._roomRulesDirty = false;
        panel._render();
      })
    );
    // Only this room was edited here: IQLight keeps everything saved elsewhere in the meantime.
    const saveMsg = () => {
      const base = draftBase(panel._roomRulesDraft);
      const profile = mergeRoomRules(base, panel._roomRulesDraft, panel._roomRulesId);
      return { type: "iqlight/profile/save", profile, base };
    };
    const saveRoomRules = async () => {
      const res = await call(
        saveMsg(),
        `Regeln für „${panel._roomRulesDraft.name}“ gespeichert`
      );
      if (res?.profile) {
        panel._roomRulesDirty = false;
        panel._roomRulesDraft = openDraft(res.profile);
        if (panel._editProfile?.id === res.profile.id && !panel._editProfileDirty) {
          panel._editProfile = openDraft(res.profile);
        }
        panel._render();
      }
    };
    r.getElementById("btn-rr-copy")?.addEventListener("click", () => {
      panel._rrCopy = panel._rrCopy ? null : { targets: [], scope: "room" };
      if (panel._rrCopy) panel._scrollTo = "#rr-copy-box";
      panel._render();
    });
    r.getElementById("btn-rr-copy-cancel")?.addEventListener("click", () => {
      panel._rrCopy = null;
      panel._render();
    });
    r.querySelectorAll("[data-rr-copy-target]").forEach((el) =>
      el.addEventListener("click", () => {
        const id = el.dataset.rrCopyTarget;
        const t = new Set(panel._rrCopy?.targets || []);
        if (t.has(id)) t.delete(id);
        else t.add(id);
        panel._rrCopy = { ...panel._rrCopy, targets: [...t] };
        panel._render();
      })
    );
    r.querySelector("[data-rr-copy-all-targets]")?.addEventListener("click", () => {
      const others = (panel._state.profiles || [])
        .map((p) => p.id)
        .filter((id) => id !== panel._roomRulesDraft.id);
      const all = others.every((id) => (panel._rrCopy?.targets || []).includes(id));
      panel._rrCopy = { ...panel._rrCopy, targets: all ? [] : others };
      panel._render();
    });
    r.querySelectorAll('input[name="rr-copy-scope"]').forEach((el) =>
      el.addEventListener("change", () => {
        panel._rrCopy = { ...panel._rrCopy, scope: el.value };
      })
    );
    r.getElementById("btn-rr-copy-run")?.addEventListener("click", async () => {
      const draft = panel._roomRulesDraft;
      const msg = buildCopyRulesMsg(panel._rrCopy, draft.id, panel._roomRulesId);
      if (!msg.target_ids.length) return;
      const names = (panel._state.profiles || [])
        .filter((p) => msg.target_ids.includes(p.id))
        .map((p) => p.name);
      const what = msg.part
        ? "das Gerätelicht dieses Raums"
        : msg.room_ids ? "die Regeln dieses Raums" : "die Regeln aller Räume und die Globalen Vorgaben";
      if (!window.confirm(`${what} aus „${draft.name}“ nach ${names.map((n) => `„${n}“`).join(", ")} kopieren? Bestehende Regeln dort werden überschrieben.`)) return;
      if (panel._roomRulesDirty) {
        const saved = await call(saveMsg());
        if (!saved?.profile) return;
        panel._roomRulesDirty = false;
        panel._roomRulesDraft = openDraft(saved.profile);
      }
      const res = await call(msg, `Kopiert nach ${names.join(", ")}`);
      if (res?.profiles) {
        panel._rrCopy = null;
        for (const p of res.profiles) {
          if (panel._editProfile?.id === p.id && !panel._editProfileDirty) {
            panel._editProfile = openDraft(p);
          }
        }
        panel._render();
      }
    });
    r.getElementById("btn-rr-save")?.addEventListener("click", saveRoomRules);
    r.querySelectorAll("[data-rr-save]").forEach((el) =>
      el.addEventListener("click", saveRoomRules)
    );
    bindSingleRoomModeEvents(panel, panel._roomRulesDraft, {
      root: r.getElementById("room-rules") || r,
      onDirty: () => {
        panel._roomRulesDirty = true;
        showDirtyBadges(r, "rr");
      },
    });
  }

  const room = panel._editRoom;
  if (!room) return;
  bindTargets(r, room, panel);
  bindPowerRules(r, room, panel);
  r.getElementById("room-automation-room")?.addEventListener("change", (e) => {
    room.automation_room = e.target.checked;
    if (room.automation_room && (!room.icon || room.icon === "mdi:sofa-outline")) room.icon = "mdi:robot";
    panel._render();
  });
  r.getElementById("room-name")?.addEventListener("input", (e) => {
    room.name = e.target.value;
  });
  bindIconPicker(r, "room-icon", (ic) => {
    room.icon = ic;
    r.querySelector("#room-editor .iq-icon ha-icon")?.setAttribute("icon", room.icon);
  });
  r.querySelectorAll("[data-room-color]").forEach((el) =>
    el.addEventListener("click", () => {
      room.color = el.dataset.roomColor;
      panel._render();
    })
  );
  r.getElementById("room-lux")?.addEventListener("change", (e) => {
    room.lux_sensor = e.target.value || null;
  });
  r.getElementById("room-area")?.addEventListener("change", (e) => {
    room.area_id = e.target.value || null;
    if (!room.name && room.area_id) {
      room.name = (panel._catalog?.areas || []).find((a) => a.area_id === room.area_id)?.name || "";
      room.icon = guessRoomIcon(room.name);
    }
    panel._render();
  });
  r.getElementById("btn-room-fill")?.addEventListener("click", () => {
    if (!room.area_id) {
      panel._showToast("Bitte zuerst einen Bereich wählen", true);
      return;
    }
    panel._editRoom = moveDraft(room, fillRoomFromArea(room, panel._catalog, room.area_id));
    panel._render();
  });
  r.querySelectorAll("[data-room-filter-area]").forEach((el) =>
    el.addEventListener("click", () => {
      const filter = getSlotFilter(panel, el.dataset.roomFilterArea);
      filter.onlyArea = !filter.onlyArea;
      panel._render();
    })
  );
  r.querySelectorAll("[data-room-filter-kind]").forEach((el) =>
    el.addEventListener("click", () => {
      const [slotKey, kind] = el.dataset.roomFilterKind.split("|");
      const filter = getSlotFilter(panel, slotKey);
      filter.kind = kind;
      panel._render();
    })
  );
  r.querySelectorAll("[data-room-search]").forEach((el) =>
    el.addEventListener("input", () => {
      const slotKey = el.dataset.roomSearch;
      const filter = getSlotFilter(panel, slotKey);
      filter.query = el.value;
      const sel = r.querySelector(`[data-room-add-sel="${slotKey}"]`);
      const selected = room[slotKey] || [];
      if (sel) {
        r.querySelector(`[data-room-add="${slotKey}"]`).disabled = true;
        sel.innerHTML = buildSlotSelectOptionsHtml(
          panel._catalog || {},
          slotKey,
          room.area_id,
          selected,
          filter
        );
      }
      const cntEl = r.querySelector(`[data-room-count="${slotKey}"]`);
      if (cntEl) {
        const filteredCount = filterSlotOptions(
          panel._catalog || {},
          slotKey,
          room.area_id,
          filter
        ).filter((e) => !selected.includes(e.entity_id)).length;
        cntEl.textContent = `${filteredCount} passende Einträge${filteredCount > 300 ? " (erste 300 angezeigt – Suche nutzen)" : ""}`;
      }
    })
  );
  r.querySelectorAll("[data-room-add-sel]").forEach((el) =>
    el.addEventListener("change", () => {
      r.querySelector(`[data-room-add="${el.dataset.roomAddSel}"]`).disabled = !el.value;
    })
  );
  r.querySelectorAll("[data-room-add]").forEach((el) =>
    el.addEventListener("click", () => {
      const slot = el.dataset.roomAdd;
      const sel = r.querySelector(`[data-room-add-sel="${slot}"]`);
      if (!sel?.value) return;
      const eid = sel.value;
      room[slot] = [...(room[slot] || []), eid];
      if (slot === "power_switches") {
        room.lights = (room.lights || []).filter((x) => x !== eid);
      } else if (slot === "lights") {
        room.power_switches = (room.power_switches || []).filter((x) => x !== eid);
      }
      panel._render();
    })
  );
  r.getElementById("btn-room-sw-event-add")?.addEventListener("click", () => {
    const ta = r.getElementById("room-sw-event-yaml");
    const parsed = parseDeviceTriggerInput(ta?.value || "");
    if (parsed.error) {
      panel._showToast(parsed.error, true);
      return;
    }
    const list = room.switches || [];
    if (!list.includes(parsed.id)) {
      room.switches = [...list, parsed.id];
    }
    panel._render();
    panel._showToast(`Event hinzugefügt: ${nameOf(panel._catalog, parsed.id)}`);
  });
  r.querySelectorAll("[data-room-rm]").forEach((el) =>
    el.addEventListener("click", () => {
      const [slot, eid] = el.dataset.roomRm.split("|");
      room[slot] = (room[slot] || []).filter((x) => x !== eid);
      panel._render();
    })
  );
  r.getElementById("btn-room-cancel")?.addEventListener("click", () => {
    if (roomEditorDirty(panel) && !confirmDiscard()) return;
    panel._scrollTo = roomCardSelector(room.id);
    closeRoomEditor(panel);
    panel._render();
  });
  const saveRoom = async () => {
    if (!String(room.name || "").trim()) {
      panel._showToast("Bitte einen Raumnamen eingeben", true);
      return;
    }
    const powerError = powerRuleError(room, panel._catalog);
    if (powerError) {
      panel._showToast(powerError, true);
      return;
    }
    const res = await call(
      { type: "iqlight/room/save", room, base: room.id ? draftBase(room) : undefined },
      `Raum „${room.name}“ gespeichert`
    );
    if (!res) return;
    const rid = (room.id = res.room.id);
    if (await saveLampMatch(panel, room, call)) {
      for (const [modeId, draft] of Object.entries(panel._targetDrafts || {})) {
        if (!draft.changed) continue;
        const current = (panel._state.profiles || []).find((x) => x.id === modeId);
        if (!current) continue;
        const prof = clone(current);
        prof.rooms = prof.rooms || {};
        const rs = prof.rooms[rid] || emptyRoomSettings(prof.room_defaults);
        rs.motion_targets = draft.motion_targets || {};
        rs.switch_targets = draft.switch_targets || {};
        prof.rooms[rid] = rs;
        await call(
          { type: "iqlight/profile/save", profile: prof, base: current },
          `Leuchtenzuordnung für „${prof.name}“ gespeichert`
        );
      }
      panel._scrollTo = roomCardSelector(rid);
      closeRoomEditor(panel);
      panel._render();
    }
  };
  r.getElementById("btn-room-save")?.addEventListener("click", saveRoom);
  r.querySelector("[data-save-targets]")?.addEventListener("click", saveRoom);

  bindLampMatch(panel, room, r, call);
}

/* ------------------------------------------------- mode editor: room rules */

/** Under "Global" every device follows the global rule: list them, point to "Eigene". */
function globalDeviceHint(label, devices, cat) {
  if (!devices.length) return "";
  const names = devices.map((eid) => `<b>${escapeHtml(nameOf(cat, eid))}</b>`).join(", ");
  const more =
    devices.length > 1
      ? `<div class="item-meta" style="margin-top:2px;">Alle folgen der globalen Vorgabe. Einzeln abweichend einstellen: „Eigene“ wählen.</div>`
      : "";
  return `<div class="item-meta" style="margin-top:8px;">${escapeHtml(label)}: ${names}</div>${more}`;
}

export const VARIANT_LIGHT_MODES = [
  ["normal", "Wie normal (Tagesverlauf / Licht an)"],
  ["scene", "Szene"],
  ["color", "Farbe & Helligkeit"],
  ["disabled", "Bewegungsmelder deaktiviert"],
];

export function rgbToHex(rgb) {
  if (!Array.isArray(rgb) || rgb.length !== 3) return "#ff0000";
  return `#${rgb.map((v) => Number(v).toString(16).padStart(2, "0")).join("")}`;
}

/** `current` (as stored now) with the rules of one room taken from the edited `draft`. */
export function mergeRoomRules(current, draft, roomId) {
  const merged = clone(current || draft);
  const rules = draft?.rooms?.[roomId];
  if (rules) merged.rooms = { ...(merged.rooms || {}), [roomId]: clone(rules) };
  return merged;
}

/** Zustandsvarianten: special motion behaviour while conditions hold (e.g. "Im Bett"). */
export function renderVariants(room, rs, cat, openSubPanels = null) {
  const relay = roomOnlyRelays(room, cat);
  const variants = Array.isArray(rs.variants) ? rs.variants : [];
  const key = `variants:${room.id}`;
  const isOpen = isSubPanelOpen(openSubPanels, key, variants.length > 0);
  const rid = escapeHtml(room.id);
  const lights = targetLights(room);
  const condOptions = (cat.condition_entities || [])
    .map((e) => `<option value="${escapeHtml(e.entity_id)}">${escapeHtml(e.name)} (${escapeHtml(e.state)})</option>`)
    .join("");
  const body = variants
    .map((v, i) => {
      const ref = `${rid}|${i}`;
      const conds = (v.conditions || [])
        .map(
          (c, j) => `<div class="override-row">
            <div class="override-fields">
              <input type="text" list="iq-cond-${rid}" placeholder="Entität, z. B. input_boolean.im_bett" value="${escapeHtml(c.entity_id || "")}" data-mrv-cond="${ref}|${j}|entity_id" style="min-width:220px;" />
              <span>=</span>
              <input type="text" placeholder="on" value="${escapeHtml(c.state ?? "on")}" data-mrv-cond="${ref}|${j}|state" style="max-width:150px;" title="Zustand, mehrere mit Komma (z. B. armed_night, armed_away)" />
              <button type="button" class="btn btn-sm" data-mrv-cdel="${ref}|${j}" title="Bedingung entfernen"><ha-icon icon="mdi:close"></ha-icon></button>
            </div>
          </div>`
        )
        .join("");
      const mode = v.light_mode || "normal";
      return `<div class="room-box variant-box" style="margin-top:8px;">
        <div class="override-fields" style="align-items:center;">
          <label class="check-row"><input type="checkbox" data-mrv="${ref}|enabled" ${v.enabled !== false ? "checked" : ""} /></label>
          <input type="text" value="${escapeHtml(v.name || "Variante")}" data-mrv="${ref}|name" style="min-width:160px;font-weight:600;" />
          <button type="button" class="btn btn-sm" data-mrv-del="${ref}" style="margin-left:auto;"><ha-icon icon="mdi:delete-outline"></ha-icon> Entfernen</button>
        </div>
        <div class="item-meta" style="margin-top:6px;">Gilt, wenn
          <select data-mrv="${ref}|match">
            <option value="any" ${v.match !== "all" ? "selected" : ""}>eine Bedingung (ODER)</option>
            <option value="all" ${v.match === "all" ? "selected" : ""}>alle Bedingungen (UND)</option>
          </select> zutrifft:</div>
        ${conds || `<div class="item-meta">Noch keine Bedingung – die Variante ist inaktiv.</div>`}
        <button type="button" class="btn btn-sm" data-mrv-cadd="${ref}" style="margin-top:4px;"><ha-icon icon="mdi:plus"></ha-icon> Bedingung</button>
        ${mode === "disabled" ? "" : `<div class="item-meta" style="margin-top:8px;">Bewegung schaltet dann:</div>
        <div class="chips">
          <button type="button" class="target-choice" data-mrv-light="${ref}|" aria-pressed="${!(v.lights || []).length}">
            <ha-icon icon="mdi:lightbulb-group-outline"></ha-icon> Wie normal
          </button>
          ${lights.map((eid) => `<button type="button" class="target-choice" data-mrv-light="${ref}|${escapeHtml(eid)}"
              aria-pressed="${(v.lights || []).includes(eid)}" title="${escapeHtml(eid)}">
              <ha-icon icon="mdi:check"></ha-icon><ha-icon icon="mdi:plus"></ha-icon> ${escapeHtml(nameOf(cat, eid))}
            </button>`).join("")}
        </div>`}
        <div class="form-grid compact" style="margin-top:8px;">
          <label class="field">Bei Bewegung
            <select data-mrv="${ref}|light_mode">${options(relay ? VARIANT_LIGHT_MODES.filter(([k]) => ["normal", "disabled"].includes(k) || k === mode) : VARIANT_LIGHT_MODES, mode)}</select>
          </label>
          ${mode === "scene" ? `<label class="field">Szene ${sceneSelect(`data-mrv="${ref}|scene"`, cat, room, v.scene, "Szene wählen…")}</label>` : ""}
          ${mode === "color" ? `<label class="field">Farbe <input type="color" value="${rgbToHex(v.rgb_color)}" data-mrv="${ref}|rgb_color" /></label>
            <label class="field">Helligkeit (%) <input type="number" min="1" max="100" value="${v.brightness_pct ?? 10}" data-mrv="${ref}|brightness_pct" /></label>` : ""}
          ${mode === "disabled" ? "" : `<label class="field">Aus nach … Sekunden ohne Bewegung (leer = normal, 0 = sofort)
            <input type="number" min="0" max="43200" step="1" value="${v.off_seconds ?? ""}" data-mrv="${ref}|off_seconds" />
          </label>`}
          <label class="field">Nur von (optional) <input type="time" value="${escapeHtml(v.motion_time_from || "")}" data-mrv="${ref}|motion_time_from" /></label>
          <label class="field">bis <input type="time" value="${escapeHtml(v.motion_time_to || "")}" data-mrv="${ref}|motion_time_to" /></label>
        </div>
        ${mode === "disabled" ? "" : `<label class="check-row" style="margin-top:8px;">
          <input type="checkbox" data-mrv="${ref}|apply_immediately" ${v.apply_immediately ? "checked" : ""} />
          <span><strong>Sofort bei Zustandswechsel umschalten</strong> (reagiert auch ohne neue Bewegung direkt und schaltet danach zurück)</span>
        </label>`}
      </div>`;
    })
    .join("");
  return `<div class="motion-variants" style="margin-top:12px;padding-top:10px;border-top:1px solid var(--divider-color, rgba(0,0,0,.12));">
    <button type="button" class="subpanel-toggle" data-subpanel="${escapeHtml(key)}" data-default-open="${variants.length ? "1" : "0"}">
      <span><ha-icon icon="mdi:state-machine" style="--mdc-icon-size:17px;"></ha-icon> <strong>Zustandsvarianten</strong> · Sonderfälle</span>
      ${variants.length ? `<span class="badge badge-info">${variants.length}</span>` : ""}
      <span style="margin-left:auto;">${isOpen ? "▴" : "▾"}</span>
    </button>
    ${isOpen
      ? `<p class="item-meta">Solange die Bedingungen einer Variante zutreffen (z. B. Schalter „Im Bett“ an oder Alarm „Nacht scharf“), reagiert die Bewegung hier anders. Sonst gilt das normale Verhalten (Global oder Eigene). Die erste zutreffende Variante gewinnt.</p>
        <datalist id="iq-cond-${rid}">${condOptions}</datalist>
        ${body}
        <button type="button" class="btn btn-sm" data-mrv-add="${rid}" style="margin-top:8px;"><ha-icon icon="mdi:plus"></ha-icon> Variante hinzufügen</button>`
      : ""}
  </div>`;
}

function renderMotionTimeWindow(room, rs, defaults, gMotion) {
  const rid = escapeHtml(room.id);
  const hasGlobal = gMotion && defaults.motion_time_from && defaults.motion_time_to;
  const own = rs.motion_time_from && rs.motion_time_to;
  const hint = own
    ? `Bewegungsmelder reagieren hier nur von ${escapeHtml(rs.motion_time_from)} bis ${escapeHtml(rs.motion_time_to)} Uhr.`
    : hasGlobal
      ? `Leer = globales Zeitfenster (${escapeHtml(defaults.motion_time_from)}–${escapeHtml(defaults.motion_time_to)}).`
      : "Leer = rund um die Uhr. Über Mitternacht geht auch (z. B. 22:00–06:00).";
  return `<div class="form-grid compact" style="margin-top:6px;">
      <label class="field">Nur aktiv von
        <input type="time" value="${escapeHtml(rs.motion_time_from || "")}" data-mr-time="${rid}|motion_time_from" />
      </label>
      <label class="field">bis
        <input type="time" value="${escapeHtml(rs.motion_time_to || "")}" data-mr-time="${rid}|motion_time_to" />
      </label>
    </div>
    <div class="item-meta" style="margin-top:2px;">${hint}${
      rs.motion_time_from || rs.motion_time_to
        ? ` <button type="button" class="btn btn-sm" data-mr-time-clear="${rid}">Zeitfenster entfernen</button>`
        : ""
    }</div>`;
}

/** Global | Eigene | Aus. `off`: the rule does nothing in this room (`isSwitchedOff`). */
export function renderSegToggle(roomId, field, isGlobal, off = false) {
  const chosen = off ? "off" : isGlobal ? "1" : "0";
  return `<div class="seg-toggle" role="group">${[
    ["1", "Global"],
    ["0", "Eigene"],
    ["off", "Aus"],
  ]
    .map(
      ([value, label]) =>
        `<button type="button" class="seg-btn${value === "off" ? " seg-off" : ""}${value === chosen ? " active" : ""}" aria-pressed="${value === chosen}" data-mrcat="${escapeHtml(roomId)}|${field}|${value}">${label}</button>`
    )
    .join("")}</div>`;
}

function offActionLabel(action) {
  return MOTION_OFF_ACTIONS.find(([k]) => k === (action || "off"))?.[1] || "Lichter ausschalten";
}

function switchActionShort(action) {
  const all = [...SWITCH_ACTIONS, ...LEGACY_SWITCH_ACTIONS];
  return (all.find(([k]) => k === action)?.[1] || action || "").split(" (")[0];
}

function relaySwitchActionShort(action) {
  return (RELAY_SWITCH_ACTIONS.find(([k]) => k === action)?.[1] || switchActionShort(action)).split(" (")[0];
}

function windowActionLabel(action) {
  return WINDOW_ACTIONS.find(([k]) => k === action)?.[1] || action;
}

function offMinutesFieldLabel(_offAction) {
  return "Licht aus nach … Minuten ohne Bewegung (0 = bleibt an)";
}

/** Lux sensors the rooms bring from "Raum bearbeiten", most used first. */
export function roomLuxSensors(rooms) {
  const counts = new Map();
  for (const room of rooms || []) {
    if (room?.lux_sensor) counts.set(room.lux_sensor, (counts.get(room.lux_sensor) || 0) + 1);
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1]);
}

const ACTIVATE_KEEP_HINT = `<div class="item-meta" style="margin-top:6px;">Beim Umschalten in diesen Modus bleiben die Lichter zunächst unverändert.</div>`;

/** Brightness and colour of "Licht einschalten" (mode default or one room). */
function renderActivateLightFields(scope, v) {
  const s = escapeHtml(scope);
  const color = v.activate_rgb ? "rgb" : v.activate_kelvin != null ? "kelvin" : "";
  return `<label class="field">Helligkeit (%)
      <input type="number" min="1" max="100" step="1" value="${v.activate_brightness_pct ?? 100}" data-rb="${s}|activate_brightness_pct" />
    </label>
    <label class="field">Lichtfarbe
      <select data-rb="${s}|activate_color">${options(ACTIVATE_COLORS, color)}</select>
    </label>
    ${
      color === "rgb"
        ? `<label class="field">Farbe wählen
            <input type="color" value="${rgbToHex(v.activate_rgb)}" data-rb="${s}|activate_rgb" />
            <span class="item-meta">Lampen ohne Farbe leuchten im nächstliegenden Weißton.</span>
          </label>`
        : ""
    }
    ${color === "kelvin" ? `<div class="field kelvin-field" style="grid-column:1 / -1;">${renderKelvinSlider(scope, "activate_kelvin", v.activate_kelvin)}</div>` : ""}`;
}

/** Mode-wide start light; above the tabs because it applies to lamps and relays alike. */
function renderGlobalActivateCard(defaults, ownRooms, openSubPanels) {
  const d = { ...DEFAULT_BEHAVIOR, ...(defaults || {}) };
  return renderFoldCard(
    {
      scope: "default",
      part: "use_global_activate",
      openSubPanels,
      icon: "mdi:lightbulb-on-outline",
      label: "Lichtstimmung beim Modus-Start (Global)",
      info: activateSummary(d.activate_action, d),
    },
    `<div class="form-grid compact">
        <label class="field">Beim Aktivieren des Modus
          <select data-rb="default|activate_action">${options(GLOBAL_ACTIVATE_ACTIONS, d.activate_action)}</select>
        </label>
        ${d.activate_action === "light" ? renderActivateLightFields("default", d) : ""}
      </div>
      ${d.activate_action === "keep" ? ACTIVATE_KEEP_HINT : ""}
      ${
        ownRooms.length
          ? `<div class="item-meta" style="margin-top:6px;">Eigene Einstellung, folgt dieser Vorgabe nicht: ${ownRooms.map((r) => escapeHtml(r.name)).join(", ")}</div>`
          : ""
      }`
  );
}

function globalBaseCard(panel, profile) {
  return renderGlobalBaseLight(profile, panel._state?.rooms, panel._catalog || {}, panel._openSubPanels, {
    sun: DAYLIGHT.status,
    queries: panel._baseQuery,
  });
}

/** `baseCard`: HTML of the global Grundlicht, it only dims lamps and is not shown for relays.
 *  `fixedRooms`: see roomsWithFixedTime(). */
export function renderGlobalDefaultsForm(d, cat, rooms = [], tab = GLOBAL_TAB, ownActivateRooms = [], baseCard = "", fixedRooms = [], openSubPanels = null) {
  const tabs = `<div class="seg-toggle" role="tablist" style="margin:14px 0 10px;display:inline-flex;">
      <button type="button" class="seg-btn ${tab === "relays" ? "" : "active"}" role="tab" aria-selected="${tab !== "relays"}" data-gd-tab="lights"><ha-icon icon="mdi:lightbulb-outline" style="--mdc-icon-size:16px;"></ha-icon> Lichter</button>
      <button type="button" class="seg-btn ${tab === "relays" ? "active" : ""}" role="tab" aria-selected="${tab === "relays"}" data-gd-tab="relays"><ha-icon icon="mdi:electric-switch" style="--mdc-icon-size:16px;"></ha-icon> Relais / Schalter</button>
    </div>`;
  return renderGlobalActivateCard(d, ownActivateRooms, openSubPanels) + tabs + (tab === "relays" ? renderRelayDefaultsForm(d, fixedRooms, openSubPanels) : baseCard + renderLightDefaultsForm(d, cat, rooms, fixedRooms, openSubPanels));
}

/** Brightness and colour when motion switches on without Tagesverlauf. */
function renderMotionLightFields(scope, b) {
  const s = escapeHtml(scope);
  const color = b.motion_rgb ? "rgb" : b.motion_kelvin != null ? "kelvin" : "";
  return `<div class="form-grid compact" style="margin-top:6px;">
    <label class="field">Helligkeit (%)
      <input type="number" min="1" max="100" step="1" value="${b.motion_brightness_pct ?? 100}" data-rb="${s}|motion_brightness_pct" />
    </label>
    <label class="field">Lichtfarbe
      <select data-rb="${s}|motion_color">${options([["", "Farbe unverändert"], ["kelvin", "Weißton"], ["rgb", "Farbe"]], color)}</select>
    </label>
    ${
      color === "rgb"
        ? `<label class="field">Farbe wählen
            <input type="color" value="${rgbToHex(b.motion_rgb)}" data-rb="${s}|motion_rgb" />
          </label>`
        : ""
    }
    ${color === "kelvin" ? `<div class="field kelvin-field" style="grid-column:1 / -1;">${renderKelvinSlider(scope, "motion_kelvin", b.motion_kelvin)}</div>` : ""}
  </div>`;
}

/** „Zeit Fix“ or „Zeit Automatisch“ toggle and the minutes input side by side. */
function renderOffTime(scope, b, { field = "motion_off_minutes", label, fixedRooms = [] }) {
  const s = escapeHtml(scope);
  const auto = Boolean(b.motion_off_auto);
  const hint = `<div class="item-meta">Geht jemand nur kurz durch, ist das Licht bald wieder aus, frühestens nach 1 min. Bleibt jemand da, bleibt es länger an, höchstens 15 min. Jeder Raum lernt das aus seinen Bewegungen, mehrere Melder im Raum zählen wie einer.</div>`;
  const fixed = fixedRooms.length
    ? `<div class="notice auto-rooms" style="margin-top:8px;margin-bottom:0;">Noch mit eigener fester Zeit. Antippen, um auch hier umzustellen:
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">${fixedRooms
          .map((r) => `<button type="button" class="btn btn-sm" data-auto-room="${escapeHtml(r.id)}"><ha-icon icon="mdi:plus"></ha-icon> ${escapeHtml(r.name)}</button>`)
          .join("")}</div></div>`
    : "";
  return `<div class="off-time" style="grid-column:1/-1;">
      <div class="off-time-row">
        <div class="field"><span class="field-label">Nachlaufzeit</span>
          <div class="seg-toggle" role="group" aria-label="Nachlaufzeit">
            <button type="button" class="seg-btn ${!auto ? "active" : ""}" aria-pressed="${!auto}" data-rb-set="${s}|motion_off_auto|0">Zeit Fix</button>
            <button type="button" class="seg-btn ${auto ? "active" : ""}" aria-pressed="${auto}" data-rb-set="${s}|motion_off_auto|1">Zeit Automatisch</button>
          </div>
        </div>
        ${
          auto
            ? ""
            : `<label class="field">${label}
                <input type="number" min="0" max="720" step="0.5" value="${b[field]}" data-rb="${s}|${field}" ${scope === "default" ? "" : `data-motion-flow-input="${s}"`} />
              </label>`
        }
      </div>
      ${auto ? `<div style="margin-top:6px;">${hint}${fixed}</div>` : ""}
    </div>`;
}

const LEARNED_LEVELS = ["kurz durch", "zweimal", "mehrmals", "bleibt da"];

/** What a room has learned: one line for each group of motion sensors. */
export function renderLearned(learned, cat) {
  const lines = (learned || []).map((entry) => {
    const where = learned.length > 1 ? `${entry.sensors.map((eid) => nameOf(cat, eid)).join(", ")}: ` : "";
    const times = entry.minutes.map((min, i) => `${LEARNED_LEVELS[i]} ${min.toLocaleString("de-DE")} min`);
    return `<div>${escapeHtml(where)}${times.join(" · ")}${entry.seen < 30 ? " (Startwerte, lernt noch)" : ""}</div>`;
  });
  return lines.length ? `<div class="item-meta learned"><b>Gelernt, so lange bleibt das Licht an:</b>${lines.join("")}</div>` : "";
}

function renderRelayDefaultsForm(d, fixedRooms, openSubPanels) {
  const r = { ...DEFAULT_BEHAVIOR, ...(d || {}) };
  return `
    <div class="item-meta" style="margin-bottom:8px;">Für Räume, in denen nur Relais bzw. reine An/Aus-Leuchten hängen. Mehr als an und aus geht dort nicht, darum gibt es hier keinen Tagesverlauf, keine Helligkeit und kein Abdunkeln. Zeitfenster, Helligkeitssensor und Fenster gelten wie bei den Lichtern.</div>
    ${renderFoldCard(
      {
        scope: "default",
        part: "relay_motion",
        openSubPanels,
        icon: "mdi:motion-sensor",
        label: "Bewegungsmelder (Relais)",
        badges: motionBadge(relayDefaults(d)),
      },
      `<label class="check-row"><input type="checkbox" data-rb="default|relay_motion_enabled" ${r.relay_motion_enabled ? "checked" : ""} /> Bewegung schaltet an</label>
      ${
        r.relay_motion_enabled
          ? `<div class="form-grid compact" style="margin-top:8px;">
              ${renderOffTime("default", r, { field: "relay_motion_off_minutes", label: "Aus nach … Minuten ohne Bewegung (0 = bleibt an)", fixedRooms })}
            </div>`
          : ""
      }`
    )}
    ${renderFoldCard(
      {
        scope: "default",
        part: "relay_switch",
        openSubPanels,
        icon: "mdi:light-switch",
        label: "Lichtschalter / Taster (Relais)",
        info: relaySwitchActionShort(r.relay_switch_action),
      },
      `<div class="form-grid compact">
        <label class="field">Lichtschalter gedrückt
          <select data-rb="default|relay_switch_action">${options(RELAY_SWITCH_ACTIONS, r.relay_switch_action)}</select>
        </label>
      </div>`
    )}`;
}

function renderLightDefaultsForm(d, cat, rooms, fixedRooms, openSubPanels) {
  const luxOpts = slotOptions(cat, "lux_sensor", null);
  return `
    ${renderFoldCard(
      {
        scope: "default",
        part: "use_global_motion",
        openSubPanels,
        icon: "mdi:motion-sensor",
        label: "Bewegungsmelder (Global)",
        badges: motionBadge(d),
      },
      `<div class="motion-head-row">
        <label class="check-row"><input type="checkbox" data-rb="default|motion_enabled" ${d.motion_enabled ? "checked" : ""} /> Bewegungsmelder schalten das Licht</label>
        ${
          d.motion_enabled
            ? `<label class="field">Zeitfenster von (optional)
                <input type="time" value="${escapeHtml(d.motion_time_from || "")}" data-rb="default|motion_time_from" />
              </label>
              <label class="field">Zeitfenster bis (optional)
                <input type="time" value="${escapeHtml(d.motion_time_to || "")}" data-rb="default|motion_time_to" />
              </label>`
            : ""
        }
      </div>
      ${
        d.motion_enabled
          ? `<label class="check-row" style="margin-top:6px;"><input type="checkbox" data-rb="default|motion_daylight" ${d.motion_daylight ? "checked" : ""} /> Tagesverlauf: Licht folgt den Tagesphasen (Natürliches Licht)</label>
            ${!d.motion_daylight ? renderMotionLightFields("default", d) : ""}
            <div class="form-grid compact" style="margin-top:8px;">
              ${renderOffTime("default", d, { label: offMinutesFieldLabel(), fixedRooms })}
              ${renderDimBeforeOff("default", { ...d, motion_off_action: "off" })}
            </div>`
          : ""
      }`
    )}

    ${
      // Brightness only limits motion; without motion it has no effect.
      d.motion_enabled
        ? renderFoldCard(
            {
              scope: "default",
              part: "use_global_brightness",
              openSubPanels,
              icon: "mdi:brightness-6",
              label: "Helligkeit (Global)",
              info: brightnessInfo(d, Boolean(d.motion_lux_sensor || roomLuxSensors(rooms).length)),
            },
            `<div class="seg-toggle" role="group" aria-label="Helligkeitsprüfung" style="margin-bottom:10px;">
              <button type="button" class="seg-btn ${!d.motion_only_when_dark ? "active" : ""}" aria-pressed="${!d.motion_only_when_dark}" data-rb-set="default|motion_only_when_dark|0">Helligkeitssensor</button>
              <button type="button" class="seg-btn ${d.motion_only_when_dark ? "active" : ""}" aria-pressed="${Boolean(d.motion_only_when_dark)}" data-rb-set="default|motion_only_when_dark|1">Dunkelheit (Sonne ist untergegangen)</button>
            </div>
            ${
              d.motion_only_when_dark
                ? `<div class="item-meta">Bewegungsmelder schalten nur zwischen Sonnenuntergang und Sonnenaufgang.</div>`
                : `<div class="form-grid compact">
                    <label class="field">Globaler Helligkeitssensor
                      <select data-rb="default|motion_lux_sensor">
                        <option value="" ${!d.motion_lux_sensor ? "selected" : ""}>Je Raum den eigenen Sensor (aus „Raum bearbeiten“)</option>
                        ${luxOpts
                          .map(
                            (e) =>
                              `<option value="${escapeHtml(e.entity_id)}" ${d.motion_lux_sensor === e.entity_id ? "selected" : ""}>${escapeHtml(e.name)}</option>`
                          )
                          .join("")}
                        ${
                          d.motion_lux_sensor && !luxOpts.some((e) => e.entity_id === d.motion_lux_sensor)
                            ? `<option value="${escapeHtml(d.motion_lux_sensor)}" selected>${escapeHtml(d.motion_lux_sensor)}</option>`
                            : ""
                        }
                      </select>
                    </label>
                    <label class="field">Nur einschalten unter … Lux (leer = immer)
                      <input type="number" min="0" step="1" value="${d.motion_max_lux ?? ""}" data-rb="default|motion_max_lux" />
                    </label>
                    ${renderBrightOffField("default", d)}
                  </div>
                  ${
                    !d.motion_lux_sensor && roomLuxSensors(rooms).length
                      ? `<div class="notice" style="margin-top:8px;margin-bottom:0;">
                          Hier ist kein globaler Sensor gewählt. Die Räume nutzen deshalb ihren eigenen Sensor aus „Raum bearbeiten“:
                          ${roomLuxSensors(rooms)
                            .map(
                              ([eid, n]) =>
                                `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:6px;"><b>${escapeHtml(nameOf(cat, eid))}</b> <span class="item-meta">(${n} ${n === 1 ? "Raum" : "Räume"})</span> <button type="button" class="btn btn-sm btn-primary" data-adopt-lux="${escapeHtml(eid)}">Als globalen Sensor übernehmen</button></div>`
                            )
                            .join("")}
                        </div>`
                      : d.motion_max_lux != null && !d.motion_lux_sensor
                        ? `<div class="warn-hint" style="margin-top:8px;">Kein Sensor gewählt, weder hier noch in den Räumen: die Lux-Grenze wird ignoriert.</div>`
                        : ""
                  }`
            }`
          )
        : ""
    }

    ${renderFoldCard(
      {
        scope: "default",
        part: "use_global_switch",
        openSubPanels,
        icon: "mdi:light-switch",
        label: "Lichtschalter / Taster (Global)",
        info: switchActionShort(d.switch_action),
      },
      `<div class="form-grid compact">
        <label class="field">Lichtschalter gedrückt
          <select data-rb="default|switch_action">${options(switchActionOptions(GLOBAL_SWITCH_ACTIONS, d.switch_action), d.switch_action)}</select>
        </label>
        ${
          BRIGHT_ACTIONS.includes(d.switch_action)
            ? `<label class="field">Helligkeit beim Einschalten (%)
                <input type="number" min="1" max="100" step="1" value="${d.switch_brightness_pct}" data-rb="default|switch_brightness_pct" />
              </label>
              ${renderKelvinField("default", d.switch_kelvin)}`
            : ""
        }
        ${renderRoomSwitchPause("default", d, { on: true, off: true })}
      </div>`
    )}

    ${renderFoldCard(
      {
        scope: "default",
        part: "use_global_window",
        openSubPanels,
        icon: "mdi:window-open-variant",
        label: "Fenster / Türen (Global)",
        info: windowActionLabel(d.window_action),
      },
      `<div class="form-grid compact">
        <label class="field">Fenster / Tür offen
          <select data-rb="default|window_action">${options(WINDOW_ACTIONS, d.window_action)}</select>
        </label>
        <label class="field">Verzögerung (Sekunden, 0 = sofort)
          <input type="number" min="0" max="3600" step="1" value="${Number(d.window_delay_seconds || 0)}" data-rb="default|window_delay_seconds" />
        </label>
      </div>
      ${windowHintHtml(d.window_action, d)}`
    )}`;
}

function buildMotionFlowHtml(flowOn, offTime, flowOff) {
  const minText = offTime ? ` (${escapeHtml(offTime)})` : "";
  return `<span>Bewegung: <b>${escapeHtml(flowOn)}</b></span>
    <span class="arrow">→</span>
    <span>Keine Bewegung${minText}: <b>${escapeHtml(flowOff)}</b></span>`;
}

/** For the card „Gerätelicht“: what the devices do right now, as far as this mode is active. */
const liveDevices = (panel, profile, room, canCopy = false) => ({
  hass: panel._hass,
  devices: profile.id === panel._state.active_profile_id ? panel._state.room_status?.[room.id]?.devices : [],
  canCopy,
});

/** `learned`: what „Automatisch“ knows about this room, from the live status. */
export function renderSingleRoomModeBody(profile, room, cat, openSubPanels = null, queries = {}, learned = [], live = {}) {
  const relayRoom = roomOnlyRelays(room, cat);
  const defaults = relayRoom
    ? relayDefaults(profile.room_defaults)
    : { ...DEFAULT_BEHAVIOR, ...(profile.room_defaults || {}) };
  const rs = { ...emptyRoomSettings(defaults), ...((profile.rooms || {})[room.id] || {}) };
  const gMotion = categoryFlag(rs, "use_global_motion");
  const gBright = categoryFlag(rs, "use_global_brightness");
  const gSwitch = categoryFlag(rs, "use_global_switch");
  const gWindow = categoryFlag(rs, "use_global_window");
  const relay = relayRoom;
  const off = (flag) => isSwitchedOff(rs, flag);
  const b = effectiveRoomBehavior(defaults, rs);
  const start = effectiveActivate(defaults, rs);
  const effOffAction = b.motion_off_action || "off";
  const baseMotion = relay ? null : baseMotionLight(defaults, rs);
  const flowOn = baseMotion
    ? choiceSummary(baseMotion, cat)
    : b.motion_daylight && !relay
    ? `Tagesverlauf${DAYLIGHT.status?.phase_name ? ` (${DAYLIGHT.status.phase_name})` : ""}`
    : rs.motion_scene
      ? nameOf(cat, rs.motion_scene)
      : "Lichter an";
  const offText =
    effOffAction === "keep"
      ? "An lassen"
      : effOffAction === "scene"
        ? rs.motion_off_scene
          ? nameOf(cat, rs.motion_off_scene)
          : "Szene wählen (Fallback: Aus)"
        : effOffAction === "restore"
          ? "Modus-Licht"
          : "Lichter aus";
  const base = effOffAction === "keep" ? null : activeBaseLight(profile, rs, relay);
  const flowOff = !base ? offText : base.always ? "Grundlicht" : `Grundlicht (sonst ${offText})`;
  const powerList = room.power_switches || [];
  const motionSensors = room.motion_sensors || [];
  const switches = room.switches || [];
  const windows = room.windows || [];
  const effLuxSensor = b.motion_lux_sensor || room.lux_sensor || null;
  const luxOpts = slotOptions(cat, "lux_sensor", room.area_id);

  // A scene for the whole room goes before the exceptions of single lamps.
  const byScene = motionByScene(defaults, rs, b, relay);
  const exceptions = b.motion_enabled && !byScene ? motionExceptions(room, rs).length : 0;

  // Human-readable global hints
  const globalMotionParts = [defaults.motion_enabled ? "Aktiv" : "Aus"];
  if (defaults.motion_enabled) {
    globalMotionParts.push(
      staysOn(defaults) ? "bleibt an" : `${offActionLabel(defaults.motion_off_action)} (${offTimeText(defaults)})`
    );
    if (defaults.motion_time_from && defaults.motion_time_to) {
      globalMotionParts.push(`${defaults.motion_time_from}–${defaults.motion_time_to}`);
    }
    if (defaults.motion_daylight && !relay && !baseMotion) globalMotionParts.push("Tagesverlauf");
  }
  const globalLuxSensor = defaults.motion_lux_sensor || room.lux_sensor;
  // Say plainly where the lux sensor comes from: the global defaults may leave
  // it empty, then each room uses the sensor from its own room settings.
  const globalLuxSource = defaults.motion_lux_sensor
    ? `Sensor: ${nameOf(cat, defaults.motion_lux_sensor)} (in den Globalen Vorgaben gewählt)`
    : room.lux_sensor
      ? `Sensor: ${nameOf(cat, room.lux_sensor)} (aus „Raum bearbeiten“, da die Globalen Vorgaben keinen Sensor festlegen)`
      : "Kein Sensor: weder global noch im Raum gewählt";
  const globalBrightParts = defaults.motion_only_when_dark
    ? ["nur dunkel"]
    : [defaults.motion_max_lux != null ? `nur unter ${defaults.motion_max_lux} lx` : "keine Lux-Grenze"];
  if (!defaults.motion_only_when_dark && defaults.motion_max_lux != null && defaults.motion_bright_off_seconds != null) {
    globalBrightParts.push(brightOffSummary(defaults));
  }
  const globalSwitchParts = [
    relay
      ? RELAY_SWITCH_ACTIONS.find(([k]) => k === defaults.switch_action)?.[1] || switchActionShort(defaults.switch_action)
      : switchActionShort(defaults.switch_action),
  ];
  if (!relay && BRIGHT_ACTIONS.includes(defaults.switch_action)) {
    globalSwitchParts.push(`${defaults.switch_brightness_pct} %`);
    if (defaults.switch_kelvin) globalSwitchParts.push(kelvinLabel(defaults.switch_kelvin));
  }
  globalSwitchParts.push(...switchPauseParts(defaults));

  // Motion sensor overrides
  const activeMotionOvs = motionSensors.filter((eid) =>
    hasActiveSensorOverride(rs.sensor_overrides?.[eid], rs)
  );
  const renderSensorOverrideRow = (eid, { showReset = false } = {}) => {
    const ov = rs.sensor_overrides?.[eid] || {
      enabled: true,
      scene: null,
      off_minutes: null,
      off_action: null,
      off_scene: null,
      max_lux: null,
      only_when_dark: null,
    };
    const effOvOffAction = ov.off_action || effOffAction;
    const darkVal = ov.only_when_dark === true ? "true" : ov.only_when_dark === false ? "false" : "";
    return `
      <div class="override-row">
        <label class="check-row" style="margin:0;min-width:170px;">
          <input type="checkbox" data-mro="${escapeHtml(room.id)}|${escapeHtml(eid)}|enabled" ${ov.enabled !== false ? "checked" : ""} />
          <b>${escapeHtml(nameOf(cat, eid))}</b>
        </label>
        ${
          ov.enabled !== false
            ? `<div class="override-fields">
                ${sceneSelect(`data-mro="${escapeHtml(room.id)}|${escapeHtml(eid)}|scene"`, cat, room, ov.scene, rs.motion_scene ? "Szene: wie Raum" : "Szene auswählen")}
                <input type="number" min="0" max="720" step="0.5" value="${ov.off_minutes ?? ""}" placeholder="Min. (wie Raum)" title="Eigene Nachlaufzeit (Minuten)" style="width:120px;" data-mro="${escapeHtml(room.id)}|${escapeHtml(eid)}|off_minutes" />
                ${
                  effLuxSensor
                    ? `<input type="number" min="0" step="1" value="${ov.max_lux ?? ""}" placeholder="Lux (wie Raum)" title="Eigene Lux-Grenze" style="width:116px;" data-mro="${escapeHtml(room.id)}|${escapeHtml(eid)}|max_lux" />`
                    : ""
                }
                <select title="Nur bei Dunkelheit" style="width:160px;" data-mro="${escapeHtml(room.id)}|${escapeHtml(eid)}|only_when_dark">
                  <option value="" ${darkVal === "" ? "selected" : ""}>Dunkelheit: wie Raum</option>
                  <option value="true" ${darkVal === "true" ? "selected" : ""}>Nur dunkel</option>
                  <option value="false" ${darkVal === "false" ? "selected" : ""}>Immer</option>
                </select>
              </div>`
            : `<span class="badge badge-lock">In diesem Modus aus</span>`
        }
        ${
          showReset
            ? `<button type="button" class="btn btn-sm" data-mro-reset="${escapeHtml(room.id)}|${escapeHtml(eid)}">Abweichung zurücksetzen</button>`
            : ""
        }
      </div>`;
  };

  let motionOverridesHtml = "";
  if (gMotion) {
    motionOverridesHtml = globalDeviceHint("Bewegungsmelder", motionSensors, cat);
  } else if (motionSensors.length === 1) {
    const eid = motionSensors[0];
    if (activeMotionOvs.length === 0) {
      motionOverridesHtml = `<div class="item-meta" style="margin-top:8px;">Bewegungsmelder: <b>${escapeHtml(nameOf(cat, eid))}</b></div>`;
    } else {
      motionOverridesHtml = `<div style="margin-top:10px;">
        <div class="warn-hint" style="margin-bottom:6px;">Für diesen Bewegungsmelder ist noch eine Einzel-Abweichung gespeichert.</div>
        ${renderSensorOverrideRow(eid, { showReset: true })}
      </div>`;
    }
  } else if (motionSensors.length > 1) {
    const key = `motion:${room.id}`;
    const defOpen = activeMotionOvs.length > 0;
    const isOpen = isSubPanelOpen(openSubPanels, key, defOpen);
    motionOverridesHtml = `<div style="margin-top:10px;">
      <button type="button" class="subpanel-toggle" data-subpanel="${escapeHtml(key)}" data-default-open="${defOpen ? "1" : "0"}">
        <span>Einzelne Bewegungsmelder abweichend einstellen (${motionSensors.length})</span>
        ${activeMotionOvs.length > 0 ? `<span class="badge badge-info">${activeMotionOvs.length} abweichend</span>` : ""}
        <span style="margin-left:auto;">${isOpen ? "▴" : "▾"}</span>
      </button>
      ${isOpen ? `<div style="margin-top:6px;">${motionSensors.map((eid) => renderSensorOverrideRow(eid)).join("")}</div>` : ""}
    </div>`;
  }

  // Switch overrides & header badge
  const activeSwitchOvs = switches.filter((eid) =>
    hasActiveSwitchOverride(rs.switch_overrides?.[eid])
  );
  let switchBadgeLabel = switchActionShort(b.switch_action);
  let switchBadgeCls = b.switch_action === "ignore" ? "badge-lock" : "badge-info";
  if (switches.length === 1 && activeSwitchOvs.length === 1) {
    const singleOv = rs.switch_overrides?.[switches[0]];
    if (singleOv?.enabled === false) {
      switchBadgeLabel = "Gesperrt";
      switchBadgeCls = "badge-lock";
    } else {
      const effSwAction = singleOv?.action || b.switch_action;
      switchBadgeLabel = switchActionShort(effSwAction);
      switchBadgeCls = effSwAction === "ignore" ? "badge-lock" : "badge-info";
    }
  }

  const renderSwitchOverrideRow = (eid, { showReset = false } = {}) => {
    const ov = rs.switch_overrides?.[eid] || {
      enabled: true,
      action: null,
      scene: null,
      brightness_pct: null,
      pause_minutes: null,
      quiet_minutes: null,
    };
    const effAction = ov.action || b.switch_action;
    const { selected } = modeTargetSelection(room, rs, "switch_targets", eid);
    const targets = targetLights(room).filter((id) => !selected || selected.includes(id));
    const wled = targets.filter(isWledDevice);
    const primary = targets.filter((id) => !isWledDevice(id));
    const relayOnly = primary.length > 0 && primary.every((id) => isRelayTarget(cat, id));
    const mixed = !relayOnly && primary.some((id) => isRelayTarget(cat, id));
    const wledOnly = wled.length > 0 && !primary.length;
    const relayActions = [
      ["on", "Relais auf AN"], ["off", "Relais auf AUS"], ["toggle", "Relais umschalten"],
    ];
    const actions = relayOnly ? [...relayActions] : [
      ["toggle", "Hell / Aus umschalten"],
      ["bright", "Immer erst hell (nochmal = aus)"],
      ["bright_normal", "Hell / zurück auf normal"],
      ["on", "Einschalten"],
      ["off", "Licht ausschalten"],
      ["max_on", "Max Hell (100 %, 4.000 K)"],
      ["scene", "Szene schalten (nochmal = aus)"],
      ["scene_on", "Hue-Szene aktivieren"],
    ];
    // Keep an existing legacy action visible until the user chooses a replacement.
    const actionLabel = (key) =>
      actions.find(([id]) => id === key)?.[1] || switchActionShort(key);
    if (ov.action && !actions.some(([id]) => id === ov.action)) {
      actions.push([ov.action, switchActionShort(ov.action)]);
    }
    const targetBadge = selected
      ? (selected.length
          ? `<span class="badge badge-info">→ ${selected.map((id) => escapeHtml(nameOf(cat, id))).join(", ")}${relayOnly ? " · Relais" : ""}</span>`
          : `<span class="badge badge-lock">Keine Leuchte</span>`)
      : `<span class="badge badge-info">→ Alle im Raum${relayOnly ? " · Relais" : ""}</span>`;
    const hasBrightness = !relayOnly && !wledOnly && BRIGHT_ACTIONS.includes(effAction);
    const wledFields = wled.map((target) => {
      const field = `${escapeHtml(room.id)}|${escapeHtml(eid)}|`;
      const rule = ov.wled_actions?.[target] || {};
      const entry = findEntry(cat, target);
      const presets = [...new Set([...(entry?.options || []), ...(rule.preset ? [rule.preset] : [])])];
      const wActions = [
        ["on", "WLED einschalten"], ["off", "WLED ausschalten"], ["toggle", "WLED umschalten"],
      ];
      if (entry?.preset_entity_id || rule.action === "preset") {
        wActions.push(["preset", "Preset aktivieren"]);
      }
      return `<label class="field">WLED · ${escapeHtml(nameOf(cat, target))}
        <select data-mrsw="${field}wled_action|${escapeHtml(target)}">
          <option value="">Ein/Aus wie Raumaktion</option>
          ${options(wActions, rule.action)}
        </select>
      </label>
      ${rule.action === "preset" ? `<label class="field">WLED-Preset
        <select data-mrsw="${field}wled_preset|${escapeHtml(target)}">
          <option value="">Preset auswählen</option>
          ${options(presets.map((preset) => [preset, preset]), rule.preset)}
        </select>
      </label>` : ""}`;
    }).join("");
    const hasOwn = showReset || hasActiveSwitchOverride(ov);
    return `
      <div class="room-box" style="margin-top:8px;padding:10px 12px;">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <label class="check-row" style="margin:0;">
            <input type="checkbox" data-mrsw="${escapeHtml(room.id)}|${escapeHtml(eid)}|enabled" ${ov.enabled !== false ? "checked" : ""} />
            <b>${escapeHtml(nameOf(cat, eid))}</b>
          </label>
          ${targetBadge}
          <span style="margin-left:auto;display:flex;align-items:center;gap:6px;">
            ${ov.enabled === false ? `<span class="badge badge-lock">Schalter gesperrt</span>` : ""}
            ${hasOwn ? `<button type="button" class="btn btn-sm" data-mrsw-reset="${escapeHtml(room.id)}|${escapeHtml(eid)}">${showReset ? "Auf Raum-Standard zurücksetzen" : "Zurücksetzen"}</button>` : ""}
          </span>
        </div>
        ${
          ov.enabled !== false
            ? `<div class="form-grid compact" style="margin-top:8px;">
                ${wledOnly ? "" : `<label class="field">${relayOnly && wled.length ? "Relaisaktion" : mixed || wled.length ? "Leuchtenaktion" : "Aktion"}
                <select aria-label="Aktion für ${escapeHtml(nameOf(cat, eid))}" data-mrsw="${escapeHtml(room.id)}|${escapeHtml(eid)}|action">
                  <option value="" ${!ov.action ? "selected" : ""}>Wie Raum (${escapeHtml(actionLabel(b.switch_action))})</option>
                  ${options(actions, ov.action)}
                </select>
                </label>`}
                ${mixed ? `<label class="field">Relaisaktion
                  <select data-mrsw="${escapeHtml(room.id)}|${escapeHtml(eid)}|relay_action">
                    <option value="">Wie Leuchtenaktion</option>
                    ${options(relayActions, ov.relay_action)}
                  </select>
                </label>` : ""}
                ${
                  !relayOnly && !wledOnly && ["scene", "scene_on"].includes(effAction)
                    ? `<label class="field">Szene
                        ${sceneSelect(`data-mrsw="${escapeHtml(room.id)}|${escapeHtml(eid)}|scene"`, cat, room, ov.scene, rs.switch_scene ? "Szene: wie Raum" : "Szene auswählen")}
                      </label>`
                    : ""
                }
                ${
                  hasBrightness
                    ? `<label class="field">Helligkeit (%)
                        <input type="number" min="1" max="100" step="1" value="${ov.brightness_pct ?? ""}" placeholder="${b.switch_brightness_pct}" data-mrsw="${escapeHtml(room.id)}|${escapeHtml(eid)}|brightness_pct" />
                      </label>`
                    : ""
                }
                ${
                  b.motion_enabled && effAction !== "ignore"
                    ? renderSwitchPauseFields(
                        effAction,
                        (field) =>
                          `value="${ov[field] ?? ""}" placeholder="Standard (${b[`switch_${field}`]})" data-mrsw="${escapeHtml(room.id)}|${escapeHtml(eid)}|${field}"`,
                        // Relays and WLED lamps with their own action can end up either way.
                        ov.relay_action || Object.keys(ov.wled_actions || {}).length ? { on: true, off: true } : {}
                      )
                    : ""
                }
                ${wledFields}
              </div>
              ${hasBrightness ? `<div style="margin-top:8px;">${renderSwitchKelvinOverride(room.id, eid, ov.kelvin, b.switch_kelvin)}</div>` : ""}`
            : ""
        }
      </div>`;
  };

  const multiIndividual =
    !gSwitch &&
    switches.length > 1 &&
    !(b.switch_action === "ignore" && activeSwitchOvs.length === 0);
  let switchOverridesHtml = "";
  if (gSwitch) {
    switchOverridesHtml = globalDeviceHint("Schalter", switches, cat);
  } else if (switches.length === 1) {
    const eid = switches[0];
    switchOverridesHtml = `<div style="margin-top:10px;">
      ${renderSwitchOverrideRow(eid, { showReset: activeSwitchOvs.length > 0 })}
    </div>`;
  } else if (multiIndividual) {
    switchOverridesHtml = `<div style="margin-top:6px;">
      <div class="item-meta" style="margin-bottom:4px;">Jede Taste / jeder Schalter kann hier einzeln eingestellt werden.</div>
      ${switches.map((eid) => renderSwitchOverrideRow(eid)).join("")}
    </div>`;
  } else if (switches.length > 1) {
    const key = `switch:${room.id}`;
    const defOpen = activeSwitchOvs.length > 0;
    const isOpen = isSubPanelOpen(openSubPanels, key, defOpen);
    const label = `Einzelne Schalter trotzdem freigeben (${switches.length})`;
    switchOverridesHtml = `<div style="margin-top:10px;">
      <button type="button" class="subpanel-toggle" data-subpanel="${escapeHtml(key)}" data-default-open="${defOpen ? "1" : "0"}">
        <span>${escapeHtml(label)}</span>
        ${activeSwitchOvs.length > 0 ? `<span class="badge badge-info">${activeSwitchOvs.length} individuell</span>` : ""}
        <span style="margin-left:auto;">${isOpen ? "▴" : "▾"}</span>
      </button>
      ${isOpen ? `<div style="margin-top:6px;">${switches.map((eid) => renderSwitchOverrideRow(eid)).join("")}</div>` : ""}
    </div>`;
  }

  // Window overrides
  const activeWinOvs = windows.filter((eid) =>
    hasActiveWindowOverride(rs.window_overrides?.[eid])
  );
  let windowOverridesHtml = "";
  if (gWindow) {
    windowOverridesHtml = globalDeviceHint("Kontakt", windows, cat);
  } else if (windows.length === 1 && activeWinOvs.length === 0 && !WINDOW_LIGHT_ACTIONS.includes(b.window_action)) {
    windowOverridesHtml = `<div class="item-meta" style="margin-top:8px;">Kontakt: <b>${escapeHtml(nameOf(cat, windows[0]))}</b></div>`;
  } else if (windows.length >= 1) {
    const key = `window:${room.id}`;
    const defOpen = activeWinOvs.length > 0;
    const isOpen = isSubPanelOpen(openSubPanels, key, defOpen);
    windowOverridesHtml = `<div style="margin-top:10px;">
      <button type="button" class="subpanel-toggle" data-subpanel="${escapeHtml(key)}" data-default-open="${defOpen ? "1" : "0"}">
        <span>Einzelne Fenster / Türen abweichend einstellen (${windows.length})</span>
        ${activeWinOvs.length > 0 ? `<span class="badge badge-info">${activeWinOvs.length} abweichend</span>` : ""}
        <span style="margin-left:auto;">${isOpen ? "▴" : "▾"}</span>
      </button>
      ${
        isOpen
          ? `<div style="margin-top:6px;">${windows
              .map((eid) => {
                const ov = rs.window_overrides?.[eid] || { action: null };
                const action = ov.action || b.window_action;
                return `
                  <div class="override-row">
                    <span style="min-width:170px;"><b>${escapeHtml(nameOf(cat, eid))}</b></span>
                    <div class="override-fields">
                      <select data-mrw="${escapeHtml(room.id)}|${escapeHtml(eid)}|action" style="min-width:210px;">
                        <option value="" ${!ov.action ? "selected" : ""}>Wie Raum (${escapeHtml(windowActionLabel(b.window_action))})</option>
                        ${options(WINDOW_ACTIONS, ov.action)}
                      </select>
                      <label class="unit-field" title="Reagiert erst, wenn so lange offen ist (leer = wie Raum)">Verzögerung
                        <input type="number" min="0" max="3600" step="1" placeholder="${Number(b.window_delay_seconds || 0)}"
                          value="${ov.delay_seconds ?? ""}" data-mrw="${escapeHtml(room.id)}|${escapeHtml(eid)}|delay_seconds" /> s</label>
                      ${
                        WINDOW_LIGHT_ACTIONS.includes(action)
                          ? sceneSelect(`data-mrw="${escapeHtml(room.id)}|${escapeHtml(eid)}|scene"`, cat, room, ov.scene, "Licht wie bei Bewegung")
                          : ""
                      }
                      ${ov.action ? windowHintHtml(ov.action, b) : ""}
                    </div>
                  </div>`;
              })
              .join("")}</div>`
          : ""
      }
    </div>`;
  }

  return `
    ${renderModeTargets(room, rs, cat, openSubPanels)}
    ${
      powerList.length
        ? `<div class="power-note">
            ${kindTagHtml({ entity_id: powerList[0], kind: "power_switch" }, cat)}
            <span><b>Bleibt bei Licht-Aus an:</b> ${powerList.map((eid) => escapeHtml(nameOf(cat, eid))).join(", ")}</span>
          </div>`
        : ""
    }
    ${renderFoldCard(
      {
        scope: room.id,
        part: "use_global_activate",
        openSubPanels,
        icon: "mdi:lightbulb-on-outline",
        label: "Lichtstimmung beim Modus-Start",
        info:
          off("use_global_activate")
            ? ""
            : start.action === "scene" && rs.activate_scene
              ? `Szene ${nameOf(cat, rs.activate_scene)}`
              : activateSummary(start.action, relay ? null : start),
        right: renderSegToggle(room.id, "use_global_activate", start.global, off("use_global_activate")),
      },
      off("use_global_activate")
        ? switchedOffHint("Beim Start dieses Modus ändert sich das Licht in diesem Raum nicht.")
        : `${
        start.global
          ? `<div class="global-hint"><span><b>Global</b> („${escapeHtml(profile.name)}“): ${escapeHtml(activateSummary(start.action, relay ? null : start))}</span></div>`
          : `<div class="form-grid compact">
        <label class="field">Beim Aktivieren des Modus
          <select data-mr="${escapeHtml(room.id)}|on_activate">${options(ACTIVATE_ACTIONS, rs.on_activate)}</select>
        </label>
        ${rs.on_activate === "light" && !relay ? renderActivateLightFields(room.id, start) : ""}
        ${
          rs.on_activate === "scene"
            ? `<label class="field">Szene
                ${sceneSelect(`data-mr="${escapeHtml(room.id)}|activate_scene"`, cat, room, rs.activate_scene, "Szene wählen…")}
              </label>`
            : ""
        }
      </div>
      ${rs.on_activate === "keep" ? ACTIVATE_KEEP_HINT : ""}
      ${rs.on_activate === "items" ? renderRoomItems(room, rs, cat) : ""}`
      }
      ${
        start.action !== "keep"
          ? `<div style="margin-top:8px;"><button type="button" class="btn btn-sm" data-mr-preview="${escapeHtml(room.id)}"><ha-icon icon="mdi:play"></ha-icon> Live testen</button></div>`
          : ""
      }`
    )}
    ${renderBaseLight(room, rs, profile, cat, openSubPanels, { sun: DAYLIGHT.status, queries })}
    ${renderDeviceLights(room, rs, cat, openSubPanels, { queries, live })}

    ${
      motionSensors.length === 0
        ? `<div class="sub-card muted">
            <div class="sub-card-title" style="margin-bottom:4px;">
              <ha-icon icon="mdi:motion-sensor" style="--mdc-icon-size:17px;"></ha-icon>
              Bewegungsmelder
              <span class="badge badge-info">Keiner im Raum</span>
            </div>
            <div class="item-meta">Diesem Raum sind keine Bewegungsmelder zugeordnet.</div>
          </div>`
        : renderFoldCard(
            {
              scope: room.id,
              part: "use_global_motion",
              openSubPanels,
              icon: "mdi:motion-sensor",
              label: "Bewegungsmelder",
              badges: off("use_global_motion")
                ? ""
                : (open) =>
                    motionBadge(b)(open) +
                    (exceptions ? `<span class="badge badge-info">${exceptionCount(exceptions)}</span>` : ""),
              info: off("use_global_motion") ? "" : [
                !gMotion && activeMotionOvs.length ? `${activeMotionOvs.length} abweichend` : "",
                variantCount(rs.variants?.length),
              ]
                .filter(Boolean)
                .join(" · "),
              right: renderSegToggle(room.id, "use_global_motion", gMotion, off("use_global_motion")),
            },
            off("use_global_motion")
              ? switchedOffHint("Bewegung schaltet in diesem Raum kein Licht.")
              : `${
              gMotion
                ? `<div class="global-hint">
                    <span><b>Global${relay ? " · Relais" : ""}</b> („${escapeHtml(profile.name)}“): ${escapeHtml(globalMotionParts.join(" · "))}</span>
                    ${
                      !defaults.motion_enabled
                        ? `<button type="button" class="btn btn-sm btn-primary" data-mr-enable-motion="${escapeHtml(room.id)}">Für diesen Raum aktivieren</button>`
                        : ""
                    }
                  </div>
                  ${renderMotionTimeWindow(room, rs, defaults, gMotion)}`
                : `<div class="motion-head-row">
                    <label class="check-row"><input type="checkbox" data-rb="${escapeHtml(room.id)}|motion_enabled" ${b.motion_enabled ? "checked" : ""} /> Bewegungsmelder schalten das Licht</label>
                    ${
                      b.motion_enabled
                        ? `<label class="field">Nur aktiv von
                            <input type="time" value="${escapeHtml(rs.motion_time_from || "")}" data-mr-time="${escapeHtml(room.id)}|motion_time_from" />
                          </label>
                          <label class="field">bis
                            <input type="time" value="${escapeHtml(rs.motion_time_to || "")}" data-mr-time="${escapeHtml(room.id)}|motion_time_to" />
                          </label>`
                        : ""
                    }
                  </div>
                  ${
                    b.motion_enabled && (rs.motion_time_from || rs.motion_time_to)
                      ? `<div class="item-meta" style="margin-bottom:8px;">Bewegungsmelder reagieren hier nur von ${escapeHtml(rs.motion_time_from || "00:00")} bis ${escapeHtml(rs.motion_time_to || "23:59")} Uhr. <button type="button" class="btn btn-sm" data-mr-time-clear="${escapeHtml(room.id)}">Zeitfenster entfernen</button></div>`
                      : ""
                  }`
            }
            ${
              b.motion_enabled
                ? `<div class="motion-flow" data-motion-flow-for="${escapeHtml(room.id)}" data-flow-on="${escapeHtml(flowOn)}" data-flow-off="${escapeHtml(flowOff)}">
                    ${buildMotionFlowHtml(flowOn, offTimeText(b), flowOff)}
                  </div>
                  ${b.motion_off_auto && !staysOn(b) ? renderLearned(learned, cat) : ""}
                  ${relay ? RELAY_HINT : ""}
                  ${
                    !gMotion && !relay && !baseMotion
                      ? `<label class="check-row" style="margin:6px 0;"><input type="checkbox" data-rb="${escapeHtml(room.id)}|motion_daylight" ${b.motion_daylight ? "checked" : ""} /> Tagesverlauf: Licht folgt den Tagesphasen (Natürliches Licht)</label>`
                      : ""
                  }
                  ${
                    !gMotion && !relay && !baseMotion && !b.motion_daylight && !rs.motion_scene
                      ? renderMotionLightFields(room.id, b)
                      : ""
                  }
                  ${baseMotion ? `<div class="item-meta">Das Licht bei Bewegung ist oben beim Grundlicht unter „Erweitert“ eingestellt.</div>` : ""}
                  <div class="form-grid compact">
                    ${
                      !baseMotion &&
                      (!b.motion_daylight || relay) &&
                      (rs.motion_scene || (!relay && isSubPanelOpen(openSubPanels, `mscene:${room.id}`, false)))
                        ? `<label class="field">Szene bei Bewegung (statt Licht an)
                            ${sceneSelect(`data-mr="${escapeHtml(room.id)}|motion_scene"`, cat, room, rs.motion_scene, "Keine – einfach Licht an")}
                          </label>`
                        : ""
                    }
                    ${
                      !gMotion
                        ? `${renderOffTime(room.id, b, { label: offMinutesFieldLabel() })}
                          ${relay ? "" : renderDimBeforeOff(room.id, { ...b, motion_off_action: "off" })}
`
                        : ""
                    }
                  </div>
                  ${b.motion_daylight && !gMotion && !relay ? renderRoomDaylight(room, rs, cat, openSubPanels) : ""}
                  ${
                    !relay &&
                    !baseMotion &&
                    !b.motion_daylight &&
                    !rs.motion_scene &&
                    !isSubPanelOpen(openSubPanels, `mscene:${room.id}`, false)
                      ? `<button type="button" class="btn btn-sm" style="margin-top:6px;" data-subpanel="mscene:${escapeHtml(room.id)}" data-default-open="0"><ha-icon icon="mdi:palette-outline"></ha-icon> Erweitert: Szene statt Licht an</button>`
                      : ""
                  }
                  ${renderMotionLamps(room, rs, cat, openSubPanels, {
                    scene: byScene,
                    daylight: b.motion_daylight && !relay,
                    global: gMotion,
                  })}
                  ${motionOverridesHtml}`
                : gMotion
                  ? ""
                  : `<div class="item-meta">In diesem Raum sind Bewegungsmelder in „${escapeHtml(profile.name)}“ ausgeschaltet.</div>`
            }
            ${renderVariants(room, rs, cat, openSubPanels)}`
          )
    }

    ${
      motionSensors.length > 0 && b.motion_enabled
        ? renderFoldCard(
            {
              scope: room.id,
              part: "use_global_brightness",
              openSubPanels,
              icon: "mdi:brightness-6",
              label: "Helligkeit",
              info: off("use_global_brightness") ? "" : brightnessInfo(b, Boolean(effLuxSensor)),
              right: renderSegToggle(room.id, "use_global_brightness", gBright, off("use_global_brightness")),
            },
            off("use_global_brightness")
              ? switchedOffHint("Licht bei Bewegung geht hier immer an, egal wie hell es ist.")
              : `${
              gBright
                ? `<div class="global-hint" style="flex-direction:column;align-items:flex-start;gap:2px;"><span><b>Global</b> („${escapeHtml(profile.name)}“): ${escapeHtml(globalBrightParts.join(" · "))}</span><span>${escapeHtml(globalLuxSource)}</span></div>
                   ${
                     defaults.motion_max_lux != null && !globalLuxSensor
                       ? `<div class="warn-hint">Kein Helligkeitssensor zugeordnet – Lux-Grenze (&lt; ${defaults.motion_max_lux} lx) greift erst mit Sensor.</div>`
                       : ""
                   }`
                : `<div class="seg-toggle" role="group" aria-label="Helligkeitsprüfung" style="margin-bottom:10px;">
                    <button type="button" class="seg-btn ${!b.motion_only_when_dark ? "active" : ""}" aria-pressed="${!b.motion_only_when_dark}" data-rb-set="${escapeHtml(room.id)}|motion_only_when_dark|0">Helligkeitssensor</button>
                    <button type="button" class="seg-btn ${b.motion_only_when_dark ? "active" : ""}" aria-pressed="${Boolean(b.motion_only_when_dark)}" data-rb-set="${escapeHtml(room.id)}|motion_only_when_dark|1">Dunkelheit (Sonne ist untergegangen)</button>
                  </div>
                  ${
                    b.motion_only_when_dark
                      ? `<div class="item-meta">Bewegungsmelder schalten nur zwischen Sonnenuntergang und Sonnenaufgang.</div>`
                      : `<div class="form-grid compact">
                          <label class="field">Helligkeitssensor
                            <select data-rb="${escapeHtml(room.id)}|motion_lux_sensor">
                              <option value="" ${!b.motion_lux_sensor ? "selected" : ""}>${room.lux_sensor ? `Raum-Sensor (${escapeHtml(nameOf(cat, room.lux_sensor))})` : "Keiner"}</option>
                              ${luxOpts
                                .map(
                                  (e) =>
                                    `<option value="${escapeHtml(e.entity_id)}" ${b.motion_lux_sensor === e.entity_id ? "selected" : ""}>${escapeHtml(e.name)}</option>`
                                )
                                .join("")}
                              ${
                                b.motion_lux_sensor && !luxOpts.some((e) => e.entity_id === b.motion_lux_sensor)
                                  ? `<option value="${escapeHtml(b.motion_lux_sensor)}" selected>${escapeHtml(b.motion_lux_sensor)}</option>`
                                  : ""
                              }
                            </select>
                          </label>
                          <label class="field">Nur einschalten unter … Lux (leer = immer)
                            <input type="number" min="0" step="1" value="${b.motion_max_lux ?? ""}" data-rb="${escapeHtml(room.id)}|motion_max_lux" />
                          </label>
                          ${renderBrightOffField(room.id, b)}
                        </div>
                        ${
                          b.motion_max_lux != null && !effLuxSensor
                            ? `<div class="warn-hint" style="margin-top:8px;">Kein Helligkeitssensor gewählt – die Lux-Grenze greift erst, sobald ein Sensor gewählt ist.</div>`
                            : ""
                        }`
                  }`
            }`
          )
        : ""
    }

    ${
      switches.length === 0
        ? `<div class="sub-card muted">
            <div class="sub-card-title" style="margin-bottom:4px;">
              <ha-icon icon="mdi:light-switch" style="--mdc-icon-size:17px;"></ha-icon>
              Lichtschalter / Taster
              <span class="badge badge-info">Keiner im Raum</span>
            </div>
            <div class="item-meta">Diesem Raum sind keine Lichtschalter oder Taster zugeordnet.</div>
          </div>`
        : renderFoldCard(
            {
              scope: room.id,
              part: "use_global_switch",
              openSubPanels,
              icon: "mdi:light-switch",
              label: "Lichtschalter / Taster",
              badges: off("use_global_switch") ? "" : `${multiIndividual && activeSwitchOvs.length === switches.length ? "" : `<span class="badge ${switchBadgeCls}">${escapeHtml(switchBadgeLabel)}</span>`}
              ${!gSwitch && switches.length > 1 && activeSwitchOvs.length > 0 ? `<span class="badge badge-info">${activeSwitchOvs.length} Tasten individuell</span>` : ""}`,
              right: renderSegToggle(room.id, "use_global_switch", gSwitch, off("use_global_switch")),
            },
            off("use_global_switch")
              ? switchedOffHint("Die Lichtschalter dieses Raums lösen in IQLight nichts aus.")
              : `${
              gSwitch
                ? `<div class="global-hint"><span><b>Global${relay ? " · Relais" : ""}</b>: ${escapeHtml(globalSwitchParts.join(" · "))}</span></div>
                   ${
                     ["scene", "scene_on"].includes(b.switch_action)
                       ? `<div class="form-grid compact" style="margin-top:8px;">
                           <label class="field">Szene für den Lichtschalter
                             ${sceneSelect(`data-mr="${escapeHtml(room.id)}|switch_scene"`, cat, room, rs.switch_scene, "Keine Szene – hell schalten")}
                           </label>
                         </div>`
                       : ""
                   }
                   ${switchOverridesHtml}`
                : multiIndividual
                  ? `${switchOverridesHtml}
                     ${(() => {
                       const defKey = `switch-default:${room.id}`;
                       const defOpen = isSubPanelOpen(openSubPanels, defKey, false);
                       const defSummary = [switchActionShort(b.switch_action), ...switchPauseParts(b)].join(" · ");
                       return `<div style="margin-top:10px;">
                         <button type="button" class="subpanel-toggle" data-subpanel="${escapeHtml(defKey)}" data-default-open="0">
                           <span>Raum-Standard für Tasten ohne eigene Auswahl (${escapeHtml(defSummary)})</span>
                           <span style="margin-left:auto;">${defOpen ? "▴" : "▾"}</span>
                         </button>
                         ${
                           defOpen
                             ? `<div style="margin-top:8px;">
                                 <div class="form-grid compact" style="margin-bottom:8px;">
                                   <label class="field">Lichtschalter gedrückt
                                     <select data-rb="${escapeHtml(room.id)}|switch_action">${options(relay ? [...RELAY_SWITCH_ACTIONS, ...SWITCH_ACTIONS.filter(([k]) => k === b.switch_action && !RELAY_SWITCH_ACTIONS.some(([r]) => r === k))] : switchActionOptions(SWITCH_ACTIONS, b.switch_action), b.switch_action)}</select>
                                   </label>
                                   ${
                                     !relay && BRIGHT_ACTIONS.includes(b.switch_action)
                                       ? `<label class="field">Helligkeit beim Einschalten (%)
                                           <input type="number" min="1" max="100" step="1" value="${b.switch_brightness_pct}" data-rb="${escapeHtml(room.id)}|switch_brightness_pct" />
                                         </label>
                                         ${renderKelvinField(room.id, b.switch_kelvin)}`
                                       : ""
                                   }
                                   ${renderRoomSwitchPause(room.id, b)}
                                 </div>
                                 ${
                                   ["scene", "scene_on"].includes(b.switch_action)
                                     ? `<div class="form-grid compact">
                                         <label class="field">Szene für den Lichtschalter
                                           ${sceneSelect(`data-mr="${escapeHtml(room.id)}|switch_scene"`, cat, room, rs.switch_scene, "Keine Szene – hell schalten")}
                                         </label>
                                       </div>`
                                     : ""
                                 }
                               </div>`
                             : ""
                         }
                       </div>`;
                     })()}`
                  : `<div class="form-grid compact" style="margin-bottom:8px;">
                      <label class="field">Lichtschalter gedrückt
                        <select data-rb="${escapeHtml(room.id)}|switch_action">${options(relay ? [...RELAY_SWITCH_ACTIONS, ...SWITCH_ACTIONS.filter(([k]) => k === b.switch_action && !RELAY_SWITCH_ACTIONS.some(([r]) => r === k))] : switchActionOptions(SWITCH_ACTIONS, b.switch_action), b.switch_action)}</select>
                      </label>
                      ${
                        !relay && BRIGHT_ACTIONS.includes(b.switch_action)
                          ? `<label class="field">Helligkeit beim Einschalten (%)
                              <input type="number" min="1" max="100" step="1" value="${b.switch_brightness_pct}" data-rb="${escapeHtml(room.id)}|switch_brightness_pct" />
                            </label>
                            ${renderKelvinField(room.id, b.switch_kelvin)}`
                          : ""
                      }
                      ${renderRoomSwitchPause(room.id, b)}
                    </div>
                    ${
                      ["scene", "scene_on"].includes(b.switch_action)
                        ? `<div class="form-grid compact">
                            <label class="field">Szene für den Lichtschalter
                              ${sceneSelect(`data-mr="${escapeHtml(room.id)}|switch_scene"`, cat, room, rs.switch_scene, "Keine Szene – hell schalten")}
                            </label>
                          </div>`
                        : ""
                    }
                    ${switchOverridesHtml}`
            }`
          )
    }

    ${
      windows.length === 0
        ? `<div class="sub-card muted">
            <div class="sub-card-title" style="margin-bottom:4px;">
              <ha-icon icon="mdi:window-open-variant" style="--mdc-icon-size:17px;"></ha-icon>
              Fenster / Türen
              <span class="badge badge-info">Keins im Raum</span>
            </div>
            <div class="item-meta">Diesem Raum sind keine Fenster- oder Türkontakte zugeordnet.</div>
          </div>`
        : renderFoldCard(
            {
              scope: room.id,
              part: "use_global_window",
              openSubPanels,
              icon: "mdi:window-open-variant",
              label: "Fenster / Türen",
              badges: off("use_global_window") ? "" : `<span class="badge ${b.window_action === "normal" ? "badge-info" : "badge-lock"}">${escapeHtml(windowActionLabel(b.window_action))}</span>`,
              info: !gWindow && !off("use_global_window") && activeWinOvs.length ? `${activeWinOvs.length} abweichend` : "",
              right: renderSegToggle(room.id, "use_global_window", gWindow, off("use_global_window")),
            },
            off("use_global_window")
              ? switchedOffHint("Fenster und Türen haben hier keinen Einfluss auf das Licht.")
              : `${
              gWindow
                ? `<div class="global-hint"><span><b>Global</b>: ${escapeHtml(windowActionLabel(defaults.window_action))}${Number(defaults.window_delay_seconds) > 0 ? ` (nach ${Number(defaults.window_delay_seconds)} s)` : ""}</span></div>`
                : `<div class="form-grid compact" style="margin-bottom:8px;">
                    <label class="field">Fenster / Tür offen
                      <select data-rb="${escapeHtml(room.id)}|window_action">${options(WINDOW_ACTIONS, b.window_action)}</select>
                    </label>
                    <label class="field">Verzögerung (Sekunden, 0 = sofort)
                      <input type="number" min="0" max="3600" step="1" value="${Number(b.window_delay_seconds || 0)}" data-rb="${escapeHtml(room.id)}|window_delay_seconds" />
                    </label>
                  </div>
                  ${windowHintHtml(b.window_action, b)}`
            }
            ${windowOverridesHtml}`
          )
    }`;
}

export function renderModeRooms(panel) {
  const p = panel._editProfile;
  const rooms = panel._state.rooms || [];
  const cat = panel._catalog || {};
  const defaults = { ...DEFAULT_BEHAVIOR, ...(p.room_defaults || {}) };

  if (!rooms.length) {
    return `
      <div class="section">
        <h2>Räume in diesem Modus</h2>
        <div class="item-meta">Lege zuerst im Tab <b>Räume</b> deine Räume mit Lichtern, Schaltern, Bewegungsmeldern und Fenstern an. Danach stellst du hier pro Raum ein, was in diesem Modus passiert.</div>
      </div>`;
  }

  return `
    <div class="section" id="global-defaults">
      <h2>Globale Vorgaben für „${escapeHtml(p.name)}“</h2>
      <div class="item-meta" style="margin-bottom:10px;">Gelten für alle Räume, bei denen die jeweilige Kategorie auf „Global“ steht.</div>
      ${renderGlobalDefaultsForm(defaults, cat, rooms, GLOBAL_TAB, roomsWithOwnActivate(p, rooms), globalBaseCard(panel, p), roomsWithFixedTime(p, rooms), panel._openSubPanels)}
    </div>
    <div class="section">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:12px;">
        <h2 style="margin:0;">Räume in diesem Modus (${rooms.length})</h2>
        <div style="display:flex;gap:6px;">
          <button type="button" class="btn btn-sm" id="btn-mr-expand">Alle aufklappen</button>
          <button type="button" class="btn btn-sm" id="btn-mr-collapse">Alle zuklappen</button>
        </div>
      </div>
      ${rooms
        .map((room) => {
          const rs = { ...emptyRoomSettings(defaults), ...((p.rooms || {})[room.id] || {}) };
          const b = effectiveRoomBehavior(defaults, rs);
          const hasOwn =
            rs.off.length ||
            motionExceptions(room, rs).length ||
            rs.device_lights.length ||
            !categoryFlag(rs, "use_global_motion") ||
            !categoryFlag(rs, "use_global_brightness") ||
            !categoryFlag(rs, "use_global_switch") ||
            !categoryFlag(rs, "use_global_window") ||
            !categoryFlag(rs, "use_global_activate") ||
            !usesGlobalBase(rs);
          const open = panel._openModeRooms.has(room.id);
          const color = room.color || "#3b82f6";
          const start = effectiveActivate(defaults, rs);
          const startScene = start.action === "scene" && rs.activate_scene ? ` (${nameOf(cat, rs.activate_scene)})` : "";
          return `
          <details class="room-box room-mode-box" style="border-left:4px solid ${escapeHtml(color)};" data-mr-details="${escapeHtml(room.id)}" ${open ? "open" : ""}>
            <summary>
              <span class="pill-icon sm" style="background:${escapeHtml(color)}"><ha-icon icon="${escapeHtml(room.icon)}" style="--mdc-icon-size:18px;"></ha-icon></span>
              <b>${escapeHtml(room.name)}</b>
              <span class="pill-badges">
                <span class="badge ${b.motion_enabled ? "badge-open" : "badge-lock"}">${b.motion_enabled ? "Bewegung an" : "Bewegung aus"}</span>
                <span class="badge ${b.switch_action === "ignore" ? "badge-lock" : "badge-info"}">${escapeHtml(switchActionShort(b.switch_action))}</span>
                ${b.window_action !== "normal" ? `<span class="badge badge-lock">${escapeHtml(windowActionLabel(b.window_action))}</span>` : ""}
                ${activeBaseLight(p, rs, roomOnlyRelays(room, cat)) ? `<span class="badge badge-info">Grundlicht</span>` : ""}
                ${activeDevices(rs).length ? `<span class="badge badge-info">Gerätelicht</span>` : ""}
                ${hasOwn ? `<span class="badge badge-info">eigene Regeln</span>` : ""}
              </span>
              <span class="item-meta" style="width:100%;">Start: ${escapeHtml(activateSummary(start.action, roomOnlyRelays(room, cat) ? null : start) + startScene)} · ${escapeHtml(behaviorSummary(b))}</span>
            </summary>
            <div class="room-box-body">
              ${renderSingleRoomModeBody(p, room, cat, panel._openSubPanels, panel._baseQuery, panel._state.room_status?.[room.id]?.learned, liveDevices(panel, p, room))}
            </div>
          </details>`;
        })
        .join("")}
    </div>`;
}

function roomItemEntities(room, cat) {
  const entities = (room.lights || []).map((eid) =>
    isWledDevice(eid) ? findEntry(cat, eid)?.preset_entity_id : eid
  );
  return [...new Set(entities.filter(Boolean))];
}

function renderRoomItems(room, rs, cat, { key = room.id, capture = true, scenes = true } = {}) {
  const items = rs.items || [];
  const k = escapeHtml(key);
  const missing = roomItemEntities(room, cat).filter((eid) => !items.some((i) => i.entity_id === eid));
  const sceneOpts = slotOptionsScenes(cat, room).filter(
    (s) => !items.some((i) => i.entity_id === s.entity_id)
  );
  return `
    <div style="margin-top:12px;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
        ${capture ? `<div style="${LABEL_CSS};margin:0;">Feste Lichtstimmung (${items.length})</div>` : ""}
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          ${capture ? `<button type="button" class="btn btn-sm" data-mr-capture="${escapeHtml(room.id)}"><ha-icon icon="mdi:camera-outline"></ha-icon> Aktuelles Licht des Raums übernehmen</button>` : ""}
        </div>
      </div>
      ${
        items.length === 0
          ? capture
            ? `<div class="item-meta">Stelle das Licht im Raum live ein und übernimm es mit einem Klick, oder füge unten Lampen, WLED-Presets oder Szenen hinzu.</div>`
            : `<div class="item-meta">Füge Lampen oder WLED-Presets hinzu, die in dieser Phase einen festen Wert bekommen.</div>`
          : items
              .map((item, idx) => {
                const displayName = item.name || nameOf(cat, item.entity_id);
                const catEntry = findEntry(cat, item.entity_id);
                const isLight = item.entity_id.startsWith("light.");
                const showColorPicker =
                  catEntry?.kind !== "iqlight_cct" &&
                  (!(catEntry?.supported_color_modes || []).length ||
                    catEntry.supported_color_modes.some((m) =>
                      ["rgb", "rgbw", "rgbww", "hs", "xy"].includes(String(m).toLowerCase())
                    ));
                const isSelect =
                  item.entity_id.startsWith("select.") ||
                  item.entity_id.startsWith("input_select.");
                const isSwitch = item.entity_id.startsWith("switch.");
                const pct = brightnessToPercent(item.brightness);
                const rgb = Array.isArray(item.rgb_color) ? item.rgb_color : null;
                const hex = rgb
                  ? `#${rgb.map((c) => Number(c).toString(16).padStart(2, "0")).join("")}`
                  : "#ffffff";
                const effects = Array.isArray(catEntry?.effect_list) ? catEntry.effect_list : [];
                const presetOpts = Array.isArray(catEntry?.options) ? catEntry.options : [];
                return `
                <div class="item-row">
                  <div class="item-left">
                    <span class="swatch" style="background:${itemSwatchColor(item)}"></span>
                    <div>
                      <div style="font-size:13px;font-weight:600;display:flex;align-items:center;gap:5px;flex-wrap:wrap;">${kindTagHtml(item.entity_id, cat)}${escapeHtml(displayName)}</div>
                      <div class="item-meta">${escapeHtml(itemSummary(item))}</div>
                    </div>
                  </div>
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    ${
                      isLight || isSwitch
                        ? `<button type="button" class="btn btn-sm" data-mri="${k}|${idx}|toggle">${item.state === "on" ? "An" : "Aus"}</button>`
                        : ""
                    }
                    ${
                      isLight && item.state === "on"
                        ? `<input type="number" min="1" max="100" value="${pct ?? 100}" style="width:68px;" data-mri="${k}|${idx}|bri" title="Helligkeit %" />
                           ${showColorPicker ? `<input type="color" value="${hex}" data-mri="${k}|${idx}|color" title="RGB-Farbe" />` : ""}
                           <input type="number" min="1500" max="10000" step="100" value="${item.color_temp_kelvin ?? ""}" placeholder="K" style="width:76px;" data-mri="${k}|${idx}|kelvin" title="Farbtemperatur in Kelvin" />
                           <span class="kelvin-btns">
                             <button type="button" class="btn btn-sm" data-mri="${k}|${idx}|kpreset|2700" title="Warmweiß 2700 K">W</button>
                             <button type="button" class="btn btn-sm" data-mri="${k}|${idx}|kpreset|4000" title="Neutralweiß 4000 K">N</button>
                             <button type="button" class="btn btn-sm" data-mri="${k}|${idx}|kpreset|6000" title="Kaltweiß 6000 K">K</button>
                           </span>
                           ${
                             effects.length
                               ? `<select style="width:130px;" data-mri="${k}|${idx}|effect" title="Effekt">
                                   <option value="">Kein Effekt</option>
                                   ${effects
                                     .map(
                                       (ef) =>
                                         `<option value="${escapeHtml(ef)}" ${item.effect === ef ? "selected" : ""}>${escapeHtml(ef)}</option>`
                                     )
                                     .join("")}
                                  </select>`
                               : ""
                           }`
                        : ""
                    }
                    ${
                      isSelect && presetOpts.length
                        ? `<select style="width:160px;" data-mri="${k}|${idx}|option">
                            ${presetOpts
                              .map(
                                (opt) =>
                                  `<option value="${escapeHtml(opt)}" ${item.option === opt ? "selected" : ""}>${escapeHtml(opt)}</option>`
                              )
                              .join("")}
                           </select>`
                        : ""
                    }
                    <button type="button" class="btn btn-sm btn-danger" data-mri="${k}|${idx}|del"><ha-icon icon="mdi:close"></ha-icon></button>
                  </div>
                </div>`;
              })
              .join("")
      }
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">
        ${
          missing.length
            ? `<div style="display:flex;gap:6px;">
                <select data-mr-additem-sel="${k}">
                  ${missing.map((eid) => `<option value="${escapeHtml(eid)}">[${escapeHtml(roomKindMeta(findEntry(cat, eid) || { entity_id: eid }).label)}] ${escapeHtml(nameOf(cat, eid))}</option>`).join("")}
                </select>
                <button type="button" class="btn btn-sm" data-mr-additem="${k}"><ha-icon icon="mdi:plus"></ha-icon> Licht / Preset</button>
              </div>`
            : ""
        }
        ${
          scenes && sceneOpts.length
            ? `<div style="display:flex;gap:6px;">
                <select data-mr-addscene-sel="${escapeHtml(room.id)}">
                  <option value="">Szene hinzufügen…</option>
                  ${sceneOpts
                    .map(
                      (s) =>
                        `<option value="${escapeHtml(s.entity_id)}">${s._match ? "★ " : ""}${escapeHtml(s.name)}</option>`
                    )
                    .join("")}
                </select>
                <button type="button" class="btn btn-sm" data-mr-addscene="${escapeHtml(room.id)}"><ha-icon icon="mdi:plus"></ha-icon> Szene</button>
              </div>`
            : ""
        }
      </div>
    </div>`;
}

/** Warm/Normal/Kalt shortcuts: move the slider and fire its change event. */
function bindKelvinPresets(root) {
  if (!root) return;
  root.querySelectorAll("[data-kelvin-set]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const parts = btn.dataset.kelvinSet.split("|");
      const k = parts.pop();
      const range = [...root.querySelectorAll('input[type="range"].kelvin-range')].find(
        (el) => (el.dataset.rb ?? el.dataset.bl ?? el.dataset.dv) === parts.join("|")
      );
      if (!range) return;
      range.value = k;
      range.dispatchEvent(new Event("change"));
    })
  );
}

/** "Als globalen Sensor übernehmen": pick it in the global sensor dropdown. */
function bindAdoptLux(root) {
  if (!root) return;
  root.querySelectorAll("[data-adopt-lux]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const sel = root.querySelector('[data-rb="default|motion_lux_sensor"]');
      if (!sel) return;
      if (![...sel.options].some((o) => o.value === btn.dataset.adoptLux)) {
        sel.add(new Option(btn.dataset.adoptLux, btn.dataset.adoptLux));
      }
      sel.value = btn.dataset.adoptLux;
      sel.dispatchEvent(new Event("change"));
    })
  );
}

/** Rooms with own rules keep them, only their fixed time ends. */
function bindAutoRooms(root, profile, onChange) {
  root?.querySelectorAll("[data-auto-room]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const rs = profile.rooms[btn.dataset.autoRoom];
      rs.behavior = { ...rs.behavior, motion_off_auto: true };
      onChange();
    })
  );
}

export const KELVIN_MIN = 2200;
export const KELVIN_MAX = 6500;
export const KELVIN_NORMAL = 4000;

export function kelvinLabel(k) {
  if (!k) return "Farbe unverändert";
  const name = k < 3300 ? "Warmweiß" : k <= 4700 ? "Normalweiß" : "Kaltweiß";
  return `${name} ${k} K`;
}

/** Warm ↔ cold slider with a Normalweiß mark for one behaviour field. */
export function renderKelvinSlider(scope, field, kelvin, attr = "data-rb") {
  const key = `${escapeHtml(scope)}|${escapeHtml(field)}`;
  const pos = ((KELVIN_NORMAL - KELVIN_MIN) / (KELVIN_MAX - KELVIN_MIN)) * 100;
  return `<div style="font-size:12px;font-weight:700;margin-top:4px;">${escapeHtml(kelvinLabel(kelvin))}</div>
             <input type="range" class="kelvin-range" min="${KELVIN_MIN}" max="${KELVIN_MAX}" step="100" value="${kelvin}" list="kelvin-marks" ${attr}="${key}"
               style="width:100%;margin:6px 0 0;-webkit-appearance:none;appearance:none;height:14px;border-radius:999px;border:1px solid rgba(128,128,128,0.35);background:linear-gradient(90deg,#ffa94d 0%,#ffe9c7 ${pos.toFixed(1)}%,#f8fbff ${pos.toFixed(1)}%,#bcd7ff 100%);" />
             <datalist id="kelvin-marks"><option value="${KELVIN_NORMAL}"></option></datalist>
             <div style="position:relative;height:30px;font-size:11px;color:var(--secondary-text-color,#9ca3af);">
               <span style="position:absolute;left:0;">Warmweiß</span>
               <span style="position:absolute;left:${pos.toFixed(1)}%;transform:translateX(-50%);text-align:center;white-space:nowrap;"><span style="display:block;width:2px;height:8px;margin:0 auto 1px;background:currentColor;"></span><b>Normalweiß</b></span>
               <span style="position:absolute;right:0;">Kaltweiß</span>
             </div>
             <div style="display:flex;gap:6px;flex-wrap:wrap;">
               ${attr === "data-bl" ? `<button type="button" class="btn btn-sm" data-kelvin-set="${key}|2200">Volles Warmweiß 2200 K</button>` : ""}
               <button type="button" class="btn btn-sm" data-kelvin-set="${key}|2700">Warm 2700 K</button>
               <button type="button" class="btn btn-sm" data-kelvin-set="${key}|${KELVIN_NORMAL}">Normal ${KELVIN_NORMAL} K</button>
               <button type="button" class="btn btn-sm" data-kelvin-set="${key}|6000">Kalt 6000 K</button>
               ${attr === "data-dv" ? `<button type="button" class="btn btn-sm" data-kelvin-set="${key}|6500">Tageslicht 6500 K</button>` : ""}
             </div>`;
}

/** Colour temperature on switch-on: unchanged, or a value on the slider. */
export function renderKelvinField(scope, kelvin) {
  const on = kelvin != null;
  return `<div class="field kelvin-field" style="grid-column:1 / -1;">
      <label class="check-row" style="margin:0;"><input type="checkbox" data-rb="${escapeHtml(scope)}|switch_kelvin" ${on ? "checked" : ""} /> Farbtemperatur beim Einschalten festlegen</label>
      ${
        on
          ? renderKelvinSlider(scope, "switch_kelvin", kelvin)
          : `<div class="item-meta">Aus: die Lampen behalten ihre letzte Farbe.</div>`
      }
    </div>`;
}

/** Per-switch colour temperature: "wie Raum" or an own warm↔cold value. */
export function renderSwitchKelvinOverride(roomId, eid, kelvin, roomKelvin) {
  const key = `${escapeHtml(roomId)}|${escapeHtml(eid)}`;
  const own = kelvin != null;
  const pos = ((KELVIN_NORMAL - KELVIN_MIN) / (KELVIN_MAX - KELVIN_MIN)) * 100;
  return `<div style="flex-basis:100%;">
      <select data-mrsw="${key}|kelvin_mode" style="max-width:none;width:100%;">
        <option value="" ${own ? "" : "selected"}>Farbe: wie Raum (${escapeHtml(kelvinLabel(roomKelvin))})</option>
        <option value="own" ${own ? "selected" : ""}>Farbe: eigene Farbtemperatur</option>
      </select>
      ${
        own
          ? `<div style="font-size:12px;font-weight:700;margin-top:6px;">${escapeHtml(kelvinLabel(kelvin))}</div>
             <input type="range" class="kelvin-range" min="${KELVIN_MIN}" max="${KELVIN_MAX}" step="100" value="${kelvin}" data-mrsw="${key}|kelvin"
               style="width:100%;margin:6px 0 0;-webkit-appearance:none;appearance:none;height:14px;border-radius:999px;border:1px solid rgba(128,128,128,0.35);background:linear-gradient(90deg,#ffa94d 0%,#ffe9c7 ${pos.toFixed(1)}%,#f8fbff ${pos.toFixed(1)}%,#bcd7ff 100%);" />
             <div style="position:relative;height:30px;font-size:11px;color:var(--secondary-text-color,#9ca3af);">
               <span style="position:absolute;left:0;">Warmweiß</span>
               <span style="position:absolute;left:${pos.toFixed(1)}%;transform:translateX(-50%);text-align:center;white-space:nowrap;"><span style="display:block;width:2px;height:8px;margin:0 auto 1px;background:currentColor;"></span><b>Normalweiß</b></span>
               <span style="position:absolute;right:0;">Kaltweiß</span>
             </div>
             <div style="display:flex;gap:6px;flex-wrap:wrap;">
               <button type="button" class="btn btn-sm" data-mrsw-kset="${key}|2700">Warm 2700 K</button>
               <button type="button" class="btn btn-sm" data-mrsw-kset="${key}|${KELVIN_NORMAL}">Normal ${KELVIN_NORMAL} K</button>
               <button type="button" class="btn btn-sm" data-mrsw-kset="${key}|6000">Kalt 6000 K</button>
             </div>`
          : ""
      }
    </div>`;
}

/** Hue-like warning: dim first, then off (only for "Licht aus" with a delay). */
export function renderDimBeforeOff(scope, b) {
  if ((b.motion_off_action || "off") !== "off" || staysOn(b)) return "";
  const sc = escapeHtml(scope);
  return `<div class="dim-before-off" style="grid-column:1/-1;">
    <label class="check-row"><input type="checkbox" data-rb="${sc}|motion_dim_before_off" ${b.motion_dim_before_off ? "checked" : ""} />
      Wie Hue: vor dem Ausschalten erst abdunkeln (Bewegung macht wieder hell)</label>
    ${b.motion_dim_before_off
      ? `<div class="form-grid compact" style="margin-top:6px;">
          <label class="field">Abdunkeln um (%)
            <input type="number" min="10" max="90" step="5" value="${Number(b.motion_dim_percent ?? 50)}" data-rb="${sc}|motion_dim_percent" />
          </label>
          <label class="field">Dann aus nach (Sekunden)
            <input type="number" min="5" max="600" step="5" value="${Number(b.motion_dim_seconds ?? 30)}" data-rb="${sc}|motion_dim_seconds" />
          </label>
        </div>`
      : ""}
  </div>`;
}

function parseBehaviorValue(field, el) {
  if (field === "switch_kelvin") {
    if (el.type === "checkbox") return el.checked ? KELVIN_NORMAL : null;
    return el.value === "" ? null : Number(el.value);
  }
  if (
    field === "motion_enabled" ||
    field === "motion_only_when_dark" ||
    field === "motion_daylight" ||
    field === "motion_dim_before_off" ||
    field === "motion_off_auto" ||
    field === "relay_motion_enabled"
  ) {
    return el.checked;
  }
  if (
    field === "switch_action" ||
    field === "window_action" ||
    field === "motion_off_action" ||
    field === "relay_switch_action" ||
    field === "activate_action"
  ) {
    return el.value;
  }
  if (field === "activate_rgb" || field === "motion_rgb") return hexToRgb(el.value);
  if (field === "motion_kelvin") return el.value === "" ? null : Number(el.value);
  if (field === "motion_brightness_pct") {
    return Math.max(1, Math.min(100, Math.round(Number(el.value)) || 100));
  }
  if (field === "motion_time_from" || field === "motion_time_to" || field === "motion_lux_sensor") {
    return el.value || null;
  }
  if (field === "motion_max_lux" || field === "motion_bright_off_seconds") {
    return el.value === "" ? null : Number(el.value);
  }
  return Number(el.value || 0);
}

/** Write one form field into a behaviour object (mode defaults or a room's rules). */
export function setBehaviorField(target, field, el) {
  if (field === "activate_color") {
    // Weißton and Farbe exclude each other.
    target.activate_kelvin = el.value === "kelvin" ? (target.activate_kelvin ?? 2700) : null;
    target.activate_rgb = el.value === "rgb" ? (target.activate_rgb ?? [255, 0, 0]) : null;
    return;
  }
  if (field === "motion_color") {
    target.motion_kelvin = el.value === "kelvin" ? (target.motion_kelvin ?? 2700) : null;
    target.motion_rgb = el.value === "rgb" ? (target.motion_rgb ?? [255, 160, 60]) : null;
    if (target.motion_brightness_pct == null) target.motion_brightness_pct = 100;
    return;
  }
  if (field === "motion_daylight" && !el.checked && target.motion_brightness_pct == null) {
    target.motion_brightness_pct = 100;
  }
  target[field] = parseBehaviorValue(field, el);
}

export function hexToRgb(hex) {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex || "");
  return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)] : null;
}

function syncUseDefaults(rs) {
  rs.use_defaults = Boolean(
    categoryFlag(rs, "use_global_motion") &&
      categoryFlag(rs, "use_global_brightness") &&
      categoryFlag(rs, "use_global_switch") &&
      categoryFlag(rs, "use_global_window")
  );
}

function ensureOwnFlags(rs) {
  for (const flag of Object.keys(CATEGORY_FIELDS)) {
    if (typeof rs[flag] !== "boolean") rs[flag] = categoryFlag(rs, flag);
  }
  rs.use_global_base_light = usesGlobalBase(rs);
}

/** A tap on „Global“ ("1"), „Eigene“ ("0") or „Aus“ ("off") for one kind of rule, `field`: its
 *  flag. Changes the room's settings `rs`; own values are kept for the way back. */
export function chooseRuleSource(profile, rs, field, value, { room = null, cat = null } = {}) {
  ensureOwnFlags(rs);
  rs.off = (rs.off || []).filter((flag) => flag !== field);
  if (value === "off") {
    rs.off.push(field);
    return;
  }
  if (field === DEVICE_LIGHTS) return; // only „An“ and „Aus“, there is no global one
  const useGlobal = value === "1";
  if (field === "use_global_base_light") {
    // The room's own Grundlicht is a set of its own and simply stays stored.
    if (!useGlobal && usesGlobalBase(rs)) rs.base_light = ownBaseLight(profile, rs, room, cat);
    rs.use_global_base_light = useGlobal;
    return;
  }
  const defaults = profile.room_defaults;
  const keys = OVERRIDE_KEYS[field] || [];
  rs.behavior = { ...defaults, ...(rs.behavior || {}) };
  rs.parked = rs.parked || {};
  if (useGlobal && rs[field] === false) {
    // Park the own values (incl. device rules) so "Eigene" can bring them back later.
    const parked = { behavior: {} };
    for (const k of CATEGORY_FIELDS[field] || []) parked.behavior[k] = rs.behavior[k];
    for (const key of keys) {
      parked[key] = rs[key] || {};
      rs[key] = {};
    }
    if (field === "use_global_activate") {
      parked.on_activate = rs.on_activate;
      rs.on_activate = "keep";
    }
    rs.parked[field] = parked;
  } else if (!useGlobal && rs[field] !== false) {
    const parked = rs.parked[field];
    for (const k of CATEGORY_FIELDS[field] || []) {
      rs.behavior[k] = parked?.behavior && k in parked.behavior ? parked.behavior[k] : defaults[k];
    }
    // Until v0.51 the light of single lamps was parked as well.
    for (const key of [...keys, "motion_light_overrides"]) {
      if (parked?.[key]) rs[key] = { ...parked[key], ...(rs[key] || {}) };
    }
    if (field === "use_global_activate") {
      rs.on_activate = parked?.on_activate || defaults.activate_action;
    }
    delete rs.parked[field];
    if (field === "use_global_motion" && rs.motion_off_action) {
      rs.behavior.motion_off_action = rs.motion_off_action;
      rs.motion_off_action = null;
    }
  } else if (useGlobal && field === "use_global_motion") {
    rs.motion_off_action = null;
  }
  rs[field] = useGlobal;
  syncUseDefaults(rs);
}

export function setSubPanelOpen(panel, key, open) {
  panel._openSubPanels = panel._openSubPanels || new Set();
  panel._openSubPanels.delete(`${key}:open`);
  panel._openSubPanels.delete(`${key}:closed`);
  panel._openSubPanels.add(`${key}:${open ? "open" : "closed"}`);
}

function bindSubPanels(root, panel) {
  root.querySelectorAll("[data-subpanel]").forEach((el) =>
    el.addEventListener("click", () => {
      const key = el.dataset.subpanel;
      const defOpen = el.dataset.defaultOpen === "1";
      setSubPanelOpen(panel, key, !isSubPanelOpen(panel._openSubPanels, key, defOpen));
      panel._render();
    })
  );
}

function bindSingleRoomModeEvents(panel, p, { onDirty = null, root = null } = {}) {
  const r = root || panel.shadowRoot;
  if (!p || !r) return;
  p.rooms = p.rooms || {};
  p.room_defaults = { ...DEFAULT_BEHAVIOR, ...(p.room_defaults || {}) };
  const settingsFor = (rid) => {
    if (!p.rooms[rid]) p.rooms[rid] = emptyRoomSettings(p.room_defaults);
    return p.rooms[rid];
  };
  const markDirty = () => {
    if (onDirty) onDirty();
  };
  // Items of a room ("rid") or of one Tagesverlauf phase ("rid~phase").
  const dlPhase = (rid, phaseId) => {
    const rs = settingsFor(rid);
    rs.daylight_phases = rs.daylight_phases || {};
    if (!rs.daylight_phases[phaseId]) {
      rs.daylight_phases[phaseId] = { brightness_pct: null, kelvin: null, scene: null, items: [] };
    }
    const ph = rs.daylight_phases[phaseId];
    ph.items = ph.items || [];
    return ph;
  };
  const itemsFor = (key) => {
    const [rid, phaseId] = String(key).split("~");
    if (phaseId) return dlPhase(rid, phaseId).items;
    const rs = settingsFor(rid);
    rs.items = rs.items || [];
    return rs.items;
  };
  const rerenderFields = new Set([
    "motion_enabled",
    "relay_motion_enabled",
    "motion_daylight",
    "motion_color",
    "motion_kelvin",
    "motion_off_action",
    "motion_off_auto",
    "motion_dim_before_off",
    "window_action",
    "switch_action",
    "motion_only_when_dark",
    "motion_lux_sensor",
    "switch_kelvin",
    "activate_kelvin",
  ]);

  const updateMotionFlow = (scope, value) => {
    const flowEl = r.querySelector(`[data-motion-flow-for="${scope}"]`);
    if (!flowEl) return;
    const flowOn = flowEl.dataset.flowOn || "Lichter an";
    const flowOff = flowEl.dataset.flowOff || "Lichter aus";
    flowEl.innerHTML = buildMotionFlowHtml(flowOn, value > 0 ? `${value} min` : "", flowOff);
  };

  bindBaseLight(r, panel, {
    settingsFor: (scope) => (scope === "default" ? p : settingsFor(scope)),
    markDirty,
    profile: p,
  });
  bindDeviceLights(r, panel, { settingsFor, markDirty });
  bindAdoptLux(r.querySelector("#global-defaults"));
  bindAutoRooms(r.querySelector("#global-defaults"), p, () => {
    markDirty();
    panel._render();
  });
  r.querySelectorAll("[data-gd-tab]").forEach((el) =>
    el.addEventListener("click", () => {
      GLOBAL_TAB = el.dataset.gdTab === "relays" ? "relays" : "lights";
      panel._render();
    })
  );
  bindKelvinPresets(r);
  r.querySelectorAll("[data-rb-set]").forEach((el) =>
    el.addEventListener("click", () => {
      const [scope, field, val] = el.dataset.rbSet.split("|");
      const target = scope === "default" ? p.room_defaults : settingsFor(scope).behavior;
      target[field] = val === "1";
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-rb]").forEach((el) => {
    const apply = (shouldRerender) => {
      const [scope, field] = el.dataset.rb.split("|");
      const target = scope === "default" ? p.room_defaults : settingsFor(scope).behavior;
      setBehaviorField(target, field, el);
      if (scope !== "default" && field === "motion_off_action") {
        settingsFor(scope).motion_off_action = null;
      }
      if (scope !== "default" && field === "motion_off_minutes") {
        updateMotionFlow(scope, target[field]);
      }
      markDirty();
      if (shouldRerender) panel._render();
    };
    if (el.tagName === "INPUT" && el.type !== "checkbox") {
      el.addEventListener("input", () => apply(false));
    }
    el.addEventListener("change", () => {
      const [, field] = el.dataset.rb.split("|");
      apply(rerenderFields.has(field) || field === "motion_max_lux" || el.tagName === "SELECT");
    });
  });
  r.querySelectorAll("[data-mr]").forEach((el) =>
    el.addEventListener("change", () => {
      const [rid, field] = el.dataset.mr.split("|");
      settingsFor(rid)[field] = el.value || (field === "on_activate" ? "keep" : null);
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mr-time]").forEach((el) =>
    el.addEventListener("change", () => {
      const [rid, field] = el.dataset.mrTime.split("|");
      settingsFor(rid)[field] = el.value || null;
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mr-time-clear]").forEach((el) =>
    el.addEventListener("click", () => {
      const rs = settingsFor(el.dataset.mrTimeClear);
      rs.motion_time_from = null;
      rs.motion_time_to = null;
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mrcat]").forEach((el) =>
    el.addEventListener("click", () => {
      const [rid, field, value] = el.dataset.mrcat.split("|");
      // „Eigene“ is chosen to set something: show the fields right away.
      if (value === "0") setSubPanelOpen(panel, cardKey(rid, field), true);
      const room = (panel._state?.rooms || []).find((x) => x.id === rid);
      chooseRuleSource(p, settingsFor(rid), field, value, { room, cat: panel._catalog });
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mr-enable-motion]").forEach((el) =>
    el.addEventListener("click", () => {
      const rs = settingsFor(el.dataset.mrEnableMotion);
      ensureOwnFlags(rs);
      rs.behavior = { ...p.room_defaults, ...(rs.behavior || {}) };
      for (const key of CATEGORY_FIELDS.use_global_motion) {
        rs.behavior[key] = p.room_defaults[key];
      }
      rs.behavior.motion_enabled = true;
      rs.use_global_motion = false;
      syncUseDefaults(rs);
      markDirty();
      panel._render();
    })
  );
  bindSubPanels(r, panel);
  r.querySelectorAll("[data-mrt]").forEach((el) =>
    el.addEventListener("click", () => {
      const [rid, key, source, target] = el.dataset.mrt.split("|");
      const room = (panel._state?.rooms || []).find((x) => x.id === rid);
      if (!room) return;
      const rs = settingsFor(rid);
      const map = (rs[key] = { ...(rs[key] || {}) });
      if (!target) {
        delete map[source];
      } else if (target === "*") {
        map[source] = "all";
      } else {
        const lights = targetLights(room);
        const ids = new Set(Array.isArray(map[source]) ? map[source] : []);
        if (ids.has(target)) ids.delete(target);
        else ids.add(target);
        map[source] = lights.filter((eid) => ids.has(eid));
      }
      markDirty();
      panel._render();
    })
  );
  const variantAt = (ref) => {
    const [rid, idx] = ref.split("|");
    const rs = settingsFor(rid);
    rs.variants = Array.isArray(rs.variants) ? rs.variants : [];
    return { rs, rid, list: rs.variants, v: rs.variants[Number(idx)], idx: Number(idx) };
  };
  r.querySelectorAll("[data-mrv-add]").forEach((el) =>
    el.addEventListener("click", () => {
      const rs = settingsFor(el.dataset.mrvAdd);
      rs.variants = [
        ...(Array.isArray(rs.variants) ? rs.variants : []),
        { name: "Im Bett", match: "any", conditions: [{ entity_id: "", state: "on" }], lights: [],
          light_mode: "color", rgb_color: [255, 0, 0], brightness_pct: 10, off_seconds: 0, enabled: true, apply_immediately: false },
      ];
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mrv-del]").forEach((el) =>
    el.addEventListener("click", () => {
      const { list, idx } = variantAt(el.dataset.mrvDel);
      list.splice(idx, 1);
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mrv-cadd]").forEach((el) =>
    el.addEventListener("click", () => {
      const { v } = variantAt(el.dataset.mrvCadd);
      if (!v) return;
      v.conditions = [...(v.conditions || []), { entity_id: "", state: "on" }];
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mrv-cdel]").forEach((el) =>
    el.addEventListener("click", () => {
      const parts = el.dataset.mrvCdel.split("|");
      const { v } = variantAt(`${parts[0]}|${parts[1]}`);
      if (!v) return;
      v.conditions = (v.conditions || []).filter((_, j) => j !== Number(parts[2]));
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mrv-cond]").forEach((el) =>
    el.addEventListener("change", () => {
      const [rid, idx, j, field] = el.dataset.mrvCond.split("|");
      const { v } = variantAt(`${rid}|${idx}`);
      const cond = v?.conditions?.[Number(j)];
      if (!cond) return;
      cond[field] = el.value.trim();
      markDirty();
    })
  );
  r.querySelectorAll("[data-mrv-light]").forEach((el) =>
    el.addEventListener("click", () => {
      const [rid, idx, eid] = el.dataset.mrvLight.split("|");
      const { v } = variantAt(`${rid}|${idx}`);
      if (!v) return;
      const set = new Set(v.lights || []);
      if (!eid) set.clear();
      else if (set.has(eid)) set.delete(eid);
      else set.add(eid);
      v.lights = [...set];
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mrv]").forEach((el) =>
    el.addEventListener("change", () => {
      const [rid, idx, field] = el.dataset.mrv.split("|");
      const { v } = variantAt(`${rid}|${idx}`);
      if (!v) return;
      if (field === "enabled" || field === "apply_immediately") v[field] = el.checked;
      else if (field === "rgb_color") v.rgb_color = hexToRgb(el.value);
      else if (field === "brightness_pct") v.brightness_pct = el.value === "" ? null : Number(el.value);
      else if (field === "off_seconds") v.off_seconds = el.value === "" ? null : Number(el.value);
      else v[field] = el.value || null;
      markDirty();
      if (field === "light_mode") panel._render();
    })
  );
  r.querySelectorAll("[data-mro-reset]").forEach((el) =>
    el.addEventListener("click", () => {
      const [rid, eid] = el.dataset.mroReset.split("|");
      const rs = settingsFor(rid);
      if (rs.sensor_overrides) delete rs.sensor_overrides[eid];
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mrsw-reset]").forEach((el) =>
    el.addEventListener("click", () => {
      const [rid, eid] = el.dataset.mrswReset.split("|");
      const rs = settingsFor(rid);
      if (rs.switch_overrides) delete rs.switch_overrides[eid];
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mro]").forEach((el) => {
    const apply = (allowRerender) => {
      const [rid, eid, field] = el.dataset.mro.split("|");
      const rs = settingsFor(rid);
      rs.sensor_overrides = rs.sensor_overrides || {};
      const ov = rs.sensor_overrides[eid] || {
        enabled: true,
        scene: null,
        off_minutes: null,
        off_action: null,
        off_scene: null,
        max_lux: null,
        only_when_dark: null,
      };
      if (field === "enabled") {
        ov.enabled = el.checked;
        rs.sensor_overrides[eid] = ov;
        markDirty();
        if (allowRerender) panel._render();
      } else if (field === "scene" || field === "off_scene") {
        ov[field] = el.value || null;
        rs.sensor_overrides[eid] = ov;
        markDirty();
      } else if (field === "off_action") {
        ov.off_action = el.value || null;
        rs.sensor_overrides[eid] = ov;
        markDirty();
        if (allowRerender) panel._render();
      } else if (field === "off_minutes" || field === "max_lux") {
        ov[field] = el.value === "" ? null : Number(el.value);
        rs.sensor_overrides[eid] = ov;
        markDirty();
      } else if (field === "only_when_dark") {
        ov.only_when_dark = el.value === "true" ? true : el.value === "false" ? false : null;
        rs.sensor_overrides[eid] = ov;
        markDirty();
      }
    };
    if (el.tagName === "INPUT" && el.type !== "checkbox") {
      el.addEventListener("input", () => apply(false));
    }
    el.addEventListener("change", () => apply(true));
  });
  r.querySelectorAll("[data-mrsw-kset]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const parts = btn.dataset.mrswKset.split("|");
      const k = parts.pop();
      const range = [...r.querySelectorAll('input[type="range"][data-mrsw]')].find(
        (el) => el.dataset.mrsw === `${parts.join("|")}|kelvin`
      );
      if (!range) return;
      range.value = k;
      range.dispatchEvent(new Event("change"));
    })
  );
  r.querySelectorAll("[data-mrsw]").forEach((el) => {
    const apply = (allowRerender) => {
      const [rid, eid, field, target] = el.dataset.mrsw.split("|");
      const rs = settingsFor(rid);
      rs.switch_overrides = rs.switch_overrides || {};
      const ov = rs.switch_overrides[eid] || {
        enabled: true,
        action: null,
        scene: null,
        brightness_pct: null,
        pause_minutes: null,
        quiet_minutes: null,
      };
      if (field === "enabled") {
        ov.enabled = el.checked;
        rs.switch_overrides[eid] = ov;
        markDirty();
        if (allowRerender) panel._render();
      } else if (field === "action" || field === "relay_action") {
        ov[field] = el.value || null;
        rs.switch_overrides[eid] = ov;
        markDirty();
        if (allowRerender) panel._render();
      } else if (field === "wled_action" || field === "wled_preset") {
        ov.wled_actions ||= {};
        if (field === "wled_preset") {
          ov.wled_actions[target] = { action: "preset", preset: el.value };
        } else if (el.value) {
          ov.wled_actions[target] = { action: el.value };
        } else {
          delete ov.wled_actions[target];
        }
        rs.switch_overrides[eid] = ov;
        markDirty();
        if (field === "wled_action" && allowRerender) panel._render();
      } else if (field === "scene") {
        ov.scene = el.value || null;
        rs.switch_overrides[eid] = ov;
        markDirty();
      } else if (["brightness_pct", "pause_minutes", "quiet_minutes"].includes(field)) {
        ov[field] = el.value === "" ? null : Number(el.value);
        rs.switch_overrides[eid] = ov;
        markDirty();
      } else if (field === "kelvin_mode") {
        ov.kelvin = el.value === "own" ? (p.room_defaults?.switch_kelvin ?? KELVIN_NORMAL) : null;
        rs.switch_overrides[eid] = ov;
        markDirty();
        if (allowRerender) panel._render();
      } else if (field === "kelvin") {
        ov.kelvin = Number(el.value);
        rs.switch_overrides[eid] = ov;
        markDirty();
        if (allowRerender) panel._render();
      }
    };
    if (el.tagName === "INPUT" && el.type !== "checkbox") {
      el.addEventListener("input", () => apply(false));
    }
    el.addEventListener("change", () => apply(true));
  });
  r.querySelectorAll("[data-mrw]").forEach((el) =>
    el.addEventListener("change", () => {
      const [rid, eid, field] = el.dataset.mrw.split("|");
      const rs = settingsFor(rid);
      rs.window_overrides = rs.window_overrides || {};
      const ov = { action: null, scene: null, delay_seconds: null, ...(rs.window_overrides[eid] || {}) };
      ov[field] = field === "delay_seconds" ? (el.value === "" ? null : Number(el.value)) : el.value || null;
      if (!ov.action && !ov.scene && ov.delay_seconds == null) delete rs.window_overrides[eid];
      else rs.window_overrides[eid] = ov;
      markDirty();
      if (field === "action") panel._render();
    })
  );
  r.querySelectorAll("[data-mri]").forEach((el) => {
    const [rid, idxText, action, extra] = el.dataset.mri.split("|");
    const evt = action === "toggle" || action === "del" || action === "kpreset" ? "click" : "change";
    el.addEventListener(evt, () => {
      const list = itemsFor(rid);
      const idx = Number(idxText);
      const item = list[idx];
      if (!item) return;
      if (action === "toggle") item.state = item.state === "on" ? "off" : "on";
      else if (action === "del") list.splice(idx, 1);
      else if (action === "bri") item.brightness = percentToBrightness(el.value);
      else if (action === "color") {
        const rgb = hexToRgb(el.value);
        if (rgb) {
          item.rgb_color = rgb;
          for (const k of ["color_temp_kelvin", "hs_color", "xy_color", "rgbw_color", "rgbww_color"]) {
            delete item[k];
          }
        }
      } else if (action === "kelvin") {
        if (el.value === "") {
          delete item.color_temp_kelvin;
        } else {
          item.color_temp_kelvin = Math.max(1500, Math.min(10000, Math.round(Number(el.value))));
          for (const k of ["rgb_color", "hs_color", "xy_color", "rgbw_color", "rgbww_color"]) {
            delete item[k];
          }
        }
      } else if (action === "kpreset") {
        item.color_temp_kelvin = Number(extra);
        for (const k of ["rgb_color", "hs_color", "xy_color", "rgbw_color", "rgbww_color"]) {
          delete item[k];
        }
      } else if (action === "effect") {
        if (el.value) item.effect = el.value;
        else delete item.effect;
      } else if (action === "option") {
        item.option = el.value;
      }
      markDirty();
      panel._render();
    });
  });
  r.querySelectorAll("[data-mr-additem]").forEach((el) =>
    el.addEventListener("click", () => {
      const rid = el.dataset.mrAdditem;
      const sel = r.querySelector(`[data-mr-additem-sel="${rid}"]`);
      if (!sel?.value) return;
      const eid = sel.value;
      const entry = findEntry(panel._catalog, eid);
      const isSelect = eid.startsWith("select.") || eid.startsWith("input_select.");
      const item = {
        entity_id: eid,
        state: isSelect ? "option" : "on",
        name: entry?.name || eid,
      };
      if (eid.startsWith("light.")) item.brightness = 200;
      if (isSelect && entry?.options?.length) item.option = entry.options[0];
      itemsFor(rid).push(item);
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mr-addscene]").forEach((el) =>
    el.addEventListener("click", () => {
      const rid = el.dataset.mrAddscene;
      const sel = r.querySelector(`[data-mr-addscene-sel="${rid}"]`);
      if (!sel?.value) return;
      const eid = sel.value;
      settingsFor(rid).items.push({
        entity_id: eid,
        state: "activate",
        name: nameOf(panel._catalog, eid),
      });
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-mr-capture]").forEach((el) =>
    el.addEventListener("click", async () => {
      const rid = el.dataset.mrCapture;
      const room = (panel._state.rooms || []).find((x) => x.id === rid);
      if (!room?.lights?.length) {
        panel._showToast("Dem Raum sind noch keine Lichter zugeordnet", true);
        return;
      }
      try {
        const res = await panel._hass.callWS({
          type: "iqlight/preview_capture",
          entities: roomItemEntities(room, panel._catalog),
          include_off: true,
          include_presets: true,
          skip_light_groups: false,
        });
        const rs = settingsFor(rid);
        rs.items = res.items || [];
        rs.on_activate = "items";
        markDirty();
        panel._showToast(
          `${rs.items.length} Lichter aus „${room.name}“ übernommen – Speichern nicht vergessen`
        );
      } catch (err) {
        panel._showToast(`Übernehmen fehlgeschlagen: ${err?.message || err}`, true);
      }
    })
  );
  r.querySelectorAll("[data-dl]").forEach((el) =>
    el.addEventListener("change", () => {
      const [rid, phaseId, field] = el.dataset.dl.split("|");
      const ph = dlPhase(rid, phaseId);
      if (field === "scene") ph.scene = el.value || null;
      else if (el.value === "") ph[field] = null;
      else {
        const [lo, hi] = field === "kelvin" ? [1500, 10000] : [1, 100];
        ph[field] = Math.max(lo, Math.min(hi, Math.round(Number(el.value))));
      }
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-dl-scale]").forEach((el) =>
    el.addEventListener("change", () => {
      const rs = settingsFor(el.dataset.dlScale);
      rs.daylight_scale = Math.max(10, Math.min(200, Math.round(Number(el.value) || 100)));
      markDirty();
      panel._render();
    })
  );
  r.querySelectorAll("[data-dl-test]").forEach((el) =>
    el.addEventListener("click", async () => {
      const [rid, phaseId] = el.dataset.dlTest.split("|");
      try {
        const res = await panel._hass.callWS({
          type: "iqlight/daylight/preview",
          room_id: rid,
          phase_id: phaseId,
          settings: settingsFor(rid),
        });
        if (res.state) panel._state = res.state;
        const name = (DAYLIGHT.plan?.phases || []).find((x) => x.id === phaseId)?.name || phaseId;
        panel._showToast(`Test „${name}“ · ${res.result?.applied || 0} geschaltet`);
      } catch (err) {
        panel._showToast(`Test fehlgeschlagen: ${err?.message || err}`, true);
      }
    })
  );
  r.querySelectorAll("[data-mr-preview]").forEach((el) =>
    el.addEventListener("click", async () => {
      const rid = el.dataset.mrPreview;
      const rs = settingsFor(rid);
      const { global, action, ...light } = effectiveActivate(p.room_defaults, rs);
      const settings = global
        ? { ...rs, use_global_activate: false, on_activate: action, behavior: { ...rs.behavior, ...light } }
        : rs;
      try {
        const res = await panel._hass.callWS({
          type: "iqlight/room/preview",
          room_id: rid,
          settings,
          transition: p.transition ?? 1,
        });
        if (res.state) panel._state = res.state;
        const rinfo = res.result || {};
        const errNote = rinfo.errors?.length ? ` (${rinfo.errors.length} Hinweise)` : "";
        panel._showToast(`Live-Test ausgeführt · ${rinfo.applied || 0} geschaltet${errNote}`);
      } catch (err) {
        panel._showToast(`Live-Test fehlgeschlagen: ${err?.message || err}`, true);
      }
    })
  );
}

export function bindModeRooms(panel, options = {}) {
  const r = panel.shadowRoot;
  const p = panel._editProfile;
  if (!p) return;
  const rooms = panel._state.rooms || [];
  r.getElementById("btn-mr-expand")?.addEventListener("click", () => {
    for (const room of rooms) panel._openModeRooms.add(room.id);
    panel._render();
  });
  r.getElementById("btn-mr-collapse")?.addEventListener("click", () => {
    panel._openModeRooms.clear();
    panel._render();
  });
  r.querySelectorAll("[data-mr-details]").forEach((el) =>
    el.addEventListener("toggle", () => {
      if (el.open) panel._openModeRooms.add(el.dataset.mrDetails);
      else panel._openModeRooms.delete(el.dataset.mrDetails);
    })
  );
  bindSingleRoomModeEvents(panel, p, options);
}
