import assert from "node:assert/strict";
import test from "node:test";
import { renderOverviewTab } from "../../custom_components/iqlight/frontend/iqlight-overview.js";
import {
  behaviorSummary,
  DEFAULT_BEHAVIOR,
  effectiveRoomBehavior,
  emptyRoomSettings,
  renderGlobalDefaultsForm,
  renderLearned,
  renderSingleRoomModeBody,
  roomsWithFixedTime,
  setBehaviorField,
  windowActionHint,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";

const AUTO = { ...DEFAULT_BEHAVIOR, motion_off_minutes: 3, motion_off_auto: true };
const ROOM = { id: "flur", name: "Flur", lights: ["light.flur"], motion_sensors: ["binary_sensor.a"], switches: [], windows: [] };
const own = (behavior) => ({ ...emptyRoomSettings(AUTO), use_global_motion: false, use_defaults: false, behavior: { ...DEFAULT_BEHAVIOR, ...behavior } });
const form = (d, tab, fixed) => renderGlobalDefaultsForm(d, {}, [ROOM], tab, [], "", fixed);

test("Globale Vorgaben: one switch replaces the minutes, for lamps and relays", () => {
  const minutes = /data-rb="default\|(relay_)?motion_off_minutes"/;
  for (const tab of ["lights", "relays"]) {
    const off = form({ ...AUTO, motion_off_auto: false }, tab);
    assert.match(off, /data-rb-set="default\|motion_off_auto\|0"[^>]*>Zeit Fix</);
    assert.match(off, /aria-pressed="true" data-rb-set="default\|motion_off_auto\|0"/);
    assert.match(off, minutes);
    assert.doesNotMatch(off, /höchstens 15 min/);
    const on = form(AUTO, tab);
    assert.match(on, /aria-pressed="true" data-rb-set="default\|motion_off_auto\|1">Zeit Automatisch</);
    assert.match(on, /höchstens 15 min/);
    assert.doesNotMatch(on, minutes);
  }
  assert.match(form(AUTO, "lights"), /motion_dim_before_off/);
  assert.match(form({ ...AUTO, motion_off_minutes: 0 }, "lights"), /motion_dim_before_off/);
  const target = {};
  setBehaviorField(target, "motion_off_auto", { checked: true });
  assert.equal(target.motion_off_auto, true);
});

test("rooms with a fixed time of their own are named and can join with one tap", () => {
  const rooms = ["global", "fest", "auto", "aus", "bleibt", "ohne"].map((id) => ({
    ...ROOM, id, name: id === "fest" ? "Fest <1>" : id, motion_sensors: id === "ohne" ? [] : ROOM.motion_sensors,
  }));
  const profile = {
    room_defaults: AUTO,
    rooms: {
      global: emptyRoomSettings(AUTO),
      fest: own({ motion_off_minutes: 10 }),
      auto: own({ motion_off_auto: true }),
      aus: own({ motion_enabled: false }),
      bleibt: own({ motion_off_minutes: 0 }),
      ohne: own({}),
    },
  };
  const fixed = roomsWithFixedTime(profile, rooms);
  assert.deepEqual(fixed.map((r) => r.id), ["fest"]);
  assert.match(form(AUTO, "lights", fixed), /data-auto-room="fest"><ha-icon icon="mdi:plus"><\/ha-icon> Fest &lt;1&gt;</);
  assert.doesNotMatch(form({ ...AUTO, motion_off_auto: false }, "lights", fixed), /data-auto-room/);
  assert.deepEqual(roomsWithFixedTime({}, rooms), []);
});

test("the room follows Global or has its own switch, and shows what it learned", () => {
  const learned = [{ sensors: ["binary_sensor.a"], minutes: [1, 1.5, 5, 8], seen: 200 }];
  const body = (rs) => renderSingleRoomModeBody({ id: "n", name: "N", room_defaults: AUTO, rooms: { flur: rs } }, ROOM, {}, null, {}, learned);
  const global = body(emptyRoomSettings(AUTO));
  assert.match(global, /class="global-hint">\s*<span><b>Global.*?\(automatisch\)/s);
  assert.match(global, /Keine Bewegung \(automatisch\)/);
  assert.match(global, /kurz durch 1 min · zweimal 1,5 min · mehrmals 5 min · bleibt da 8 min</);
  assert.doesNotMatch(global, /flur\|motion_off_auto/);
  const fixed = body(own({ motion_off_minutes: 10 }));
  assert.match(fixed, /Keine Bewegung \(10 min\)/);
  assert.match(fixed, /value="10" data-rb="flur\|motion_off_minutes" data-motion-flow-input="flur"/);
  assert.match(fixed, /data-rb-set="flur\|motion_off_auto\|1"/);
  assert.doesNotMatch(fixed, /Gelernt/);
  assert.equal(effectiveRoomBehavior(AUTO, own({})).motion_off_auto, false);
});

test("several light groups are named, new rooms say that they still learn", () => {
  const cat = { motion: [{ entity_id: "binary_sensor.a", name: "Tür <1>" }] };
  const html = renderLearned(
    [
      { sensors: ["binary_sensor.a"], minutes: [1, 2, 4, 6], seen: 3 },
      { sensors: ["binary_sensor.b"], minutes: [1, 2, 4, 6], seen: 90 },
    ],
    cat
  );
  assert.match(html, /Tür &lt;1&gt;: kurz durch 1 min.*lernt noch/);
  assert.equal(html.match(/lernt noch/g).length, 1);
  assert.equal(renderLearned([], cat), "");
  assert.equal(renderLearned(undefined, cat), "");
});

test("summaries and hints", () => {
  assert.match(behaviorSummary({ ...AUTO, motion_dim_before_off: true }), /aus nach automatischer Zeit \(vorher abdunkeln\)/);
  assert.match(behaviorSummary({ ...AUTO, motion_off_action: "scene" }), /Szene nach automatischer Zeit/);
  assert.match(behaviorSummary({ ...AUTO, motion_off_action: "keep" }), /bleibt an/);
  assert.match(windowActionHint("light_on", AUTO), /automatisch wieder aus/);
});

test("Übersicht: the timer says that the time was learned", () => {
  const group = { lights: ["light.flur"], lights_on: ["light.flur"], source: "motion", off_action: "off", off_auto: true, off_minutes: 2.5 };
  const html = (extra) =>
    renderOverviewTab({
      _hass: { states: {} },
      _state: { rooms: [ROOM], room_status: { flur: { lights_on: true, groups: [{ ...group, ...extra }] } } },
    });
  assert.match(html({ motion: true }), /\(2,5 min, automatisch\)/);
  assert.match(html({ off_at: Date.now() / 1000 + 90 }), /um \d\d:\d\d \(automatisch\)/);
  assert.match(html({ off_at: Date.now() / 1000 + 90, off_action: "scene" }), /\(dann Szene, automatisch\)/);
  assert.doesNotMatch(html({ off_at: Date.now() / 1000 + 90, off_auto: false }), /automatisch/);
});
