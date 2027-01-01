import assert from "node:assert/strict";
import test from "node:test";
import {
  EMPTY_BASE_LIGHT,
  activeBaseLight,
  baseExceptions,
  baseLight,
  baseMotionLight,
  bindBaseLight,
  basePickerOptions,
  baseSummary,
  choiceSummary,
  dayPointText,
  ownBaseLight,
  renderBaseLight,
  renderBaseStatus,
  renderGlobalBaseLight,
  roomsWithOwnBase,
  setBaseField,
  todayText,
  usesGlobalBase,
} from "../../custom_components/iqlight/frontend/iqlight-base.js";
import {
  effectiveRoomBehavior,
  emptyRoomSettings,
  renderGlobalDefaultsForm,
  renderSingleRoomModeBody,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";
import { baseRooms, litRooms, renderOverviewTab } from "../../custom_components/iqlight/frontend/iqlight-overview.js";

const catalog = {
  lights: [
    { entity_id: "light.tuer", name: "Haustür", supported_color_modes: ["color_temp"] },
    { entity_id: "light.wand", name: "Wand", supported_color_modes: ["color_temp"] },
    { entity_id: "light.relais", name: "Relais", supported_color_modes: ["onoff"] },
  ],
  motion: [{ entity_id: "binary_sensor.treppe", name: "Treppe" }],
  scenes: [
    { entity_id: "scene.tuer_gedimmt", name: "Tür gedimmt" },
    { entity_id: "scene.tuer_hell", name: "Tür hell" },
  ],
  condition_entities: [
    { entity_id: "input_boolean.zuhause", name: "Zuhause", state: "on" },
    { entity_id: "person.a", name: "Person A", state: "home" },
  ],
};
const ROOM = {
  id: "vorne", name: "Vorne", lights: ["light.tuer", "light.wand"], motion_sensors: ["binary_sensor.treppe"],
  switches: [], windows: [], power_switches: [],
};
const withBase = (base = {}) => ({
  ...emptyRoomSettings(), use_global_base_light: false, base_light: { enabled: true, ...base },
});
const EVENING = { name: "Abend <1>", base_light: { enabled: true, light: { brightness_pct: 5, kelvin: 2200 } } };
const render = (rs, opts, room = ROOM) => renderBaseLight(room, rs, {}, catalog, null, opts);

test("the Grundlicht starts as full warm white at 1 % from sunset to sunrise", () => {
  const base = baseLight({ base_light: { enabled: true } });
  assert.equal(choiceSummary(base.light, catalog), "1 %, Warmweiß 2200 K");
  assert.equal(base.always, false);
  assert.equal(base.motion.mode, "rule");
  assert.equal(todayText(base, { sunrise: "08:24", sunset: "16:12" }), "Heute 16:12 bis 08:24 Uhr");
  // A copy: editing one room must not change the next one.
  base.light.scenes.push("scene.x");
  assert.deepEqual(EMPTY_BASE_LIGHT.light.scenes, []);
});

test("times: offsets, fixed times, day and night, unknown sun", () => {
  const sun = { sunrise: "08:24", sunset: "16:12" };
  const base = baseLight({ base_light: { end: { type: "sunrise", offset_minutes: 30 } } });
  assert.equal(todayText(base, sun), "Heute 16:12 bis 08:54 Uhr");
  assert.equal(dayPointText(base.end), "30 min nach Sonnenaufgang");
  assert.equal(dayPointText({ type: "sunset", offset_minutes: -15 }), "15 min vor Sonnenuntergang");
  assert.equal(dayPointText({ type: "time", time: "23:00" }), "23:00");
  assert.equal(todayText(base, null), "");
  assert.equal(todayText({ ...base, always: true }, sun), "");
});

test("a light the mode sets itself goes before the Grundlicht", () => {
  assert.ok(activeBaseLight({}, withBase()));
  assert.equal(activeBaseLight({}, emptyRoomSettings()), null);
  const rs = { ...withBase(), use_global_activate: false, on_activate: "scene", activate_scene: "scene.tuer_hell" };
  assert.equal(activeBaseLight({}, rs), null);
  assert.match(render(rs), /Inaktiv/);
  assert.match(render(rs), /setzt beim Start schon ein eigenes Licht/);
  // The same with the light the mode's global default sets.
  const mode = { ...EVENING, room_defaults: { activate_action: "light" } };
  assert.equal(activeBaseLight(mode, emptyRoomSettings()), null);
});

test("motion follows its normal rule unless the Grundlicht has a light for it", () => {
  const defaults = { motion_daylight: true };
  assert.equal(baseMotionLight(defaults, withBase()), null);
  assert.equal(effectiveRoomBehavior(defaults, withBase()).motion_daylight, true);
  const own = withBase({ motion: { mode: "light", brightness_pct: 60 } });
  assert.equal(baseMotionLight(defaults, own).brightness_pct, 60);
  assert.equal(effectiveRoomBehavior(defaults, own).motion_daylight, false);
});

test("card: closed while unused, all settings when used", () => {
  const off = render(withBase({ enabled: false }));
  assert.match(off, /Grundlicht nutzen/);
  assert.doesNotMatch(off, /brightness_pct/);

  const html = render(withBase(), { sun: { sunrise: "08:24", sunset: "16:12" } });
  assert.match(html, /value="1" data-bl="vorne\|light\|brightness_pct"/);
  assert.match(html, /data-kelvin-set="vorne\|light\|kelvin\|2200"/);
  assert.match(html, /Heute 16:12 bis 08:24 Uhr/);
  assert.match(html, /danach kommt das Grundlicht zurück/);
  assert.match(html, /Einzelne Lampen abweichend einstellen \(2\)/);
  assert.doesNotMatch(html, /Nur an, wenn/); // folded until something is set
  assert.doesNotMatch(html, /Pause, solange/);
  assert.doesNotMatch(html, /Erst am nächsten Abend/);
  assert.doesNotMatch(html, /wake_sensors/);

  const always = render(withBase({ always: true, after_switch: "return" }));
  assert.doesNotMatch(always, /data-bl="vorne\|start/);
  const openExtra = render(withBase({ after_switch: "return", conditions: [{ entity_id: "input_boolean.zuhause", state: "on" }] }));
  assert.match(openExtra, /aria-pressed="true" data-bl-after="vorne\|return">Zurück zum Grundlicht</);
  assert.match(openExtra, /data-bl-after="vorne\|quiet_timer">Ausschalten und nach Ablauf des \(Bewegungsmelder deaktiviert\) Timers wieder Grundlicht einschalten</);
});

test("card: own look of a lamp and conditions open their sections", () => {
  const html = render(withBase({
    own: { "light.wand": { mode: "light", brightness_pct: 10, kelvin: 2700, rgb: null, scenes: [] } },
    conditions: [{ entity_id: "input_boolean.zuhause", state: "on" }],
  }));
  assert.match(html, /1 abweichend/);
  assert.match(html, /value="10" data-bl="vorne\|own\|light\.wand\|brightness_pct"/);
  assert.match(html, /Zustand \(gerade: on\)/);
});

test("card on Global: shows the value of the mode, nothing to edit", () => {
  const card = (rs, profile = EVENING, room = ROOM) => renderBaseLight(room, rs, profile, catalog);
  const html = card(emptyRoomSettings());
  assert.match(html, /Global<\/b> \(„Abend &lt;1&gt;“\): 5 %, Warmweiß 2200 K · Sonnenuntergang bis Sonnenaufgang/);
  assert.match(html, /seg-btn active" aria-pressed="true" data-mrcat="vorne\|use_global_base_light\|1"/);
  assert.match(html, /data-bl-test="vorne\|light"/);
  assert.doesNotMatch(html, /data-bl="/);
  assert.match(card(emptyRoomSettings(), { name: "Leer" }), /\(„Leer“\): Aus/);

  const relays = card(emptyRoomSettings(), EVENING, { ...ROOM, lights: ["light.relais"] });
  assert.match(relays, /Inaktiv/);
  assert.match(relays, /Relais bleiben aus/);
  assert.doesNotMatch(relays, /data-bl-test/);
});

// „Ausnahme für eine Leuchte“: the room follows the mode, except for single lamps.
const OPEN = new Set(["card:vorne:use_global_base_light:open", "exception-base:vorne:open"]);
const lampOf = (mode, more) => ({ mode, brightness_pct: 5, kelvin: null, rgb: null, scenes: [], ...more });
const except = (base_light_overrides, more) => ({ ...emptyRoomSettings(), base_light_overrides, ...more });
const MIXED = { ...ROOM, lights: [...ROOM.lights, "light.relais"] };
const onGlobal = (rs, { open = null, room = MIXED, profile = EVENING, cat = catalog } = {}) =>
  renderBaseLight(room, rs, profile, cat, open);

test("exception: two taps for a lamp without Grundlicht, relays never have one", () => {
  const closed = onGlobal(except({}));
  assert.match(closed, /data-subpanel="exception-base:vorne"[^>]*>.*Ausnahme für eine Leuchte/);
  assert.match(closed, /data-bl-test="vorne\|light"/);
  assert.doesNotMatch(closed, /data-bl-exc-add|1 Ausnahme/);
  const open = onGlobal(except({ "light.wand": lampOf("off") }), { open: OPEN });
  assert.deepEqual([...open.matchAll(/data-bl-exc-add="([^"]+)"/g)].map((m) => m[1]), ["vorne|base|light.tuer"]);
  assert.match(open, />1 Ausnahme</);
  assert.match(open, /<b>Wand<\/b>/);
  assert.match(open, /value="off" selected>Kein Grundlicht</);
  assert.match(open, /Zeit und alles andere kommen weiter aus „Global“/);
});

test("exception: another light or scene, as far as the lamp can do it", () => {
  const html = onGlobal(except({ "light.wand": lampOf("light", { brightness_pct: 12 }) }));
  assert.match(html, /value="12" data-bl="vorne\|base_own\|light\.wand\|brightness_pct"/);
  assert.match(html, /Wie die anderen Lampen/);
  assert.doesNotMatch(html, /Eigene Szene</); // it has none
  assert.doesNotMatch(html, /WLED-Preset/);
  const cat = { ...catalog, scenes: [{ entity_id: "scene.nacht", name: "Nacht", members: ["light.wand"] }] };
  const scene = onGlobal(except({ "light.wand": lampOf("scene", { scenes: ["scene.nacht"] }) }), { cat });
  assert.match(scene, /value="scene\.nacht" selected>Nacht</);
});

test("Grundlicht on Global offers only the selected WLED device's presets", () => {
  const cat = { ...catalog, wled_devices: [
    { entity_id: "wled_device.tor", name: "Tor", light_entity_id: "light.tor",
      preset_entity_id: "select.tor_preset", options: ["Abend & Nacht", "Winter"] },
    { entity_id: "wled_device.garten", name: "Garten",
      preset_entity_id: "select.garten_preset", options: ["Gartenparty"] },
  ] };
  for (const id of ["wled_device.tor", "light.tor"]) {
    const room = { ...ROOM, lights: [id] };
    const rs = except({ [id]: lampOf("off") });
    const elements = [];
    const fields = ["mode", "preset"].map((field) => ({
      value: field === "mode" ? "preset" : "Abend & Nacht",
      dataset: { bl: `vorne|base_own|${id}|${field}` },
      addEventListener: (event, fn) => { if (event === "change") elements.push(fn); },
    }));
    const root = { querySelectorAll: (selector) => selector === "[data-bl]" ? fields : [] };
    bindBaseLight(root, { _render() {} }, { settingsFor: () => rs, markDirty() {} });
    assert.match(onGlobal(rs, { cat, room }), /<option value="preset"\s*>WLED-Preset/);
    for (const change of elements) change();
    const html = onGlobal(rs, { cat, room });
    assert.match(html, /value="preset" selected>WLED-Preset/);
    assert.match(html, /value="Abend &amp; Nacht" selected>Abend &amp; Nacht/);
    assert.doesNotMatch(html, /Gartenparty|\|brightness_pct"/);
    assert.equal(rs.use_global_base_light, true);
    assert.equal(ownBaseLight(EVENING, rs, room, cat).own[id].preset, "Abend & Nacht");
  }
});

test("exception: only where the Grundlicht of the mode counts", () => {
  const rs = except({ "light.wand": lampOf("off"), "light.relais": lampOf("off"), "light.weg": lampOf("off") });
  const of = (more, profile = EVENING) => baseExceptions(profile, MIXED, { ...rs, ...more }, catalog);
  assert.deepEqual(of(), ["light.wand"]);
  assert.deepEqual(of({ use_global_base_light: false, base_light: { enabled: true } }), []);
  assert.deepEqual(of({ off: ["use_global_base_light"] }), []);
  assert.deepEqual(of({}, { base_light: { enabled: false } }), []);
  assert.doesNotMatch(onGlobal(rs, { profile: {} }), /Ausnahme/);
  assert.deepEqual(baseExceptions(EVENING, MIXED, undefined, catalog), []);
});

test("exception: lamps with the same name can be told apart", () => {
  const cat = { ...catalog, lights: [
    { entity_id: "light.tuer", name: "Tresen", integration: "Philips Hue", supported_color_modes: ["color_temp"] },
    { entity_id: "light.wand", name: "Tresen", integration: "WLED", supported_color_modes: ["rgb"] },
    { entity_id: "light.relais", name: "Lampe", supported_color_modes: ["color_temp"] },
  ] };
  const names = [...onGlobal(except({}), { cat, open: OPEN }).matchAll(/data-bl-exc-add[^>]*>.*?<\/ha-icon> ([^<]+)</g)].map((m) => m[1]);
  assert.deepEqual(names, ["Tresen (Philips Hue)", "Tresen (WLED)", "Lampe"]);
  cat.lights[1].integration = "Philips Hue";
  assert.match(onGlobal(except({}), { cat, open: OPEN }), /Tresen \(light\.wand\)/);
});

test("exception: Eigene takes them along, the test button too", async () => {
  const rs = except({ "light.tuer": lampOf("off"), "light.wand": lampOf("light", { brightness_pct: 12 }) });
  const own = ownBaseLight(EVENING, rs, ROOM, catalog);
  assert.deepEqual([own.enabled, own.lights], [true, ["light.wand"]]);
  assert.deepEqual(own.own, { "light.wand": lampOf("light", { brightness_pct: 12, kelvin: 2200 }) });
  const none = except({ "light.tuer": lampOf("off"), "light.wand": lampOf("off") });
  assert.equal(ownBaseLight(EVENING, none, ROOM, catalog).enabled, false);

  let click = null;
  let sent = null;
  const button = { getAttribute: () => "vorne|light", addEventListener: (_t, fn) => (click = fn) };
  const root = { querySelectorAll: (sel) => (sel === "[data-bl-test]" ? [button] : []) };
  const panel = {
    _catalog: catalog, _state: { rooms: [MIXED] }, _showToast() {},
    _hass: { callWS: async (msg) => ((sent = msg), { result: { applied: 1 } }) },
  };
  bindBaseLight(root, panel, { settingsFor: () => rs, markDirty() {}, profile: EVENING });
  await click();
  assert.equal(sent.settings.use_global_base_light, false);
  assert.deepEqual(sent.settings.base_light.lights, ["light.tuer", "light.wand"]);
  assert.equal(sent.settings.base_light.own["light.tuer"].mode, "off");
  assert.equal(sent.settings.base_light.own["light.wand"].kelvin, 2200);
  assert.equal(rs.use_global_base_light, true); // only the test
});

test("exception: the controls change the room and draw it again", () => {
  const rs = emptyRoomSettings();
  const fire = (attr, value, type, extra = {}) => {
    const handlers = {};
    const el = { tagName: "SELECT", getAttribute: () => value, dataset: { bl: value }, addEventListener: (t, fn) => (handlers[t] = fn), ...extra };
    let drawn = 0;
    const panel = { _catalog: catalog, _state: {}, _render: () => (drawn += 1), _openSubPanels: new Set(OPEN) };
    const root = { querySelectorAll: (sel) => (sel === `[${attr}]` ? [el] : []), querySelector: () => null };
    bindBaseLight(root, panel, { settingsFor: () => rs, markDirty() {}, profile: EVENING });
    handlers[type]();
    assert.equal(drawn, 1, attr);
    return panel;
  };
  const panel = fire("data-bl-exc-add", "vorne|base|light.wand", "click");
  assert.ok(!panel._openSubPanels.has("exception-base:vorne:open"));
  assert.deepEqual(rs.base_light_overrides, { "light.wand": lampOf("off") });
  fire("data-bl", "vorne|base_own|light.wand|mode", "change", { value: "light" });
  assert.deepEqual(rs.base_light_overrides, { "light.wand": lampOf("light") }); // as bright as the others
  fire("data-bl-exc-rm", "vorne|base|light.wand", "click");
  assert.deepEqual([rs.base_light_overrides, rs.use_global_base_light], [{}, true]);
  assert.deepEqual(rs.motion_light_overrides, {});
});

test("Global or Eigene: older data, rooms that do not follow", () => {
  assert.equal(usesGlobalBase(undefined), true);
  assert.equal(usesGlobalBase({ base_light: { enabled: true } }), false); // from v0.36.0
  assert.equal(usesGlobalBase({ use_global_base_light: true, base_light: { enabled: true } }), true);
  const profile = { ...EVENING, rooms: { vorne: withBase({ enabled: false }), flur: emptyRoomSettings() } };
  const rooms = [ROOM, { ...ROOM, id: "flur" }, { ...ROOM, id: "bad" }];
  assert.deepEqual(roomsWithOwnBase(profile, rooms).map((r) => r.id), ["vorne"]);
  assert.equal(activeBaseLight(profile, profile.rooms.vorne), null);
  assert.equal(activeBaseLight(profile, profile.rooms.flur).light.brightness_pct, 5);
});

test("Eigene starts with the global values, later with the room's own ones", () => {
  const start = (rs, room = ROOM) => ownBaseLight(EVENING, rs, room, catalog);
  assert.deepEqual([start(emptyRoomSettings()).enabled, start(emptyRoomSettings()).light.brightness_pct], [true, 5]);
  assert.equal(start({ base_light: { enabled: false, light: { brightness_pct: 9 } } }).light.brightness_pct, 9);
  // Relays were off with the global one and stay off.
  assert.equal(start(emptyRoomSettings(), { ...ROOM, lights: ["light.relais"] }).enabled, false);
  assert.deepEqual(start(emptyRoomSettings(), { ...ROOM, lights: ["light.tuer", "light.relais"] }).lights, ["light.tuer"]);
});

test("Globale Vorgaben: the card has no room settings and is not shown for relays", () => {
  const profile = {
    ...EVENING,
    base_light: { ...EVENING.base_light, stay_off: true, conditions: [{ entity_id: "person.a", state: "home" }] },
    rooms: { vorne: withBase() },
  };
  const html = renderGlobalBaseLight(profile, [ROOM], catalog, null, { sun: { sunrise: "08:24", sunset: "16:12" } });
  assert.match(html, /value="5" data-bl="default\|light\|brightness_pct"/);
  assert.match(html, /data-kelvin-set="default\|light\|kelvin\|2200"/);
  assert.match(html, /Heute 16:12 bis 08:24 Uhr/);
  assert.match(html, /data-bl-cond="default\|conditions\|0"/);
  assert.match(html, /folgt dieser Vorgabe nicht: Vorne/);
  assert.doesNotMatch(html, /Bei Bewegung<|data-bl-own|data-bl-lamp|wake_sensors|data-bl-test/);
  assert.equal(baseSummary(baseLight(profile), catalog), "5 %, Warmweiß 2200 K · Sonnenuntergang bis Sonnenaufgang · 1 Bedingung");

  const off = renderGlobalBaseLight({ name: "X" }, [], catalog);
  assert.match(off, /Aus/);
  assert.doesNotMatch(off, /brightness_pct/);

  assert.match(renderGlobalDefaultsForm({}, {}, [], "lights", [], off), /Grundlicht \(Global\)/);
  assert.doesNotMatch(renderGlobalDefaultsForm({}, {}, [], "relays", [], off), /Grundlicht/);
});

test("card: relays have no brightness, rooms without lamps no card", () => {
  const html = render(withBase(), {}, { ...ROOM, lights: ["light.relais"] });
  assert.doesNotMatch(html, /brightness_pct/);
  assert.doesNotMatch(html, /Bei Bewegung/);
  assert.equal(render(withBase(), {}, { ...ROOM, lights: [] }), "");
});

test("names from Home Assistant are escaped", () => {
  const cat = { ...catalog, lights: [{ entity_id: "light.tuer", name: "<img src=x>" }, catalog.lights[1]] };
  const html = renderBaseLight(ROOM, withBase({ own: { "light.tuer": { brightness_pct: 5 } } }), {}, cat);
  assert.doesNotMatch(html, /<img/);
});

test("pickers leave out what is already chosen", () => {
  const base = baseLight({ base_light: {
    light: { mode: "scene", scenes: ["scene.tuer_hell"] },
    conditions: [{ entity_id: "input_boolean.zuhause", state: "on" }],
  } });
  assert.doesNotMatch(basePickerOptions("light", ROOM, base, catalog), /scene\.tuer_hell/);
  assert.match(basePickerOptions("light", ROOM, base, catalog), /scene\.tuer_gedimmt/);
  assert.doesNotMatch(basePickerOptions("conditions", ROOM, base, catalog), /input_boolean\.zuhause/);
  assert.match(basePickerOptions("conditions", ROOM, base, catalog, "person"), /person\.a/);
});

test("setBaseField writes checkboxes, looks, own lamps and times", () => {
  const base = baseLight({ base_light: { own: { "light.wand": { brightness_pct: 5, kelvin: 2200, rgb: null } } } });
  setBaseField(base, ["enabled"], { checked: true });
  setBaseField(base, ["always"], { checked: true });
  setBaseField(base, ["light", "brightness_pct"], { value: "500" });
  assert.deepEqual([base.enabled, base.always, base.light.brightness_pct], [true, true, 100]);
  setBaseField(base, ["light", "color"], { value: "rgb" });
  setBaseField(base, ["light", "rgb"], { value: "#ff8800" });
  assert.deepEqual([base.light.rgb, base.light.kelvin], [[255, 136, 0], null]);
  setBaseField(base, ["light", "color"], { value: "kelvin" });
  assert.deepEqual([base.light.rgb, base.light.kelvin], [null, 2200]);
  setBaseField(base, ["own", "light.wand", "kelvin"], { value: "2700" });
  assert.equal(base.own["light.wand"].kelvin, 2700);
  setBaseField(base, ["own", "light.weg", "kelvin"], { value: "2700" }); // unticked meanwhile
  assert.equal(base.own["light.weg"], undefined);
  setBaseField(base, ["end", "offset_minutes"], { value: "30" });
  setBaseField(base, ["start", "type"], { value: "time" });
  assert.deepEqual([base.end.offset_minutes, base.start.type], [30, "time"]);
});

test("room card badge", () => {
  assert.match(renderBaseStatus({ base: { state: "on", until: "08:24" } }), /badge-open.*Grundlicht bis 08:24/);
  assert.match(renderBaseStatus({ base: { state: "on", until: null } }), /Grundlicht</);
  assert.match(renderBaseStatus({ base: { state: "waiting", from: "16:12" } }), /Grundlicht ab 16:12/);
  assert.match(renderBaseStatus({ base: { state: "off" } }), /Grundlicht ausgeschaltet/);
  assert.equal(renderBaseStatus({ base: { state: "unknown" } }), "");
  assert.equal(renderBaseStatus({}), "");
});

test("the mode rules show that the lights go back to the Grundlicht", () => {
  const profile = (rs) => ({ id: "normal", name: "Natürliches Licht", room_defaults: {}, rooms: { vorne: rs } });
  const html = renderSingleRoomModeBody(profile(withBase()), ROOM, catalog);
  assert.match(html, /Grundlicht \(sonst Lichter aus\)/);
  assert.doesNotMatch(renderSingleRoomModeBody(profile(emptyRoomSettings()), ROOM, catalog), /Grundlicht \(sonst/);
});

test("overview: a room with only the Grundlicht is one line, not a card", () => {
  const group = (source, more) => ({
    lights: ["light.tuer"], lights_on: ["light.tuer"], base_lights: source === "base" ? ["light.tuer"] : [], source, ...more,
  });
  const state = {
    enabled: true, active_profile_name: "Natürliches Licht", rooms: [ROOM, { ...ROOM, id: "flur", name: "Flur" }],
    room_status: {
      vorne: { groups: [group("base")], base: { state: "on", until: "08:24" } },
      flur: { groups: [group("motion", { off_at: Date.now() / 1000 + 60, off_action: "base" })], base: { state: "back" } },
    },
  };
  assert.deepEqual(litRooms(state).map((x) => x.room.id), ["flur"]);
  assert.deepEqual(baseRooms(state).map((x) => x.room.id), ["vorne"]);
  const html = renderOverviewTab({ _state: state, _hass: { states: {} }, _catalog: catalog });
  assert.match(html, /<b>Grundlicht an:<\/b>.*Vorne.*bis 08:24/s);
  assert.match(html, /Zurück auf Grundlicht in/);
  assert.doesNotMatch(html, /> Aus in/);
});

const overviewOf = (groups) => {
  const state = {
    enabled: true, active_profile_name: "Natürliches Licht", rooms: [{ ...ROOM, id: "flur", name: "Flur EG" }],
    room_status: { flur: { groups, base: { state: "on", until: "08:24" } } },
  };
  const html = renderOverviewTab({ _state: state, _hass: { states: {} }, _catalog: catalog });
  const cut = html.indexOf('<div class="grid ov-grid">');
  return { state, line: cut < 0 ? html : html.slice(0, cut), cards: cut < 0 ? "" : html.slice(cut) };
};

test("overview: the Grundlicht line also names rooms with other light besides it", () => {
  const { state, line, cards } = overviewOf([
    { lights: ["light.tuer"], lights_on: ["light.tuer"], base_lights: ["light.tuer"], source: "base" },
    { lights: ["light.relais"], lights_on: ["light.relais"], base_lights: [], source: "other" },
  ]);
  assert.deepEqual(baseRooms(state).map((x) => x.room.id), ["flur"]);
  assert.deepEqual(litRooms(state).map((x) => x.room.id), ["flur"]);
  assert.match(line, /Grundlicht an:.*Flur EG.*bis 08:24/s);
  assert.match(cards, /Grundlicht.*Haustür.*Von außen eingeschaltet.*Relais/s);
});

test("overview: other light in the same light group is not hidden behind the Grundlicht", () => {
  const { line, cards } = overviewOf([{
    lights: ["light.tuer", "light.wand", "light.relais"], lights_on: ["light.tuer", "light.relais"],
    base_lights: ["light.tuer"], source: "base",
  }]);
  assert.match(line, /Grundlicht an:.*Flur EG/s);
  assert.match(cards, /Von außen eingeschaltet.*Relais.*1 weitere aus.*Grundlicht.*Haustür/s);
});

test("overview: Grundlicht next to a relay with a motion timer", () => {
  const timer = { off_at: Date.now() / 1000 + 60, off_minutes: 2, off_action: "base", can_shorten: true, source: "motion" };
  const lamps = { lights: ["light.tuer", "light.relais"], base_lights: ["light.tuer"], ...timer };
  const both = overviewOf([{ ...lamps, lights_on: ["light.tuer", "light.relais"] }]);
  assert.match(both.line, /Flur EG/);
  assert.match(both.cards, /Per Bewegungsmelder an.*data-light="light.relais".*Relais.*Grundlicht.*Haustür/s);
  // Only the Grundlicht is left: no card and no timer any more.
  const left = overviewOf([{ ...lamps, lights_on: ["light.tuer"] }]);
  assert.match(left.line, /Flur EG.*Sonst ist gerade in keinem Raum Licht an/s);
  assert.equal(left.cards, "");
});
