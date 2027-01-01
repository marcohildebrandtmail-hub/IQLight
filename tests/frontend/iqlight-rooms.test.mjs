import assert from "node:assert/strict";
import test from "node:test";
import {
  behaviorSummary,
  buildCopyRulesMsg,
  countActiveOverrides,
  effectiveRoomBehavior,
  emptyRoomSettings,
  fillRoomFromArea,
  filterSlotOptions,
  formatDeviceTriggerFallback,
  hasActiveSensorOverride,
  chooseRuleSource,
  bindColorFields,
  bindModeRooms,
  hasActiveSwitchOverride,
  hasActiveWindowOverride,
  mergeRoomRules,
  parseDeviceTriggerInput,
  pausedLabel,
  powerRuleError,
  powerRuleSummary,
  renderPowerRule,
  renderPowerStatus,
  activateSummary,
  effectiveActivate,
  globalStartText,
  renderGlobalDefaultsForm,
  roomsWithOwnActivate,
  setBehaviorField,
  roomLuxSensors,
  kelvinLabel,
  renderColorField,
  renderDimBeforeOff,
  renderModeTargets,
  renderRoomRuleSources,
  renderRoomsTab,
  roomRuleSources,
  ROOM_ICONS,
  DEFAULT_BEHAVIOR,
  GLOBAL_SWITCH_ACTIONS,
  SWITCH_ACTIONS,
  guessRoomIcon,
  automationRoomSummary,
  removeModeAutomation,
  roomOnlyRelays,
  automationOptionsHtml,
  renderVariants,
  renderSingleRoomModeBody,
  windowActionHint,
  slotOptions,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";
import { setLampContext } from "../../custom_components/iqlight/frontend/iqlight-match.js?v=0.63.0";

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
    "Bewegung an (aus nach 5 min) · Schalter: Immer erst hell · nach „An“ 10 min ohne Bewegung · nach „Aus“ 10 min ohne Bewegung"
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
      switch_pause_minutes: 10,
      switch_quiet_minutes: 0,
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

test("override detection helpers ignore empty defaults and detect active overrides", () => {
  assert.equal(hasActiveSensorOverride(null), false);
  assert.equal(hasActiveSensorOverride({ enabled: true, scene: null }), false);
  assert.equal(hasActiveSensorOverride({ enabled: true, scene: "scene.a" }), true);
  assert.equal(hasActiveSensorOverride({ enabled: false }), true);
  assert.equal(hasActiveSensorOverride({ enabled: true, off_minutes: 2 }), true);
  assert.equal(hasActiveSensorOverride({ enabled: true, off_action: "keep" }), true);
  assert.equal(hasActiveSensorOverride({ enabled: true, off_scene: "scene.dim" }), true);
  assert.equal(hasActiveSensorOverride({ enabled: true, max_lux: 50 }), true);
  assert.equal(hasActiveSensorOverride({ enabled: true, only_when_dark: true }), true);

  assert.equal(hasActiveSwitchOverride(null), false);
  assert.equal(hasActiveSwitchOverride({ enabled: true, action: null, scene: null }), false);
  assert.equal(hasActiveSwitchOverride({ enabled: false }), true);
  assert.equal(hasActiveSwitchOverride({ enabled: true, action: "scene" }), true);
  assert.equal(hasActiveSwitchOverride({ enabled: true, scene: "scene.bright" }), true);
  assert.equal(hasActiveSwitchOverride({ enabled: true, brightness_pct: 80 }), true);
  assert.equal(hasActiveSwitchOverride({ enabled: true, pause_minutes: 5 }), true);

  assert.equal(hasActiveWindowOverride(null), false);
  assert.equal(hasActiveWindowOverride({ action: null }), false);
  assert.equal(hasActiveWindowOverride({ action: "lights_off" }), true);
});

test("renderSingleRoomModeBody hides motion controls and brightness card when room has no motion sensor", () => {
  const room = {
    id: "esszimmer",
    name: "Esszimmer",
    area_id: "wz",
    lights: ["light.ess"],
    power_switches: [],
    switches: [],
    motion_sensors: [],
    windows: [],
    lux_sensor: null,
  };
  const profile = {
    id: "normal",
    name: "Natürliches Licht",
    room_defaults: { motion_enabled: true, motion_off_minutes: 5, switch_action: "bright" },
    rooms: {},
  };
  const html = renderSingleRoomModeBody(profile, room, { scenes: [] });
  assert.match(html, /Keiner im Raum/);
  assert.match(html, /Diesem Raum sind keine Bewegungsmelder zugeordnet/);
  assert.match(html, /Diesem Raum sind keine Lichtschalter oder Taster zugeordnet/);
  assert.match(html, /Diesem Raum sind keine Fenster- oder Türkontakte zugeordnet/);
  assert.doesNotMatch(html, /Helligkeit/);
  assert.doesNotMatch(html, /data-mrcat="esszimmer\|use_global_motion/);
});

test("renderSingleRoomModeBody cleans up single sensor, global motion, single switch, and single window", () => {
  const room = {
    id: "kinderzimmer",
    name: "Kinderzimmer",
    area_id: "kinderzimmer",
    lights: ["light.kinderzimmer"],
    power_switches: [],
    switches: ["event.sw1"],
    motion_sensors: ["binary_sensor.m1"],
    windows: ["binary_sensor.w1"],
    lux_sensor: null,
  };
  const cat = {
    motion: [{ entity_id: "binary_sensor.m1", name: "Melder Kinderzimmer" }],
    buttons: [{ entity_id: "event.sw1", name: "Taster Kinderzimmer" }],
    windows: [{ entity_id: "binary_sensor.w1", name: "Fenster Kinderzimmer" }],
    scenes: [{ entity_id: "scene.kinderzimmer_nat", name: "Kinderzimmer Natürliches Licht", area_id: "kinderzimmer" }],
  };
  const profile = {
    id: "normal",
    name: "Natürliches Licht",
    room_defaults: {
      motion_enabled: true,
      motion_off_minutes: 5,
      motion_off_action: "off",
      motion_max_lux: 500,
      switch_action: "bright",
      window_action: "normal",
    },
    rooms: {
      kinderzimmer: {
        ...emptyRoomSettings(),
        use_global_motion: true,
        use_global_brightness: true,
        use_global_switch: true,
        use_global_window: true,
        motion_scene: "scene.kinderzimmer_nat",
      },
    },
  };
  const html = renderSingleRoomModeBody(profile, room, cat);
  assert.doesNotMatch(html, /Keine Bew\.: Standard/);
  assert.doesNotMatch(html, /data-mro="kinderzimmer\|binary_sensor\.m1\|enabled"/);
  assert.doesNotMatch(html, /data-mr="kinderzimmer\|motion_off_action"/);
  assert.doesNotMatch(html, /data-mrsw="kinderzimmer\|event\.sw1\|enabled"/);
  assert.doesNotMatch(html, /data-mrw="kinderzimmer\|binary_sensor\.w1\|action"/);
  assert.match(html, /class="motion-sensor-name">Melder Kinderzimmer<\/span>/);
  assert.match(html, /Schalter: <b>Taster Kinderzimmer<\/b>/);
  assert.match(html, /Kontakt: <b>Fenster Kinderzimmer<\/b>/);
  assert.match(html, /Kein Helligkeitssensor zugeordnet/);
  assert.doesNotMatch(html, /sun\.sun/);
});

test("global motion has one collapsed row per sensor, including cameras", () => {
  const sensors = ["binary_sensor.m1", "binary_sensor.camera", "binary_sensor.m2", "binary_sensor.m3", "binary_sensor.m4"];
  const room = { id: "r", name: "Raum", lights: ["light.a"], motion_sensors: sensors };
  const cat = { motion: [{ entity_id: sensors[1], name: "Kamera Person" }] };
  const rs = emptyRoomSettings();
  const profile = { id: "n", rooms: { r: rs } };
  const open = new Set(["card:r:use_global_motion:open"]);
  const render = () => renderSingleRoomModeBody(profile, room, cat, open);
  assert.equal([...render().matchAll(/data-sensor-status="Global"/g)].length, 5);
  assert.doesNotMatch(render(), /data-mro=|data-mr-time=|Gelernt/);

  rs.sensor_overrides[sensors[1]] = { rgb_color: [255, 0, 0], brightness_pct: 25 };
  open.add(`motion-sensor:r:${sensors[1]}:open`);
  const html = render();
  assert.equal([...html.matchAll(/data-sensor-status="Global"/g)].length, 4);
  assert.match(html, /Kamera Person[\s\S]*?data-sensor-status="Eigene"/);
  assert.match(html, /value="#ff0000" data-mro="r\|binary_sensor\.camera\|rgb_color"/);
  assert.doesNotMatch(html, /data-mro="r\|binary_sensor\.m1\|/);
  assert.doesNotMatch(html, /data-mro-reset|Vorgaben übernehmen/);
  rs.sensor_overrides[sensors[1]].enabled = false;
  const disabled = render();
  assert.match(disabled, /data-sensor-status="Aus"/);
  assert.match(disabled, /data-mro="r\|binary_sensor\.camera\|enabled"/);
  assert.doesNotMatch(disabled, /data-mro-reset|Vorgaben übernehmen/);
  profile.room_defaults = {};
  chooseRuleSource(profile, rs, "use_global_motion", "0");
  chooseRuleSource(profile, rs, "use_global_motion", "1");
  assert.deepEqual(rs.sensor_overrides[sensors[1]].rgb_color, [255, 0, 0]);
});

test("changing a sensor rule leaves the room and other rules alone", () => {
  const rs = emptyRoomSettings();
  const other = { off_minutes: 4 };
  rs.sensor_overrides["binary_sensor.other"] = other;
  const fire = (selector, dataset, event, props = {}) => {
    const actions = {};
    const el = { dataset, addEventListener: (type, handler) => { actions[type] = handler; }, ...props };
    const panel = {
      _editProfile: { rooms: { r: rs } },
      _state: { rooms: [] },
      _render() {},
      shadowRoot: {
        querySelectorAll: (s) => s === selector ? [el] : [],
        querySelector: () => null,
        getElementById: () => null,
      },
    };
    bindModeRooms(panel);
    actions[event]();
  };
  fire("[data-mro]", { mro: "r|binary_sensor.camera|look" }, "change", { value: "color" });
  assert.deepEqual(rs.sensor_overrides["binary_sensor.camera"].rgb_color, [255, 0, 0]);
  assert.equal(rs.use_global_motion, true);
  assert.deepEqual(rs.sensor_overrides["binary_sensor.other"], other);
});

test("a sensor lists all its lamps on Eigene and only exceptions on Global", () => {
  const [sensor, camera] = ["binary_sensor.m", "binary_sensor.camera"];
  const [hue, spot, strip] = ["light.hue", "light.spot", "wled_device.strip"];
  const room = {
    id: "r", motion_sensors: [sensor, camera], lights: [hue, spot, strip],
    motion_targets: { [camera]: [hue] },
  };
  const cat = {
    lights: [{ entity_id: hue, name: "Decke" }, { entity_id: spot, name: "Spot" }],
    wled_devices: [{ entity_id: strip, name: "Streifen", preset_entity_id: "select.strip", options: ["Rot"] }],
    scenes: [{ entity_id: "scene.rot", name: "Hue Rot", members: [hue, spot] }],
  };
  const rs = emptyRoomSettings();
  const profile = { id: "n", rooms: { r: rs } };
  const open = new Set(["card:r:use_global_motion:open", `motion-sensor:r:${sensor}:open`]);
  const render = () => renderSingleRoomModeBody(profile, room, cat, open);
  assert.match(render(), /Welche Leuchte\?/);
  assert.doesNotMatch(render(), /data-sensor-lamp="/);
  rs.use_global_motion = false;
  assert.equal((render().match(/data-sensor-lamp="[^"]+\|mode"/g) || []).length, 3);
  assert.match(render(), /Wie im Raum/);
  assert.match(render(), /WLED-Preset/);
  assert.doesNotMatch(render(), /Welche Leuchte\?/);

  const select = (dataset, value, attr = "[data-sensor-lamp]") => {
    let change;
    const el = { dataset, value, addEventListener: (event, fn) => { if (event === "change") change = fn; } };
    const root = {
      querySelectorAll: (selector) => selector === attr ? [el] : [],
      querySelector: () => null, getElementById: () => null,
    };
    bindModeRooms({
      _editProfile: profile, _state: { rooms: [room] }, _catalog: cat, shadowRoot: root, _render() {},
    });
    change();
  };
  select({ sensorLamp: `r|${sensor}|${hue}|mode` }, "scene");
  assert.match(render(), /Hue Rot/);
  select({ sensorLamp: `r|${sensor}|${hue}|scene` }, "scene.rot");
  const looks = rs.sensor_overrides[sensor].light_overrides;
  assert.deepEqual([looks[hue].scenes, looks[spot].scenes], [["scene.rot"], ["scene.rot"]]);
  rs.use_global_motion = true;
  assert.equal((render().match(/data-sensor-lamp="[^"]+\|mode"/g) || []).length, 2);
  select({ sensorLampAdd: `r|${sensor}` }, strip, "[data-sensor-lamp-add]");
  select({ sensorLamp: `r|${sensor}|${strip}|mode` }, "preset");
  select({ sensorLamp: `r|${sensor}|${strip}|preset` }, "Rot");
  assert.match(render(), /value="Rot" selected/);
  assert.equal(looks[strip].preset, "Rot");
  assert.equal(rs.sensor_overrides[camera], undefined);
  assert.equal(rs.use_global_motion, true);
});

test("a lamp keeps the scene of its own zone next to the group it belongs to", () => {
  const sensor = "binary_sensor.m";
  const [group, lamp] = ["light.room", "light.lamp"];
  const room = { id: "r", motion_sensors: [sensor], lights: [group, lamp] };
  const cat = {
    lights: [
      { entity_id: group, name: "Küche", kind: "hue_group", members: [lamp, "light.spot"] },
      { entity_id: "light.zone", name: "Theke", kind: "hue_group", members: [lamp] },
      { entity_id: lamp, name: "Lampe" },
    ],
    scenes: [
      { entity_id: "scene.room", name: "Küche Rot", group_name: "Küche", members: [] },
      { entity_id: "scene.zone", name: "Theke Rot", group_name: "Theke", members: [] },
    ],
  };
  const rs = { ...emptyRoomSettings(), use_global_motion: false };
  rs.sensor_overrides[sensor] = {
    light_overrides: { [lamp]: { mode: "scene", scenes: ["scene.zone"], brightness_pct: 100 } },
  };
  const open = new Set(["card:r:use_global_motion:open", `motion-sensor:r:${sensor}:open`]);
  const html = renderSingleRoomModeBody({ id: "n", rooms: { r: rs } }, room, cat, open);
  const select = html.match(/<select data-sensor-lamp="[^"]*light\.lamp\|scene">[\s\S]*?<\/select>/)[0];
  assert.match(select, /value="scene\.zone" selected>Theke Rot</);
  assert.doesNotMatch(select, /scene\.room|passt nicht mehr/);
});

test("renderSingleRoomModeBody shows accurate badge and reset for single-switch override and collapses multi-switch ignore", () => {
  const cat = {
    buttons: [
      { entity_id: "event.wc_sw", name: "WC Taster" },
      { entity_id: "event.k1", name: "Taste 1" },
      { entity_id: "event.k2", name: "Taste 2" },
    ],
    scenes: [{ entity_id: "scene.wc_hell", name: "WC Hell" }],
  };
  const wcRoom = {
    id: "gaste_wc",
    name: "Gäste WC",
    lights: ["light.wc"],
    power_switches: [],
    switches: ["event.wc_sw"],
    motion_sensors: ["binary_sensor.wc_m"],
    windows: [],
  };
  const wcProfile = {
    id: "normal",
    name: "Natürliches Licht",
    room_defaults: { motion_enabled: true, switch_action: "bright" },
    rooms: {
      gaste_wc: {
        ...emptyRoomSettings(),
        use_global_switch: false,
        switch_overrides: {
          "event.wc_sw": { enabled: true, action: "scene", scene: "scene.wc_hell" },
        },
      },
    },
  };
  const wcHtml = renderSingleRoomModeBody(wcProfile, wcRoom, cat);
  assert.match(wcHtml, /Szene schalten/);
  assert.match(wcHtml, /data-mrsw-reset="gaste_wc\|event\.wc_sw"/);

  const partyRoom = {
    id: "kuche",
    name: "Küche",
    lights: ["light.k"],
    power_switches: [],
    switches: ["event.k1", "event.k2"],
    motion_sensors: [],
    windows: [],
  };
  const partyProfile = {
    id: "besuch_abends",
    name: "Besuch abends",
    room_defaults: { motion_enabled: false, switch_action: "ignore" },
    rooms: {
      kuche: {
        ...emptyRoomSettings({ motion_enabled: false, switch_action: "ignore" }),
        use_global_switch: false,
      },
    },
  };
  const partyHtml = renderSingleRoomModeBody(partyProfile, partyRoom, cat);
  assert.match(partyHtml, /Einzelne Schalter trotzdem freigeben \(2\)/);
  assert.doesNotMatch(partyHtml, /data-mrsw="kuche\|event\.k1\|enabled"/);
});

test("renderGlobalDefaultsForm hides switch pause minutes when motion is disabled", () => {
  const offHtml = renderGlobalDefaultsForm(
    { motion_enabled: false, switch_action: "bright", switch_pause_minutes: 10 },
    { lux: [] }
  );
  assert.doesNotMatch(offHtml, /Nach „Licht an“: Pause/);
  assert.doesNotMatch(offHtml, /sun\.sun/);
  assert.doesNotMatch(offHtml, /Sonnenuntergang bis Sonnenaufgang/);

  const onHtml = renderGlobalDefaultsForm(
    { motion_enabled: true, switch_action: "bright", switch_pause_minutes: 10, motion_max_lux: 500 },
    { lux: [] }
  );
  assert.match(onHtml, /Nach „Licht an“: Pause/);
  assert.match(onHtml, /Kein Sensor gewählt, weder hier noch in den Räumen/);
});

test("Global hides device rules; Eigene shows them", () => {
  const cat = { buttons: [{ entity_id: "event.t1", name: "Taste 1" }, { entity_id: "event.t4", name: "Taste 4" }] };
  const room = {
    id: "kinderzimmer",
    name: "Kinderzimmer",
    lights: ["light.s"],
    power_switches: [],
    switches: ["event.t1", "event.t4"],
    motion_sensors: [],
    windows: [],
  };
  const rs = {
    ...emptyRoomSettings(),
    switch_overrides: { "event.t4": { enabled: true, action: "off" } },
  };
  const profile = { id: "normal", name: "Natürliches Licht", room_defaults: {}, rooms: { kinderzimmer: rs } };
  const globalHtml = renderSingleRoomModeBody(profile, room, cat);
  assert.doesNotMatch(globalHtml, /individuell/);
  assert.doesNotMatch(globalHtml, /Einzel-Regeln aktiv/);
  assert.match(globalHtml, /„Eigene“ wählen/);
  rs.use_global_switch = false;
  rs.use_defaults = false;
  const ownHtml = renderSingleRoomModeBody(profile, room, cat);
  assert.match(ownHtml, /1 Tasten individuell|1 individuell/);
  assert.equal(countActiveOverrides("switch_overrides", rs), 1);
});

test("room time window works with Global and overrides the global window", () => {
  const defaults = { motion_time_from: "06:00", motion_time_to: "22:00" };
  const rs = emptyRoomSettings(defaults);
  assert.equal(effectiveRoomBehavior(defaults, rs).motion_time_from, "06:00");
  rs.motion_time_from = "20:00";
  rs.motion_time_to = "07:00";
  const b = effectiveRoomBehavior(defaults, rs);
  assert.equal(b.motion_time_from, "20:00");
  assert.equal(b.motion_time_to, "07:00");
  const room = { id: "r", name: "R", lights: [], power_switches: [], switches: [], motion_sensors: ["binary_sensor.m"], windows: [] };
  const html = renderSingleRoomModeBody({ id: "normal", name: "N", room_defaults: defaults, rooms: { r: rs } }, room, {});
  assert.match(html, /data-mr-time="r\|motion_time_from"/);
  assert.match(html, /value="20:00" data-mr-time="r\|motion_time_from"/);
  assert.match(html, /value="07:00" data-mr-time="r\|motion_time_to"/);
});

test("buildCopyRulesMsg builds room or all-rooms copy", () => {
  const one = buildCopyRulesMsg({ targets: ["a", "normal"], scope: "room" }, "normal", "kinderzimmer");
  assert.deepEqual(one, {
    type: "iqlight/profile/copy_rules",
    source_id: "normal",
    target_ids: ["a"],
    room_ids: ["kinderzimmer"],
    include_defaults: false,
  });
  const all = buildCopyRulesMsg({ targets: ["a", "b"], scope: "all" }, "normal", "kinderzimmer");
  assert.equal(all.room_ids, null);
  assert.equal(all.include_defaults, true);
});

test("global defaults offer the rooms' own lux sensor when none is set globally", () => {
  const rooms = [
    { id: "a", lux_sensor: "sensor.haus_lux" },
    { id: "b", lux_sensor: "sensor.haus_lux" },
    { id: "c", lux_sensor: null },
  ];
  assert.deepEqual(roomLuxSensors(rooms), [["sensor.haus_lux", 2]]);
  const html = renderGlobalDefaultsForm({ motion_enabled: true, motion_lux_sensor: null }, {}, rooms);
  assert.match(html, /data-adopt-lux="sensor\.haus_lux"/);
  assert.match(html, /2 Räume/);
  const set = renderGlobalDefaultsForm({ motion_enabled: true, motion_lux_sensor: "sensor.haus_lux" }, {}, rooms);
  assert.doesNotMatch(set, /data-adopt-lux/);
});

test("global brightness section is hidden while motion sensors are off", () => {
  assert.doesNotMatch(renderGlobalDefaultsForm({ motion_enabled: false }, {}, []), /Helligkeit \(Global\)/);
  assert.match(renderGlobalDefaultsForm({ motion_enabled: true }, {}, []), /Helligkeit \(Global\)/);
});

test("brightness-off duration follows the selected brightness defaults", () => {
  const defaults = { motion_enabled: true, motion_max_lux: 5000, motion_bright_off_seconds: 45 };
  const room = { id: "hwr", name: "HWR", motion_sensors: ["binary_sensor.hwr"], lights: ["light.hwr"] };
  const settings = { ...emptyRoomSettings(), behavior: { motion_bright_off_seconds: 0 } };
  const profile = { id: "normal", name: "Natürliches Licht", room_defaults: defaults, rooms: { hwr: settings } };
  assert.match(renderGlobalDefaultsForm(defaults, {}, []), /value="45"\s+placeholder="[^"]*" data-rb="default\|motion_bright_off_seconds"/);
  assert.equal(effectiveRoomBehavior(defaults, settings).motion_bright_off_seconds, 45);
  assert.match(renderSingleRoomModeBody(profile, room, {}), /Aus nach 45 s über 5000 lx/);
  settings.use_global_brightness = false;
  assert.equal(effectiveRoomBehavior(defaults, settings).motion_bright_off_seconds, 0);
  assert.match(renderSingleRoomModeBody(profile, room, {}), /value="0"\s+placeholder="[^"]*" data-rb="hwr\|motion_bright_off_seconds"/);
});

test("switch colour temperature slider with Normalweiß mark", () => {
  const off = renderGlobalDefaultsForm({ motion_enabled: false, switch_action: "toggle", switch_kelvin: null }, {}, []);
  assert.match(off, /Farbtemperatur beim Einschalten festlegen/);
  assert.doesNotMatch(off, /type="range"/);
  const on = renderGlobalDefaultsForm({ motion_enabled: false, switch_action: "instant", switch_kelvin: 4000 }, {}, []);
  assert.match(on, /type="range"[^>]*value="4000"/);
  assert.match(on, /Normalweiß/);
  assert.equal(kelvinLabel(2700), "Warmweiß 2700 K");
  assert.equal(kelvinLabel(6000), "Kaltweiß 6000 K");
});

test("single switch can get its own colour temperature", () => {
  const cat = { buttons: [{ entity_id: "event.t1", name: "Taste 1" }] };
  const room = { id: "r", name: "R", lights: ["light.a"], power_switches: [], switches: ["event.t1"], motion_sensors: [], windows: [] };
  const rs = {
    ...emptyRoomSettings(),
    use_global_switch: false,
    use_defaults: false,
    behavior: { ...emptyRoomSettings().behavior, switch_action: "toggle" },
    switch_overrides: { "event.t1": { enabled: true, kelvin: 2700 } },
  };
  assert.equal(hasActiveSwitchOverride(rs.switch_overrides["event.t1"]), true);
  const html = renderSingleRoomModeBody({ id: "n", name: "N", room_defaults: {}, rooms: { r: rs } }, room, cat);
  assert.match(html, /data-mrsw="r\|event\.t1\|kelvin"[^>]*|value="2700"[^>]*data-mrsw="r\|event\.t1\|kelvin"/);
  assert.match(html, /Warmweiß 2700 K/);
});

test("parseDeviceTriggerInput, formatDeviceTriggerFallback and switch filter chips", () => {
  const parsed = parseDeviceTriggerInput(`
device_id: b0eb94aa21d9a68a8099fb9fd302f966
domain: mqtt
id: single_up
metadata: {}
subtype: single_up
trigger: device
type: action
  `);
  assert.equal(parsed.id, "device_trigger.mqtt:b0eb94aa21d9a68a8099fb9fd302f966:action:single_up");
  assert.equal(parsed.subtype, "single_up");

  const bad = parseDeviceTriggerInput("domain: mqtt\ntype: action\n");
  assert.match(bad.error, /device_id/);

  const catWithEvents = {
    ...catalog,
    devices: [{ device_id: "b0eb94aa21d9a68a8099fb9fd302f966", name: "Aquara Lichtschalter Gäste WC" }],
    buttons: [
      ...catalog.buttons,
      {
        entity_id: "device_trigger.mqtt:b0eb94aa21d9a68a8099fb9fd302f966:action:single_up",
        name: "Aquara Lichtschalter Gäste WC · single_up",
        kind: "device_trigger",
      },
    ],
  };
  assert.equal(
    formatDeviceTriggerFallback(
      "device_trigger.mqtt:b0eb94aa21d9a68a8099fb9fd302f966:action:single_down",
      catWithEvents
    ),
    "Aquara Lichtschalter Gäste WC · single_down"
  );
  const onlyEvents = filterSlotOptions(catWithEvents, "switches", null, { kind: "device_trigger" });
  assert.equal(onlyEvents.length, 1);
  assert.equal(onlyEvents[0].kind, "device_trigger");
  const onlyEntities = filterSlotOptions(catWithEvents, "switches", null, { kind: "entity" });
  assert.ok(onlyEntities.every((e) => e.kind !== "device_trigger"));
});


test("Leuchtenzuordnung je Modus: Raum-Standard und eigene Auswahl", () => {
  const room = {
    id: "hwr",
    lights: ["light.a", "light.b"],
    switches: ["event.t1"],
    motion_sensors: [],
    switch_targets: { "event.t1": ["light.a"] },
  };
  const open = new Set(["card:hwr:targets:open"]);
  assert.doesNotMatch(renderModeTargets(room, {}, {}, new Set()), /data-mrt=/);
  const render = (choice) => renderModeTargets(room, { switch_targets: choice === undefined ? {} : { "event.t1": choice } }, {}, open);
  assert.match(render(), /Standard: light\.a/);
  assert.match(render(), /data-mrt="hwr\|switch_targets\|event\.t1\|" aria-pressed="true"/);
  assert.match(render(["light.b"]), /data-mrt="hwr\|switch_targets\|event\.t1\|light\.b" aria-pressed="true"/);
  assert.match(render("all"), /data-mrt="hwr\|switch_targets\|event\.t1\|\*" aria-pressed="true"/);
  assert.match(render([]), /data-mrt="hwr\|switch_targets\|event\.t1\|-" aria-pressed="true"/);
  assert.doesNotMatch(render(), /data-room-edit|data-target-mode/);
});

test("Wie Hue: Abdunkeln vor dem Ausschalten", () => {
  assert.equal(renderDimBeforeOff("default", { motion_off_action: "scene", motion_off_minutes: 5 }), "");
  assert.equal(renderDimBeforeOff("default", { motion_off_action: "off", motion_off_minutes: 0 }), "");
  const off = renderDimBeforeOff("default", { motion_off_action: "off", motion_off_minutes: 5 });
  assert.match(off, /data-rb="default\|motion_dim_before_off"/);
  assert.doesNotMatch(off, /motion_dim_percent/);
  const on = renderDimBeforeOff("kueche", {
    motion_off_action: "off", motion_off_minutes: 5, motion_dim_before_off: true,
    motion_dim_percent: 40, motion_dim_seconds: 20,
  });
  assert.match(on, /value="40" data-rb="kueche\|motion_dim_percent"/);
  assert.match(on, /value="20" data-rb="kueche\|motion_dim_seconds"/);
  const eff = effectiveRoomBehavior({ motion_dim_before_off: true }, {});
  assert.equal(eff.motion_dim_before_off, true);
  assert.equal(eff.motion_dim_percent, 50);
});

test("Raum bearbeiten only shows equipment in collapsible categories", () => {
  const room = { id: "hwr", name: "HWR", lights: ["light.a"], switches: ["event.t1"], power_switches: ["switch.power"] };
  const panel = {
    _state: { rooms: [room], profiles: [{ id: "normal", name: "Natürliches Licht" }] },
    _editRoom: room, _catalog: {}, _openSubPanels: new Set(),
  };
  const editor = () => renderRoomsTab(panel).split('id="room-editor"')[1].split('id="rooms-list"')[0];
  const closed = editor();
  assert.match(closed, /data-inventory-fold="open"/);
  assert.match(closed, /data-subpanel="card:hwr:inventory_lights"[^>]*aria-expanded="false"/);
  assert.doesNotMatch(closed, /data-room-search="lights"/);
  assert.match(closed, /class="room-editor-slots">[\s\S]*?inventory_windows[\s\S]*?id="room-devices"/);
  for (const part of ["lights", "switches", "power_switches", "devices"]) panel._openSubPanels.add(`card:hwr:inventory_${part}:open`);
  const open = editor();
  assert.match(open, /data-room-search="lights"/);
  assert.match(open, /data-room-search="power_switches"/);
  assert.doesNotMatch(open, /data-mrt=|data-pw=|data-mode-automation|Leuchten zuweisen/);
});

test("button rules recognize relay wrappers and offer dedicated on and off actions", () => {
  const cat = {
    lights: [{ entity_id: "light.relay", supported_color_modes: ["onoff"] }],
    scenes: [{ entity_id: "scene.cool", name: "Kühl hell" }],
  };
  const room = {
    id: "wc", name: "Gäste WC", lights: ["light.relay", "light.spot"],
    switches: ["event.wall", "event.up", "event.down"],
    switch_targets: {
      "event.wall": ["light.relay"], "event.up": ["light.spot", "light.relay"], "event.down": ["light.spot"],
    },
  };
  const rs = {
    ...emptyRoomSettings(),
    use_global_switch: false,
    switch_overrides: {
      "event.wall": { action: "toggle" },
      "event.up": { action: "scene_on", scene: "scene.cool" },
      "event.down": { action: "off" },
    },
  };
  const mode = { id: "normal", room_defaults: {}, rooms: { wc: rs } };
  const html = renderSingleRoomModeBody(mode, room, cat, new Set(["card:wc:use_global_switch:open", "switch:wc:open"]));
  assert.match(html, /Relais umschalten/);
  assert.doesNotMatch(html, /data-mrsw="wc\|event\.wall\|brightness_pct"/);
  assert.match(html, /data-mrsw="wc\|event\.up\|scene"/);
  assert.match(html, /data-mrsw="wc\|event\.up\|relay_action"/);
  assert.doesNotMatch(html, /data-mrsw="wc\|event\.down\|relay_action"/);
  assert.match(html, /Max Hell \(100 %, 4\.000 K\)/);
  assert.match(html, /value="off" selected>Licht ausschalten/);
});

test("WLED device has its own preset control alongside Hue and relay actions", () => {
  const target = "wled_device.strip";
  const room = {
    id: "fitness", lights: ["light.hue", "switch.relay", target], switches: ["event.left"],
  };
  const cat = {
    wled_devices: [{
      entity_id: target, name: "Fitnessraum", kind: "wled_device",
      preset_entity_id: "select.strip", options: ["Sport"],
    }],
    scenes: [{ entity_id: "scene.training", name: "Training" }],
  };
  const mode = {
    id: "normal", room_defaults: {}, rooms: {
      fitness: {
        ...emptyRoomSettings(),
        use_global_switch: false,
        switch_overrides: {
          "event.left": {
            action: "scene_on", scene: "scene.training", relay_action: "on",
            wled_actions: { [target]: { action: "preset", preset: "Sport" } },
          },
        },
      },
    },
  };
  const html = renderSingleRoomModeBody(mode, room, cat);
  assert.match(html, /Leuchtenaktion/);
  assert.match(html, /Relaisaktion/);
  assert.match(html, /WLED · Fitnessraum/);
  assert.match(html, /data-mrsw="fitness\|event.left\|wled_preset\|wled_device.strip"/);
  assert.match(html, /value="Sport" selected/);
});

test("Sonder-Automatisierungen je Raum und Modus", () => {
  const cat = { automations: [
    { entity_id: "automation.wandregal", name: "Wandregal", state: "on" },
    { entity_id: "automation.treppe", name: "Treppe", state: "off" },
  ] };
  const room = { id: "flur", automations: { "automation.wandregal": ["party"] } };
  const body = (id, rs = {}) => renderSingleRoomModeBody({ id, rooms: { flur: rs } }, room, cat);
  assert.match(body("normal"), /data-mode-automation="flur\|automation.wandregal"[\s\S]*?value="off" selected/);
  assert.match(body("party"), /data-mode-automation="flur\|automation.wandregal"[\s\S]*?value="on" selected/);
  // Removed from this mode: no row any more, but it can be added again.
  const removed = body("normal", { automation_actions: { "automation.wandregal": "keep" } });
  assert.doesNotMatch(removed, /data-mode-automation=/);
  assert.match(removed, /<option value="automation.wandregal">/);
  assert.doesNotMatch(body("party"), /<option value="automation.wandregal">/);
});

test("Automatisierung aus einem Modus entfernen", () => {
  const room = { id: "flur", automations: { "automation.alt": ["party"] } };
  const rs = { automation_actions: { "automation.neu": "on", "automation.alt": "on" } };
  const cat = { automations: [] };
  const profile = { id: "normal", name: "Normal", rooms: { flur: rs } };
  assert.match(renderSingleRoomModeBody(profile, room, cat), /class="device-remove"[^>]*data-mode-auto-rm="automation.neu"/);
  removeModeAutomation(room, rs, "automation.neu");
  // The old room-wide assignment would switch it off here, so the mode must opt out.
  removeModeAutomation(room, rs, "automation.alt");
  assert.deepEqual(rs.automation_actions, { "automation.alt": "keep" });
  assert.doesNotMatch(renderSingleRoomModeBody(profile, room, cat), /data-mode-auto-rm=/);
  assert.match(automationRoomSummary(room, cat, [profile]), /Noch keine Automatisierung/);
  assert.match(automationRoomSummary(room, cat, [profile, { id: "party", name: "Party" }]), /automation.alt[\s\S]*Party/);
});

test("Tür/Fenster auf → Licht an mit optionaler Szene", () => {
  const room = { id: "flur", name: "Flur", lights: ["light.a"], windows: ["binary_sensor.tuer"], motion_sensors: [], switches: [] };
  const profile = {
    id: "normal",
    room_defaults: {},
    rooms: { flur: { use_global_window: false, behavior: { window_action: "light_on" }, window_overrides: {} } },
  };
  const html = renderSingleRoomModeBody(profile, room, { scenes: [{ entity_id: "scene.flur_hell", name: "Hell" }] }, new Set(["card:flur:use_global_window:open", "window:flur:open"]));
  assert.match(html, /value="light_on"/);
  assert.match(html, /data-mrw="flur\|binary_sensor.tuer\|scene"/);
  assert.equal(hasActiveWindowOverride({ action: null, scene: "scene.x" }), true);
});

test("Luke: Auf = Licht an, Zu = Licht aus", () => {
  const room = { id: "dach", name: "Dachboden", lights: ["light.a"], windows: ["binary_sensor.luke", "binary_sensor.fenster"], motion_sensors: [], switches: [] };
  const profile = {
    id: "normal",
    room_defaults: { motion_off_minutes: 2.5 },
    rooms: { dach: { use_global_window: false, behavior: {}, window_overrides: { "binary_sensor.luke": { action: "light_while_open", delay_seconds: 5 } } } },
  };
  const render = () => renderSingleRoomModeBody(profile, room, {}, new Set(["card:dach:use_global_window:open", "window:dach:open"]));
  let html = render();
  assert.match(html, /<option value="light_while_open" selected>Auf: Licht an, Zu: Licht aus<\/option>/);
  assert.match(html, /data-mrw="dach\|binary_sensor.luke\|scene"/);
  assert.doesNotMatch(html, /data-mrw="dach\|binary_sensor.fenster\|scene"/);
  assert.equal(html.match(/window-hint/g).length, 1);
  assert.match(html, /bleibt an, bis wieder geschlossen ist/);
  profile.rooms.dach.window_overrides["binary_sensor.luke"].action = "light_on";
  html = render();
  assert.match(html, /geht nach 2,5 Min. aus, auch wenn noch offen ist/);
  assert.equal(windowActionHint("lights_off", {}), "");
});

test("Fenster/Tür: Verzögerung im Raum und je Kontakt", () => {
  const room = { id: "flur", name: "Flur", lights: ["light.a"], windows: ["binary_sensor.tuer", "binary_sensor.fenster"], motion_sensors: [], switches: [] };
  const profile = {
    id: "normal",
    room_defaults: {},
    rooms: { flur: { use_global_window: false, behavior: { window_action: "lights_off", window_delay_seconds: 20 },
      window_overrides: { "binary_sensor.tuer": { delay_seconds: 5 } } } },
  };
  const html = renderSingleRoomModeBody(profile, room, {}, new Set(["card:flur:use_global_window:open", "window:flur:open"]));
  assert.match(html, /value="20" data-rb="flur\|window_delay_seconds"/);
  assert.match(html, /value="5" data-mrw="flur\|binary_sensor.tuer\|delay_seconds"/);
  assert.equal(effectiveRoomBehavior({ window_delay_seconds: 7 }, {}).window_delay_seconds, 7);
  assert.equal(hasActiveWindowOverride({ delay_seconds: 0 }), true);
  assert.equal(hasActiveWindowOverride({ delay_seconds: null }), false);
});

test("Zustandsvarianten im Modus-Raum", () => {
  const room = { id: "schlafen", name: "Schlafzimmer", lights: ["light.bett", "light.bett_rechts"], motion_sensors: ["binary_sensor.bett"], switches: [] };
  const none = renderVariants(room, {}, {});
  assert.match(none, /Zustandsvarianten/);
  assert.doesNotMatch(none, /data-mrv-add/); // closed while empty
  const rs = { variants: [{
    name: "Im Bett", match: "any",
    conditions: [{ entity_id: "input_boolean.im_bett", state: "on" }, { entity_id: "alarm_control_panel.iqalarm", state: "armed_night" }],
    lights: ["light.bett_rechts"], light_mode: "color", rgb_color: [255, 0, 0], brightness_pct: 10, off_seconds: 0,
    apply_immediately: true,
  }] };
  const html = renderVariants(room, rs, { condition_entities: [{ entity_id: "input_boolean.im_bett", name: "Im Bett", state: "off" }] });
  assert.match(html, /value="Im Bett" data-mrv="schlafen\|0\|name"/);
  assert.match(html, /value="alarm_control_panel.iqalarm" data-mrv-cond="schlafen\|0\|1\|entity_id"/);
  assert.match(html, /data-mrv-light="schlafen\|0\|light.bett_rechts"\s+aria-pressed="true"/);
  assert.match(html, /type="color" value="#ff0000"/);
  assert.match(html, /value="0" data-mrv="schlafen\|0\|off_seconds"/);
  assert.match(html, /data-mrv="schlafen\|0\|apply_immediately" checked/);
  assert.match(html, /<datalist id="iq-cond-schlafen"><option value="input_boolean.im_bett">/);
  const body = renderSingleRoomModeBody({ id: "normal", room_defaults: {}, rooms: { schlafen: rs } }, room, {}, null);
  assert.match(body, /Zustandsvarianten/);
  assert.match(body, /class="motion-variants"/); // inside the Bewegungsmelder card
});

test("Zustandsvariante: Bewegungsmelder deaktiviert", () => {
  const room = { id: "wohnen", name: "Wohnen", lights: ["light.a"], motion_sensors: ["binary_sensor.m"], switches: [] };
  const html = renderVariants(room, { variants: [{ name: "Film", conditions: [{ entity_id: "input_boolean.film", state: "on" }], light_mode: "disabled" }] }, {});
  assert.match(html, /Bewegungsmelder deaktiviert/);
  assert.doesNotMatch(html, /data-mrv-light=/);
  assert.doesNotMatch(html, /data-mrv="wohnen\|0\|off_seconds"/);
  assert.doesNotMatch(html, /data-mrv="wohnen\|0\|apply_immediately"/);
});

test("Sonder-Automatisierungen: Suchfeld + Auswahl + Plus", () => {
  const cat = { automations: [
    { entity_id: "automation.wandregal", name: "Wandregal Flur", state: "on" },
    { entity_id: "automation.treppe", name: "Treppen-Lauflicht", state: "off" },
  ] };
  const html = renderSingleRoomModeBody({ id: "n" }, { id: "flur" }, cat);
  assert.match(html, /data-mode-auto-search/);
  assert.match(html, /data-mode-auto-choice/);
  assert.match(html, /data-mode-auto-add disabled/);
  const f = automationOptionsHtml(cat.automations, "trep");
  assert.match(f, /automation.treppe/);
  assert.doesNotMatch(f, /automation.wandregal/);
  assert.match(automationOptionsHtml(cat.automations, "xyz"), /Keine Treffer/);
});

test("Raum nur mit Relais: keine Dimm-, Farb- und Tagesverlauf-Optionen", () => {
  const room = { id: "lager", name: "Lagerplatz", lights: ["switch.lager_relais"], motion_sensors: ["binary_sensor.lager"], switches: [] };
  const cat = { lights: [], switches: [{ entity_id: "switch.lager_relais", name: "Relais" }] };
  assert.equal(roomOnlyRelays(room, cat), true);
  const profile = { id: "normal", name: "Natürliches Licht", room_defaults: { motion_daylight: true }, rooms: { lager: { use_global_motion: false, use_global_switch: false, variants: [{ name: "X", conditions: [], light_mode: "normal" }] } } };
  const body = renderSingleRoomModeBody(profile, room, cat, null);
  assert.doesNotMatch(body, /Tagesverlauf: Licht folgt/);
  assert.doesNotMatch(body, /Wie Hue: vor dem Ausschalten/);
  assert.doesNotMatch(body, /Erweitert: Szene statt Licht an/);
  assert.doesNotMatch(body, /Helligkeit beim Einschalten/);
  assert.doesNotMatch(body, /value="color"/);
  assert.doesNotMatch(body, /value="max_on"/);
  const dimmable = { ...room, lights: ["light.lager"] };
  const cat2 = { lights: [{ entity_id: "light.lager", name: "L", supported_color_modes: ["brightness"] }] };
  assert.equal(roomOnlyRelays(dimmable, cat2), false);
  assert.match(renderSingleRoomModeBody(profile, dimmable, cat2, null), /Wie Hue: vor dem Ausschalten/);
});

test("Globale Vorgaben: Kategorien Lichter und Relais", () => {
  const d = { motion_enabled: true, motion_daylight: true, relay_motion_enabled: true, relay_motion_off_minutes: 2, relay_switch_action: "toggle" };
  const lights = renderGlobalDefaultsForm(d, {}, [], "lights");
  assert.match(lights, /data-gd-tab="relays"/);
  assert.match(lights, /Tagesverlauf: Licht folgt/);
  const relays = renderGlobalDefaultsForm(d, {}, [], "relays");
  assert.match(relays, /data-rb="default\|relay_motion_enabled" checked/);
  assert.match(relays, /value="2" data-rb="default\|relay_motion_off_minutes"/);
  assert.match(relays, /data-rb="default\|relay_switch_action"/);
  assert.doesNotMatch(relays, /Tagesverlauf: Licht folgt/);
  assert.doesNotMatch(relays, /Helligkeit beim Einschalten/);
  const room = { id: "lager", name: "Lagerplatz", lights: ["switch.lager"], motion_sensors: ["binary_sensor.lager"], switches: ["event.t"] };
  const body = renderSingleRoomModeBody({ id: "normal", name: "N", room_defaults: { ...d, relay_motion_off_minutes: 3 }, rooms: {} }, room, {}, null);
  assert.match(body, /data-sensor-status="Global"/);
  assert.match(body, /3 min/);
  assert.doesNotMatch(body, /Tagesverlauf: Licht folgt|Bewegung: <b>Tagesverlauf/);
});

test("Automatisierungsraum: Schalter und Kartenübersicht", () => {
  const room = { id: "auto", name: "Automatisierungen", automation_room: true, automations: { "automation.treppe": ["normal"] } };
  const cat = { automations: [{ entity_id: "automation.treppe", name: "Treppen-Lauflicht", state: "on" }] };
  const html = renderSingleRoomModeBody({ id: "normal" }, room, cat);
  assert.match(html, /data-mode-automation="auto\|automation.treppe"/);
  assert.doesNotMatch(html, /Grundlicht|Bewegungsmelder/);
  const summary = automationRoomSummary(room, cat, [{ id: "normal", name: "Natürliches Licht" }]);
  assert.match(summary, /Treppen-Lauflicht/);
  assert.match(summary, /Natürliches Licht/);
  assert.ok(ROOM_ICONS.includes("mdi:robot"));
});

test("Raum bearbeiten: RGB oder RGBW steht unter der Leuchte mit Weißkanal", () => {
  const room = { id: "garten", name: "Garten", lights: ["light.beet", "light.pergola"], power_switches: ["light.pergola"] };
  const state = { rooms: [room], profiles: [], light_calibrations: { "light.pergola": { rgb_only: true } } };
  const panel = {
    _state: state, _editRoom: room,
    _catalog: {
      lights: [
        { entity_id: "light.beet", name: "Beet", supported_color_modes: ["color_temp"] },
        { entity_id: "light.pergola", name: "Pergola", supported_color_modes: ["rgbw"] },
      ],
    },
    _openSubPanels: new Set(["card:garten:inventory_lights:open", "card:garten:inventory_power_switches:open"]),
  };
  setLampContext(state);
  const editor = renderRoomsTab(panel).split('id="room-editor"')[1].split('id="rooms-list"')[0];
  setLampContext(null);
  assert.deepEqual(
    [...editor.matchAll(/aria-pressed="(\w+)" data-color-way="([^"]+)"/g)].map((m) => [m[2], m[1]]),
    [["light.pergola|RGB", "true"], ["light.pergola|RGBW", "false"]]
  );
  // One frame around the lamp and its choice, so that it does not look like one for all lamps.
  assert.equal(editor.split('class="device-entry-box"').length, 2);
  assert.match(editor, /<div class="device-entry-box"><div class="device-entry" title="light\.pergola">[\s\S]*?<\/div><div class="device-entry-extra"><div class="color-way">/);
  assert.match(editor, /nur für diese Leuchte/);
});

test("Automatisierungsraum-Karte ohne Bewegungsmelder-Status und Pause", () => {
  const room = { id: "auto", name: "Automatisierungen", icon: "mdi:robot", automation_room: true, automations: {} };
  const panel = { _state: { rooms: [room], profiles: [], room_status: { auto: { status: "motion", room_switch: true } }, enabled: false }, _catalog: {} };
  const html = renderRoomsTab(panel);
  assert.match(html, /Raumschalter AN/);
  assert.doesNotMatch(html, /Bewegungsmelder aktiv/);
  assert.match(html, /Automatisierungen schalten aktiv/);
  assert.doesNotMatch(html, /data-room-pause="auto"/);
});

test("saving one room's rules keeps changes saved elsewhere meanwhile", () => {
  const draft = {
    id: "normal",
    name: "Alt",
    room_defaults: { motion_off_minutes: 5 },
    rooms: { bad: { on_activate: "off" }, flur: { on_activate: "keep" } },
  };
  const current = {
    id: "normal",
    name: "Neu",
    room_defaults: { motion_off_minutes: 9 },
    rooms: { bad: { on_activate: "keep" }, flur: { on_activate: "scene" } },
  };
  const merged = mergeRoomRules(current, draft, "bad");
  assert.equal(merged.name, "Neu");
  assert.equal(merged.room_defaults.motion_off_minutes, 9);
  assert.equal(merged.rooms.bad.on_activate, "off");
  assert.equal(merged.rooms.flur.on_activate, "scene");
  assert.equal(current.rooms.bad.on_activate, "keep");
  assert.deepEqual(mergeRoomRules(undefined, draft, "bad"), draft);
});

test("Raumkarte nennt, was im aktiven Modus von Global abweicht", () => {
  const room = {
    id: "flur", name: "Flur EG", icon: "mdi:door", lights: ["light.flur"],
    motion_sensors: ["binary_sensor.m"], switches: ["event.t"], windows: ["binary_sensor.f"],
  };
  const own = { ...emptyRoomSettings(), use_global_base_light: false };
  const profiles = [
    { id: "normal", name: "Natürliches Licht", room_defaults: {}, rooms: {} },
    { id: "besuch", name: "Besuch", room_defaults: {}, rooms: { flur: own } },
  ];
  const card = (active) => renderRoomsTab({
    _state: { rooms: [room], profiles, active_profile_id: active, room_status: {}, enabled: true }, _catalog: {},
  });
  assert.match(card("normal"), /class="room-slots room-rule-sources"/);
  assert.doesNotMatch(card("normal"), /rule-eig|rule-aus/);
  assert.match(card("besuch"), /title="Grundlicht: Eigene".*?>Grundlicht<\/span>\s*<b class="rule-val rule-eig">Eigene<\/b>/s);
  assert.match(
    card("besuch"),
    /Modus „Besuch“ · Modus-Start: Global · Grundlicht: Eigene · Bewegungsmelder: Global · Helligkeit: Global · Lichtschalter: Global · Fenster: Global/
  );
});

test("Raumkarte: nur Regeln, die es im Raum gibt", () => {
  const sources = (profile, room) =>
    roomRuleSources(profile, { id: "r", ...room }, {}).map((r) => `${r.label} ${r.source}`);
  const normal = { id: "normal", name: "N", room_defaults: {}, rooms: {} };
  assert.deepEqual(sources(normal, { switches: ["event.t"] }), ["Modus-Start Global", "Lichtschalter Global"]);
  // Like the rules drawer: no brightness rule while the motion sensors are off.
  const motionOff = { ...normal, room_defaults: { motion_enabled: false } };
  assert.deepEqual(sources(motionOff, { lights: ["light.a"], motion_sensors: ["binary_sensor.m"] }), [
    "Modus-Start Global", "Grundlicht Global", "Bewegungsmelder Global",
  ]);
  // Rules saved before the per-category switches only have use_defaults. It never covered
  // the Modus-Start and the Grundlicht.
  const legacy = { ...normal, rooms: { r: { use_defaults: false } } };
  assert.deepEqual(sources(legacy, { lights: ["light.a"], switches: ["event.t"], windows: ["binary_sensor.f"] }), [
    "Modus-Start Global", "Grundlicht Global", "Lichtschalter Eigene", "Fenster Eigene",
  ]);
  assert.match(renderRoomRuleSources(normal, { id: "r", lights: ["light.a"] }, {}), /rule-glo">Global</);
  assert.equal(renderRoomRuleSources(undefined, { id: "r", switches: ["event.t"] }, {}), "");
});

test("Raumkarte: auch was neben Global gilt, und kein „sonst“ ohne Rest", () => {
  const room = {
    id: "r", lights: ["light.a", "light.b"], motion_sensors: ["binary_sensor.m"], switches: ["event.t"], windows: [],
  };
  const html = (rs, mode) =>
    renderRoomRuleSources({ id: "n", name: "N", ...mode, room_defaults: { motion_enabled: true }, rooms: { r: { ...emptyRoomSettings(), ...rs } } }, room, {});
  assert.match(html({ variants: [{ name: "Im Bett" }] }), /title="Bewegungsmelder: Global, 1 Variante".*?>Bewegung<\/span>\s*<b class="rule-val rule-glo">Global\*<\/b>/s);
  assert.match(
    html({ motion_time_from: "22:00", motion_time_to: "06:00" }),
    /title="Bewegungsmelder: Global, nur 22:00–06:00 Uhr".*?>Bewegung<\/span>\s*<b class="rule-val rule-glo">Global\*<\/b>/s
  );
  assert.match(html({ motion_targets: { "binary_sensor.m": ["light.a"] } }), /title="Leuchtenzuordnung: angepasst".*?>Leuchten<\/span>\s*<b class="rule-val rule-eig">Eigene<\/b>/s);
  assert.doesNotMatch(html({ motion_targets: { "binary_sensor.weg": ["light.a"] } }), /Leuchten/);
  // A scene for the whole room goes before the exceptions, the rules do not count them either.
  const exception = { motion_light_overrides: { "light.a": { mode: "off" } } };
  assert.match(html(exception), /title="Bewegungsmelder: Global, 1 Ausnahme".*?>Bewegung<\/span>\s*<b class="rule-val rule-glo">Global\*<\/b>/s);
  assert.doesNotMatch(html({ ...exception, motion_scene: "scene.x" }), /Global\*/);
  const base = { base_light_overrides: { "light.a": { mode: "off" } } };
  assert.doesNotMatch(html(base), /Global\*/); // the mode has no Grundlicht
  assert.match(
    html(base, { base_light: { enabled: true } }),
    /title="Grundlicht: Global, 1 Ausnahme".*?>Grundlicht<\/span>\s*<b class="rule-val rule-glo">Global\*<\/b>/s
  );
  const all = ["use_global_activate", "use_global_base_light", "use_global_motion", "use_global_switch"];
  assert.doesNotMatch(html({ off: all }), /rule-glo/);
});

test("Mehrere Schalter unter Eigene: jede Taste einzeln sichtbar mit Ziel-Leuchte und eingeklapptem Raum-Standard", () => {
  const cat = {
    lights: [
      { entity_id: "light.decke", name: "Wohnzimmer TV Decke" },
      { entity_id: "light.gebamsel", name: "Gebamsel TV", supported_color_modes: ["onoff"] },
    ],
    buttons: [
      { entity_id: "event.left", name: "Taste links" },
      { entity_id: "event.right", name: "Taste rechts" },
      { entity_id: "event.hold", name: "Taste lang" },
    ],
  };
  const room = {
    id: "tv",
    name: "Wohnzimmer TV",
    lights: ["light.decke", "light.gebamsel"],
    switches: ["event.left", "event.right", "event.hold"],
    switch_targets: {
      "event.left": ["light.decke"],
      "event.right": ["light.gebamsel"],
    },
    motion_sensors: ["binary_sensor.tv"],
    windows: [],
  };
  const rs = {
    ...emptyRoomSettings(),
    use_global_switch: false,
    behavior: { ...emptyRoomSettings().behavior, motion_enabled: true, switch_action: "scene", switch_pause_minutes: 10 },
  };
  const profile = { id: "normal", name: "Natürliches Licht", room_defaults: {}, rooms: { tv: rs } };

  const html = renderSingleRoomModeBody(profile, room, cat);
  assert.match(html, /Jede Taste \/ jeder Schalter kann hier einzeln eingestellt werden/);
  assert.match(html, /data-mrsw="tv\|event\.left\|action"/);
  assert.match(html, /data-mrsw="tv\|event\.right\|action"/);
  assert.match(html, /data-mrsw="tv\|event\.hold\|action"/);
  assert.match(html, /→ Wohnzimmer TV Decke/);
  assert.match(html, /→ Gebamsel TV · Relais/);
  assert.match(html, /→ Alle im Raum/);
  assert.match(html, /data-mrsw="tv\|event\.left\|pause_minutes"/);
  assert.match(html, /placeholder="Standard \(10\)" data-mrsw="tv\|event\.left\|quiet_minutes"/);
  assert.match(html, /value="toggle"\s*>Hell \/ Aus umschalten/);
  assert.match(html, /value="scene_on"\s*>Hue-Szene aktivieren/);
  assert.doesNotMatch(html, /value="restore"/);
  assert.match(html, /data-subpanel="switch-default:tv"/);
  assert.doesNotMatch(html, /data-rb="tv\|switch_action"/);

  const expanded = renderSingleRoomModeBody(profile, room, cat, new Set(["card:tv:use_global_switch:open", "switch-default:tv:open"]));
  assert.match(expanded, /data-rb="tv\|switch_action"/);
});

/* ---------------------------------------------------------- Vorschalt-Schalter */

const powerCat = {
  switches: [{ entity_id: "switch.spiegel", name: "Badspiegel Strom" }],
  motion: [
    { entity_id: "binary_sensor.bett", name: "Bett" },
    { entity_id: "binary_sensor.flur", name: "Flur" },
  ],
  condition_entities: [
    { entity_id: "alarm_control_panel.iqalarm", name: "IQAlarm", state: "disarmed" },
    { entity_id: "input_boolean.gaeste", name: "Gäste", state: "off" },
  ],
};

function powerSetup(rule) {
  const bad = {
    id: "bad",
    name: "Elternbad",
    lights: ["light.spiegel"],
    motion_sensors: ["binary_sensor.bad"],
    power_switches: ["switch.spiegel"],
    ...(rule ? { power_rules: { "switch.spiegel": rule } } : {}),
  };
  const rooms = [
    bad,
    { id: "schlaf", name: "Schlafzimmer", motion_sensors: ["binary_sensor.bett"] },
    { id: "keller", name: "Keller", motion_sensors: [], power_switches: ["switch.spiegel"] },
    { id: "auto", name: "Automatisierungen", automation_room: true, motion_sensors: ["binary_sensor.flur"] },
  ];
  return { bad, rooms, panel: { _state: { rooms, profiles: [] }, _catalog: powerCat } };
}

test("Vorschalt-Schalter ohne Regel: Räume und Melder zur Auswahl, bleibt an", () => {
  const { bad, panel } = powerSetup();
  const html = renderPowerRule(panel, bad, "switch.spiegel", powerCat);
  assert.match(html, /kein Vorwärmen · bleibt an/);
  assert.match(html, /data-pw-room="switch.spiegel\|schlaf" aria-pressed="false"/);
  assert.doesNotMatch(html, /switch.spiegel\|(bad|keller|auto)"/);
  assert.match(html, /data-pw-search="switch.spiegel\|sensor"/);
  assert.match(html, /disabled type="button" class="btn btn-primary" data-pw-add="switch.spiegel\|sensor"/);
  assert.doesNotMatch(html, /Nicht vorwärmen, wenn/);
  assert.match(html, /Versorgt auch „Keller“/);
});

test("Vorschalt-Schalter mit Regel: Vorwärmen, Sperre und Strom aus", () => {
  const { bad, rooms, panel } = powerSetup({
    warm_rooms: ["schlaf", "geloescht"],
    warm_sensors: ["binary_sensor.flur"],
    block_conditions: [{ entity_id: "alarm_control_panel.iqalarm", state: "armed_night" }],
    block_from: "00:00",
    block_to: "05:00",
    off_minutes: 15,
  });
  const rule = bad.power_rules["switch.spiegel"];
  assert.equal(
    powerRuleSummary(rule, rooms, powerCat),
    "Vorwärmen: Schlafzimmer, Flur · aus nach 15 min"
  );
  const html = renderPowerRule(panel, bad, "switch.spiegel", powerCat);
  assert.match(html, /data-pw-room="switch.spiegel\|schlaf" aria-pressed="true"/);
  assert.match(html, /data-pw-sensor-rm="switch.spiegel\|binary_sensor.flur"/);
  assert.match(html, /Nicht vorwärmen, wenn/);
  assert.match(html, /value="armed_night" data-pw-cond="switch.spiegel\|0"/);
  assert.match(html, /gerade: disarmed/);
  assert.match(html, /value="15" data-pw="switch.spiegel\|off_minutes"/);
  // Chosen entries are not offered again; one condition needs no ODER / UND.
  assert.doesNotMatch(html, /<option value="binary_sensor.flur">/);
  assert.doesNotMatch(html, /<option value="alarm_control_panel.iqalarm">/);
  assert.match(html, /<option value="input_boolean.gaeste">/);
  assert.doesNotMatch(html, /block_match/);
  rule.block_conditions.push({ entity_id: "input_boolean.gaeste", state: "on" });
  assert.match(renderPowerRule(panel, bad, "switch.spiegel", powerCat), /data-pw="switch.spiegel\|block_match"/);
});

test("Vorschalt-Regeln werden vor dem Speichern geprüft", () => {
  assert.equal(powerRuleError(powerSetup().bad, powerCat), "");
  assert.equal(powerRuleError(powerSetup({ block_from: "00:00", block_to: "05:00" }).bad, powerCat), "");
  assert.match(powerRuleError(powerSetup({ block_from: "00:00" }).bad, powerCat), /Badspiegel Strom: .*Beginn und Ende/);
  assert.match(
    powerRuleError(powerSetup({ block_conditions: [{ entity_id: "input_boolean.gaeste", state: "" }] }).bad, powerCat),
    /einen Zustand/
  );
});

test("Raumkarte zeigt den Vorschalt-Strom nur für Schalter mit Regel", () => {
  const off_at = new Date(2026, 11, 22, 10, 35).getTime() / 1000;
  const power = [{ entity_id: "switch.spiegel", on: true, off_at }];
  assert.equal(renderPowerStatus(powerSetup().bad, { power }, powerCat), "");
  const { bad } = powerSetup({ off_minutes: 15 });
  assert.equal(renderPowerStatus(bad, {}, powerCat), "");
  assert.match(renderPowerStatus(bad, { power }, powerCat), /Strom an bis 10:35/);
  assert.match(renderPowerStatus(bad, { power: [{ ...power[0], on: false, off_at: null }] }, powerCat), /Strom aus</);
});

test("Taster „Hell / zurück auf normal“ hat eigene Helligkeit und steht je Taste zur Wahl", () => {
  const defaults = { motion_enabled: true, switch_action: "bright_normal", switch_brightness_pct: 90 };
  const form = renderGlobalDefaultsForm({ ...emptyRoomSettings().behavior, ...defaults }, powerCat);
  assert.match(form, /value="bright_normal" selected/);
  assert.match(form, /data-rb="default\|switch_brightness_pct"/);
  assert.match(behaviorSummary(defaults), /Schalter: Hell \/ zurück auf normal/);
  const room = { id: "bad", name: "Bad", lights: ["light.spiegel"], switches: ["event.a", "event.b"] };
  const html = renderSingleRoomModeBody(
    {
      id: "normal",
      room_defaults: {},
      rooms: { bad: { use_defaults: false, use_global_switch: false, switch_overrides: { "event.a": { enabled: true, action: "bright_normal" } } } },
    },
    room,
    { ...powerCat, lights: [{ entity_id: "light.spiegel", name: "Spiegel", supported_color_modes: ["color_temp"] }] },
    new Set(["card:bad:use_global_switch:open", "switch:bad:open"])
  );
  assert.match(html, /<option value="bright_normal" selected>Hell \/ zurück auf normal<\/option>/);
  assert.match(html, /data-mrsw="bad\|event.a\|brightness_pct"/);
});

test("Modus-Start: Globale Vorgabe steht über den Reitern und nennt Räume mit eigener Einstellung", () => {
  const d = { ...emptyRoomSettings().behavior, activate_action: "off" };
  for (const tab of ["lights", "relays"]) {
    const html = renderGlobalDefaultsForm(d, {}, [], tab, [{ id: "flur", name: "Flur <EG>" }]);
    assert.match(html, /data-rb="default\|activate_action"[^]*value="off" selected/);
    assert.ok(html.indexOf("activate_action") < html.indexOf("data-gd-tab"));
    assert.match(html, /folgt dieser Vorgabe nicht: Flur &lt;EG&gt;/);
    assert.doesNotMatch(html, /activate_brightness_pct|value="items"/);
  }
  const light = renderGlobalDefaultsForm({ ...d, activate_action: "light", activate_kelvin: 2700 }, {}, []);
  assert.match(light, /value="100" data-rb="default\|activate_brightness_pct"/);
  assert.match(light, /type="range"[^>]*value="2700"[^>]*data-rb="default\|activate_kelvin"/);
  assert.doesNotMatch(light, /folgt dieser Vorgabe nicht|data-rb="default\|activate_rgb"/);
});

test("Modus-Start: Raum folgt Global oder hat seine eigene Einstellung", () => {
  const room = { id: "bad", name: "Bad", lights: ["light.bad"] };
  const cat = { lights: [{ entity_id: "light.bad", name: "Bad", supported_color_modes: ["xy"] }] };
  const profile = { id: "alarm", name: "Alarm", room_defaults: { activate_action: "light", activate_brightness_pct: 40, activate_kelvin: 2700 }, rooms: {} };
  const global = renderSingleRoomModeBody(profile, room, cat);
  assert.match(global, /Licht einschalten \(40 %, Warmweiß 2700 K\)/);
  assert.match(global, /data-mr-preview="bad"/);
  assert.doesNotMatch(global, /data-mr="bad\|on_activate"/);
  // Settings from before v0.33.0 have no flag: an own start light stays "Eigene".
  profile.rooms.bad = { on_activate: "scene", activate_scene: "scene.x" };
  assert.deepEqual(roomsWithOwnActivate(profile, [room, { id: "neu", name: "Neu" }]), [room]);
  assert.equal(effectiveActivate(profile.room_defaults, profile.rooms.bad).action, "scene");
  profile.rooms.bad = { use_global_activate: false, on_activate: "keep" };
  const own = renderSingleRoomModeBody(profile, room, cat);
  assert.match(own, /data-mr="bad\|on_activate"/);
  assert.doesNotMatch(own, /data-mr-preview/);
  assert.equal(activateSummary("light", { activate_brightness_pct: 10, activate_rgb: [255, 0, 0] }), "Licht einschalten (10 %, Farbe)");
  assert.equal(activateSummary("light", null), "Licht einschalten");
});

test("Modus-Start: Weißton und Farbe schließen sich aus", () => {
  const b = {};
  setBehaviorField(b, "activate_color", { value: "kelvin" });
  assert.deepEqual(b, { activate_kelvin: 2700, activate_rgb: null });
  setBehaviorField(b, "activate_color", { value: "rgb" });
  setBehaviorField(b, "activate_rgb", { value: "#00ff10" });
  assert.deepEqual(b, { activate_kelvin: null, activate_rgb: [0, 255, 16] });
  setBehaviorField(b, "activate_color", { value: "" });
  assert.deepEqual(b, { activate_kelvin: null, activate_rgb: null });
});

test("Farbe: R, G und B stehen als Zahlen neben dem Farbfeld", () => {
  const html = renderColorField("Farbe wählen", [255, 160, 0], 'data-bl="garten|light|rgb"', "<i>Hinweis</i>");
  assert.match(html, /type="color" value="#ffa000" data-bl="garten\|light\|rgb"/);
  assert.deepEqual([...html.matchAll(/value="(\d+)" data-channel="(\d)"/g)].map((m) => [m[1], m[2]]),
    [["255", "0"], ["160", "1"], ["0", "2"]]);
  assert.match(html, /aria-label="Grün \(0 bis 255\)"[\s\S]*<i>Hinweis<\/i>/);

  const places = [
    renderGlobalDefaultsForm({ activate_action: "light", activate_rgb: [1, 2, 3] }, {}, [], "lights", [], "", [],
      new Set(["card:default:use_global_activate:open"])),
    renderVariants({ id: "bad", lights: ["light.a"] }, { variants: [{ light_mode: "color", rgb_color: [1, 2, 3] }] }, {}),
  ];
  for (const place of places) assert.equal(place.match(/data-channel=/g)?.length, 3);
});

test("Farbe: getippte Werte laufen über das Farbfeld und gelten sofort", () => {
  class Field extends EventTarget {
    constructor(value) {
      super();
      this.value = value;
    }
    type(value) {
      this.value = value;
      this.dispatchEvent(new Event("input"));
    }
  }
  const picker = new Field("#ffa03c");
  const channels = [new Field("255"), new Field("160"), new Field("60")];
  const [red, green, blue] = channels;
  const row = { querySelector: () => picker, querySelectorAll: () => channels };
  const seen = [];
  for (const type of ["input", "change"]) picker.addEventListener(type, () => seen.push(`${type} ${picker.value}`));
  bindColorFields({ querySelectorAll: () => [row] });

  green.type("8");
  assert.deepEqual([seen.at(-1), red.value, green.value, blue.value], ["input #ff083c", "255", "8", "60"]);
  green.type(""); // about to type something else: the last value stays
  assert.equal(seen.length, 1);
  green.type("300");
  assert.deepEqual([seen.at(-1), green.value], ["input #ffff3c", "300"]); // not changed under the finger
  green.dispatchEvent(new Event("change"));
  assert.deepEqual([seen.at(-1), Number(green.value)], ["change #ffff3c", 255]);
  blue.type("");
  blue.dispatchEvent(new Event("change"));
  assert.equal(Number(blue.value), 60);

  picker.type("#010203"); // picked in the colour dialog
  assert.deepEqual(channels.map((el) => Number(el.value)), [1, 2, 3]);
});

test("Modus-Karte: sagt, was die globale Vorgabe beim Start wirklich erreicht", () => {
  const rooms = [
    { id: "bad", lights: ["light.bad"] },
    { id: "flur", lights: ["light.flur"] },
    { id: "auto", automation_room: true, lights: [] },
  ];
  const mode = { id: "alarm", room_defaults: { activate_action: "off" }, rooms: {} };
  const master = { enabled: true, settings: { enabled_rooms: [] }, rooms };
  assert.equal(globalStartText(mode, master), "Alle Lichter aus");
  // Teilbetrieb: only rooms with their room switch on.
  assert.equal(globalStartText(mode, { ...master, enabled: false, settings: { enabled_rooms: ["bad"] } }), "Licht aus in 1 von 2 Räumen");
  // Nothing can be activated: describe the mode itself.
  assert.equal(globalStartText(mode, { ...master, enabled: false }), "Alle Lichter aus");
  mode.rooms.flur = { use_global_activate: false, on_activate: "off" };
  assert.equal(globalStartText(mode, master), "Alle Lichter aus");
  mode.rooms.flur.on_activate = "keep";
  assert.equal(globalStartText(mode, master), "Licht aus in 1 von 2 Räumen");
  mode.rooms = {};
  mode.room_defaults = { activate_action: "light", activate_brightness_pct: 40 };
  assert.equal(globalStartText(mode, master), "Alle Lichter an (40 %)");
  assert.equal(globalStartText({ id: "x", room_defaults: { activate_action: "keep" } }, master), "");
  assert.equal(globalStartText({ id: "x" }, master), "");
});

/* ------------------------------------------------- Sperre nach „Licht aus“ (v0.39.0) */

test("Nach „Licht aus“: eigene Zeit, nur wo der Schalter ausschalten kann", () => {
  const room = {
    id: "bad", name: "Bad", lights: ["light.bad"], switches: ["event.t"], motion_sensors: ["binary_sensor.b"], windows: [],
  };
  const cat = { lights: [{ entity_id: "light.bad", name: "Bad" }], buttons: [{ entity_id: "event.t", name: "Taste" }] };
  const html = (action, override) =>
    renderSingleRoomModeBody(
      {
        id: "normal", name: "N", room_defaults: {},
        rooms: {
          bad: {
            ...emptyRoomSettings(),
            use_global_switch: false,
            behavior: { ...emptyRoomSettings().behavior, switch_action: action, switch_pause_minutes: 20, switch_quiet_minutes: 3 },
            switch_overrides: override ? { "event.t": { enabled: true, ...override } } : {},
          },
        },
      },
      room, cat
    );
  const toggle = html("toggle");
  assert.match(toggle, /value="20" data-rb="bad\|switch_pause_minutes"/);
  assert.match(toggle, /value="3" data-rb="bad\|switch_quiet_minutes"/);
  assert.match(toggle, /Jede Bewegung startet die Zeit neu/);
  assert.doesNotMatch(html("off"), /switch_pause_minutes/);
  assert.match(html("off"), /switch_quiet_minutes/);
  assert.match(html("on"), /switch_pause_minutes/);
  assert.doesNotMatch(html("on"), /switch_quiet_minutes/);
  assert.doesNotMatch(html("ignore"), /switch_(pause|quiet)_minutes/);
  // The single switch follows its own action.
  assert.doesNotMatch(html("toggle", { action: "on" }), /event\.t\|quiet_minutes/);
  assert.match(html("on", { action: "off", quiet_minutes: 45 }), /value="45" placeholder="Standard \(3\)" data-mrsw="bad\|event\.t\|quiet_minutes"/);
  assert.match(html("on", { relay_action: "off" }), /event\.t\|quiet_minutes/);
  assert.equal(hasActiveSwitchOverride({ enabled: true, quiet_minutes: 0 }), true);
});

test("Raumkarte sagt, worauf die Sperre wartet", () => {
  assert.equal(pausedLabel({ quiet_minutes: 5, paused_until: null }), "Nach „Aus“ gesperrt, noch Bewegung");
  assert.match(pausedLabel({ quiet_minutes: 5, paused_until: 1000 }), /^Nach „Aus“ gesperrt bis \d\d:\d\d$/);
  assert.match(pausedLabel({ quiet_minutes: null, paused_until: 1000 }), /^Pausiert bis \d\d:\d\d$/);
});

test("Symbol-Picker zeigt nur Icons ohne rohen MDI-Text und guessRoomIcon kennt alle Räume", async () => {
  const { PRESET_ICONS, renderIconPicker } = await import("../../custom_components/iqlight/frontend/iqlight-utils.js");
  assert.ok(ROOM_ICONS.includes("mdi:television"));
  assert.ok(ROOM_ICONS.includes("mdi:dumbbell"));
  assert.ok(ROOM_ICONS.includes("mdi:toilet"));
  assert.ok(ROOM_ICONS.includes("mdi:wardrobe-outline"));
  assert.ok(ROOM_ICONS.includes("mdi:home-roof"));
  assert.ok(ROOM_ICONS.includes("mdi:warehouse"));
  assert.ok(PRESET_ICONS.includes("mdi:shield-home-outline"));
  assert.ok(PRESET_ICONS.includes("mdi:firework"));

  assert.equal(guessRoomIcon("Wohnzimmer TV"), "mdi:television");
  assert.equal(guessRoomIcon("Fitnessraum"), "mdi:dumbbell");
  assert.equal(guessRoomIcon("Gäste WC"), "mdi:toilet");
  assert.equal(guessRoomIcon("Ankleide"), "mdi:wardrobe-outline");
  assert.equal(guessRoomIcon("Garderobe"), "mdi:hanger");
  assert.equal(guessRoomIcon("Dachboden"), "mdi:home-roof");
  assert.equal(guessRoomIcon("Lagerplatz"), "mdi:warehouse");
  assert.equal(guessRoomIcon("Garagenhof"), "mdi:car-multiple");
  assert.equal(guessRoomIcon("Haus Vorne & Eingang"), "mdi:door-open");

  const html = renderIconPicker("ed-icon", PRESET_ICONS, "mdi:white-balance-sunny");
  assert.match(html, /<ha-icon icon="mdi:white-balance-sunny"><\/ha-icon>/);
  assert.doesNotMatch(html, />white-balance-sunny</);
});

test("Bewegungsmelder: Zeitfenster oben, kein Bei-keiner-Bewegung, Lichtfelder ohne Tagesverlauf, Helligkeit-Toggle, aufgeräumte Schalter", () => {
  const noDaylight = { ...DEFAULT_BEHAVIOR, motion_enabled: true, motion_daylight: false, motion_brightness_pct: 70, motion_kelvin: 3000 };
  const html = renderGlobalDefaultsForm(noDaylight, {}, [], "lights", [], "", [], new Set(["card:default:use_global_motion:open", "card:default:use_global_brightness:open", "card:default:use_global_switch:open"]));
  assert.doesNotMatch(html, /motion_off_action/);
  assert.doesNotMatch(html, /Bei keiner Bewegung/);
  assert.match(html, /class="motion-head-row".*motion_enabled.*motion_time_from.*motion_time_to/s);
  assert.match(html, /value="70" data-rb="default\|motion_brightness_pct"/);
  assert.match(html, /data-rb="default\|motion_color"/);
  assert.match(html, /data-rb-set="default\|motion_only_when_dark\|0">Helligkeitssensor</);
  assert.match(html, /data-rb-set="default\|motion_only_when_dark\|1">Dunkelheit \(Sonne ist untergegangen\)</);

  const darkOnly = renderGlobalDefaultsForm({ ...DEFAULT_BEHAVIOR, motion_only_when_dark: true }, {}, [], "lights", [], "", [], new Set(["card:default:use_global_brightness:open"]));
  assert.doesNotMatch(darkOnly, /data-rb="default\|motion_max_lux"/);
  assert.match(darkOnly, /Sonnenuntergang und Sonnenaufgang/);

  assert.ok(!GLOBAL_SWITCH_ACTIONS.some(([k]) => ["instant", "max_toggle", "restore"].includes(k)));
  assert.ok(!SWITCH_ACTIONS.some(([k]) => ["instant", "max_toggle", "restore"].includes(k)));
  // Legacy action still renders if already saved
  const legacyHtml = renderGlobalDefaultsForm({ ...DEFAULT_BEHAVIOR, switch_action: "instant" }, {}, [], "lights", [], "", [], new Set(["card:default:use_global_switch:open"]));
  assert.match(legacyHtml, /value="instant" selected/);
});
