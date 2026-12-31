import assert from "node:assert/strict";
import test from "node:test";
import {
  bindBaseLight,
  motionExceptions,
  motionLamps,
  newMotionLook,
  renderMotionLamps,
  setLookField,
} from "../../custom_components/iqlight/frontend/iqlight-base.js";
import {
  chooseRuleSource,
  emptyRoomSettings,
  renderRoomRuleSources,
  renderSingleRoomModeBody,
  scenesOfLamp,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";

const catalog = {
  lights: [
    { entity_id: "light.decke", name: "Decke", supported_color_modes: ["color_temp"] },
    { entity_id: "light.regal", name: "Regal <1>", supported_color_modes: ["color_temp", "xy"] },
    { entity_id: "light.spot", name: "Spot", supported_color_modes: ["brightness"] },
    { entity_id: "light.relais", name: "Relais", supported_color_modes: ["onoff"] },
    { entity_id: "light.kueche", name: "Küche", kind: "hue_group", members: ["light.decke", "light.regal"] },
    { entity_id: "light.nur_regal", name: "Regalzone", kind: "hue_group", members: ["light.regal"] },
  ],
  motion: [
    { entity_id: "binary_sensor.tuer", name: "Tür" },
    { entity_id: "binary_sensor.fenster", name: "Fenster" },
  ],
  scenes: [
    { entity_id: "scene.essen", name: "Essen", group_name: "Küche" },
    { entity_id: "scene.glut", name: "Glut", group_name: "Regalzone" },
    { entity_id: "scene.eigene", name: "Eigene", members: ["light.decke"] },
    { entity_id: "scene.beide", name: "Beide", members: ["light.decke", "light.regal"] },
    { entity_id: "scene.fremd", name: "Fremd" },
  ],
};
const ROOM = {
  id: "kueche", name: "Küche", lights: ["light.decke", "light.regal", "light.spot", "light.relais"],
  motion_sensors: ["binary_sensor.tuer", "binary_sensor.fenster"], switches: [], windows: [], power_switches: [],
};
const look = (brightness_pct, more) => ({ mode: "light", brightness_pct, kelvin: null, rgb: null, scenes: [], ...more });
const own = (more) => ({ ...emptyRoomSettings(), use_global_motion: false, use_defaults: false, ...more });
const card = (rs, room = ROOM, open = null) =>
  renderSingleRoomModeBody({ id: "normal", name: "Normal", room_defaults: {}, rooms: { [room.id]: rs } }, room, catalog, open);
const OPEN = new Set(["card:kueche:use_global_motion:open", "motion-default:kueche:open", "exception:kueche:open"]);

test("Ausnahme: under Global and Eigene alike, the rest keeps following", () => {
  for (const rs of [emptyRoomSettings(), own()]) {
    const none = card(rs);
    assert.match(none, /data-subpanel="exception:kueche"[^>]*>.*Ausnahme für eine Leuchte/);
    assert.doesNotMatch(none, /motion_own|data-bl-exc-add|1 Ausnahme/);

    const html = card({ ...rs, motion_light_overrides: { "light.regal": look(40, { kelvin: 2700 }) } });
    assert.match(html, /data-bl-exc-rm/);
    assert.match(html, /value="40" data-bl="kueche\|motion_own\|light\.regal\|brightness_pct"/);
    assert.match(html, /data-kelvin-set="kueche\|motion_own\|light\.regal\|kelvin\|2700"/);
    assert.match(html, /data-bl-exc-rm="kueche\|motion\|light\.regal"/);
    assert.match(html, /data-bl-test="kueche\|motion"/);
    assert.doesNotMatch(html, /motion_own\|light\.decke/);
    assert.doesNotMatch(html, /Regal <1>/); // escaped
  }
  const rs = { ...emptyRoomSettings(), motion_light_overrides: { "light.regal": look(40) } };
  assert.match(card(rs), /Zeit und alles andere kommen weiter aus „Global“/);
  assert.match(card({ ...rs, use_global_motion: false }), /Alles andere gilt wie für den ganzen Raum/);
});

test("Ausnahme: the header says how many, folded too", () => {
  const rs = { ...emptyRoomSettings(), motion_light_overrides: { "light.regal": look(40), "light.relais": look(100, { mode: "off" }) } };
  assert.match(card(rs, ROOM, new Set()), />2 Ausnahmen</);
  const profile = { id: "n", name: "N", rooms: { kueche: rs } };
  assert.match(renderRoomRuleSources(profile, ROOM, catalog), /title="Bewegungsmelder: Global, 2 Ausnahmen".*?>Bewegung<\/span>\s*<b class="rule-val rule-glo">Global\*<\/b>/s);
  // Not where no sensor switches the lamp, and not while motion does nothing.
  assert.deepEqual(motionExceptions({ ...ROOM, lights: ["light.decke"] }, rs), []);
  profile.room_defaults = { motion_enabled: false, relay_motion_enabled: false };
  assert.doesNotMatch(renderRoomRuleSources(profile, ROOM, catalog), /Ausnahme/);
});

test("Ausnahme: choose the lamp, only those without one are offered", () => {
  const rs = { ...emptyRoomSettings(), motion_light_overrides: { "light.regal": look(40) } };
  const html = card(rs, ROOM, OPEN);
  const offered = [...html.matchAll(/data-bl-exc-add="kueche\|motion\|([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(offered, ["light.decke", "light.spot", "light.relais"]);
  assert.doesNotMatch(html, /Ausnahme für eine Leuchte/); // the lamps have taken its place
  assert.match(html, /data-subpanel="exception:kueche"[^>]*>Abbrechen/);
});

test("Ausnahme: light, scene or off, as far as the lamp can do it", () => {
  const modes = (id, value) => {
    const html = card({ ...emptyRoomSettings(), motion_light_overrides: { [id]: value } });
    const select = html.match(new RegExp(`<select data-bl="kueche\\|motion_own\\|${id}\\|mode">.*?</select>`, "s"))[0];
    return [...select.matchAll(/value="(\w+)"/g)].map((m) => m[1]);
  };
  assert.deepEqual(modes("light.regal", look(40)), ["light", "scene", "off"]);
  assert.deepEqual(modes("light.spot", look(40)), ["light", "off"]); // no scene of its own
  assert.deepEqual(modes("light.relais", look(100, { mode: "off" })), ["off"]);
  assert.deepEqual(modes("light.spot", look(40, { mode: "scene" })), ["light", "scene", "off"]); // stored before

  const scene = card({ ...emptyRoomSettings(), motion_light_overrides: { "light.regal": look(40, { mode: "scene", scenes: ["scene.essen"] }) } });
  assert.match(scene, /value="scene\.glut" >Glut</);
  assert.match(scene, /value="scene\.essen" selected>Essen \(passt nicht mehr\)</);
  assert.doesNotMatch(scene, /motion_own\|light\.regal\|brightness_pct/);
  const off = card({ ...emptyRoomSettings(), motion_light_overrides: { "light.regal": look(40, { mode: "off" }) } });
  assert.match(off, /Bewegung schaltet diese Leuchte nicht ein/);
  assert.doesNotMatch(off, /motion_own\|light\.regal\|brightness_pct/);
});

test("scenes that contain nothing but the lamp", () => {
  const ids = (id) => scenesOfLamp(catalog, id).map((s) => s.entity_id);
  assert.deepEqual(ids("light.decke"), ["scene.eigene"]);
  assert.deepEqual(ids("light.regal"), ["scene.glut"]);
  assert.deepEqual(ids("light.kueche"), ["scene.beide", "scene.eigene", "scene.essen", "scene.glut"]);
  assert.deepEqual(ids("light.spot"), []);
  assert.deepEqual(scenesOfLamp({}, "light.spot"), []);
});

test("Global keeps the exceptions, older parked ones only come back with „Eigene“", () => {
  const profile = { room_defaults: { motion_off_minutes: 3 }, rooms: {} };
  const rs = own({ behavior: { motion_off_minutes: 10 }, motion_light_overrides: { "light.regal": look(40) } });
  chooseRuleSource(profile, rs, "use_global_motion", "1");
  assert.deepEqual(rs.motion_light_overrides, { "light.regal": look(40) });
  assert.equal(rs.parked.use_global_motion.motion_light_overrides, undefined);

  rs.parked.use_global_motion.motion_light_overrides = { "light.regal": look(1), "light.decke": look(2) };
  assert.deepEqual(motionExceptions(ROOM, rs), ["light.regal"]);
  chooseRuleSource(profile, rs, "use_global_motion", "0");
  assert.deepEqual(rs.motion_light_overrides, { "light.regal": look(40), "light.decke": look(2) });
  assert.equal(rs.behavior.motion_off_minutes, 10);
});

test("only lamps a motion sensor switches in this mode", () => {
  const room = { ...ROOM, motion_targets: { "binary_sensor.tuer": ["light.decke"], "binary_sensor.fenster": ["light.regal"] } };
  assert.deepEqual(motionLamps(room, own()), ["light.decke", "light.regal"]);
  const mode = own({ motion_targets: { "binary_sensor.tuer": "all" } });
  assert.deepEqual(motionLamps(room, mode), ROOM.lights);
  assert.deepEqual(motionLamps({ ...ROOM, motion_sensors: [] }, own()), []);
  const none = own({ motion_targets: { "binary_sensor.tuer": [], "binary_sensor.fenster": [] } });
  assert.equal(renderMotionLamps(room, none, catalog, OPEN), "");
});

test("the only lamp of a room can have an exception, its only relay cannot", () => {
  assert.match(card(own(), { ...ROOM, lights: ["light.decke"] }), /Ausnahme für eine Leuchte/);
  assert.doesNotMatch(card(own(), { ...ROOM, lights: ["light.relais"] }), /Ausnahme/);
  const relays = { ...ROOM, lights: ["light.relais", "switch.zwei"] };
  assert.match(card(emptyRoomSettings(), relays), /Ausnahme für eine Leuchte/);
});

test("the colours a lamp can do", () => {
  const motion_light_overrides = {
    "light.decke": look(50), "light.regal": look(50), "light.spot": look(50),
  };
  const boxes = renderMotionLamps(ROOM, own({ motion_light_overrides }), catalog).split('<div class="room-box"');
  const [decke, regal, spot] = ["Decke", "Regal", "Spot"].map((name) => boxes.find((x) => x.includes(`<b>${name}`)));
  assert.match(decke, /Wie die anderen Lampen/);
  assert.match(decke, /Weißton/);
  assert.doesNotMatch(decke, />Farbe</);
  assert.match(regal, />Farbe</);
  assert.doesNotMatch(spot, /Lichtfarbe/);
  // What is stored stays visible, also if the lamp cannot show it.
  const odd = own({ motion_light_overrides: { "light.decke": look(50, { rgb: [255, 0, 0] }) } });
  assert.match(renderMotionLamps(ROOM, odd, catalog), />Farbe</);
});

test("a scene decides about all lamps", () => {
  const rs = own({ motion_scene: "scene.essen" });
  assert.doesNotMatch(card(rs, ROOM, OPEN), /Ausnahme/);
  rs.motion_light_overrides = { "light.regal": look(40) };
  assert.match(card(rs, ROOM, OPEN), /gelten nicht, solange bei Bewegung eine Szene/);
  assert.doesNotMatch(card(rs, ROOM, OPEN), /1 Ausnahme/);
  // With the Tagesverlauf the scene is not used.
  rs.behavior = { ...rs.behavior, motion_daylight: true };
  assert.match(card(rs, ROOM, OPEN), /Feste Werte und Szenen einer Tagesphase gehen vor/);
});

test("the motion light of the Grundlicht can differ per lamp too", () => {
  const base = (motion) => own({
    use_global_base_light: false,
    base_light: { enabled: true, motion },
    motion_light_overrides: { "light.regal": look(40) },
  });
  assert.match(card(base({ mode: "light", brightness_pct: 80 })), /motion_own\|light\.regal/);
  assert.match(card(base({ mode: "scene", scenes: ["scene.essen"] })), /gelten nicht, solange bei Bewegung eine Szene/);
});

test("a lamp starts with the brightness motion gives now", () => {
  assert.deepEqual(newMotionLook({}, own()), look(100));
  assert.equal(newMotionLook({}, own(), { brightness_pct: 35 }).brightness_pct, 35);
  const base = own({
    use_global_base_light: false,
    base_light: { enabled: true, motion: { mode: "light", brightness_pct: 80 } },
  });
  assert.equal(newMotionLook({}, base, { brightness_pct: 35 }).brightness_pct, 80);
  assert.equal(newMotionLook({}, own(), null, true).mode, "off"); // a relay has nothing else
});

test("the controls of an exception change the room and draw it again", () => {
  const rs = emptyRoomSettings();
  const fire = (attr, value, type, extra = {}) => {
    const handlers = {};
    const el = { tagName: "SELECT", getAttribute: () => value, dataset: { bl: value }, addEventListener: (t, fn) => (handlers[t] = fn), ...extra };
    let drawn = 0;
    const panel = { _catalog: catalog, _state: { daylight_status: { brightness_pct: 30 } }, _render: () => (drawn += 1) };
    const root = { querySelectorAll: (sel) => (sel === `[${attr}]` ? [el] : []), querySelector: () => null };
    bindBaseLight(root, panel, { settingsFor: () => rs, markDirty() {}, profile: { room_defaults: { motion_daylight: true } } });
    handlers[type]();
    assert.equal(drawn, 1, attr);
  };
  fire("data-bl-exc-add", "kueche|motion|light.regal", "click");
  assert.deepEqual(rs.motion_light_overrides, { "light.regal": look(30) }); // what motion gives now
  fire("data-bl-exc-add", "kueche|motion|light.relais", "click");
  assert.equal(rs.motion_light_overrides["light.relais"].mode, "off");
  fire("data-bl", "kueche|motion_own|light.regal|mode", "change", { value: "scene" });
  fire("data-bl", "kueche|motion_own|light.regal|scene", "change", { value: "scene.glut" });
  assert.deepEqual(rs.motion_light_overrides["light.regal"], look(30, { mode: "scene", scenes: ["scene.glut"] }));
  fire("data-bl-exc-rm", "kueche|motion|light.relais", "click");
  assert.deepEqual(Object.keys(rs.motion_light_overrides), ["light.regal"]);
  assert.equal(rs.use_global_motion, true);
});

test("setLookField: brightness has limits, white and colour exclude each other", () => {
  const lamp = look(50);
  setLookField(lamp, "brightness_pct", { value: "0" });
  assert.equal(lamp.brightness_pct, 1);
  setLookField(lamp, "color", { value: "kelvin" });
  setLookField(lamp, "kelvin", { value: "3000" });
  assert.deepEqual([lamp.kelvin, lamp.rgb], [3000, null]);
  setLookField(lamp, "color", { value: "rgb" });
  assert.equal(lamp.kelvin, null);
  setLookField(lamp, "color", { value: "" });
  assert.deepEqual([lamp.kelvin, lamp.rgb], [null, null]);
});
