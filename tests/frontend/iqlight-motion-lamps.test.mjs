import assert from "node:assert/strict";
import test from "node:test";
import {
  motionLamps,
  newMotionLook,
  renderMotionLamps,
  setLookField,
} from "../../custom_components/iqlight/frontend/iqlight-base.js";
import {
  emptyRoomSettings,
  renderSingleRoomModeBody,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";

const catalog = {
  lights: [
    { entity_id: "light.decke", name: "Decke", supported_color_modes: ["color_temp"] },
    { entity_id: "light.regal", name: "Regal <1>", supported_color_modes: ["color_temp", "xy"] },
    { entity_id: "light.spot", name: "Spot", supported_color_modes: ["brightness"] },
    { entity_id: "light.relais", name: "Relais", supported_color_modes: ["onoff"] },
  ],
  motion: [
    { entity_id: "binary_sensor.tuer", name: "Tür" },
    { entity_id: "binary_sensor.fenster", name: "Fenster" },
  ],
  scenes: [{ entity_id: "scene.essen", name: "Essen" }],
};
const ROOM = {
  id: "kueche", name: "Küche", lights: ["light.decke", "light.regal", "light.spot", "light.relais"],
  motion_sensors: ["binary_sensor.tuer", "binary_sensor.fenster"], switches: [], windows: [], power_switches: [],
};
const look = (brightness_pct, more) => ({ mode: "light", brightness_pct, kelvin: null, rgb: null, scenes: [], ...more });
const own = (more) => ({ ...emptyRoomSettings(), use_global_motion: false, use_defaults: false, ...more });
const card = (rs, room = ROOM, open = null) =>
  renderSingleRoomModeBody({ id: "normal", name: "Normal", room_defaults: {}, rooms: { [room.id]: rs } }, room, catalog, open);
const OPEN = new Set(["card:kueche:use_global_motion:open", "motion-own:kueche:open"]);

test("Eigene: every dimmable lamp of the room can be set on its own", () => {
  const closed = card(own());
  assert.match(closed, /Einzelne Lampen abweichend einstellen \(3\)/);
  assert.doesNotMatch(closed, /data-bl-own/);

  const html = card(own({ motion_light_overrides: { "light.regal": look(40, { kelvin: 2700 }) } }));
  assert.match(html, /1 abweichend/); // open by itself, because there is something set
  assert.match(html, /data-bl-own="kueche\|motion_own\|light\.regal" checked/);
  assert.match(html, /value="40" data-bl="kueche\|motion_own\|light\.regal\|brightness_pct"/);
  assert.match(html, /data-kelvin-set="kueche\|motion_own\|light\.regal\|kelvin\|2700"/);
  assert.match(html, /data-bl-own="kueche\|motion_own\|light\.decke"  ?\/>/);
  assert.match(html, /data-bl-test="kueche\|motion"/);
  assert.doesNotMatch(html, /motion_own\|light\.relais/);
  assert.doesNotMatch(html, /Regal <1>/); // escaped
});

test("Global: only the way to get there", () => {
  const html = card(emptyRoomSettings(), ROOM, OPEN);
  assert.doesNotMatch(html, /motion_own/);
  assert.match(html, /Lampen und Melder einzeln abweichend einstellen: „Eigene“ wählen/);
  const relays = card(emptyRoomSettings(), { ...ROOM, lights: ["light.relais"] });
  assert.doesNotMatch(relays, /Lampen und Melder/);
});

test("only lamps a motion sensor switches in this mode", () => {
  const room = { ...ROOM, motion_targets: { "binary_sensor.tuer": ["light.decke"], "binary_sensor.fenster": ["light.regal"] } };
  assert.deepEqual(motionLamps(room, own(), catalog), ["light.decke", "light.regal"]);
  const mode = own({ motion_targets: { "binary_sensor.tuer": "all" } });
  assert.deepEqual(motionLamps(room, mode, catalog), ["light.decke", "light.regal", "light.spot"]);
  assert.deepEqual(motionLamps({ ...ROOM, motion_sensors: [] }, own(), catalog), []);
  const none = own({ motion_targets: { "binary_sensor.tuer": [], "binary_sensor.fenster": [] } });
  assert.equal(renderMotionLamps(room, none, catalog, OPEN), "");
});

test("a single lamp can be set as well, a room with relays only has nothing to set", () => {
  assert.match(card(own(), { ...ROOM, lights: ["light.decke"] }), /abweichend einstellen \(1\)/);
  assert.doesNotMatch(card(own(), { ...ROOM, lights: ["light.relais"] }), /Einzelne Lampen/);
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
  assert.doesNotMatch(card(rs, ROOM, OPEN), /Einzelne Lampen/);
  rs.motion_light_overrides = { "light.regal": look(40) };
  assert.match(card(rs, ROOM, OPEN), /gilt nicht, solange bei Bewegung eine Szene/);
  // With the Tagesverlauf the scene is not used.
  rs.behavior = { ...rs.behavior, motion_daylight: true };
  assert.match(card(rs, ROOM, OPEN), /die anderen folgen dem Tagesverlauf/);
});

test("the motion light of the Grundlicht can differ per lamp too", () => {
  const base = (motion) => own({
    use_global_base_light: false,
    base_light: { enabled: true, motion },
    motion_light_overrides: { "light.regal": look(40) },
  });
  assert.match(card(base({ mode: "light", brightness_pct: 80 })), /motion_own\|light\.regal/);
  assert.match(card(base({ mode: "scene", scenes: ["scene.essen"] })), /gilt nicht, solange bei Bewegung eine Szene/);
});

test("a lamp starts with the brightness motion gives now", () => {
  assert.deepEqual(newMotionLook({}, own()), look(100));
  assert.equal(newMotionLook({}, own(), { brightness_pct: 35 }).brightness_pct, 35);
  const base = own({
    use_global_base_light: false,
    base_light: { enabled: true, motion: { mode: "light", brightness_pct: 80 } },
  });
  assert.equal(newMotionLook({}, base, { brightness_pct: 35 }).brightness_pct, 80);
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
