import assert from "node:assert/strict";
import test from "node:test";
import {
  dayLabel,
  logRequest,
  renderLogList,
} from "../../custom_components/iqlight/frontend/iqlight-log.js";

const NOW = new Date(2026, 11, 21, 20, 0, 0);
const ts = (d, h) => new Date(2026, 11, d, h).getTime() / 1000;
const NAMES = { "light.k": "Küche Decke", "binary_sensor.m": "Melder Küche" };
const opts = { nameOf: (id) => NAMES[id] || id, now: NOW };

function entry(id, extra = {}) {
  return { id, ts: ts(21, 19), source: "motion", room: "Küche", mode: "Natürliches Licht", trigger: "binary_sensor.m", text: "Bewegung → Licht an", items: [{ entity_id: "light.k", action: "on", brightness_pct: 40, kelvin: 2700 }], ...extra };
}

test("dayLabel", () => {
  assert.equal(dayLabel(new Date(2026, 11, 21, 0, 1), NOW), "Heute");
  assert.equal(dayLabel(new Date(2026, 11, 20, 23, 59), NOW), "Gestern");
  assert.match(dayLabel(new Date(2026, 11, 19, 12), NOW), /19\.12\./);
});

test("logRequest sends only chosen filters and local day limits", () => {
  assert.deepEqual(logRequest({ room: "", source: "", day: "", text: "" }, NOW), { type: "iqlight/log/get", limit: 100 });
  assert.deepEqual(logRequest({ room: "k", source: "switch", day: "1", text: "decke", limit: 200 }, NOW), {
    type: "iqlight/log/get", limit: 200, room_id: "k", source: "switch", text: "decke",
    since: ts(20, 0), until: ts(21, 0),
  });
});

test("list shows time, cause, values and day headings", () => {
  const html = renderLogList({ entries: [entry(2), entry(1, { ts: ts(20, 8) })], matches: 5 }, opts);
  assert.match(html, /Heute[\s\S]*19:00:00[\s\S]*Gestern[\s\S]*08:00:00/);
  assert.match(html, /Küche · Auslöser: Melder Küche · Modus Natürliches Licht/);
  assert.match(html, /Küche Decke[\s\S]*an · 40 % · 2700 K/);
  assert.match(html, /noch 3/);
});

test("errors are visible and text is escaped", () => {
  const html = renderLogList({ matches: 1, entries: [entry(1, {
    text: "<img src=x>", items: [{ entity_id: "light.k", action: "on", error: "nicht erreichbar" }],
  })] }, opts);
  assert.match(html, /1 nicht geschaltet/);
  assert.match(html, /an · Fehler: nicht erreichbar/);
  assert.doesNotMatch(html, /<img/);
});

test("a lamp without power is off and no error", () => {
  const html = renderLogList({ matches: 1, entries: [entry(1, {
    items: [{ entity_id: "light.k", action: "off", note: "ohne Strom" }],
  })] }, opts);
  assert.match(html, /aus · ohne Strom/);
  assert.match(html, /lightbulb-off-outline/);
  assert.doesNotMatch(html, /Fehler|nicht geschaltet/);
});

test("many lights collapse and stay open after a refresh", () => {
  const items = Array.from({ length: 6 }, (_, i) => ({ entity_id: `light.${i}`, action: "off" }));
  const data = { matches: 1, entries: [entry(7, { items })] };
  assert.match(renderLogList(data, opts), /data-log-id="7" ><summary>6 Geräte/);
  assert.match(renderLogList(data, { ...opts, open: new Set([7]) }), /data-log-id="7" open/);
});

test("loading, empty and error states", () => {
  assert.match(renderLogList(null, opts), /wird geladen/);
  assert.match(renderLogList({ entries: [], matches: 0 }, opts), /Noch keine Einträge/);
  assert.match(renderLogList({ entries: [], matches: 0 }, { ...opts, filtered: true }), /Keine passenden/);
  assert.match(renderLogList({ entries: [], error: "weg" }, opts), /nicht verfügbar: weg/);
});
