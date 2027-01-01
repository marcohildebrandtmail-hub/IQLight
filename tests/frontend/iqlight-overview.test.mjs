import assert from "node:assert/strict";
import test from "node:test";
import {
  automationsBehind,
  bindOverviewTab,
  formatCountdown,
  lightSignature,
  lightTotals,
  litRooms,
  renderOverviewTab,
} from "../../custom_components/iqlight/frontend/iqlight-overview.js";

const STATE = {
  enabled: true,
  active_profile_name: "Natürliches Licht",
  daylight: { phases: [{ id: "abend", name: "Abend" }] },
  rooms: [
    { id: "kueche", name: "Küche", lights: ["light.kueche"] },
    { id: "bad", name: "Bad", lights: ["light.bad"] },
  ],
  room_status: {
    kueche: {
      lights_on: true,
      groups: [{
        lights: ["light.kueche"], lights_on: ["light.kueche"], source: "motion", motion: false,
        off_at: Date.now() / 1000 + 125, off_minutes: 5, off_action: "off", paused_until: null,
        daylight: { brightness_pct: 40, kelvin: 2700, phase: "abend" },
      }],
    },
    bad: { lights_on: false, groups: [{ lights: ["light.bad"], lights_on: [], source: "other" }] },
  },
};

const HASS = {
  states: {
    "light.kueche": { state: "on", attributes: { friendly_name: "Küche Decke", brightness: 102, color_mode: "color_temp", color_temp_kelvin: 2700 } },
    "light.bad": { state: "off", attributes: {} },
  },
};

test("formatCountdown", () => {
  assert.equal(formatCountdown(245), "4:05");
  assert.equal(formatCountdown(3725), "1:02:05");
  assert.equal(formatCountdown(-3), "0:00");
});

test("overview lists only rooms with lights on, with source, timer and values", () => {
  assert.deepEqual(litRooms(STATE).map((x) => x.room.id), ["kueche"]);
  const html = renderOverviewTab({ _state: STATE, _hass: HASS });
  assert.match(html, /Küche/);
  assert.doesNotMatch(html, /Bad/);
  assert.match(html, /Per Bewegungsmelder an/);
  assert.match(html, /Aus in <b class="ov-countdown"/);
  assert.match(html, /Tagesverlauf Abend · 40 % · 2700 K/);
  assert.match(html, /Küche Decke/);
  assert.match(html, /40 % · 2700 K/);
});

test("switch pause shows motion lock countdown; empty state", () => {
  const st = structuredClone(STATE);
  st.room_status.kueche.groups[0] = {
    ...st.room_status.kueche.groups[0], source: "switch", off_at: null,
    paused_until: Date.now() / 1000 + 600, daylight: null,
  };
  const html = renderOverviewTab({ _state: st, _hass: HASS });
  assert.match(html, /Per Lichtschalter an/);
  assert.match(html, /Bewegungsmelder gesperrt noch/);
  const group = st.room_status.kueche.groups[0];
  group.switch_pause_minutes = 30;
  assert.match(renderOverviewTab({ _state: st, _hass: HASS }), /Nach „Licht an“ pausiert, wieder aktiv in <b class="ov-countdown"/);
  const until = group.paused_until;
  group.paused_until = null;
  const waiting = renderOverviewTab({ _state: st, _hass: HASS });
  assert.match(waiting, /Nach „Licht an“ pausiert, bis 30 min niemand gesehen wurde/);
  assert.doesNotMatch(waiting, /bleibt an bis zum nächsten Schalterdruck/);
  group.paused_until = until;
  delete group.switch_pause_minutes;
  st.room_status.kueche.groups[0].quiet_minutes = 5;
  assert.match(renderOverviewTab({ _state: st, _hass: HASS }), /Nach „Licht aus“ gesperrt, frei in <b class="ov-countdown"/);
  st.room_status.kueche.groups[0].paused_until = null;
  assert.match(renderOverviewTab({ _state: st, _hass: HASS }), /bis 5 min niemand gesehen wurde/);
  st.room_status.kueche.groups[0].lights_on = [];
  assert.match(renderOverviewTab({ _state: st, _hass: HASS }), /keinem Raum Licht an/);
});

