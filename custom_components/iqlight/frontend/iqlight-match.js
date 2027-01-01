/* IQLight 0.64.0 · brightness and white per lamp in the room editor · zero dependencies */
import { HIGH_POINT, LOW_POINT, calibrationOf, escapeHtml, lampPercent } from "./iqlight-utils.js?v=0.64.0";
import { formatCalibrationBadge } from "./iqlight-combined.js?v=0.64.0";
import { findEntry, isRelayTarget, kindTagHtml, nameOf } from "./iqlight-rooms.js?v=0.64.0";

const TEST_KELVINS = [2700, 3500, 4000, 5000, 6500];
const TEST_LEVELS = [LOW_POINT, 40, 80, HIGH_POINT];
// The backend holds the test light for 2 minutes after the last step.
const TEST_FRESH_MS = 110_000;
// Brightness sliders of each mode. The ranges have to fit the ones in combined_lights.py.
const LEVEL_SLIDERS = {
  percent: [{ field: "brightness_scale", label: "Helligkeit", min: 25, max: 200, step: 5 }],
  points: [
    { field: "brightness_low", label: `Bei ${LOW_POINT} %`, min: 1, max: 20, step: 1, level: LOW_POINT },
    { field: "brightness_high", label: `Bei ${HIGH_POINT} %`, min: 25, max: 100, step: 5, level: HIGH_POINT },
  ],
};
const MODE_LABELS = { percent: "Prozent", points: "Zweipunkt" };

/** Stored correction of a lamp; Kombi-Leuchten keep it in their own settings. */
export function savedCalibration(state, eid) {
  const cl = (state?.combined_lights || []).find(
    (x) => (x.entity_id || `light.iqlight_${x.id}`) === eid
  );
  return calibrationOf(cl || state?.light_calibrations?.[eid]);
}

// Values of the mode that is not in use do not count: they change nothing on the lamp.
const same = (a, b) =>
  a.brightness_mode === b.brightness_mode &&
  a.kelvin_offset === b.kelvin_offset &&
  LEVEL_SLIDERS[a.brightness_mode].every(({ field }) => a[field] === b[field]);
const neutral = ({ brightness_mode, rgb_only }) => calibrationOf({ brightness_mode, rgb_only });

/** The other way of setting the brightness, starting with the light the lamp has now. */
export function withLevelMode(cal, mode) {
  const next = { ...cal, brightness_mode: mode };
  const untouched = cal.brightness_low === LOW_POINT && cal.brightness_high === HIGH_POINT;
  if (mode === "points" && untouched) {
    for (const { field, min, max, level } of LEVEL_SLIDERS.points) {
      next[field] = Math.max(min, Math.min(max, Math.round((level * cal.brightness_scale) / 100)));
    }
  }
  return next;
}

