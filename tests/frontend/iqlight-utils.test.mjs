import assert from "node:assert/strict";
import test from "node:test";
import {
  brightnessToPercent,
  escapeHtml,
  groupItemsByArea,
  itemSummary,
  percentToBrightness,
  profileStatsText,
} from "../../custom_components/iqlight/frontend/iqlight-utils.js";

test("escapeHtml escapes special characters", () => {
  assert.equal(escapeHtml('<script>"&\'</script>'), "&lt;script&gt;&quot;&amp;&#39;&lt;/script&gt;");
});

test("brightness conversion roundtrip", () => {
  assert.equal(brightnessToPercent(255), 100);
  assert.equal(brightnessToPercent(128), 50);
  assert.equal(percentToBrightness(50), 128);
});

test("itemSummary formats lights, presets, and scenes", () => {
  assert.equal(
    itemSummary({ entity_id: "light.wz", state: "on", brightness: 128, color_temp_kelvin: 2700 }),
    "An · 50 % · 2700 K"
  );
  assert.equal(itemSummary({ entity_id: "light.wz", state: "off" }), "Aus");
  assert.equal(
    itemSummary({ entity_id: "select.treppe_2_voreinstellung", option: "TV_AN" }),
    "Preset: TV_AN"
  );
  assert.equal(itemSummary({ entity_id: "scene.wohnzimmer_santorini" }), "Szene aktivieren");
});

test("groupItemsByArea groups and sorts areas with fallback last", () => {
  const groups = groupItemsByArea(
    [
      { entity_id: "light.a", area_id: "wohnzimmer" },
      { entity_id: "light.b", area_id: null },
      { entity_id: "light.c", area_id: "flur" },
    ],
    [
      { area_id: "wohnzimmer", name: "Wohnzimmer" },
      { area_id: "flur", name: "Flur EG" },
    ]
  );
  assert.deepEqual(
    groups.map((g) => g.label),
    ["Flur EG", "Wohnzimmer", "Ohne Bereich"]
  );
});

test("profileStatsText handles builtins and custom profiles", () => {
  assert.equal(profileStatsText({ id: "normal", items: [] }), "Alltags-Automatik aktiv");
  assert.equal(profileStatsText({ id: "party", items: [1, 2, 3] }), "3 Elemente");
  assert.equal(
    profileStatsText({
      id: "normal",
      items: [],
      rooms: { kueche: { on_activate: "keep", motion_scene: "scene.kueche" } },
    }),
    "1 Raum · Bewegung aktiv"
  );
  assert.equal(
    profileStatsText({
      id: "halloween",
      items: [],
      rooms: {
        kueche: { on_activate: "scene" },
        flur: { on_activate: "off" },
      },
    }),
    "2 Räume konfiguriert"
  );
  assert.equal(
    profileStatsText({
      id: "silvester",
      items: [1],
      rooms: { kueche: { on_activate: "items", items: [{}] } },
    }),
    "1 Raum · 1 Element"
  );
});
