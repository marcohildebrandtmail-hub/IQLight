import assert from "node:assert/strict";
import test from "node:test";
import {
  brightnessToPercent,
  callSave,
  draftBase,
  escapeHtml,
  formatOffDelay,
  groupItemsByArea,
  itemSummary,
  liveSubscription,
  nextState,
  moveDraft,
  openDraft,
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
  assert.equal(profileStatsText({ id: "normal", items: [] }), "Standardmodus");
  assert.equal(profileStatsText({ id: "party", items: [1, 2, 3] }), "3 Elemente");
  assert.equal(
    profileStatsText({
      id: "normal",
      items: [],
      rooms: { kueche: { on_activate: "keep", motion_scene: "scene.kueche" } },
    }),
    "Standardmodus · 1 Raum"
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
  assert.equal(profileStatsText({ id: "silvester", items: [] }), "Ändert beim Aktivieren kein Licht");
  assert.equal(profileStatsText({ id: "alarm", items: [] }, "Alle Lichter aus"), "Alle Lichter aus");
  assert.equal(
    profileStatsText({ id: "alarm", items: [1], rooms: { bad: { on_activate: "off" } } }, "Alle Lichter aus"),
    "Alle Lichter aus · 1 Raum mit eigenen Regeln · 1 Element"
  );
  assert.equal(profileStatsText({ id: "normal", items: [] }, "Alle Lichter aus"), "Standardmodus · Alle Lichter aus");
});

test("formatOffDelay shows short delays readable", () => {
  assert.equal(formatOffDelay(1 / 60), "sofort");
  assert.equal(formatOffDelay(0.5), "30 s");
  assert.equal(formatOffDelay(5), "5 min");
  assert.equal(formatOffDelay(2.5), "2,5 min");
  assert.equal(formatOffDelay(null), "?");
});

/** Connection whose `iqlight/subscribe` fails while `loaded` is false (HA still starting). */
function fakeConnection() {
  const conn = { loaded: true, ready: [], subs: [], unsubscribed: 0, options: null };
  conn.addEventListener = (_type, cb) => conn.ready.push(cb);
  conn.removeEventListener = (_type, cb) => (conn.ready = conn.ready.filter((x) => x !== cb));
  conn.subscribeMessage = async (cb, _msg, options) => {
    conn.options = options;
    if (!conn.loaded) throw new Error("Unknown command.");
    conn.subs.push(cb);
    return async () => (conn.unsubscribed += 1);
  };
  return conn;
}
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

test("liveSubscription comes back after a Home Assistant restart", async () => {
  const conn = fakeConnection();
  const seen = [];
  let opened = 0;
  const errors = [];
  const stop = liveSubscription(conn, {
    onState: (s) => seen.push(s),
    onOpen: async () => (opened += 1),
    onError: (err) => errors.push(err.message),
    retryMs: 5,
  });
  await wait(1);
  conn.subs[0]({ state: "a" });
  assert.equal(conn.options.resubscribe, false);

  // Reconnected, but IQLight is not loaded yet: keep trying, complain only once.
  conn.loaded = false;
  conn.ready.forEach((cb) => cb());
  await wait(30);
  assert.deepEqual(errors, ["Unknown command."]);
  conn.loaded = true;
  await wait(20);
  assert.equal(conn.subs.length, 2);
  assert.equal(opened, 2);
  conn.subs[0]({ state: "stale" });
  conn.subs[1]({ state: "b" });
  assert.deepEqual(seen, ["a", "b"]);

  stop();
  await wait(1);
  assert.equal(conn.unsubscribed, 1);
  assert.equal(conn.ready.length, 0);
  conn.subs[1]({ state: "late" });
  assert.deepEqual(seen, ["a", "b"]);
});

test("nextState applies only what changed", () => {
  const flur = { status: "motion" };
  const state = nextState(null, { state: { enabled: true, rooms: [1], room_status: { flur, bad: {} } } });
  const next = nextState(state, { changes: { enabled: false }, room_status: { bad: { status: "paused" } } });
  assert.deepEqual(next, { enabled: false, rooms: [1], room_status: { flur, bad: { status: "paused" } } });
  assert.equal(state.enabled, true); // the page may still be showing the old one
  assert.deepEqual(state.room_status.bad, {});
  const gone = nextState(next, { changes: { room_status: { flur } } });
  assert.deepEqual(gone.room_status, { flur });
});

test("liveSubscription stopped while connecting leaves nothing behind", async () => {
  const conn = fakeConnection();
  const stop = liveSubscription(conn, { onState: () => assert.fail("no state expected") });
  stop();
  await wait(1);
  assert.equal(conn.unsubscribed, 1);
});

test("liveSubscription does not keep asking without the right to read", async () => {
  const conn = fakeConnection();
  let asked = 0;
  conn.subscribeMessage = async () => {
    asked += 1;
    throw { code: "unauthorized", message: "Unauthorized" };
  };
  const codes = [];
  const stop = liveSubscription(conn, { onError: (err) => codes.push(err.code), retryMs: 1 });
  await wait(20);
  assert.equal(asked, 1);
  assert.deepEqual(codes, ["unauthorized"]);
  stop();
});

test("a draft remembers what it looked like when it was opened", () => {
  const saved = { name: "Bad", lights: ["light.a"] };
  const draft = openDraft(saved);
  draft.lights.push("light.b");
  saved.name = "Elternbad";
  assert.deepEqual(draftBase(draft), { name: "Bad", lights: ["light.a"] });
  const next = moveDraft(draft, { ...draft, area_id: "bad" });
  assert.deepEqual(draftBase(next), { name: "Bad", lights: ["light.a"] });
  assert.equal(draftBase({ name: "Neu" }), undefined);
});

test("callSave asks before it replaces changes of another window", async (t) => {
  const conflict = Object.assign(new Error("Modus „Abend“ wurde geändert: Name."), { code: "conflict" });
  const sent = [];
  const hass = {
    callWS: async (msg) => {
      sent.push(msg);
      if (!msg.overwrite) throw conflict;
      return "ok";
    },
  };
  const answers = [false, true];
  globalThis.window = { confirm: () => answers.shift() };
  t.after(() => delete globalThis.window);

  await assert.rejects(callSave(hass, { type: "x" }), /noch nicht gespeichert/);
  assert.equal(sent.length, 1);
  assert.equal(await callSave(hass, { type: "x" }), "ok");
  assert.deepEqual(sent.at(-1), { type: "x", overwrite: true });

  const broken = { callWS: async () => { throw new Error("weg"); } };
  await assert.rejects(callSave(broken, { type: "x" }), /weg/);
});