/** Lamps of the room that can be dimmed, with the entity their correction belongs to. */
export function matchLamps(room, cat) {
  return (room.lights || []).flatMap((target) => {
    const eid = target.startsWith("wled_device.")
      ? findEntry(cat, target)?.light_entity_id
      : target;
    if (!String(eid || "").startsWith("light.") || isRelayTarget(cat, eid)) return [];
    const modes = findEntry(cat, eid)?.supported_color_modes || [];
    const white = !modes.length || modes.some((m) => !["onoff", "brightness", "white"].includes(m));
    const rgbw = modes.includes("rgbw") && !modes.includes("rgb");
    return [{ target, eid, white, rgbw, name: nameOf(cat, target) }];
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
  const white = lamp.white ? ` · ${kelvin + draft.kelvin_offset} K` : "";
  return `Bei ${brightness} % bekommt diese Lampe ${lampPercent(draft, brightness)} %${white}`;
}

// The state with the stored corrections, set by the panel before rendering.
let STATE = null;
export function setLampContext(state) {
  STATE = state;
}

/** How a colour reaches the lamps in `targets` that have a white channel, "" without such lamps. */
export function renderColorWay(cat, targets) {
  const lamps = matchLamps({ lights: targets }, cat).filter((lamp) => lamp.rgbw);
  if (!lamps.length) return "";
  const row = ({ eid, name }) => {
    const { rgb_only: rgbOnly } = savedCalibration(STATE, eid);
    const button = (way, active) =>
      `<button type="button" class="seg-btn ${active ? "active" : ""}" aria-pressed="${active}" data-color-way="${escapeHtml(eid)}|${way}">${way}</button>`;
    const lamp = targets.length > 1 ? `an „${escapeHtml(name)}“ ` : "";
    return `<div class="color-way"><span>Farbe ${lamp}weitergeben als</span>
        <div class="seg-toggle" role="group" aria-label="Farbe an „${escapeHtml(name)}“ weitergeben als">${button("RGB", rgbOnly)}${button("RGBW", !rgbOnly)}</div>
      </div>`;
  };
  return `${lamps.map(row).join("")}
      <div class="item-meta"><b>RGB:</b> genau diese Werte, der Weißkanal bleibt aus. <b>RGBW:</b> Home Assistant nutzt den Weißkanal mit. Gilt sofort und nur für ${targets.length > 1 ? "die genannte" : "diese"} Leuchte, in jedem Modus und auch bei Weißtönen.</div>`;
}

/** The choice belongs to the lamp, not to the form around it, so it is saved at once. */
export function bindColorWay(panel, r) {
  r.querySelectorAll("[data-color-way]").forEach((el) =>
    el.addEventListener("click", async () => {
      const [eid, way] = el.dataset.colorWay.split("|");
      const saved = savedCalibration(panel._state, eid);
      const rgbOnly = way === "RGB";
      if (saved.rgb_only === rgbOnly) return;
      try {
        const res = await panel._hass.callWS(saveMsg(eid, { ...saved, rgb_only: rgbOnly }));
        panel._state = res.state;
        if (panel._calDrafts?.[eid]) panel._calDrafts[eid].rgb_only = rgbOnly;
        panel._showToast(`„${nameOf(panel._catalog, eid)}“ bekommt Farben jetzt als ${way}`);
      } catch (err) {
        panel._showToast(`Fehler: ${err?.message || err}`, true);
      }
    })
  );
}

/** Small button on a lamp in the list: shows its correction and opens the sliders. */
export function renderLampLevel(panel, target, cat) {
  const [lamp] = matchLamps({ lights: [target] }, cat);
  if (!lamp) return "";
  const saved = savedCalibration(panel._state, lamp.eid);
  const label = formatCalibrationBadge(saved);
  return `<button type="button" class="device-level ${label ? "own" : ""}" data-rcal-open="${escapeHtml(lamp.eid)}" title="Helligkeit dieser Lampe anpassen" aria-label="Helligkeit von ${escapeHtml(lamp.name)} anpassen">
    <ha-icon icon="mdi:brightness-6"></ha-icon> ${escapeHtml(label || "100 %")}
  </button>`;
}

function renderLamp(panel, lamp, cat) {
  const saved = savedCalibration(panel._state, lamp.eid);
  const draft = draftOf(panel, lamp.eid);
  const eid = escapeHtml(lamp.eid);
  const name = escapeHtml(lamp.name);
  const modes = Object.entries(MODE_LABELS).map(([mode, label]) => {
    const active = mode === draft.brightness_mode;
    return `<button type="button" class="seg-btn ${active ? "active" : ""}" aria-pressed="${active}" data-rcal-mode="${eid}|${mode}">${label}</button>`;
  });
  const levels = LEVEL_SLIDERS[draft.brightness_mode].map(
    ({ field, label, min, max, step }) => `<label class="cal-slider-row">
        <span>${label}</span>
        <input type="range" class="cal-range" min="${min}" max="${max}" step="${step}" value="${draft[field]}" data-rcal="${eid}|${field}" aria-label="Helligkeit von ${name}${label === "Helligkeit" ? "" : `, ${label.toLowerCase()} im Raum`}" />
        <span class="cal-val" data-rcal-val="${eid}|${field}">${draft[field]} %</span>
      </label>`
  );
  return `
    <div class="cal-row" data-rcal-row="${eid}">
      <div class="cal-name">${kindTagHtml(lamp.target, cat)} <span>${name}</span>
        <div class="seg-toggle" role="group" aria-label="Helligkeit von ${name} einstellen">${modes.join("")}</div>
      </div>
      ${levels.join("")}
      ${lamp.white ? `<label class="cal-slider-row">
        <span>Weißton</span>
        <input type="range" class="cal-range" min="-1500" max="1500" step="50" value="${draft.kelvin_offset}" data-rcal="${eid}|kelvin_offset" aria-label="Weißton von ${name}, links wärmer, rechts kälter" />
        <span class="cal-val" data-rcal-val="${eid}|kelvin_offset">${offsetLabel(draft.kelvin_offset)}</span>
      </label>` : ""}
      ${renderColorWay(cat, [lamp.target])}
      <div class="item-meta" data-rcal-sent="${eid}">${sentText(panel, lamp)}</div>
      <div class="card-actions">
        <button type="button" class="btn btn-sm btn-primary" data-rcal-save="${eid}" ${same(draft, saved) ? "hidden" : ""}><ha-icon icon="mdi:content-save"></ha-icon> Speichern</button>
        <button type="button" class="btn btn-sm" data-rcal-reset="${eid}" ${same(draft, saved) && same(saved, neutral(saved)) ? "hidden" : ""}>Zurücksetzen</button>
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
        <div class="item-meta">Leuchtet eine Lampe heller als die anderen? Schalte das Testlicht an und schiebe die hellere herunter, bis alle gleich aussehen. Die Lampe ändert sich sofort mit.<br /><b>Prozent</b> ändert die Lampe überall gleich stark. Mit <b>Zweipunkt</b> stellst du dunkel und hell getrennt ein, alles dazwischen und darunter rechnet IQLight aus.</div>
        <div class="lamp-match-test">
          <b>Testlicht für den ganzen Raum</b>
          <div class="chips">${TEST_LEVELS.map((v) => chip("data-rcal-level", v, "%", v === test.brightness)).join("")}</div>
          <div class="chips">${TEST_KELVINS.map((v) => chip("data-rcal-kelvin", v, "K", v === test.kelvin)).join("")}</div>
          <div class="item-meta" id="room-cal-note" role="status">${escapeHtml(panel._roomTest?.id === room.id ? panel._roomTest.note : "")}</div>
        </div>
        ${lamps.map((lamp) => renderLamp(panel, lamp, cat)).join("")}
        <button type="button" class="btn btn-sm" id="btn-rcal-save-all">Lampenabgleich speichern</button>
        <div class="item-meta">Gilt in jedem Modus, wenn IQLight die Helligkeit vorgibt. Hue-Szenen und WLED-Presets bleiben, wie sie sind. Über 100 % hilft nur bei gedimmtem Licht, denn heller als voll kann keine Lampe.</div>
      </div>
    </details>`;
}

export const lampMatchChanged = (panel, room) =>
  matchLamps(room, panel._catalog).some(({ eid }) => isChanged(panel, eid));

export function dropLampMatch(panel, room) {
  for (const { eid } of matchLamps(room, panel._catalog)) delete panel._calDrafts?.[eid];
}

const saveMsg = (eid, cal) => ({
  type: "iqlight/calibration/save",
  entity_id: eid,
  ...calibrationOf(cal),
});

/** Save pending calibration edits independently of the mode. */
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
  r.getElementById("btn-rcal-save-all")?.addEventListener("click", async () => {
    if (await saveLampMatch(panel, room, call)) panel._showToast("Lampenabgleich gespeichert");
  });
  const cat = panel._catalog;
  const lamps = matchLamps(room, cat);
  const lampBy = (eid) => lamps.find((lamp) => lamp.eid === eid);
  const find = (attr, value) => r.querySelector(`[${attr}="${CSS.escape(value)}"]`);

  const preview = (eid) => {
    const { kelvin, brightness } = testLevel(panel);
    return panel._hass.callWS({
      type: "iqlight/calibration/preview",
      entity_id: eid,
      test_kelvin: kelvin,
      test_brightness_pct: brightness,
      ...calibrationOf(draftOf(panel, eid)),
    });
  };
  const testRunning = () =>
    panel._roomTest?.id === room.id &&
    panel._roomTest.brightness === testLevel(panel).brightness &&
    Date.now() - panel._roomTest.at < TEST_FRESH_MS;

  // All lamps on the same light. The room knows only saved values and saved lamps, so
  // what is still open in this editor follows one by one.
  const startTest = async () => {
    const { kelvin, brightness } = testLevel(panel);
    const test = (panel._roomTest = { id: room.id, at: Date.now(), brightness, note: "" });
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

  // Update in place: a new render would tear the slider out of the finger.
  const showSent = () => {
    for (const lamp of lamps) find("data-rcal-sent", lamp.eid).textContent = sentText(panel, lamp);
  };
  const setLevel = (level) => {
    panel._roomCalLevel = level;
    r.querySelectorAll("[data-rcal-level]").forEach((chip) => {
      const selected = Number(chip.dataset.rcalLevel) === level;
      chip.classList.toggle("selected", selected);
      chip.setAttribute("aria-pressed", String(selected));
    });
  };

  r.querySelectorAll("[data-rcal]").forEach((el) =>
    el.addEventListener("input", () => {
      const [eid, field] = el.dataset.rcal.split("|");
      panel._calDrafts ||= {};
      const draft = (panel._calDrafts[eid] ||= savedCalibration(panel._state, eid));
      draft[field] = Math.round(Number(el.value));
      // Each point belongs to one brightness, so the test light of the room goes there.
      const { level } = LEVEL_SLIDERS[draft.brightness_mode].find((x) => x.field === field) || {};
      if (level) setLevel(level);
      find("data-rcal-val", el.dataset.rcal).textContent =
        field === "kelvin_offset" ? offsetLabel(draft[field]) : `${draft[field]} %`;
      showSent();
      find("data-rcal-save", eid).hidden = !isChanged(panel, eid);
      find("data-rcal-reset", eid).hidden = same(draft, neutral(draft)) && !isChanged(panel, eid);
      showSoon(eid);
    })
  );
  r.querySelectorAll("[data-rcal-mode]").forEach((el) =>
    el.addEventListener("click", async () => {
      const [eid, mode] = el.dataset.rcalMode.split("|");
      const draft = draftOf(panel, eid);
      if (draft.brightness_mode === mode) return;
      panel._calDrafts ||= {};
      panel._calDrafts[eid] = withLevelMode(draft, mode);
      panel._render();
      if (testRunning()) await show(eid);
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
      const saved = savedCalibration(panel._state, eid);
      const reset = neutral(draftOf(panel, eid));
      if (!same(saved, reset) && !(await call(saveMsg(eid, reset)))) return;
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
