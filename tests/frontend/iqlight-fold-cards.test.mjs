import assert from "node:assert/strict";
import test from "node:test";
import { renderGlobalBaseLight } from "../../custom_components/iqlight/frontend/iqlight-base.js";
import {
  emptyRoomSettings,
  renderGlobalDefaultsForm,
  renderSingleRoomModeBody,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";

const cat = {
  lights: [{ entity_id: "light.beet", name: "Beet", supported_color_modes: ["color_temp"] }],
  scenes: [{ entity_id: "scene.abend", name: "Abend <1>" }],
};
const ROOM = {
  id: "terrasse", name: "Terrasse", lights: ["light.beet"], motion_sensors: ["binary_sensor.m"],
  switches: ["event.taster"], windows: ["binary_sensor.tuer"], power_switches: [], lux_sensor: "sensor.lux",
};
const FLAGS = [
  "use_global_activate", "use_global_base_light", "use_global_motion",
  "use_global_brightness", "use_global_switch", "use_global_window",
];
const DEFAULTS = {
  motion_enabled: true, motion_off_auto: false, motion_off_minutes: 5, motion_max_lux: 3500,
  switch_action: "toggle", window_action: "normal",
};
const own = (more) => ({ ...emptyRoomSettings(), ...Object.fromEntries(FLAGS.map((f) => [f, false])), use_defaults: false, ...more });
const room = (rs, open, defaults = DEFAULTS, r = ROOM) =>
  renderSingleRoomModeBody({ id: "n", name: "N", room_defaults: defaults, rooms: { [r.id]: rs } }, r, cat, open);
const keys = (html) => [...html.matchAll(/class="fold-toggle" data-subpanel="([^"]+)"/g)].map((m) => m[1]);
const FIELD = /data-(rb|mr|bl|mrsw|mrw)="/;

test("Raum: jeder Kasten ist erst zugeklappt und zeigt nur die Kopfzeile", () => {
  const html = room(own({ behavior: { ...DEFAULTS } }), new Set());
  // Same name as the flag of Global/Eigene, so that „Eigene“ opens the right card.
  // The Gerätelicht is not on „Global“ or „Eigene“.
  const all = ["targets", "automations", ...FLAGS.slice(0, 2), "device_lights", ...FLAGS.slice(2)];
  assert.deepEqual(keys(html), all.map((flag) => `card:terrasse:${flag}`));
  for (const flag of FLAGS) assert.match(html, new RegExp(`data-mrcat="terrasse\\|${flag}\\|0"`));
  assert.doesNotMatch(html, /aria-expanded="true"/);
  assert.doesNotMatch(html, FIELD);
});

test("zugeklappt steht in der Kopfzeile, was eingestellt ist", () => {
  const html = room(emptyRoomSettings(), new Set());
  for (const text of ["Nichts ändern", "Aktiv · 5 min", "Unter 3500 lx", "Hell / Aus umschalten", "Keine Auswirkung"]) {
    assert.ok(html.includes(`>${text}</span>`), text);
  }
  const badge = (defaults, rs = emptyRoomSettings(), r = ROOM) => room(rs, new Set(), { ...DEFAULTS, ...defaults }, r);
  assert.match(badge({ motion_off_auto: true }), />Aktiv · automatisch</);
  assert.match(badge({ motion_off_minutes: 0 }), />Aktiv · bleibt an</);
  assert.match(badge({ motion_enabled: false }), />Aus</);
  assert.match(badge({}, undefined, { ...ROOM, lux_sensor: null }), />Sensor fehlt</);
  assert.match(badge({ motion_max_lux: null, motion_only_when_dark: true }), />Nur dunkel</);
  assert.match(badge({ motion_max_lux: null }), />Immer</);
  assert.match(badge({}, own({ on_activate: "scene", activate_scene: "scene.abend" })), />Szene Abend &lt;1&gt;</);
  assert.match(badge({}, own({ window_overrides: { "binary_sensor.tuer": { action: "light_on" } } })), />1 abweichend</);
  assert.match(badge({}, own({ variants: [{ name: "Im Bett", conditions: [] }] })), />1 Variante</);
});

test("aufgeklappt sind nur die Felder dieses Kastens da", () => {
  const html = room(own({ behavior: { ...DEFAULTS } }), new Set(["card:terrasse:use_global_brightness:open"]));
  assert.equal(html.match(/class="fold-toggle"[^>]*aria-expanded="true"/g).length, 1);
  assert.match(html, /data-rb="terrasse\|motion_max_lux"/);
  assert.doesNotMatch(html, /data-rb="terrasse\|(motion_enabled|switch_action|window_action)"/);
  assert.doesNotMatch(html, />Unter 3500 lx</); // the field below says it
  const other = room(own(), new Set(["card:flur:use_global_brightness:open"]));
  assert.doesNotMatch(other, /aria-expanded="true"/); // each room for itself
});

test("Globale Vorgaben: Lichter und Relais lassen sich genauso einklappen", () => {
  const form = (tab, open) => {
    const base = renderGlobalBaseLight({ base_light: { enabled: true } }, [ROOM], cat, open);
    return renderGlobalDefaultsForm({ ...DEFAULTS, relay_switch_action: "toggle", relay_motion_enabled: true, relay_motion_off_minutes: 3 }, cat, [ROOM], tab, [], base, [], open);
  };
  const lights = form("lights", new Set());
  assert.deepEqual(keys(lights), FLAGS.map((flag) => `card:default:${flag}`));
  assert.doesNotMatch(lights, FIELD);
  assert.match(lights, />Unter 3500 lx</);
  const relays = form("relays", new Set());
  assert.deepEqual(keys(relays), ["use_global_activate", "relay_motion", "relay_switch"].map((part) => `card:default:${part}`));
  assert.doesNotMatch(relays, FIELD);
  assert.match(relays, />Aktiv · 3 min</);
  assert.match(relays, />An \/ Aus umschalten</);
  assert.match(form("relays", new Set(["card:default:relay_motion:open"])), /data-rb="default\|relay_motion_off_minutes"/);
});