test("small icon button without text shortens the timer of its light group", async () => {
  const st = structuredClone(STATE);
  assert.doesNotMatch(renderOverviewTab({ _state: st, _hass: HASS }), /data-ov-shorten/);
  st.room_status.kueche.groups[0].can_shorten = true;
  const html = renderOverviewTab({ _state: st, _hass: HASS });
  const button = html.match(/<button class="ov-shorten"[^>]*>(.*?)<\/button>/);
  assert.match(button[0], /data-ov-shorten="kueche" data-light="light\.kueche"/);
  assert.match(button[0], /aria-label="Timer auf 5 Sekunden verkürzen"/);
  assert.equal(button[1], '<ha-icon icon="mdi:motion-sensor-off"></ha-icon>');

  let click;
  const el = { dataset: { ovShorten: "kueche", light: "light.kueche" }, addEventListener: (_type, fn) => { click = fn; } };
  const calls = [];
  const toasts = [];
  const panel = {
    shadowRoot: { querySelectorAll: (sel) => (sel === "[data-ov-shorten]" ? [el] : []) },
    _hass: { callWS: async (msg) => { calls.push(msg); } },
    _showToast: (text) => toasts.push(text),
  };
  bindOverviewTab(panel);
  await click();
  assert.deepEqual(calls, [{ type: "iqlight/room/shorten_off", room_id: "kueche", light: "light.kueche" }]);
  assert.deepEqual([el.disabled, toasts], [true, []]);
  panel._hass.callWS = async () => { throw new Error("kein Timer"); };
  await click();
  assert.deepEqual([el.disabled, toasts], [false, ["Fehler: kein Timer"]]);
});

test("lightSignature changes with light values", () => {
  const a = lightSignature(STATE, HASS);
  const b = lightSignature(STATE, { states: { ...HASS.states, "light.bad": { state: "on", attributes: {} } } });
  assert.notEqual(a, b);
});

test("Licht von bekannter Automatisierung: Automatisierung aktiv statt von außen", () => {
  const room = { id: "treppe", automations: { "automation.treppe": ["normal"] } };
  const other = { id: "auto", automation_room: true, automations: { "automation.wandregal": ["normal"] } };
  const state = { rooms: [room, other] };
  const group = { lights_on: ["light.stufe"], source: "other" };
  const hass = { states: {
    "light.stufe": { state: "on", context: { id: "c1" } },
    "automation.wandregal": { state: "on", context: { id: "c1" } },
    "automation.treppe": { state: "on", context: { id: "c0" } },
  } };
  assert.deepEqual(automationsBehind(group, room, state, hass), ["automation.wandregal"]);
  hass.states["light.stufe"].context = { id: "zz" };
  assert.deepEqual(automationsBehind(group, room, state, hass), ["automation.treppe"]);
  hass.states["automation.treppe"].state = "off";
  assert.deepEqual(automationsBehind(group, room, state, hass), []);
  assert.deepEqual(automationsBehind(group, room, { rooms: [] }, hass), []);
});

test("a variant that switches off at once shows no odd fraction of a minute", () => {
  const state = structuredClone(STATE);
  Object.assign(state.room_status.kueche.groups[0], { motion: true, off_at: null, off_minutes: 1 / 60 });
  const html = renderOverviewTab({ _state: state, _hass: HASS, _catalog: {} });
  assert.match(html, /keine Bewegung mehr \(sofort\)/);
  assert.doesNotMatch(html, /0\.01/);
});

test("light called by the scene „Natürliches Licht“ is named as such", () => {
  const state = structuredClone(STATE);
  Object.assign(state.room_status.kueche.groups[0], { source: "scene", off_at: null });
  const html = renderOverviewTab({ _state: state, _hass: HASS, _catalog: {} });
  assert.match(html, /Szene „Natürliches Licht“/);
  assert.doesNotMatch(html, /Von außen eingeschaltet/);
});

test("light kept on by an open hatch has no off timer", () => {
  const state = structuredClone(STATE);
  Object.assign(state.room_status.kueche.groups[0], { source: "contact", off_at: null, off_minutes: null, off_action: null });
  const html = renderOverviewTab({ _state: state, _hass: HASS, _catalog: {} });
  assert.match(html, /An, solange offen ist/);
  assert.match(html, /geht beim Schließen aus/);
  assert.doesNotMatch(html, /Per Bewegungsmelder an/);
});

test("light totals count every light once, also when it is in two rooms", () => {
  assert.deepEqual(lightTotals(STATE), { on: 1, total: 2 });
  const st = structuredClone(STATE);
  st.room_status.bad.groups[0].lights.push("light.kueche");
  st.room_status.bad.groups[0].lights_on.push("light.kueche");
  assert.deepEqual(lightTotals(st), { on: 1, total: 2 });
  assert.deepEqual(lightTotals({ rooms: [{ id: "neu" }] }), { on: 0, total: 0 });
  assert.deepEqual(lightTotals(null), { on: 0, total: 0 });
});

test("an outdoor light can be displayed in an automation room without moving control", () => {
  const group = { lights: ["outdoor"], lights_on: ["outdoor"], source: "other" };
  const rooms = litRooms({
    rooms: [{ id: "garage" }, { id: "yard", automation_room: true }],
    room_status: {
      garage: { groups: [group], display_groups: [] },
      yard: { groups: [], display_groups: [group] },
    },
  });
  assert.deepEqual(rooms.map(({ room }) => room.id), ["yard"]);
});
