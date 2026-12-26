import assert from "node:assert/strict";
import test from "node:test";
import {
  matchLamps,
  renderLampLevel,
  renderLampMatch,
  saveLampMatch,
  savedCalibration,
  testNote,
  withLevelMode,
} from "../../custom_components/iqlight/frontend/iqlight-match.js";
import { formatCalibrationBadge } from "../../custom_components/iqlight/frontend/iqlight-combined.js";
import { calibrationOf, lampPercent } from "../../custom_components/iqlight/frontend/iqlight-utils.js";

const cat = {
  lights: [
    { entity_id: "light.decke", name: "Decke", supported_color_modes: ["color_temp"] },
    { entity_id: "light.iqlight_spiegel", name: "Spiegel", supported_color_modes: ["color_temp"] },
    { entity_id: "light.nische", name: "Nische", supported_color_modes: ["brightness"] },
    { entity_id: "light.relais", name: "Relais", supported_color_modes: ["onoff"] },
    { entity_id: "light.wled_main", name: "WLED Main", supported_color_modes: ["rgb"] },
  ],
  wled_devices: [
    { entity_id: "wled_device.abc", name: "Regal", light_entity_id: "light.wled_main" },
    { entity_id: "wled_device.leer", name: "Nur Preset", light_entity_id: null },
  ],
};
const room = {
  id: "bad",
  lights: ["light.decke", "light.iqlight_spiegel", "light.nische", "light.relais", "wled_device.abc",
    "wled_device.leer", "switch.steckdose", "select.preset"],
};
const points = (low, high) => ({ brightness_mode: "points", brightness_low: low, brightness_high: high });
const panel = (extra = {}) => ({
  _catalog: cat,
  _state: {
    combined_lights: [{ id: "spiegel", kelvin_offset: 0, brightness_scale: 70 }],
    light_calibrations: { "light.decke": { kelvin_offset: 200, brightness_scale: 100 } },
  },
  ...extra,
});

test("Angleichen: nur dimmbare Lampen, WLED-Gerät über seine Leuchte", () => {
  assert.deepEqual(
    matchLamps(room, cat).map((l) => [l.eid, l.name, l.white]),
    [
      ["light.decke", "Decke", true],
      ["light.iqlight_spiegel", "Spiegel", true],
      ["light.nische", "Nische", false],
      ["light.wled_main", "Regal", true],
    ]
  );
});

test("Angleichen: vorhandene Korrekturen gelten weiter, auch die der Kombi-Leuchten", () => {
  const p = panel();
  assert.deepEqual(savedCalibration(p._state, "light.iqlight_spiegel"), calibrationOf({ brightness_scale: 70 }));
  assert.deepEqual(savedCalibration(p._state, "light.nische"), calibrationOf());
  assert.match(renderLampLevel(p, "light.iqlight_spiegel", cat), /70 %/);
  assert.match(renderLampLevel(p, "light.decke", cat), /\+200 K/);
  assert.match(renderLampLevel(p, "light.nische", cat), /100 %/);
  assert.equal(renderLampLevel(p, "light.relais", cat), "");
  assert.equal(renderLampLevel(p, "switch.steckdose", cat), "");
});

test("Angleichen: Regler zeigen den Entwurf, Weißton nur wo die Lampe ihn kann", () => {
  const html = renderLampMatch(
    panel({ _calDrafts: { "light.nische": calibrationOf({ brightness_scale: 50 }) }, _roomCalLevel: 40 }),
    room,
    cat
  );
  assert.match(html, /data-rcal="light\.decke\|kelvin_offset"/);
  assert.doesNotMatch(html, /data-rcal="light\.nische\|kelvin_offset"/);
  assert.match(html, /data-rcal-sent="light\.nische">Bei 40 % bekommt diese Lampe 20 %</);
  assert.match(html, /data-rcal-save="light\.nische" >/);
  assert.match(html, /data-rcal-save="light\.decke" hidden>/);
  assert.equal(renderLampMatch(panel(), { id: "x", lights: ["switch.a"] }, cat), "");
});

