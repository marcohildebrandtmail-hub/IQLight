/* IQLight 0.41.0 · brightness and white per lamp in the room editor · zero dependencies */
import { escapeHtml } from "./iqlight-utils.js?v=0.41.0";
import { formatCalibrationBadge } from "./iqlight-combined.js?v=0.41.0";
import { findEntry, isRelayTarget, kindTagHtml, nameOf } from "./iqlight-rooms.js?v=0.41.0";

const TEST_KELVINS = [2700, 3500, 4000, 5000, 6500];
const TEST_LEVELS = [10, 40, 80];
// The backend holds the test light for 2 minutes after the last step.
const TEST_FRESH_MS = 110_000;
const NEUTRAL = { kelvin_offset: 0, brightness_scale: 100 };

/** Stored correction of a lamp; Kombi-Leuchten keep it in their own settings. */
export function savedCalibration(state, eid) {
  const cl = (state?.combined_lights || []).find(
    (x) => (x.entity_id || `light.iqlight_${x.id}`) === eid
  );
  const cal = cl || state?.light_calibrations?.[eid];
  return {
    kelvin_offset: Math.round(Number(cal?.kelvin_offset || 0)),
    brightness_scale: Math.round(Number(cal?.brightness_scale ?? 100)),
  };
}

const same = (a, b) =>
  a.kelvin_offset === b.kelvin_offset && a.brightness_scale === b.brightness_scale;

/** Lamps of the room that can be dimmed, with the entity their correction belongs to. */
export function matchLamps(room, cat) {
  return (room.lights || []).flatMap((target) => {
    const eid = target.startsWith("wled_device.")
      ? findEntry(cat, target)?.light_entity_id
      : target;
    if (!String(eid || "").startsWith("light.") || isRelayTarget(cat, eid)) return [];
    const modes = findEntry(cat, eid)?.supported_color_modes || [];
    const white = !modes.length || modes.some((m) => !["onoff", "brightness", "white"].includes(m));
    return [{ target, eid, white, name: nameOf(cat, target) }];
  });
}

const draftOf = (panel, eid) => panel._calDrafts?.[eid] || savedCalibration(panel._state, eid);
const isChanged = (panel, eid) => !same(draftOf(panel, eid), savedCalibration(panel._state, eid));

const testLevel = (panel) => ({
  kelvin: Number(panel._roomCalKelvin || 5000),
  brightness: Number(panel._roomCalLevel || 80),
});

const offsetLabel = (n) => (n === 0 ? "0 K" : `${n > 0 ? "+" : ""}${n} K`);

function sentText(panel, lamp) {
  const { kelvin, brightness } = testLevel(panel);
  const draft = draftOf(panel, lamp.eid);
  const pct = Math.max(1, Math.min(100, Math.round((brightness * draft.brightness_scale) / 100)));
  const white = lamp.white ? ` · ${kelvin + draft.kelvin_offset} K` : "";
  return `Bei ${brightness} % bekommt diese Lampe ${pct} %${white}`;
}

/** Small button on a lamp in the list: shows its correction and opens the sliders. */
export function renderLampLevel(panel, target, cat) {
  const [lamp] = matchLamps({ lights: [target] }, cat);
  if (!lamp) return "";
  const saved = savedCalibration(panel._state, lamp.eid);
  const label = formatCalibrationBadge(saved.kelvin_offset, saved.brightness_scale);
  return `<button type="button" class="device-level ${label ? "own" : ""}" data-rcal-open="${escapeHtml(lamp.eid)}" title="Helligkeit dieser Lampe anpassen" aria-label="Helligkeit von ${escapeHtml(lamp.name)} anpassen">
    <ha-icon icon="mdi:brightness-6"></ha-icon> ${escapeHtml(label || "100 %")}
  </button>`;
}

function renderLamp(panel, lamp, cat) {
  const saved = savedCalibration(panel._state, lamp.eid);
  const draft = draftOf(panel, lamp.eid);
  const eid = escapeHtml(lamp.eid);
  const name = escapeHtml(lamp.name);
  return `
    <div class="cal-row" data-rcal-row="${eid}">
      <div class="cal-name">${kindTagHtml(lamp.target, cat)} <span>${name}</span></div>
      <label class="cal-slider-row">
        <span>Helligkeit</span>
        <input type="range" class="cal-range" min="25" max="200" step="5" value="${draft.brightness_scale}" data-rcal="${eid}|brightness_scale" aria-label="Helligkeit von ${name}" />
        <span class="cal-val" data-rcal-val="${eid}|brightness_scale">${draft.brightness_scale} %</span>
      </label>
      ${lamp.white ? `<label class="cal-slider-row">
        <span>Weißton</span>
        <input type="range" class="cal-range" min="-1500" max="1500" step="50" value="${draft.kelvin_offset}" data-rcal="${eid}|kelvin_offset" aria-label="Weißton von ${name}, links wärmer, rechts kälter" />
        <span class="cal-val" data-rcal-val="${eid}|kelvin_offset">${offsetLabel(draft.kelvin_offset)}</span>
      </label>` : ""}
      <div class="item-meta" data-rcal-sent="${eid}">${sentText(panel, lamp)}</div>
      <div class="card-actions">
        <button type="button" class="btn btn-sm btn-primary" data-rcal-save="${eid}" ${same(draft, saved) ? "hidden" : ""}><ha-icon icon="mdi:content-save"></ha-icon> Speichern</button>
        <button type="button" class="btn btn-sm" data-rcal-reset="${eid}" ${same(draft, saved) && same(saved, NEUTRAL) ? "hidden" : ""}>Zurücksetzen</button>
      </div>
    </div>`;
}

