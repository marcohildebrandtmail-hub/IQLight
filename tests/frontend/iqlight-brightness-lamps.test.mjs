import assert from "node:assert/strict";
import test from "node:test";
import { bindBaseLight, brightnessExceptions } from "../../custom_components/iqlight/frontend/iqlight-base.js";
import {
  emptyRoomSettings,
  renderRoomRuleSources,
  renderSingleRoomModeBody,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";
import { countConfiguredRooms } from "../../custom_components/iqlight/frontend/iqlight-utils.js";

// „Helligkeit“: one lamp goes on with motion and stays on, however bright it is.
const white = { supported_color_modes: ["color_temp"] };
const catalog = {
  lights: [
    { entity_id: "light.decke", name: "Decke", ...white },
    { entity_id: "light.regal", name: "Regal <1>", ...white },
    { entity_id: "light.relais", name: "Relais", supported_color_modes: ["onoff"] },
    { entity_id: "light.gruppe", name: "Gruppe", kind: "hue_group", members: ["light.spot_1", "light.spot_2"], ...white },
    { entity_id: "light.spot_1", name: "Spot 1", ...white },
    { entity_id: "light.spot_2", name: "Spot 2", ...white },
  ],
  motion: [{ entity_id: "binary_sensor.tuer", name: "Tür" }],
  scenes: [],
};
const ROOM = {
  id: "flur", name: "Flur", lights: ["light.decke", "light.regal", "light.relais", "light.gruppe"],
  motion_sensors: ["binary_sensor.tuer"], switches: [], windows: [], power_switches: [],
};
const LIMIT = { motion_max_lux: 5000, lux_sensor: "sensor.lux" };
const settings = (more) => ({ ...emptyRoomSettings(), ...more });
const always = (...ids) => ({ brightness_overrides: Object.fromEntries(ids.map((id) => [id, "always"])) });
const GLOBAL = (more) => [settings(more), LIMIT];
const OWN = (more) => {
  const rs = settings({ use_global_brightness: false, use_defaults: false, ...more });
  return [{ ...rs, behavior: { ...rs.behavior, ...LIMIT } }, {}];
};
const profileOf = ([rs, defaults]) => ({ id: "n", name: "N", room_defaults: defaults, rooms: { flur: rs } });
const card = (setup, room = ROOM, ...keys) =>
  renderSingleRoomModeBody(
    profileOf(setup), room, catalog, new Set(["card:flur:use_global_brightness", ...keys].map((key) => `${key}:open`)),
  );
const offered = (html) => [...html.matchAll(/data-bl-exc-add="flur\|bright\|([^"]+)"/g)].map((m) => m[1]);
const ADD = /data-subpanel="exception-bright:flur"[^>]*>.*Ausnahme für eine Leuchte/;
const ADDING = "exception-bright:flur";

test("the card offers the exception under Global and Eigene alike", () => {
  for (const setup of [GLOBAL, OWN]) {
    assert.match(card(setup()), ADD);
    assert.deepEqual(offered(card(setup())), []);
    assert.deepEqual(offered(card(setup(), ROOM, ADDING)), ["light.decke", "light.regal", "light.relais"]);

    const html = card(setup(always("light.regal")), ROOM, ADDING);
    assert.match(html, /<b>Regal &lt;1&gt;<\/b>/);
    assert.match(html, /Geht bei Bewegung immer an und bleibt an, egal wie hell es ist\./);
    assert.match(html, /data-bl-exc-rm="flur\|bright\|light\.regal"/);
    assert.doesNotMatch(html, /bright_own/); // nothing else to choose
    assert.deepEqual(offered(html), ["light.decke", "light.relais"]);
  }
  assert.match(card(GLOBAL(always("light.regal"))), /Alle anderen Leuchten richten sich weiter nach „Global“\./);
  assert.match(card(OWN(always("light.regal"))), /Alle anderen Leuchten richten sich weiter nach der Helligkeit\./);
});

test("a light group opens its lamps", () => {
  const group = "group-lamps:flur|bright|light.gruppe";
  assert.deepEqual(offered(card(GLOBAL(), ROOM, ADDING, group)), [
    "light.decke", "light.regal", "light.relais", "light.gruppe", "light.spot_1", "light.spot_2",
  ]);
  const html = card(GLOBAL(always("light.spot_2")), ROOM);
  assert.match(html, /<b>Spot 2<\/b> <span class="item-meta">aus „Gruppe“/);
});

test("without a limit there is nothing to except", () => {
  const none = card([settings(), {}]);
  assert.doesNotMatch(none, /exception-bright/);
  assert.match(card([settings(always("light.regal")), {}]), /gelten erst wieder, wenn hier eine Helligkeitsgrenze eingestellt ist/);
  const off = card(GLOBAL({ off: ["use_global_brightness"], ...always("light.regal") }));
  assert.doesNotMatch(off, /exception-bright|data-bl-exc-rm="flur\|bright/);
  // A limit of a single sensor counts too.
  const sensor = { sensor_overrides: { "binary_sensor.tuer": { max_lux: 20 } } };
  assert.match(card([settings(sensor), {}]), ADD);
  // For the only lamp of a room „Aus“ says the same.
  assert.doesNotMatch(card(GLOBAL(), { ...ROOM, lights: ["light.decke"] }), /exception-bright/);
  assert.match(card(GLOBAL(), { ...ROOM, lights: ["light.gruppe"] }), ADD);
});

test("folded card and room card say how many", () => {
  const two = always("light.regal", "light.spot_1", "light.fremd");
  const folded = renderSingleRoomModeBody(profileOf(GLOBAL(two)), ROOM, catalog, new Set());
  assert.match(folded, / · 2 Ausnahmen</);
  assert.deepEqual(brightnessExceptions(ROOM, settings(two), catalog), ["light.regal", "light.spot_1"]);
  const line = (setup) => renderRoomRuleSources(profileOf(setup), ROOM, catalog);
  assert.match(line(GLOBAL(two)), /title="Helligkeit: Global, 2 Ausnahmen"/);
  assert.doesNotMatch(line([settings(two), {}]), /Ausnahme/);
  assert.equal(countConfiguredRooms(profileOf(GLOBAL(two))), 1);
  assert.equal(countConfiguredRooms(profileOf(GLOBAL())), 0);
});

test("the buttons add and remove the exception", () => {
  const rs = emptyRoomSettings();
  const click = (attr, value) => {
    const handlers = {};
    const el = { tagName: "BUTTON", getAttribute: () => value, dataset: {}, addEventListener: (t, fn) => (handlers[t] = fn) };
    const panel = { _catalog: catalog, _state: {}, _render() {}, _openSubPanels: new Set([`${ADDING}:open`]) };
    const root = { querySelectorAll: (sel) => (sel === `[${attr}]` ? [el] : []), querySelector: () => null };
    bindBaseLight(root, panel, { settingsFor: () => rs, markDirty() {}, profile: {} });
    handlers.click();
    return panel;
  };
  const panel = click("data-bl-exc-add", "flur|bright|light.regal");
  assert.ok(!panel._openSubPanels.has(`${ADDING}:open`));
  click("data-bl-exc-add", "flur|bright|light.spot_1");
  assert.deepEqual(rs, settings(always("light.regal", "light.spot_1")));
  click("data-bl-exc-rm", "flur|bright|light.regal");
  assert.deepEqual(rs, settings(always("light.spot_1")));
});
