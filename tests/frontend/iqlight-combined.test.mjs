import assert from "node:assert/strict";
import test from "node:test";
import { renderCombinedTab, roomsWithLight } from "../../custom_components/iqlight/frontend/iqlight-combined.js";

test("roomsWithLight lists every IQLight room that uses the combined light", () => {
  const rooms = [
    { id: "kueche", name: "Küche", lights: ["light.iqlight_ap", "light.spot"] },
    { id: "flur", name: "Flur", lights: [] },
    { id: "essen", name: "Esszimmer", lights: ["light.iqlight_ap"] },
  ];
  assert.deepEqual(roomsWithLight(rooms, "light.iqlight_ap").map((r) => r.name), ["Küche", "Esszimmer"]);
  assert.deepEqual(roomsWithLight(rooms, "light.other"), []);
  assert.deepEqual(roomsWithLight(undefined, "light.x"), []);
});

test("Kombi-Leuchten: bei Zweipunkt steht statt des Faktors, wo man es ändert", () => {
  const light = { id: "ap", name: "Arbeitsplatte", warm_entity_id: "light.ww", cold_entity_id: "light.kw",
    kelvin_offset: 0, brightness_scale: 50, brightness_mode: "points", brightness_low: 1, brightness_high: 90 };
  const render = (cl) => renderCombinedTab({
    _state: { combined_lights: [cl], rooms: [] },
    _catalog: {},
    _hass: { states: {} },
    _editCombined: cl,
    _calDrafts: { "light.iqlight_ap": { ...cl, open: true } },
  });
  const html = render(light);
  assert.match(html, /badge-info">1–90 %</);
  assert.equal(html.match(/Bei 10 % bekommt die Leuchte 1 %, bei 100 % 90 %/g).length, 2);
  assert.match(html, /<b>5000 K<\/b> · <b>70 %<\/b>/);
  assert.doesNotMatch(html, /data-cal-bscale=|id="cl-b-scale"/);
  const percent = render({ ...light, brightness_mode: "percent" });
  assert.match(percent, /data-cal-bscale="light\.iqlight_ap"/);
  assert.match(percent, /id="cl-b-scale"/);
});