export function renderLampMatch(panel, room, cat) {
  const lamps = matchLamps(room, cat);
  if (!lamps.length) return "";
  const test = testLevel(panel);
  const chip = (attr, value, unit, selected) =>
    `<button type="button" class="chip chip-sm ${selected ? "selected" : ""}" aria-pressed="${selected}" ${attr}="${value}">${value} ${unit}</button>`;
  return `
    <details class="room-box lamp-match" id="room-cal-details" ${panel._roomCalOpen ? "open" : ""}>
      <summary>
        <ha-icon icon="mdi:brightness-6"></ha-icon>
        <b>Helligkeit je Lampe angleichen</b>
        <ha-icon class="lamp-match-arrow" icon="mdi:chevron-down"></ha-icon>
      </summary>
      <div class="room-box-body">
        <div class="item-meta">Leuchtet eine Lampe heller als die anderen? Schalte das Testlicht an und schiebe die hellere herunter, bis alle gleich aussehen. Die Lampe ändert sich sofort mit.</div>
        <div class="lamp-match-test">
          <b>Testlicht für den ganzen Raum</b>
          <div class="chips">${TEST_LEVELS.map((v) => chip("data-rcal-level", v, "%", v === test.brightness)).join("")}</div>
          <div class="chips">${TEST_KELVINS.map((v) => chip("data-rcal-kelvin", v, "K", v === test.kelvin)).join("")}</div>
          <div class="item-meta" id="room-cal-note" role="status">${escapeHtml(panel._roomTest?.id === room.id ? panel._roomTest.note : "")}</div>
        </div>
        ${lamps.map((lamp) => renderLamp(panel, lamp, cat)).join("")}
        <div class="item-meta">Gilt in jedem Modus, wenn IQLight die Helligkeit vorgibt. Hue-Szenen und WLED-Presets bleiben, wie sie sind. Über 100 % hilft nur bei gedimmtem Licht, denn heller als voll kann keine Lampe.</div>
      </div>
    </details>`;
}

const saveMsg = (eid, cal) => ({
  type: "iqlight/calibration/save",
  entity_id: eid,
  kelvin_offset: cal.kelvin_offset,
  brightness_scale: cal.brightness_scale,
});

/** Save what was moved but not saved yet: „Speichern“ of the room covers its lamps too. */
export async function saveLampMatch(panel, room, call) {
  for (const { eid } of matchLamps(room, panel._catalog)) {
    if (isChanged(panel, eid) && !(await call(saveMsg(eid, draftOf(panel, eid))))) return false;
    delete panel._calDrafts?.[eid];
  }
  return true;
}

export function testNote(res) {
  const parts = ["Testlicht ist an."];
  if (res?.waiting?.length) {
    parts.push(`${res.waiting.join(", ")}: kommt nach, sobald Strom da ist.`);
  } else if (res?.errors?.length) {
    parts.push("Eine Lampe antwortet noch nicht.");
  }
  return parts.join(" ");
}

