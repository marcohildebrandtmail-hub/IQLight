import assert from "node:assert/strict";
import test from "node:test";
import { activeBaseLight, roomsWithOwnBase } from "../../custom_components/iqlight/frontend/iqlight-base.js";
import {
  chooseRuleSource,
  effectiveActivate,
  effectiveRoomBehavior,
  emptyRoomSettings,
  renderRoomRuleSources,
  renderSingleRoomModeBody,
  roomRuleSources,
  roomsWithOwnActivate,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";
import { countConfiguredRooms } from "../../custom_components/iqlight/frontend/iqlight-utils.js";

const cat = { lights: [{ entity_id: "light.beet", name: "Beet", supported_color_modes: ["color_temp"] }] };
const ROOM = {
  id: "terrasse", name: "Terrasse", lights: ["light.beet"], motion_sensors: ["binary_sensor.m"],
  switches: ["event.taster"], windows: ["binary_sensor.tuer"], power_switches: [], lux_sensor: "sensor.lux",
};
const TEXTS = {
  use_global_activate: "Beim Start dieses Modus ändert sich das Licht in diesem Raum nicht.",
  use_global_base_light: "In diesem Raum gibt es in diesem Modus kein Grundlicht.",
  use_global_motion: "Bewegung schaltet in diesem Raum kein Licht.",
  use_global_brightness: "Licht bei Bewegung geht hier immer an, egal wie hell es ist.",
  use_global_switch: "Die Lichtschalter dieses Raums lösen in IQLight nichts aus.",
  use_global_window: "Fenster und Türen haben hier keinen Einfluss auf das Licht.",
};
const FLAGS = Object.keys(TEXTS);
const profile = (rs) => ({
  id: "n", name: "N", base_light: { enabled: true }, rooms: { terrasse: rs },
  room_defaults: {
    motion_enabled: true, motion_off_minutes: 5, motion_max_lux: 3500, motion_only_when_dark: true,
    motion_bright_off_seconds: 60, switch_action: "toggle", window_action: "block_motion",
    window_delay_seconds: 9, activate_action: "off",
  },
});
/** The card of one kind of rule. */
const card = (rs, flag, open = null) => {
  const html = renderSingleRoomModeBody(profile(rs), ROOM, cat, open);
  return html.split('<div class="sub-card').find((part) => part.includes(`data-mrcat="terrasse|${flag}|off"`));
};
const chosen = (html) => [...html.matchAll(/seg-btn[^"]*active" aria-pressed="true" data-mrcat="[^"]*\|([^"|]+)"/g)].map((m) => m[1]);
const FIELD = /data-(rb|mr|bl|mrsw|mrw|mro)="/;

test("every card has Global | Eigene | Aus, one of them is chosen", () => {
  for (const flag of FLAGS) {
    const rs = emptyRoomSettings();
    assert.deepEqual(chosen(card(rs, flag)), ["1"], flag);
    chooseRuleSource(profile(rs), rs, flag, "0", { room: ROOM, cat });
    assert.deepEqual(chosen(card(rs, flag)), ["0"], flag);
    chooseRuleSource(profile(rs), rs, flag, "off", { room: ROOM, cat });
    assert.deepEqual(chosen(card(rs, flag)), ["off"], flag);
  }
});

test("Aus: the card only says what it means", () => {
  for (const flag of FLAGS) {
    const html = card({ ...emptyRoomSettings(), off: [flag] }, flag);
    assert.ok(html.includes(TEXTS[flag]), flag);
    assert.match(html, /Deine Werte unter „Eigene“ bleiben gespeichert/);
    assert.doesNotMatch(html, FIELD, flag);
    assert.doesNotMatch(html, /class="badge/, flag); // the button in the same line says it
    assert.doesNotMatch(card({ ...emptyRoomSettings(), off: [flag] }, flag, new Set()), /class="badge|bleiben gespeichert/);
  }
});

test("Aus: what the page counts with is the same as in the backend", () => {
  const rs = { ...emptyRoomSettings(), off: FLAGS };
  const b = effectiveRoomBehavior(profile(rs).room_defaults, rs);
  assert.equal(b.motion_enabled, false);
  assert.deepEqual([b.motion_max_lux, b.motion_bright_off_seconds, b.motion_only_when_dark], [null, null, false]);
  assert.equal(b.switch_action, "ignore");
  assert.deepEqual([b.window_action, b.window_delay_seconds], ["normal", 0]);
  assert.equal(b.motion_off_minutes, 5); // the rest stays as it was
  assert.equal(effectiveActivate(profile(rs).room_defaults, rs).action, "keep");
  assert.equal(activeBaseLight(profile(rs), rs), null);
  assert.equal(activeBaseLight(profile(rs), { ...rs, off: [], use_global_activate: false }).enabled, true);
  // These rooms do not follow the global value.
  assert.deepEqual(roomsWithOwnActivate(profile(rs), [ROOM]), [ROOM]);
  assert.deepEqual(roomsWithOwnBase(profile(rs), [ROOM]), [ROOM]);
  assert.equal(countConfiguredRooms(profile(rs)), 1);
  assert.equal(countConfiguredRooms(profile(emptyRoomSettings())), 0);
});

test("Aus and back: Global and Eigene are as before", () => {
  for (const flag of FLAGS) {
    const rs = emptyRoomSettings();
    const p = profile(rs);
    chooseRuleSource(p, rs, flag, "0", { room: ROOM, cat });
    rs.behavior = { ...rs.behavior, motion_off_minutes: 12, motion_max_lux: 7, switch_action: "bright", window_action: "light_on" };
    if (flag === "use_global_activate") rs.on_activate = "light";
    if (flag === "use_global_motion") rs.sensor_overrides = { "binary_sensor.m": { enabled: false } };
    if (flag === "use_global_base_light") rs.base_light.light.brightness_pct = 33;
    const own = structuredClone(rs);

    chooseRuleSource(p, rs, flag, "off", { room: ROOM, cat });
    assert.deepEqual({ ...rs, off: [] }, own, flag);
    chooseRuleSource(p, rs, flag, "0", { room: ROOM, cat });
    assert.deepEqual(rs, own, flag);

    // The long way: Aus → Global → Aus → Eigene.
    for (const value of ["off", "1", "off", "0"]) chooseRuleSource(p, rs, flag, value, { room: ROOM, cat });
    assert.deepEqual(rs, own, flag);
  }
});

test("room card: „Aus“ stands out next to Global", () => {
  const rs = { ...emptyRoomSettings(), off: ["use_global_switch"], use_global_window: false };
  const html = renderRoomRuleSources(profile(rs), ROOM, cat);
  assert.match(html, /title="Lichtschalter: Aus".*?>Lichtschalter<\/span>\s*<b class="rule-val rule-aus">Aus<\/b>/s);
  assert.match(html, /title="Fenster: Eigene".*?>Fenster<\/span>\s*<b class="rule-val rule-eig">Eigene<\/b>/s);
  // Without motion there is nothing the brightness could decide about.
  rs.off = ["use_global_motion", "use_global_brightness"];
  const noMotion = renderRoomRuleSources(profile(rs), ROOM, cat);
  assert.match(noMotion, /title="Bewegungsmelder: Aus".*?>Bewegung<\/span>\s*<b class="rule-val rule-aus">Aus<\/b>/s);
  assert.doesNotMatch(noMotion, /Helligkeit/);
});

test("room card: names the same cards as the mode rules, with what is chosen there", () => {
  // A new card with Global | Eigene | Aus needs its line in ROOM_RULES, otherwise this fails.
  const names = { 1: "Global", 0: "Eigene", off: "Aus" };
  const inRules = (p, room) =>
    [...renderSingleRoomModeBody(p, room, cat, new Set()).matchAll(/aria-pressed="true" data-mrcat="[^"|]*\|([^"|]+)\|([^"|]+)"/g)]
      .map(([, flag, value]) => [flag, names[value]]);
  const onCard = (p, room) => roomRuleSources(p, room, cat).map((r) => [r.flag, r.source]);
  const rooms = [
    ROOM,
    { ...ROOM, motion_sensors: [] },
    { ...ROOM, switches: [], windows: [] },
    { ...ROOM, lights: [] },
    { ...ROOM, lights: ["switch.relais"] },
  ];
  for (const room of rooms) {
    for (const flag of [null, ...FLAGS]) {
      for (const value of ["0", "off"]) {
        const rs = emptyRoomSettings();
        const p = profile(rs);
        if (flag) chooseRuleSource(p, rs, flag, value, { room, cat });
        assert.deepEqual(onCard(p, room), inRules(p, room), `${flag} ${value}`);
      }
    }
  }
  assert.deepEqual(onCard(profile(emptyRoomSettings()), ROOM).map(([flag]) => flag), FLAGS);
});
