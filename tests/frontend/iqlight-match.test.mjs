import assert from "node:assert/strict";
import test from "node:test";
import {
  matchLamps,
  renderLampLevel,
  renderLampMatch,
  saveLampMatch,
  savedCalibration,
  testNote,
} from "../../custom_components/iqlight/frontend/iqlight-match.js";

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
  assert.deepEqual(savedCalibration(p._state, "light.iqlight_spiegel"), { kelvin_offset: 0, brightness_scale: 70 });
  assert.deepEqual(savedCalibration(p._state, "light.nische"), { kelvin_offset: 0, brightness_scale: 100 });
  assert.match(renderLampLevel(p, "light.iqlight_spiegel", cat), /70 %/);
  assert.match(renderLampLevel(p, "light.decke", cat), /\+200 K/);
  assert.match(renderLampLevel(p, "light.nische", cat), /100 %/);
  assert.equal(renderLampLevel(p, "light.relais", cat), "");
  assert.equal(renderLampLevel(p, "switch.steckdose", cat), "");
});

test("Angleichen: Regler zeigen den Entwurf, Weißton nur wo die Lampe ihn kann", () => {
  const html = renderLampMatch(
    panel({ _calDrafts: { "light.nische": { kelvin_offset: 0, brightness_scale: 50 } }, _roomCalLevel: 40 }),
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

test("Raum speichern nimmt nur verschobene Lampen mit und hält bei einem Fehler an", async () => {
  const drafts = () => ({
    "light.decke": { kelvin_offset: 200, brightness_scale: 100 },
    "light.nische": { kelvin_offset: 0, brightness_scale: 55 },
  });
  const p = panel({ _calDrafts: drafts() });
  const sent = [];
  assert.equal(await saveLampMatch(p, room, async (msg) => sent.push(msg)), true);
  assert.deepEqual(sent, [
    { type: "iqlight/calibration/save", entity_id: "light.nische", kelvin_offset: 0, brightness_scale: 55 },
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