export function bindLampMatch(panel, room, r, call) {
  const details = r.getElementById("room-cal-details");
  if (!details) return;
  const cat = panel._catalog;
  const lamps = matchLamps(room, cat);
  const lampBy = (eid) => lamps.find((lamp) => lamp.eid === eid);
  const find = (attr, value) => r.querySelector(`[${attr}="${CSS.escape(value)}"]`);

  const preview = (eid) => {
    const { kelvin, brightness } = testLevel(panel);
    const draft = draftOf(panel, eid);
    return panel._hass.callWS({
      type: "iqlight/calibration/preview",
      entity_id: eid,
      test_kelvin: kelvin,
      test_brightness_pct: brightness,
      kelvin_offset: draft.kelvin_offset,
      brightness_scale: draft.brightness_scale,
    });
  };
  const testRunning = () =>
    panel._roomTest?.id === room.id && Date.now() - panel._roomTest.at < TEST_FRESH_MS;

  // All lamps on the same light. The room knows only saved values and saved lamps, so
  // what is still open in this editor follows one by one.
  const startTest = async () => {
    const { kelvin, brightness } = testLevel(panel);
    const test = (panel._roomTest = { id: room.id, at: Date.now(), note: "" });
    try {
      const res = await panel._hass.callWS({
        type: "iqlight/room/test_kelvin",
        room_id: room.id,
        kelvin,
        brightness_pct: brightness,
      });
      test.note = testNote(res);
      const note = panel.shadowRoot.getElementById("room-cal-note");
      if (note) note.textContent = test.note;
      const known = (panel._state?.rooms || []).find((x) => x.id === room.id)?.lights || [];
      const open = lamps.filter((lamp) => isChanged(panel, lamp.eid) || !known.includes(lamp.target));
      await Promise.allSettled(open.map((lamp) => preview(lamp.eid)));
    } catch (err) {
      if (panel._roomTest === test) panel._roomTest = null;
      panel._showToast(`Testlicht fehlgeschlagen: ${err?.message || err}`, true);
    }
  };
  const show = async (eid) => {
    if (!testRunning()) {
      await startTest();
      return;
    }
    panel._roomTest.at = Date.now();
    try {
      await preview(eid);
    } catch (err) {
      panel._showToast(String(err?.message || err), true);
    }
  };
  const showSoon = (eid) => {
    panel._calPreviewTimers ||= {};
    clearTimeout(panel._calPreviewTimers[eid]);
    panel._calPreviewTimers[eid] = setTimeout(() => show(eid), 160);
  };
  const forget = (eid) => {
    clearTimeout(panel._calPreviewTimers?.[eid]);
    delete panel._calDrafts?.[eid];
  };

  details.addEventListener("toggle", () => {
    panel._roomCalOpen = details.open;
  });
  r.querySelectorAll("[data-rcal-open]").forEach((el) =>
    el.addEventListener("click", () => {
      panel._roomCalOpen = true;
      panel._scrollTo = { selector: `[data-rcal-row="${CSS.escape(el.dataset.rcalOpen)}"]`, force: true };
      panel._render();
    })
  );
  const testChip = (attr, key, field) =>
    r.querySelectorAll(`[${attr}]`).forEach((el) =>
      el.addEventListener("click", async () => {
        panel[key] = Number(el.dataset[field]);
        panel._render();
        await startTest();
      })
    );
  testChip("data-rcal-level", "_roomCalLevel", "rcalLevel");
  testChip("data-rcal-kelvin", "_roomCalKelvin", "rcalKelvin");

  r.querySelectorAll("[data-rcal]").forEach((el) =>
    el.addEventListener("input", () => {
      const [eid, field] = el.dataset.rcal.split("|");
      const saved = savedCalibration(panel._state, eid);
      panel._calDrafts ||= {};
      const draft = (panel._calDrafts[eid] ||= saved);
      draft[field] = Math.round(Number(el.value));
      // Update in place: a new render would tear the slider out of the finger.
      find("data-rcal-val", el.dataset.rcal).textContent =
        field === "kelvin_offset" ? offsetLabel(draft[field]) : `${draft[field]} %`;
      find("data-rcal-sent", eid).textContent = sentText(panel, lampBy(eid));
      find("data-rcal-save", eid).hidden = !isChanged(panel, eid);
      find("data-rcal-reset", eid).hidden = same(draft, NEUTRAL) && !isChanged(panel, eid);
      showSoon(eid);
    })
  );
  r.querySelectorAll("[data-rcal-save]").forEach((el) =>
    el.addEventListener("click", async () => {
      const eid = el.dataset.rcalSave;
      if (!(await call(saveMsg(eid, draftOf(panel, eid))))) return;
      forget(eid);
      panel._showToast(`Helligkeit für „${lampBy(eid).name}“ gespeichert`);
    })
  );
  r.querySelectorAll("[data-rcal-reset]").forEach((el) =>
    el.addEventListener("click", async () => {
      const eid = el.dataset.rcalReset;
      if (!same(savedCalibration(panel._state, eid), NEUTRAL) && !(await call(saveMsg(eid, NEUTRAL)))) {
        return;
      }
      forget(eid);
      panel._render();
      if (testRunning()) await show(eid);
    })
  );
  // „Abbrechen“: what was only tried out goes back to the saved value.
  r.getElementById("btn-room-cancel")?.addEventListener("click", () => {
    for (const { eid } of lamps) {
      const tried = isChanged(panel, eid);
      forget(eid);
      if (tried && testRunning()) preview(eid).catch(() => {});
    }
  });
}
