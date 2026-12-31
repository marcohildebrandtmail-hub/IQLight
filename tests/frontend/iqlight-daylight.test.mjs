import assert from "node:assert/strict";
import test from "node:test";
import {
  phaseRoomValues,
  renderSingleRoomModeBody,
  setDaylightContext,
} from "../../custom_components/iqlight/frontend/iqlight-rooms.js";
import { kelvinSwatch, startRuleText } from "../../custom_components/iqlight/frontend/iqlight-daylight.js";

const PLAN = {
  phases: [
    { id: "tag", name: "Tag", start_type: "time", time: "09:00", brightness_pct: 100, kelvin: 4600 },
    { id: "abend", name: "Abend", start_type: "sunset", time: "20:00", offset_minutes: 34,
      not_before: "20:00", brightness_pct: 35, kelvin: 2900 },
  ],
};

test("phaseRoomValues: own values win, else plan scaled", () => {
  assert.deepEqual(phaseRoomValues(PLAN.phases[1], null, 50), { bri: 18, kelvin: 2900 });
  assert.deepEqual(phaseRoomValues(PLAN.phases[1], { brightness_pct: 70, kelvin: null }, 50), {
    bri: 70,
    kelvin: 2900,
  });
});

test("startRuleText describes sunset offset and clamp", () => {
  assert.equal(startRuleText(PLAN.phases[1]), "Sonnenuntergang + 34 min (frühestens 20:00)");
  assert.equal(startRuleText(PLAN.phases[0]), "09:00");
  assert.match(kelvinSwatch(2700), /^rgb\(255,/);
});

test("room rules show Tagesverlauf instead of the motion scene", () => {
  setDaylightContext(PLAN, { phase_id: "abend", phase_name: "Abend" });
  const room = {
    id: "hwr",
    name: "HWR",
    lights: ["light.hwr"],
    motion_sensors: ["binary_sensor.hwr"],
    switches: [],
    windows: [],
  };
  const profile = {
    id: "normal",
    name: "Natürliches Licht",
    room_defaults: { motion_enabled: true, motion_daylight: true },
    rooms: { hwr: { use_global_motion: true, daylight_scale: 80, daylight_phases: { tag: { kelvin: 5000 } } } },
  };
  // Global: the room follows the global Tagesverlauf, no room tweaks offered.
  const glob = renderSingleRoomModeBody(profile, room, { scenes: [] });
  assert.match(glob, /Tagesverlauf \(Abend\)/);
  assert.doesNotMatch(glob, /Tagesverlauf für diesen Raum anpassen/);
  profile.rooms.hwr.use_global_motion = false;
  profile.rooms.hwr.behavior = { motion_enabled: true, motion_daylight: true };
  const closed = renderSingleRoomModeBody(profile, room, { scenes: [] });
  assert.match(closed, /Tagesverlauf \(Abend\)/);
  assert.doesNotMatch(closed, /data-mr="hwr\|motion_scene"/);
  assert.match(closed, /Tagesverlauf für diesen Raum anpassen/);
  const open = renderSingleRoomModeBody(profile, room, { scenes: [] }, new Set(["card:hwr:use_global_motion:open", "motion-default:hwr:open", "daylight:hwr:open"]));
  assert.match(open, /data-dl="hwr\|tag\|kelvin"/);
  assert.match(open, /100 % · 5000 K|80 % · 5000 K/);
  assert.match(open, /28 % · 2900 K/);
  assert.match(open, /data-dl-test="hwr\|abend"/);
  setDaylightContext(null, null);
});

test("Tagesverlauf tab renders schedule, active phase and helpers", async () => {
  const { renderDaylightTab } = await import(
    "../../custom_components/iqlight/frontend/iqlight-daylight.js"
  );
  const panel = {
    _hass: { states: { "input_datetime.morgens": { attributes: { friendly_name: "Morgens" } } } },
    _state: {
      active_profile_id: "normal",
      profiles: [{ id: "normal", room_defaults: { motion_daylight: true }, rooms: {} }],
      rooms: [{ id: "hwr", name: "HWR" }],
      daylight: { ...PLAN, follow: true, transition_seconds: 30 },
      daylight_status: {
        phase_id: "tag",
        phase_name: "Tag",
        next_phase_name: "Abend",
        next_start: "20:00",
        sunrise: "08:20",
        sunset: "16:07",
        schedule: [
          { phase_id: "tag", start: "09:00" },
          { phase_id: "abend", start: "20:00" },
        ],
      },
    },
  };
  const html = renderDaylightTab(panel);
  assert.match(html, /Jetzt: Tag/);
  assert.match(html, /danach Abend ab 20:00/);
  assert.match(html, /heute 09:00 – 20:00 Uhr/);
  assert.match(html, /heute 20:00 – 09:00 Uhr · Start: Sonnenuntergang \+ 34 min/);
  assert.doesNotMatch(html, /Start: 09:00/);
  assert.match(html, /Räume mit Tagesverlauf im aktiven Modus: HWR/);
  assert.match(html, /data-dlp-test="abend"/);
  assert.match(html, /id="btn-dl-save" disabled/);
  // Without lights a room has no scene, so nothing is promised.
  assert.doesNotMatch(html, /Szene aktivieren/);
  panel._state.rooms = [{ id: "hwr", name: "HWR" }, { id: "bad", name: "Bad <1>", lights: ["light.bad"] }];
  assert.match(renderDaylightTab(panel), /Szene aktivieren.*Natürliches Licht Bad &lt;1&gt;/);
});

test("planPhaseValues follows the sun for sun phases", async () => {
  const { planPhaseValues } = await import("../../custom_components/iqlight/frontend/iqlight-rooms.js");
  const sun = { source: "sun", brightness_pct: 100, kelvin: 4600, horizon_brightness_pct: 80, horizon_kelvin: 3100 };
  assert.deepEqual(planPhaseValues(sun, 1), { bri: 100, kelvin: 4600 });
  assert.deepEqual(planPhaseValues(sun, 0), { bri: 80, kelvin: 3100 });
  assert.equal(planPhaseValues(sun, 0.5).bri, 90);
});

test("motion scene list is hidden behind Erweitert and only shows the room's scenes", () => {
  setDaylightContext(null, null);
  const room = { id: "bad", name: "Badezimmer", area_id: "bad", lights: ["light.bad"],
    motion_sensors: ["binary_sensor.bad"], switches: [], windows: [] };
  const cat = { scenes: [
    { entity_id: "scene.bad_glanz", name: "Badezimmer Glanz", area_id: "bad" },
    { entity_id: "scene.ankleide_hell", name: "Ankleide Hell", area_id: "ankleide" },
  ] };
  const profile = { id: "x", name: "X", room_defaults: { motion_enabled: true }, rooms: {} };
  const closed = renderSingleRoomModeBody(profile, room, cat);
  assert.doesNotMatch(closed, /data-mr="bad\|motion_scene"/);
  assert.match(closed, /Erweitert: Szene statt Licht an/);
  const open = renderSingleRoomModeBody(profile, room, cat, new Set(["card:bad:use_global_motion:open", "motion-default:bad:open", "mscene:bad:open"]));
  assert.match(open, /Badezimmer Glanz/);
  assert.doesNotMatch(open, /Ankleide Hell/);
});
