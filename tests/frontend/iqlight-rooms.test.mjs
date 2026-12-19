import assert from "node:assert/strict";
import test from "node:test";
import {
  behaviorSummary,
  emptyRoomSettings,
  fillRoomFromArea,
  slotOptions,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";

const catalog = {
  areas: [{ area_id: "kueche", name: "Küche" }],
  lights: [
    { entity_id: "light.kueche_gruppe", name: "Küche", area_id: "kueche", is_group: true },
    { entity_id: "light.kueche_spot", name: "Spot", area_id: "kueche", is_group: false },
    { entity_id: "light.flur", name: "Flur", area_id: "flur", is_group: false },
  ],
  switches: [{ entity_id: "switch.kueche_led", name: "LED", area_id: "kueche" }],
  buttons: [
    { entity_id: "event.kueche_taster", name: "Taster", area_id: "kueche" },
    { entity_id: "binary_sensor.irgendwas", name: "X", area_id: "kueche", secondary: true },
  ],
  motion: [{ entity_id: "binary_sensor.kueche_motion", name: "Bewegung", area_id: "kueche" }],
  windows: [{ entity_id: "binary_sensor.kueche_fenster", name: "Fenster", area_id: "kueche" }],
  lux: [{ entity_id: "sensor.kueche_lux", name: "Lux", area_id: "kueche" }],
};

test("slotOptions puts entities of the room's area first", () => {
  const opts = slotOptions(catalog, "lights", "flur");
  assert.equal(opts[0].entity_id, "light.flur");
  assert.equal(opts.length, 4);
});

test("fillRoomFromArea fills slots, prefers groups and skips secondary switches", () => {
  const room = fillRoomFromArea({ name: "Küche", lights: [], switches: [], motion_sensors: [], windows: [] }, catalog, "kueche");
  assert.deepEqual(room.lights.sort(), ["light.kueche_gruppe", "switch.kueche_led"]);
  assert.deepEqual(room.switches, ["event.kueche_taster"]);
  assert.deepEqual(room.motion_sensors, ["binary_sensor.kueche_motion"]);
  assert.deepEqual(room.windows, ["binary_sensor.kueche_fenster"]);
  assert.equal(room.lux_sensor, "sensor.kueche_lux");
});

test("behaviorSummary describes the rules in German", () => {
  assert.equal(
    behaviorSummary({ motion_enabled: true, motion_off_minutes: 5, switch_action: "bright", switch_pause_minutes: 10 }),
    "Bewegung an (aus nach 5 min) · Schalter: Hell schalten · Pause 10 min"
  );
  assert.equal(
    behaviorSummary({ motion_enabled: false, switch_action: "ignore", window_action: "lights_off" }),
    "Bewegung aus · Schalter: Nichts tun · Fenster: Licht ausschalten"
  );
});

test("emptyRoomSettings copies mode defaults", () => {
  const rs = emptyRoomSettings({ motion_enabled: false });
  assert.equal(rs.use_defaults, true);
  assert.equal(rs.behavior.motion_enabled, false);
  assert.equal(rs.on_activate, "keep");
});
