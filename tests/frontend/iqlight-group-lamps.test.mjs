import assert from "node:assert/strict";
import test from "node:test";
import {
  baseExceptions,
  groupLamps,
  motionExceptions,
  ownBaseLight,
  renderBaseLight,
  renderSensorLamps,
  withGroupLamps,
} from "../../custom_components/iqlight/frontend/iqlight-base.js";
import {
  emptyRoomSettings,
  renderRoomRuleSources,
  renderSingleRoomModeBody,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";
import { lightSignature, lightTotals } from "../../custom_components/iqlight/frontend/iqlight-overview.js";

// A Hue room, a strip and a second Hue group: every light group opens the same way.
const white = { supported_color_modes: ["color_temp"] };
const catalog = {
  lights: [
    { entity_id: "light.ankleide", name: "Ankleide", kind: "hue_group", members: ["light.spot_1", "light.spot_2"], ...white },
    { entity_id: "light.spot_1", name: "Spot 1", ...white },
    { entity_id: "light.spot_2", name: "Spot <2>", ...white },
    { entity_id: "light.led", name: "LED Ankleide", ...white },
    { entity_id: "light.zone", name: "Zone", kind: "hue_group", members: ["light.led", "light.spiegel", "switch.dose"], ...white },
    { entity_id: "light.spiegel", name: "Spiegel", ...white },
  ],
  motion: [{ entity_id: "binary_sensor.tuer", name: "Tür" }],
  scenes: [],
};
const ROOM = {
  id: "ankleide", name: "Ankleide", lights: ["light.ankleide", "light.led"],
  motion_sensors: ["binary_sensor.tuer"], switches: [], windows: [], power_switches: [],
};
const PROFILE = { name: "Normal", base_light: { enabled: true, light: { brightness_pct: 1, kelvin: 2200 } } };
const look = (mode, more) => ({ mode, brightness_pct: 40, kelvin: null, rgb: null, scenes: [], ...more });
const settings = (more) => ({ ...emptyRoomSettings(), ...more });
const CARDS = ["card:ankleide:use_global_base_light", "card:ankleide:use_global_motion", "motion-default:ankleide"];
const open = (...keys) => new Set([...CARDS, ...keys].map((key) => `${key}:open`));
const base = (own, keys = open("exception-base:ankleide"), room = ROOM) =>
  renderBaseLight(room, settings({ base_light_overrides: own }), PROFILE, catalog, keys);
const offered = (html, part = "base") =>
  [...html.matchAll(new RegExp(`data-bl-exc-add="ankleide\\|${part}\\|([^"]+)"`, "g"))].map((m) => m[1]);
const GROUP = "group-lamps:ankleide|base|light.ankleide";

test("the lamps of a light group, without those the room has anyway", () => {
  assert.deepEqual(groupLamps(ROOM, catalog, "light.ankleide"), ["light.spot_1", "light.spot_2"]);
  assert.deepEqual(groupLamps(ROOM, catalog, "light.zone"), ["light.spiegel"]); // no relay, not the strip twice
  assert.deepEqual(groupLamps(ROOM, catalog, "light.led"), []);
  assert.deepEqual(groupLamps({ ...ROOM, power_switches: ["light.spot_1"] }, catalog, "light.ankleide"), ["light.spot_2"]);
  assert.deepEqual(groupLamps(null, null, "light.ankleide"), []);
  const one = { lights: [{ entity_id: "light.g", members: ["light.a"] }] };
  assert.deepEqual(groupLamps(ROOM, one, "light.g"), []); // a group of one lamp is that lamp
  assert.deepEqual(withGroupLamps(ROOM, catalog, ROOM.lights), ["light.ankleide", "light.spot_1", "light.spot_2", "light.led"]);
});

test("Ausnahme: a tap on any light group opens its lamps", () => {
  for (const [part, key] of [["base", "exception-base:ankleide"], ["motion", "exception:ankleide"]]) {
    const room = { ...ROOM, lights: ["light.ankleide", "light.zone"] };
    const render = (...groups) => {
      const keys = open(key, ...groups.map((id) => `group-lamps:ankleide|${part}|${id}`));
      const rs = settings({});
      return part === "base"
        ? renderBaseLight(room, rs, PROFILE, catalog, keys)
        : renderSingleRoomModeBody({ id: "normal", name: "Normal", room_defaults: {}, rooms: { ankleide: rs } }, room, catalog, keys);
    };
    const closed = render();
    assert.deepEqual(offered(closed, part), []);
    assert.match(closed, new RegExp(`data-subpanel="group-lamps:ankleide\\|${part}\\|light\\.ankleide"[^>]*aria-expanded="false"[^>]*>.*Ankleide \\(2\\)`));
    assert.deepEqual(offered(render("light.ankleide"), part), ["light.ankleide", "light.spot_1", "light.spot_2"]);
    assert.deepEqual(offered(render("light.zone"), part), ["light.zone", "light.led", "light.spiegel"]);
    assert.match(render("light.zone"), /> Ganze Gruppe</);
  }
});

test("Ausnahme: a lamp of a group says where it comes from", () => {
  const html = base({ "light.spot_2": look("off") }, open("exception-base:ankleide", GROUP));
  assert.match(html, /<b>Spot &lt;2&gt;<\/b> <span class="item-meta">aus „Ankleide“/);
  assert.match(html, /data-bl-exc-rm="ankleide\|base\|light\.spot_2"/);
  assert.match(html, />1 Ausnahme</);
  assert.deepEqual(offered(html), ["light.ankleide", "light.spot_1", "light.led"]);
  // The group has its exception already: only its lamps are left to choose.
  const group = base({ "light.ankleide": look("off") }, open("exception-base:ankleide", GROUP));
  assert.deepEqual(offered(group), ["light.spot_1", "light.spot_2", "light.led"]);
  assert.doesNotMatch(group, /aus „Ankleide|Ganze Gruppe/);
  const all = Object.fromEntries(withGroupLamps(ROOM, catalog, ROOM.lights).map((id) => [id, look("off")]));
  assert.doesNotMatch(base(all, open()), /Ausnahme für eine Leuchte/);
});

test("the exceptions of such lamps are counted", () => {
  const rs = settings({
    base_light_overrides: { "light.spot_1": look("off"), "light.fremd": look("off") },
    motion_light_overrides: { "light.spot_1": look("light"), "light.led": look("off") },
  });
  assert.deepEqual(baseExceptions(PROFILE, ROOM, rs, catalog), ["light.spot_1"]);
  assert.deepEqual(motionExceptions(ROOM, rs, catalog), ["light.spot_1", "light.led"]);
  const sources = renderRoomRuleSources({ id: "n", rooms: { ankleide: rs }, ...PROFILE }, ROOM, catalog);
  assert.match(sources, /Bewegungsmelder: Global, 2 Ausnahmen/);
  assert.match(sources, /Grundlicht: Global, 1 Ausnahme"/);
});

test("Eigene: the lamps are folded inside their group", () => {
  const own = (looks, keys) => {
    const rs = settings({ use_global_base_light: false, base_light: { enabled: true, own: looks } });
    return renderBaseLight(ROOM, rs, {}, catalog, keys);
  };
  const boxes = (html) => [...html.matchAll(/data-bl-own="ankleide\|([^"]+)"/g)].map((m) => m[1]);
  const closed = own({}, open("base-own:ankleide"));
  assert.deepEqual(boxes(closed), ["light.ankleide", "light.led"]);
  assert.match(closed, /Leuchten der Gruppe einzeln \(2\)/);
  const shown = own({ "light.spot_1": look("off") }, null); // opens by itself when something is set
  assert.deepEqual(boxes(shown), ["light.ankleide", "light.spot_1", "light.spot_2", "light.led"]);
  assert.equal([...shown.matchAll(/1 abweichend/g)].length, 2);
  assert.match(shown, /value="off" selected>Kein Grundlicht</);
  // A room with nothing but one light group has them as well.
  const only = renderBaseLight({ ...ROOM, lights: ["light.ankleide"] },
    settings({ use_global_base_light: false, base_light: { enabled: true } }), {}, catalog, null);
  assert.match(only, /Einzelne Lampen abweichend einstellen \(1\)/);
});

test("Eigene takes over exceptions inside a group", () => {
  const take = (own) => ownBaseLight(PROFILE, settings({ base_light_overrides: own }), ROOM, catalog);
  const one = take({ "light.spot_1": look("off"), "light.led": look("off") });
  assert.deepEqual(one.lights, ["light.ankleide"]);
  assert.deepEqual(Object.keys(one.own), ["light.spot_1"]);
  // „Kein Grundlicht“ for the group, but one of its lamps has some: the group stays chosen.
  const spot = take({ "light.ankleide": look("off"), "light.spot_1": look("light") });
  assert.deepEqual([spot.lights, Object.keys(spot.own).sort()], [[], ["light.ankleide", "light.spot_1"]]);
  assert.equal(spot.own["light.spot_1"].kelvin, 2200);
  const none = take({ "light.ankleide": look("off"), "light.spot_1": look("off"), "light.led": look("off") });
  assert.equal(none.own["light.spot_1"].mode, "off");
});

test("one motion sensor: the lamps of a group can be chosen too", () => {
  const sensor = (own, global, keys = null) =>
    renderSensorLamps(ROOM, catalog, "binary_sensor.tuer", ROOM.lights, own, global, () => [], keys);
  const global = sensor({ "light.spot_2": look("off") }, true);
  const group = global.match(/<optgroup label="Ankleide">(.*?)<\/optgroup>/s)[1];
  assert.deepEqual([...group.matchAll(/value="([^"]+)">([^<]+)</g)].map((m) => [m[1], m[2]]),
    [["light.ankleide", "Ganze Gruppe"], ["light.spot_1", "Spot 1"]]);
  assert.match(global, /aus „Ankleide“/);
  const key = "group-lamps:ankleide|binary_sensor.tuer|light.ankleide";
  assert.doesNotMatch(sensor({}, false), /Spot 1/);
  const own = sensor({}, false, open(key));
  assert.match(own, /<b>Spot 1<\/b>/);
  assert.match(own, /Wie die Gruppe/);
});

test("the overview counts a light group once", () => {
  const inside = { "light.spot_1": "light.ankleide", "light.spot_2": "light.ankleide" };
  const state = {
    rooms: [ROOM],
    room_status: { ankleide: { groups: [{
      lights: ["light.ankleide", "light.spot_1", "light.led"], lights_on: ["light.spot_1"], inside,
    }] } },
  };
  assert.deepEqual(lightTotals(state), { on: 1, total: 2 });
  const hass = (level) => ({ states: { "light.spot_2": { state: "on", attributes: { brightness: level } } } });
  assert.notEqual(lightSignature(state, hass(10)), lightSignature(state, hass(20)));
});
