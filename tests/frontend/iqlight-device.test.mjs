import assert from "node:assert/strict";
import test from "node:test";
import {
  EMPTY_DEVICE_LIGHT,
  activeDevices,
  bindDeviceLights,
  bindRoomDevices,
  bindDeviceTargets,
  deviceLights,
  deviceSummary,
  lampChoices,
  renderDeviceLights,
  renderDeviceStatus,
  renderRoomDevices,
  toggleDeviceTarget,
  setDeviceField,
  toggleState,
  triggerEntities,
} from "../../custom_components/iqlight/frontend/iqlight-device.js";
import { baseRooms, litRooms, renderOverviewTab } from "../../custom_components/iqlight/frontend/iqlight-overview.js";
import {
  buildCopyRulesMsg,
  chooseRuleSource,
  emptyRoomSettings,
  renderRoomRuleSources,
  renderSingleRoomModeBody,
  renderModeTargets,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";

const cat = {
  lights: [
    { entity_id: "light.kueche", name: "Küche", kind: "hue_group", members: ["light.links", "light.rechts"] },
    { entity_id: "light.links", name: "Spot links", supported_color_modes: ["color_temp"] },
    { entity_id: "light.rechts", name: "Spot <rechts>", supported_color_modes: ["color_temp"] },
    { entity_id: "light.flur", name: "Flur", supported_color_modes: ["color_temp"] },
    { entity_id: "light.relais", name: "Relais", supported_color_modes: ["onoff"] },
  ],
  windows: [{ entity_id: "binary_sensor.tuer", name: "Backofentür" }],
  condition_entities: [
    { entity_id: "binary_sensor.tuer", name: "Backofentür", state: "off" },
    { entity_id: "binary_sensor.kochfeld", name: "Kochfeld", state: "off" },
    { entity_id: "switch.dose", name: "Steckdose", state: "on" },
  ],
  device_states: [{ entity_id: "sensor.kaffee", name: "Kaffeemaschine", state: "ready", options: ["off", "ready", "run"] }],
  power_sensors: [{ entity_id: "sensor.watt", name: "Kochfeld Leistung", state: "0.4", unit: "W" }],
};
const ROOM = { id: "kueche", name: "Küche", lights: ["light.kueche"], motion_sensors: [], switches: [], windows: [], power_switches: [] };
const DOOR = { kind: "contact", entity_id: "binary_sensor.tuer", state: "on", on_watt: 15, off_watt: 10 };
const POWER = { ...DOOR, kind: "power", entity_id: "sensor.watt" };
const COFFEE = { ...DOOR, kind: "state", entity_id: "sensor.kaffee", state: "ready, run" };
const device = (id, name, more) => ({ ...EMPTY_DEVICE_LIGHT, id, name, triggers: [DOOR], lights: ["light.links"], ...more });
const rules = (...devices) => ({ ...emptyRoomSettings(), device_lights: devices });
const card = (rs, open = ["card:kueche:device_lights:open"], options = {}) =>
  renderDeviceLights(ROOM, rs, cat, open && new Set(open), options);
const editor = (rule, options) =>
  card(rules(rule), ["card:kueche:device_lights:open", `device:kueche:${rule.id}:open`], options);

test("the card is right below „Grundlicht“", () => {
  const html = renderSingleRoomModeBody({ id: "n", name: "N", room_defaults: {}, rooms: {} }, ROOM, cat, new Set());
  const keys = [...html.matchAll(/class="fold-toggle" data-subpanel="card:kueche:([^"]+)"/g)].map((m) => m[1]);
  assert.equal(keys[keys.indexOf("use_global_base_light") + 1], "device_lights");
  assert.equal(renderDeviceLights({ ...ROOM, lights: [] }, rules(), cat), "");
});

test("without a device there is nothing to switch off", () => {
  const html = card(rules());
  assert.match(html, />Kein Gerät</);
  assert.match(html, /Raum bearbeiten → Gerätelicht/);
  assert.doesNotMatch(html, /data-dv-new/);
  assert.match(card(rules(), undefined, { live: { canCopy: true } }), /data-room-edit="kueche" data-edit-devices/);
  assert.doesNotMatch(html, /data-mrcat|data-dv="|data-dv-copy/);
});

test("An and Aus of the mode", () => {
  const rs = rules(device("ofen", "Backofen"));
  assert.match(card(rs), /active" aria-pressed="true" data-mrcat="kueche\|device_lights\|1">An</);
  assert.doesNotMatch(card(rs), /Global/);
  chooseRuleSource({ room_defaults: {} }, rs, "device_lights", "off");
  assert.deepEqual(rs.off, ["device_lights"]);
  const html = card(rs, undefined, { live: { devices: [{ id: "ofen", name: "Backofen", state: "running" }] } });
  assert.match(html, /seg-off active" aria-pressed="true" data-mrcat="kueche\|device_lights\|off">Aus</);
  assert.match(html, /Deine Geräte bleiben gespeichert/);
  assert.doesNotMatch(html, /class="badge|data-dv/);
  assert.deepEqual(activeDevices(rs), []);
  chooseRuleSource({ room_defaults: {} }, rs, "device_lights", "1");
  assert.deepEqual(rs.off, []);
  assert.equal(rs.device_lights.length, 1);
  assert.equal(rs.use_global_motion, true);
});

test("the title line tells what is running", () => {
  const rs = rules(device("ofen", "Backofen"), device("herd", "Herd <1>", { triggers: [POWER] }));
  assert.match(card(rs, []), />2 Geräte</);
  const devices = [
    { id: "ofen", name: "Backofen", state: "waiting" },
    { id: "herd", name: "Herd <1>", state: "running" },
  ];
  const html = card(rs, undefined, { live: { devices } });
  assert.match(html, /badge-open">Herd &lt;1&gt;</);
  assert.match(html, /Herd &lt;1&gt;<span class="badge badge-open">läuft</);
  assert.match(card(rs, undefined, { live: { devices: [{ ...devices[1], state: "blocked" }] } }), /gesperrt, bis das Gerät aus war/);
  assert.match(card(rs, undefined, { live: { canCopy: true } }), /data-dv-copy="kueche"/);
});

test("one line about a folded device", () => {
  assert.equal(deviceSummary(device("o", "Ofen"), cat), "Backofentür offen → Spot links · 100\u00a0%, Kaltweiß 6500 K");
  const rule = device("k", "Kaffee", { triggers: [COFFEE, POWER], lights: ["light.kueche"], kelvin: null, time_from: "20:00", time_to: "07:00" });
  const hass = {
    states: { "sensor.kaffee": { state: "ready" } },
    formatEntityState: (_st, state) => ({ ready: "Bereit", run: "Läuft" })[state] || state,
  };
  assert.equal(
    deviceSummary(rule, cat, hass),
    "Kaffeemaschine: Bereit, Läuft oder Kochfeld Leistung ab 15 W → Küche · 100\u00a0% · 20:00 bis 07:00"
  );
  assert.match(deviceSummary(device("r", "R", { lights: ["light.relais"] }), cat), /→ Relais · an$/);
  assert.equal(deviceSummary(device("x", "X", { lights: [] }), cat), "Leuchte fehlt");
  assert.equal(deviceSummary({ ...EMPTY_DEVICE_LIGHT }, cat), "Auslöser und Leuchte fehlen");
  assert.match(card(rules(device("x", "X", { lights: [] }))), />unvollständig</);
  assert.match(card(rules(device("x", "X", { enabled: false }))), />nicht aktiv</);
});

test("single spots of a Hue room can be chosen", () => {
  assert.deepEqual(lampChoices(ROOM, cat, ["light.flur"]).map((l) => [l.id, l.group]), [
    ["light.kueche", true], ["light.links", false], ["light.rechts", false], ["light.flur", false],
  ]);
  const room = { ...ROOM, light_devices: [{ id: "ofen", name: "Backofen", triggers: [DOOR] }], device_targets: { ofen: ["light.links"] } };
  const html = renderModeTargets(room, { device_targets: { ofen: ["light.links"] } }, cat);
  assert.match(html, /data-dv-target="kueche\|ofen\|light\.links" aria-pressed="true"/);
  assert.match(html, /data-dv-target="kueche\|ofen\|light\.rechts" aria-pressed="false"[^]*?Spot &lt;rechts&gt;/);
  assert.match(html, /Küche \(alle\)/);
  assert.doesNotMatch(editor(device("ofen", "Backofen")), /data-dv-lamp|data-dv-target/);
});

test("devices are room equipment even before the room has a lamp or a rule", () => {
  const room = { ...ROOM, lights: [], light_devices: [{ id: "ofen", name: "Ofen", triggers: [DOOR, POWER, COFFEE] }] };
  const html = renderRoomDevices(room, cat, { _openSubPanels: new Set(["room-device:kueche:ofen:open"]) });
  assert.match(html, /data-dv-new="kueche"/);
  assert.match(html, /value="Ofen".*data-dv="kueche\|0\|name"/);
  assert.match(html, /Backofentür/);
  assert.match(html, /Kochfeld Leistung/);
  assert.match(html, /Kaffeemaschine/);
  assert.match(html, /data-dv-rm/);
  assert.doesNotMatch(html, /data-dv-state|on_watt|brightness_pct|follow_seconds|data-dv-test|data-dv-target/);
  assert.match(renderModeTargets(room, {}, cat), /data-dv-target="kueche\|ofen\|" aria-pressed="true"/);
  assert.deepEqual(activeDevices({}, room), []);
});

test("each mode gets the right conditions, separately from the lamps", () => {
  const room = { ...ROOM, light_devices: [
    { id: "ofen", name: "Backofen", triggers: [DOOR] },
    { id: "kochen", name: "Kochfeld", triggers: [POWER, COFFEE] },
  ], device_targets: { kochen: ["light.links"] } };
  const rs = rules({ id: "kochen", name: "alter Name", room_device: true, enabled: true,
    triggers: [COFFEE, { ...POWER, on_watt: 250 }] });
  const [oven, stove] = deviceLights(rs, room);
  assert.equal(oven.enabled, false);
  assert.deepEqual(oven.lights, []);
  assert.equal(stove.name, "Kochfeld");
  assert.deepEqual(stove.lights, ["light.links"]);
  assert.equal(stove.triggers[0].on_watt, 250);
  assert.equal(stove.triggers[1].state, "ready, run");
  assert.deepEqual(activeDevices(rs, room).map((d) => d.id), ["kochen"]);
  rs.device_targets = { kochen: [] };
  assert.deepEqual(activeDevices(rs, room), []);
  rs.device_targets.kochen = "all";
  assert.deepEqual(activeDevices(rs, room)[0].lights, ["light.kueche"]);
  assert.deepEqual(room.device_targets, { kochen: ["light.links"] });
  const html = renderModeTargets(room, rs, cat);
  assert.match(html, /data-dv-target="kueche\|kochen\|\*" aria-pressed="true"/);
  assert.match(html, /data-dv-target="kueche\|ofen\|" aria-pressed="true"/);
  assert.doesNotMatch(html, /data-dv-target="kueche\|kochen\|light\.links" aria-pressed="true"/);
});

test("group and spot exclude each other per device, sharing spots is allowed", () => {
  const room = { ...ROOM };
  const toggle = (id, lamp) => toggleDeviceTarget(room, id, lamp, cat);
  toggle("ofen", "light.kueche");
  toggle("ofen", "light.links");
  toggle("kaffee", "light.links");
  assert.deepEqual(room.device_targets, { ofen: ["light.links"], kaffee: ["light.links"] });
  toggle("ofen", "light.rechts");
  toggle("ofen", "light.kueche");
  assert.deepEqual(room.device_targets.ofen, ["light.kueche"]);
  toggle("ofen", "light.kueche");
  assert.deepEqual(room.device_targets.ofen, []);
  toggle("ofen", "*");
  assert.equal(room.device_targets.ofen, "all");
  toggle("ofen", "-");
  assert.deepEqual(room.device_targets.ofen, []);
  toggle("ofen", "");
  assert.equal(room.device_targets.ofen, undefined);
  assert.deepEqual(room.lights, ["light.kueche"]);
});

test("nested groups resolve once, without presets, supply relays or cycles", () => {
  const room = { ...ROOM, lights: ["light.all"], power_switches: ["switch.supply"] };
  const catalog = { lights: [
    { entity_id: "light.all", members: ["light.kueche", "switch.supply", "select.preset"] },
    { entity_id: "light.kueche", members: ["light.all", "light.links", "light.links"] },
  ] };
  assert.deepEqual(lampChoices(room, catalog).map((l) => l.id), ["light.all", "light.kueche", "light.links"]);
  toggleDeviceTarget(room, "oven", "light.all", catalog);
  toggleDeviceTarget(room, "oven", "light.links", catalog);
  assert.deepEqual(room.device_targets.oven, ["light.links"]);
  toggleDeviceTarget(room, "oven", "light.all", catalog);
  assert.deepEqual(room.device_targets.oven, ["light.all"]);
});

test("the mode waits for a status instead of guessing the current state", () => {
  const room = { ...ROOM, light_devices: [{ id: "c", name: "Kaffee", triggers: [COFFEE] }],
    device_targets: { c: ["light.links"] } };
  const rs = rules({ id: "c", enabled: true, room_device: true });
  const [rule] = deviceLights(rs, room);
  assert.equal(rule.triggers[0].state, "");
  assert.deepEqual(activeDevices(rs, room), []);
  assert.equal(deviceSummary(rule, cat), "Zustand fehlt");
  assert.equal(toggleState(rule.triggers[0].state, "ready"), "ready");
  rs.device_lights[0].triggers = [{ ...COFFEE, state: "ready" }];
  assert.equal(activeDevices(rs, room).length, 1);
});

test("the fields of a device", () => {
  const html = editor(device("k", "Kaffee", { triggers: [COFFEE, POWER, DOOR], max_minutes: 90, after: "before" }));
  assert.match(html, /Kaffee/);
  assert.doesNotMatch(html, /data-dv="kueche\|0\|name"|data-dv-rm|data-dv-new|data-dv-del|data-dv-add/);
  assert.match(html, /value="ready, run" data-dv="kueche\|0\|triggers\|0\|state"/);
  assert.match(html, /data-dv-state="kueche\|0\|0\|run" aria-pressed="true"/);
  assert.match(html, /data-dv-state="kueche\|0\|0\|off" aria-pressed="false"/);
  assert.match(html, /value="15" data-dv="kueche\|0\|triggers\|1\|on_watt"/);
  assert.match(html, /value="10" data-dv="kueche\|0\|triggers\|1\|off_watt"/);
  assert.match(html, /gerade: 0\.4 W/);
  assert.match(html, /value="6500"[^>]*data-dv="kueche\|0\|kelvin"/);
  assert.match(html, /data-kelvin-set="kueche\|0\|kelvin\|6500"/);
  assert.match(html, /value="90"[^>]*data-dv="kueche\|0\|max_minutes"/);
  assert.match(html, /<option value="before" selected>Vorheriger Zustand/);
  // `data-dl` belongs to the Tagesverlauf of the same page.
  assert.doesNotMatch(html, /data-dl/);
  // A relay has neither brightness nor colour.
  assert.doesNotMatch(editor(device("r", "R", { lights: ["light.relais"] })), /brightness_pct|kelvin/);
  assert.match(editor(device("r", "R", { lights: [] })), /data-dv-test="kueche\|0" disabled/);
});

const STRIPS = {
  ...cat,
  lights: [
    { entity_id: "light.alles", name: "Alles", members: ["light.links", "light.segment"] },
    { entity_id: "light.segment", name: "Segment 0", supported_color_modes: ["rgb"] },
    ...cat.lights,
  ],
  wled_devices: [
    { entity_id: "wled_device.tv", name: "TV-Streifen", light_entity_id: "light.master", light_entity_ids: ["light.master", "light.segment"],
      preset_entity_id: "select.tv", options: ["TV <an>", "Abend"] },
    { entity_id: "wled_device.regal", name: "Regal", light_entity_id: "light.regal", preset_entity_id: "select.regal", options: ["Abend"] },
    { entity_id: "wled_device.ohne", name: "Ohne", light_entity_id: "light.ohne", preset_entity_id: null, options: [] },
  ],
};
const stripEditor = (more) => {
  const rule = device("tv", "TV", more);
  return renderDeviceLights(ROOM, rules(rule), STRIPS, new Set(["card:kueche:device_lights:open", "device:kueche:tv:open"]));
};

test("a WLED strip can load a preset", () => {
  const plain = stripEditor({ lights: ["wled_device.tv"] });
  assert.match(plain, /<select data-dv="kueche\|0\|preset"><option value="" selected>Helligkeit und Farbe/);
  assert.match(plain, /<option value="TV &lt;an&gt;" *>Preset TV &lt;an&gt;</);
  assert.match(plain, /brightness_pct/);
  // The strip is the same one, whichever of its lamps has been chosen and is active now.
  for (const id of ["wled_device.tv", "light.master", "light.segment"]) {
    const html = stripEditor({ lights: [id], preset: "TV <an>" });
    assert.match(html, /<option value="TV &lt;an&gt;" selected>/);
    assert.match(html, /lädt das Preset einmal/);
    assert.doesNotMatch(html, /brightness_pct|kelvin/);
  }
  const group = stripEditor({ lights: ["light.alles"], preset: "Abend" });
  assert.match(group, /Für die übrigen Leuchten:[^]*brightness_pct/);
  const several = stripEditor({ lights: ["wled_device.tv", "wled_device.regal"], preset: "TV <an>" });
  assert.match(several, /WLED-Streifen zeigen/);
  assert.match(several, /<option value="Abend" *>Preset Abend</);
  assert.match(several, /selected>Preset TV &lt;an&gt; \(gerade nicht gefunden\)/);
  for (const lights of [["light.links"], ["wled_device.ohne"], ["light.relais"]]) {
    assert.doesNotMatch(stripEditor({ lights, preset: "Abend" }), /\|preset"|lädt das Preset/);
  }
});

test("the summary names the preset", () => {
  const text = (more) => deviceSummary(device("tv", "TV", more), STRIPS).split(" · ")[1];
  const bright = "100\u00a0%, Kaltweiß 6500 K";
  assert.equal(text({ lights: ["wled_device.tv"], preset: "Abend" }), "Preset Abend");
  assert.equal(text({ lights: ["wled_device.tv"] }), bright);
  assert.equal(text({ lights: ["light.alles"], preset: "Abend" }), `Preset Abend, sonst ${bright}`);
  assert.equal(text({ lights: ["light.segment", "light.relais"], preset: "Abend" }), "Preset Abend, sonst an");
  assert.equal(text({ lights: ["light.links"], preset: "Abend" }), bright);
});

test("off when the device is finished", () => {
  const html = editor(device("o", "Ofen", { after: "off" }));
  assert.match(html, /<option value="off" selected>Ausschalten/);
  assert.match(html, /auch wenn im Raum Grundlicht gilt/);
  assert.doesNotMatch(editor(device("o", "Ofen")), /gehen danach aus/);
});

test("a time window or the sun", () => {
  const times = { time_from: "20:00", time_to: "07:00" };
  const html = editor(device("o", "Ofen", times));
  assert.match(html, /aria-pressed="true" data-dv-sun="kueche\|0\|">Zeitraum</);
  assert.match(html, /value="20:00" data-dv="kueche\|0\|time_from"/);
  const sun = device("o", "Ofen", { ...times, sun: "up" });
  assert.match(editor(sun), /aria-pressed="true" data-dv-sun="kueche\|0\|down">Sonne</);
  assert.match(editor(sun), /<option value="up" selected>Sonne ist aufgegangen/);
  assert.doesNotMatch(editor(sun), /type="time"/);
  assert.match(deviceSummary(sun, cat), / · nur nach Sonnenaufgang$/);

  const rs = rules(sun);
  const panel = { _render() {}, _state: { rooms: [ROOM] } };
  const root = page([["data-dv-sun", "kueche|0|"], ["data-dv-sun", "kueche|0|down"]]);
  bindDeviceLights(root, panel, { settingsFor: () => rs, markDirty() {} });
  const [time, sunny] = root.nodes.map((node) => node.handlers.click);
  const now = () => [rs.device_lights[0].sun, rs.device_lights[0].time_from];
  sunny();
  assert.deepEqual(now(), ["up", "20:00"]);
  time();
  assert.deepEqual(now(), [null, "20:00"]);
  sunny();
  assert.deepEqual(now(), ["down", "20:00"]);
});

test("which entities can tell something about a device", () => {
  const ids = (kind) => triggerEntities(cat, kind).map((e) => e.entity_id);
  assert.deepEqual(ids("contact"), ["binary_sensor.tuer", "binary_sensor.kochfeld"]);
  assert.deepEqual(ids("state"), ["sensor.kaffee", "binary_sensor.tuer", "binary_sensor.kochfeld", "switch.dose"]);
  assert.deepEqual(ids("power"), ["sensor.watt"]);
  assert.deepEqual(triggerEntities({}, "state"), []);
});

test("states are chosen by tapping", () => {
  assert.equal(toggleState("ready, run", "Ready"), "run");
  assert.equal(toggleState("ready", "run"), "ready, run");
  assert.equal(toggleState("", "run"), "run");
});

test("typed values stay in their limits", () => {
  const rule = device("o", "O", { triggers: [{ ...POWER }] });
  const set = (path, value) => setDeviceField(rule, path.split("|"), { value, checked: value });
  set("brightness_pct", "500");
  set("follow_seconds", "");
  set("max_minutes", "");
  set("triggers|0|on_watt", "5");
  assert.deepEqual([rule.brightness_pct, rule.follow_seconds, rule.max_minutes], [100, 2, null]);
  assert.deepEqual([rule.triggers[0].on_watt, rule.triggers[0].off_watt], [5, 5]);
  set("triggers|0|off_watt", "20");
  assert.equal(rule.triggers[0].off_watt, 5);
  set("color", "");
  assert.equal(rule.kelvin, null);
  set("color", "kelvin");
  assert.equal(rule.kelvin, 6500);
  set("preset", "Abend");
  assert.equal(rule.preset, "Abend");
  set("preset", "");
  assert.equal(rule.preset, null);
  set("max_minutes", "30");
  set("time_from", "20:00");
  set("time_to", "");
  set("enabled", false);
  assert.deepEqual([rule.max_minutes, rule.time_from, rule.time_to, rule.enabled], [30, "20:00", null, false]);
});

/** Just enough of a page: elements with one attribute each. */
function page(elements) {
  const nodes = elements.map(([attr, key, more]) => ({
    dataset: { [attr.slice(5).replace(/-(\w)/g, (_m, c) => c.toUpperCase())]: key },
    getAttribute: () => key, handlers: {}, attr, key,
    addEventListener(event, handler) { this.handlers[event] = handler; },
    ...more,
  }));
  return {
    nodes,
    querySelectorAll: (sel) => nodes.filter((n) => sel === `[${n.attr}]`),
    querySelector: (sel) => nodes.find((n) => sel === `[${n.attr}="${n.key}"]`) || null,
  };
}

test("room input, mode activation and test light use independent drafts", async () => {
  globalThis.CSS ??= { escape: (s) => s };
  const room = { ...ROOM, light_devices: [] };
  const rs = emptyRoomSettings();
  let dirty = 0;
  const panel = { _render() {}, _catalog: cat, _state: { rooms: [room] }, toasts: [], _showToast(text) { this.toasts.push(text); } };
  const run = (isRoom) => (attr, key, event, more, others = []) => {
    const root = page([[attr, key, more], ...others]);
    if (isRoom) bindRoomDevices(root, panel, room);
    else {
      bindDeviceLights(root, panel, { settingsFor: () => rs, markDirty: () => (dirty += 1) });
      bindDeviceTargets(root, panel, () => rs, () => (dirty += 1));
    }
    return root.nodes[0].handlers[event]();
  };
  const equip = run(true), rule = run(false);
  equip("data-dv-new", "kueche", "click");
  const entry = room.light_devices[0];
  assert.ok(panel._openSubPanels.has(`room-device:kueche:${entry.id}:open`));
  equip("data-dv", "kueche|0|name", "input", { type: "text", value: "Kaffeemaschine" });
  assert.equal(entry.name, "Kaffeemaschine");
  const add = (part, id) => equip("data-dv-add", `kueche|0|${part}`, "click", {}, [["data-dv-sel", `kueche|0|${part}`, { value: id }]]);
  add("trigger", "binary_sensor.tuer");
  add("trigger", "binary_sensor.tuer");
  equip("data-dv-kind", "kueche|0", "change", { value: "state" });
  add("trigger", "sensor.kaffee");
  equip("data-dv-kind", "kueche|0", "change", { value: "power" });
  add("trigger", "sensor.watt");
  assert.deepEqual(entry.triggers, [
    { kind: "contact", entity_id: "binary_sensor.tuer" },
    { kind: "state", entity_id: "sensor.kaffee" },
    { kind: "power", entity_id: "sensor.watt" },
  ]);
  equip("data-dv-rm", "kueche|0|0", "click");
  rule("data-dv-target", `kueche|${entry.id}|light.links`, "click");
  rule("data-dv-add", "kueche|0|lamp", "click", {}, [["data-dv-sel", "kueche|0|lamp", { value: "light.flur" }]]);
  assert.deepEqual(rs.device_targets[entry.id], ["light.links", "light.flur"]);
  rule("data-dv-target", `kueche|${entry.id}|light.links`, "click");
  assert.deepEqual(rs.device_lights, []);
  assert.equal(dirty, 3);
  assert.deepEqual(activeDevices(rs, room), []);
  rule("data-dv", "kueche|0|enabled", "change", { type: "checkbox", checked: true });
  rule("data-dv", "kueche|0|triggers|0|state", "input", { type: "text", value: "ready" });
  rule("data-dv-state", "kueche|0|0|run", "click");
  assert.equal(rs.device_lights[0].triggers[0].state, "ready, run");
  assert.equal(rs.device_lights[0].room_device, true);
  assert.equal(rs.device_lights[0].lights, undefined);
  assert.equal(entry.triggers[0].state, undefined);
  const before = dirty;
  panel._hass = { callWS: async (msg) => ((panel.sent = msg), { lamps: 1, state: { rooms: [room] } }) };
  await rule("data-dv-test", "kueche|0", "click");
  assert.deepEqual([panel.sent.type, panel.sent.rule.lights, dirty], ["iqlight/device_light/test", ["light.flur"], before]);
  assert.match(panel.toasts[0], /1 Leuchte$/);
  rule("data-dv-copy", "kueche", "click");
  assert.equal(panel._rrCopy.scope, "devices");
  panel._state.rooms = [ROOM]; // brand-new appliance, no persisted rule to delete
  equip("data-dv-del", "kueche|0", "click");
  assert.deepEqual(room.light_devices, []);
  assert.deepEqual(room.device_targets || {}, {});
  assert.deepEqual(activeDevices(rs, room), []);
});

test("only the Gerätelicht goes to other modes", () => {
  const msg = buildCopyRulesMsg({ targets: ["b"], scope: "devices" }, "a", "kueche");
  assert.deepEqual([msg.part, msg.room_ids, msg.include_defaults], ["device_lights", ["kueche"], false]);
  assert.ok(!("part" in buildCopyRulesMsg({ targets: ["b"], scope: "room" }, "a", "kueche")));
});

test("room card: running and blocked devices", () => {
  const html = renderDeviceStatus({ devices: [
    { name: "Herd", state: "running" }, { name: "Ofen <1>", state: "follow" },
    { name: "Spüler", state: "blocked" }, { name: "Kaffee", state: "waiting" },
  ] });
  assert.match(html, /Gerätelicht: Herd, Ofen &lt;1&gt;</);
  assert.match(html, /Gerätelicht gesperrt: Spüler</);
  assert.doesNotMatch(html, /Kaffee/);
  assert.equal(renderDeviceStatus({}), "");
});

test("room card: the devices stand next to what differs from Global", () => {
  const rs = rules(device("ofen", "Backofen"));
  const line = () => renderRoomRuleSources({ id: "n", name: "N", room_defaults: {}, rooms: { kueche: rs } }, ROOM, cat);
  assert.match(line(), /title="Gerätelicht: 1 Gerät".*?>Gerätelicht<\/span>\s*<b class="rule-val rule-eig">1 Gerät<\/b>/s);
  rs.off = ["device_lights"];
  assert.match(line(), /title="Gerätelicht: Aus".*?>Gerätelicht<\/span>\s*<b class="rule-val rule-aus">Aus<\/b>/s);
  rs.device_lights = [];
  rs.off = [];
  assert.doesNotMatch(line(), /Gerätelicht/);
});

test("overview: the lamps of a device are a group of their own", () => {
  const now = Date.now() / 1000;
  const herd = { id: "herd", name: "Herd <1>", state: "running", since: now - 60, until: null, ends_at: now + 600, lights: ["light.links"] };
  const state = (groups, devices = [herd]) => ({
    rooms: [ROOM], profiles: [], room_status: { kueche: { groups, devices } },
  });
  const show = (st) => renderOverviewTab({ _state: st, _hass: { states: {} }, _catalog: cat });
  const group = { lights: ["light.kueche"], lights_on: ["light.kueche"], base_lights: [], device_lights: [], source: "other" };

  // Everything else in the room is off.
  const only = state([{ ...group, device_lights: ["light.kueche"] }]);
  assert.equal(litRooms(only).length, 1);
  assert.match(show(only), /Gerätelicht: Herd &lt;1&gt;/);
  assert.match(show(only), /Seit \d\d:\d\d · höchstens bis \d\d:\d\d/);
  assert.doesNotMatch(show(only), /Von außen eingeschaltet/);

  // The other spots are on the Grundlicht, or on by motion.
  const base = state([{ ...group, base_lights: ["light.kueche"], source: "base" }]);
  assert.equal(baseRooms(base).length, 1);
  assert.equal(litRooms(base).length, 1);
  const motion = show(state([{ ...group, source: "motion", motion: true, off_minutes: 5 }]));
  assert.match(motion, /Per Bewegungsmelder an[^]*Gerätelicht: Herd/);

  const single = { ...group, lights: ["light.links", "light.rechts"], lights_on: ["light.links", "light.rechts"], device_lights: ["light.links"], source: "motion" };
  assert.equal(show(state([single])).match(/Spot links/g).length, 1);
  const follow = show(state([], [{ ...herd, state: "follow", until: now + 30 }]));
  assert.match(follow, /Gerät ist fertig, Licht aus in/);
  assert.equal(litRooms(state([], [{ ...herd, state: "waiting", lights: [] }])).length, 0);
});