test("Zweipunkt: dunkel und hell getrennt, dazwischen gerechnet", () => {
  const lamp = points(1, 100);
  assert.deepEqual([5, 10, 40, 70, 100].map((room) => lampPercent(lamp, room)), [1, 1, 34, 67, 100]);
  assert.equal(lampPercent({ brightness_scale: 50 }, 40), 20);
  assert.equal(formatCalibrationBadge(lamp), "1–100 %");
  assert.equal(formatCalibrationBadge(points(10, 100)), "");
  assert.equal(formatCalibrationBadge({ brightness_scale: 50, kelvin_offset: 200 }), "+200 K · 50 %");
});

test("Umschalter: Zweipunkt beginnt mit dem bisherigen Licht und merkt sich beide Werte", () => {
  const half = calibrationOf({ brightness_scale: 50 });
  assert.deepEqual(withLevelMode(half, "points"), { ...half, ...points(5, 50) });
  const own = calibrationOf({ brightness_scale: 50, ...points(1, 100) });
  const back = withLevelMode(own, "percent");
  assert.equal(back.brightness_scale, 50);
  assert.deepEqual(withLevelMode(back, "points"), own);
  for (const scale of [25, 200]) {
    const { brightness_low, brightness_high } = withLevelMode(calibrationOf({ brightness_scale: scale }), "points");
    assert.deepEqual([brightness_low, brightness_high], scale === 25 ? [3, 25] : [20, 100]);
  }
});

test("Umschalter steht bei jeder Lampe und tauscht die Regler", () => {
  const html = renderLampMatch(
    panel({ _calDrafts: { "light.nische": calibrationOf(points(1, 100)) }, _roomCalLevel: 10 }),
    room,
    cat
  );
  assert.equal(html.match(/data-rcal-mode="[^"]+\|points"/g).length, 4);
  assert.match(html, /class="seg-btn active" aria-pressed="true" data-rcal-mode="light\.nische\|points"/);
  assert.match(html, /class="seg-btn active" aria-pressed="true" data-rcal-mode="light\.decke\|percent"/);
  assert.match(html, /min="1" max="20" step="1" value="1" data-rcal="light\.nische\|brightness_low"/);
  assert.match(html, /min="25" max="100" step="5" value="100" data-rcal="light\.nische\|brightness_high"/);
  assert.doesNotMatch(html, /data-rcal="light\.nische\|brightness_scale"/);
  assert.match(html, /data-rcal-sent="light\.nische">Bei 10 % bekommt diese Lampe 1 %</);
  // Switching there and back again without moving anything is nothing to save.
  const same = panel({
    _calDrafts: { "light.nische": withLevelMode(withLevelMode(calibrationOf(), "points"), "percent") },
  });
  assert.match(renderLampMatch(same, room, cat), /data-rcal-save="light\.nische" hidden>/);
});

test("Raum speichern nimmt nur verschobene Lampen mit und hält bei einem Fehler an", async () => {
  const drafts = () => ({
    "light.decke": calibrationOf({ kelvin_offset: 200 }),
    "light.nische": calibrationOf(points(1, 90)),
  });
  const p = panel({ _calDrafts: drafts() });
  const sent = [];
  assert.equal(await saveLampMatch(p, room, async (msg) => sent.push(msg)), true);
  assert.deepEqual(sent, [
    { type: "iqlight/calibration/save", entity_id: "light.nische", kelvin_offset: 0, brightness_scale: 100, ...points(1, 90) },
  ]);
  assert.deepEqual(p._calDrafts, {});
  const broken = panel({ _calDrafts: drafts() });
  assert.equal(await saveLampMatch(broken, room, async () => null), false);
  assert.ok(broken._calDrafts["light.nische"]);
});

test("Hinweis sagt, welche Lampen noch auf Strom warten", () => {
  assert.equal(testNote({ waiting: ["Spiegel"], errors: [] }), "Testlicht ist an. Spiegel: kommt nach, sobald Strom da ist.");
  assert.equal(testNote({ waiting: [], errors: ["x"] }), "Testlicht ist an. Eine Lampe antwortet noch nicht.");
  assert.equal(testNote({}), "Testlicht ist an.");
});
