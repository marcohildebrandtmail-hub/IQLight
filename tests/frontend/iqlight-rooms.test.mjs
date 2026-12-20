import assert from "node:assert/strict";
import test from "node:test";
import {
  behaviorSummary,
  effectiveRoomBehavior,
  emptyRoomSettings,
  fillRoomFromArea,
  filterSlotOptions,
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

test("fillRoomFromArea keeps WLED, Shelly and Matter alongside Hue group", () => {
  const richCatalog = {
    areas: [{ area_id: "kueche", name: "Küche" }],
    lights: [
      { entity_id: "light.kueche_grp", name: "Küche", area_id: "kueche", is_group: true, kind: "hue_group" },
      { entity_id: "light.kueche_hue1", name: "Hue 1", area_id: "kueche", is_group: false, kind: "hue" },
      { entity_id: "light.kueche_wled", name: "WLED", area_id: "kueche", is_group: false, kind: "wled" },
      { entity_id: "light.kueche_shelly", name: "Shelly", area_id: "kueche", is_group: false, kind: "shelly" },
      { entity_id: "light.kueche_matter", name: "Matter", area_id: "kueche", is_group: false, kind: "matter" },
    ],
    presets: [
      { entity_id: "select.kueche_wled_voreinstellung", name: "WLED Preset", area_id: "kueche", kind: "wled_preset" },
      { entity_id: "select.kueche_szene", name: "Hue Szene", area_id: "kueche", kind: "scene_select" },
    ],
    switches: [
      { entity_id: "switch.kaffee", name: "Kaffee", area_id: "kueche", kind: "switch", secondary: true },
    ],
    buttons: [
      { entity_id: "event.kueche_taster", name: "Taster", area_id: "kueche" },
      { entity_id: "event.backup", name: "Backup", area_id: "kueche", secondary: true },
    ],
  };
  const room = fillRoomFromArea({ name: "Küche", lights: [], switches: [], motion_sensors: [], windows: [] }, richCatalog, "kueche");
  assert.deepEqual(room.lights.sort(), [
    "light.kueche_grp",
    "light.kueche_matter",
    "light.kueche_shelly",
    "light.kueche_wled",
    "select.kueche_wled_voreinstellung",
  ]);
  assert.deepEqual(room.switches, ["event.kueche_taster"]);
  assert.equal(room.icon, "mdi:silverware-fork-knife");
});

test("filterSlotOptions filters by query, kind and area", () => {
  const richCatalog = {
    lights: [
      { entity_id: "light.kueche_wled", name: "WLED Strip", area_id: "kueche", kind: "wled" },
      { entity_id: "light.flur_wled", name: "Flur Band", area_id: "flur", kind: "wled" },
      { entity_id: "light.kueche_shelly", name: "Shelly Spot", area_id: "kueche", kind: "shelly" },
    ],
  };
  assert.equal(filterSlotOptions(richCatalog, "lights", "kueche", { kind: "wled" }).length, 2);
  assert.equal(filterSlotOptions(richCatalog, "lights", "kueche", { kind: "wled", onlyArea: true }).length, 1);
  assert.deepEqual(
    filterSlotOptions(richCatalog, "lights", "kueche", { query: "shelly" }).map((x) => x.entity_id),
    ["light.kueche_shelly"]
  );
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
  assert.equal(
    behaviorSummary({
      motion_enabled: true,
      motion_off_minutes: 3,
      motion_only_when_dark: true,
      motion_time_from: "22:00",
      motion_time_to: "06:00",
      switch_action: "off",
      switch_pause_minutes: 0,
      window_action: "lights_off_and_block",
    }),
    "Bewegung an (aus nach 3 min, nur dunkel, 22:00–06:00) · Schalter: Licht ausschalten · Fenster: Licht aus & Bewegung sperren"
  );
});

test("emptyRoomSettings copies mode defaults", () => {
  const rs = emptyRoomSettings({ motion_enabled: false });
  assert.equal(rs.use_defaults, true);
  assert.equal(rs.use_global_motion, true);
  assert.equal(rs.use_global_brightness, true);
  assert.equal(rs.use_global_switch, true);
  assert.equal(rs.use_global_window, true);
  assert.equal(rs.behavior.motion_enabled, false);
  assert.equal(rs.on_activate, "keep");
  assert.equal(rs.motion_off_action, null);
  assert.equal(rs.motion_off_scene, null);
  assert.deepEqual(rs.switch_overrides, {});
  assert.deepEqual(rs.window_overrides, {});
});

test("effectiveRoomBehavior merges per category and respects legacy use_defaults", () => {
  const defaults = {
    motion_enabled: false,
    motion_off_minutes: 5,
    motion_off_action: "off",
    motion_lux_sensor: "sensor.global_lux",
    motion_max_lux: 5000,
    motion_only_when_dark: false,
    switch_action: "scene",
    switch_pause_minutes: 10,
    window_action: "block_motion",
  };
  const mixed = effectiveRoomBehavior(defaults, {
    use_global_motion: false,
    use_global_brightness: true,
    use_global_switch: true,
    use_global_window: false,
    behavior: {
      motion_enabled: true,
      motion_off_minutes: 2,
      motion_max_lux: 100,
      switch_action: "off",
      window_action: "lights_off",
    },
  });
  assert.equal(mixed.motion_enabled, true);
  assert.equal(mixed.motion_off_minutes, 2);
  assert.equal(mixed.motion_lux_sensor, "sensor.global_lux");
  assert.equal(mixed.motion_max_lux, 5000);
  assert.equal(mixed.switch_action, "scene");
  assert.equal(mixed.window_action, "lights_off");

  const legacy = effectiveRoomBehavior(defaults, {
    use_defaults: false,
    behavior: { motion_enabled: true, motion_max_lux: 250 },
  });
  assert.equal(legacy.motion_enabled, true);
  assert.equal(legacy.motion_max_lux, 250);
});

test("slotOptions for power_switches excludes iqlight switches and sorts area first", () => {
  const mixed = {
    switches: [
      { entity_id: "switch.flur_relais", name: "Flur Relais", area_id: "flur", platform: "shelly" },
      { entity_id: "switch.iqlight_hauptschalter", name: "IQLight Hauptschalter", area_id: "kueche", platform: "iqlight" },
      { entity_id: "switch.kueche_trafo", name: "Küche Trafo", area_id: "kueche", platform: "shelly" },
    ],
  };
  const opts = slotOptions(mixed, "power_switches", "kueche");
  assert.deepEqual(
    opts.map((e) => e.entity_id),
    ["switch.kueche_trafo", "switch.flur_relais"]
  );
});

test("behaviorSummary formats motion_off_action variants", () => {
  assert.equal(
    behaviorSummary({ motion_enabled: true, motion_off_minutes: 3, motion_off_action: "scene", switch_action: "ignore" }),
    "Bewegung an (Szene nach 3 min) · Schalter: Nichts tun"
  );
  assert.equal(
    behaviorSummary({ motion_enabled: true, motion_off_minutes: 2, motion_off_action: "restore", switch_action: "ignore" }),
    "Bewegung an (Modus-Licht nach 2 min) · Schalter: Nichts tun"
  );
  assert.equal(
    behaviorSummary({ motion_enabled: true, motion_off_minutes: 5, motion_off_action: "keep", switch_action: "ignore" }),
    "Bewegung an (bleibt an) · Schalter: Nichts tun"
  );
});
