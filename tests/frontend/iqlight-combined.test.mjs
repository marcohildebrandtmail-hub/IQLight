import assert from "node:assert/strict";
import test from "node:test";
import { roomsWithLight } from "../../custom_components/iqlight/frontend/iqlight-combined.js";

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
