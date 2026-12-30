/* IQLight 0.53.0 · Tagesverlauf (day plan) tab · zero dependencies */
import { callSave, draftBase, escapeHtml, openDraft } from "./iqlight-utils.js?v=0.53.0";
import { DEFAULT_BEHAVIOR, effectiveRoomBehavior } from "./iqlight-rooms.js?v=0.53.0";

export const START_TYPES = [
  ["time", "Uhrzeit"],
  ["sunrise", "Sonnenaufgang ±"],
  ["sunset", "Sonnenuntergang ±"],
  ["entity", "Helfer (input_datetime)"],
];

/** Short German text for a phase's start rule. */
export function startRuleText(ph) {
  const off = Number(ph.offset_minutes || 0);
  const offTxt = off ? ` ${off > 0 ? "+" : "−"} ${Math.abs(off)} min` : "";
  let text;
  if (ph.start_type === "sunrise") text = `Sonnenaufgang${offTxt}`;
  else if (ph.start_type === "sunset") text = `Sonnenuntergang${offTxt}`;
  else if (ph.start_type === "entity") text = `Helfer ${ph.entity_id || "?"}`;
  else text = ph.time || "00:00";
  const clamps = [];
  if (ph.not_before) clamps.push(`frühestens ${ph.not_before}`);
  if (ph.not_after) clamps.push(`spätestens ${ph.not_after}`);
  return clamps.length ? `${text} (${clamps.join(", ")})` : text;
}

/** Kelvin → approximate CSS colour for the phase swatch. */
export function kelvinSwatch(kelvin) {
  const k = Math.max(1500, Math.min(10000, Number(kelvin) || 3000));
  const t = (k - 1500) / (6500 - 1500);
  const c = Math.max(0, Math.min(1, t));
  const r = 255;
  const g = Math.round(150 + 95 * c);
  const b = Math.round(60 + 195 * c);
  return `rgb(${r},${g},${b})`;
}

/** Today's time span of each phase: { id: { start, end, next } } from the schedule. */
export function phaseSpans(schedule, phases) {
  const list = schedule || [];
  const names = Object.fromEntries((phases || []).map((p) => [p.id, p.name]));
  const out = {};
  list.forEach((entry, i) => {
    const nxt = list[(i + 1) % list.length];
    out[entry.phase_id] = { start: entry.start, end: nxt.start, next: names[nxt.phase_id] || "" };
  });
  return out;
}

function newPhaseId(phases) {
  let n = phases.length + 1;
  while (phases.some((p) => p.id === `phase_${n}`)) n += 1;
  return `phase_${n}`;
}

function daylightRooms(state) {
  const mode = (state.profiles || []).find((p) => p.id === state.active_profile_id);
  if (!mode) return [];
  const defaults = { ...DEFAULT_BEHAVIOR, ...(mode.room_defaults || {}) };
  return (state.rooms || []).filter(
    (room) => effectiveRoomBehavior(defaults, (mode.rooms || {})[room.id]).motion_daylight
  );
}

export function renderDaylightTab(panel) {
  const st = panel._state || {};
  // Without own edits always show what is stored now (it may change in another window).
  if (!panel._dlDraft || !panel._dlDirty) panel._dlDraft = openDraft(st.daylight || { phases: [] });
  const plan = panel._dlDraft;
  const status = st.daylight_status || null;
  const spans = phaseSpans(status?.schedule, plan.phases);
  const rooms = st.rooms || [];
  const dlRooms = daylightRooms(st);
  const testRoom = panel._dlTestRoom && rooms.some((r) => r.id === panel._dlTestRoom)
    ? panel._dlTestRoom
    : dlRooms[0]?.id || rooms[0]?.id || "";
  const helpers = Object.keys(panel._hass?.states || {})
    .filter((eid) => eid.startsWith("input_datetime."))
    .sort();
  const dirty = Boolean(panel._dlDirty);
  const activeName = status?.phase_name || "–";
  const sceneRoom = rooms.find((r) => r.id === testRoom && (r.lights || []).length) || rooms.find((r) => (r.lights || []).length);

  const phaseRow = (ph, idx) => {
    const id = escapeHtml(ph.id);
    const active = status?.phase_id === ph.id;
    const st = ph.start_type || "time";
    return `<div class="sub-card" style="border-left:4px solid ${kelvinSwatch(ph.kelvin)};">
        <div class="sub-card-title" style="flex-wrap:wrap;">
          <input type="text" value="${escapeHtml(ph.name)}" data-dlp="${idx}|name" style="max-width:180px;font-weight:600;" />
          ${active ? '<span class="badge badge-open">jetzt aktiv</span>' : ""}
          <span class="item-meta">${
            spans[ph.id]
              ? `heute ${escapeHtml(spans[ph.id].start)} – ${escapeHtml(spans[ph.id].end)} Uhr`
              : "noch nicht gespeichert"
          }${st !== "time" ? ` · Start: ${escapeHtml(startRuleText(ph))}` : ""}${
            ph.source !== "sun" && ph.glide !== false && spans[ph.id]?.next
              ? ` · gleitet zu ${escapeHtml(spans[ph.id].next)}`
              : ""
          }</span>
          <span style="margin-left:auto;display:flex;gap:6px;">
            ${testRoom ? `<button type="button" class="btn btn-sm" data-dlp-test="${id}" title="In ausgewähltem Raum testen"><ha-icon icon="mdi:play"></ha-icon> Testen</button>` : ""}
            <button type="button" class="btn btn-sm btn-danger" data-dlp-del="${idx}" title="Phase löschen"><ha-icon icon="mdi:close"></ha-icon></button>
          </span>
        </div>
        <div class="form-grid compact">
          <label class="field">Start
            <select data-dlp="${idx}|start_type">
              ${START_TYPES.map(([v, l]) => `<option value="${v}" ${st === v ? "selected" : ""}>${l}</option>`).join("")}
            </select>
          </label>
          ${
            st === "sunrise" || st === "sunset"
              ? `<label class="field">Versatz (Minuten, − = früher)
                  <input type="number" min="-720" max="720" step="1" value="${ph.offset_minutes ?? 0}" data-dlp="${idx}|offset_minutes" />
                </label>`
              : ""
          }
          ${
            st === "entity"
              ? `<label class="field">Helfer
                  <select data-dlp="${idx}|entity_id">
                    <option value="">Helfer wählen…</option>
                    ${helpers.map((eid) => `<option value="${escapeHtml(eid)}" ${ph.entity_id === eid ? "selected" : ""}>${escapeHtml(panel._hass.states[eid]?.attributes?.friendly_name || eid)}</option>`).join("")}
                  </select>
                </label>`
              : ""
          }
          <label class="field">${st === "time" ? "Uhrzeit" : "Ersatz-Uhrzeit"}
            <input type="time" value="${escapeHtml(ph.time || "00:00")}" data-dlp="${idx}|time" />
          </label>
          ${
            st !== "time"
              ? `<label class="field">Frühestens (optional)
                  <input type="time" value="${escapeHtml(ph.not_before || "")}" data-dlp="${idx}|not_before" />
                </label>
                <label class="field">Spätestens (optional)
                  <input type="time" value="${escapeHtml(ph.not_after || "")}" data-dlp="${idx}|not_after" />
                </label>`
              : ""
          }
          <label class="field">Werte
            <select data-dlp="${idx}|source">
              <option value="fixed" ${ph.source !== "sun" ? "selected" : ""}>Fest</option>
              <option value="sun" ${ph.source === "sun" ? "selected" : ""}>Nach Sonnenstand</option>
            </select>
          </label>
          <label class="field">${ph.source === "sun" ? "Helligkeit % (Sonne am höchsten)" : "Helligkeit %"}
            <input type="number" min="1" max="100" value="${ph.brightness_pct ?? 100}" data-dlp="${idx}|brightness_pct" />
          </label>
          <label class="field">${ph.source === "sun" ? "Kelvin (Sonne am höchsten)" : "Farbtemperatur (Kelvin)"}
            <input type="number" min="1500" max="10000" step="100" value="${ph.kelvin ?? 3000}" data-dlp="${idx}|kelvin" />
          </label>
          ${
            ph.source === "sun"
              ? `<label class="field">Helligkeit % (Sonne am Horizont)
                  <input type="number" min="1" max="100" value="${ph.horizon_brightness_pct ?? 80}" data-dlp="${idx}|horizon_brightness_pct" />
                </label>
                <label class="field">Kelvin (Sonne am Horizont)
                  <input type="number" min="1500" max="10000" step="100" value="${ph.horizon_kelvin ?? 3100}" data-dlp="${idx}|horizon_kelvin" />
                </label>`
              : ""
          }
        </div>
        ${
          ph.source === "sun"
            ? '<div class="item-meta" style="margin-top:4px;">Folgt der Sonnenhöhe: mittags der Höchstwert, zum Horizont hin der Horizontwert. Danach übernimmt die nächste Phase.</div>'
            : `<label class="check-row" style="margin-top:6px;"><input type="checkbox" data-dlp-glide="${idx}" ${ph.glide !== false ? "checked" : ""} /> Weich bis zur nächsten Phase gleiten</label>`
        }
      </div>`;
  };

  return `
    <div class="section">
      <h2>Tagesverlauf („Natürliches Licht“)</h2>
      <div class="notice">
        IQLight führt Helligkeit und Farbtemperatur über den Tag selbst, für jede Lampe mit Kelvin (Hue, Kombi-Leuchten, WLED, Dimmer).
        Einschalten je Modus und Raum unter <b>Bei Bewegung → Tagesverlauf</b> (auch in den Globalen Vorgaben).
        ${
          sceneRoom
            ? `<div style="margin-top:6px;">In Automatisierungen: Aktion <b>Szene aktivieren</b> und die Szene des Raums wählen, z. B. <b>Natürliches Licht ${escapeHtml(sceneRoom.name)}</b>. Das Licht folgt dann dem Tagesverlauf, bis es jemand ausschaltet oder anders einstellt.</div>`
            : ""
        }
      </div>
      <div class="sub-card">
        <div class="sub-card-title">
          <ha-icon icon="mdi:weather-sunset" style="--mdc-icon-size:17px;"></ha-icon>
          Jetzt: ${escapeHtml(activeName)}${status?.brightness_pct != null ? ` · ${status.brightness_pct} % · ${status.kelvin} K` : ""}
          ${status?.next_phase_name ? `<span class="item-meta" style="margin-left:auto;">danach ${escapeHtml(status.next_phase_name)} ab ${escapeHtml(status.next_start)}</span>` : ""}
        </div>
        <div class="item-meta">
          Sonnenaufgang ${escapeHtml(status?.sunrise || "?")} · Sonnenuntergang ${escapeHtml(status?.sunset || "?")}${status?.sun_elevation != null ? ` · Sonnenhöhe ${status.sun_elevation}°` : ""}
          · ${dlRooms.length ? `Räume mit Tagesverlauf im aktiven Modus: ${dlRooms.map((r) => escapeHtml(r.name)).join(", ")}` : "Im aktiven Modus nutzt noch kein Raum den Tagesverlauf."}
        </div>
        ${
          rooms.length
            ? `<label class="field" style="max-width:320px;margin-top:8px;">Test-Raum
                <select id="dl-test-room">
                  ${rooms.map((r) => `<option value="${escapeHtml(r.id)}" ${r.id === testRoom ? "selected" : ""}>${escapeHtml(r.name)}</option>`).join("")}
                </select>
              </label>`
            : ""
        }
      </div>

      ${(plan.phases || []).map(phaseRow).join("")}

      <div style="display:flex;gap:8px;flex-wrap:wrap;margin:8px 0 14px;">
        <button type="button" class="btn" id="btn-dl-add"><ha-icon icon="mdi:plus"></ha-icon> Phase hinzufügen</button>
      </div>

      <div class="sub-card">
        <label class="check-row"><input type="checkbox" id="dl-follow" ${plan.follow !== false ? "checked" : ""} /> Brennende Lichter dem Tagesverlauf nachführen (per Bewegung oder Szene „Natürliches Licht“ eingeschaltete)</label>
        <label class="field" style="max-width:260px;margin-top:8px;">Nachführen alle … Minuten
          <input type="number" id="dl-follow-min" min="1" max="60" step="1" value="${plan.follow_minutes ?? 5}" />
        </label>
        <label class="field" style="max-width:260px;margin-top:8px;">Überblendzeit beim Nachführen (Sekunden)
          <input type="number" id="dl-transition" min="0" max="300" step="5" value="${plan.transition_seconds ?? 30}" />
        </label>
      </div>

      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button type="button" class="btn btn-primary" id="btn-dl-save" ${dirty ? "" : "disabled"}><ha-icon icon="mdi:content-save"></ha-icon> Tagesplan speichern</button>
        ${dirty ? '<button type="button" class="btn" id="btn-dl-reset">Verwerfen</button>' : ""}
      </div>
    </div>`;
}

export function bindDaylightTab(panel) {
  const r = panel.shadowRoot;
  const plan = panel._dlDraft;
  if (!r || !plan) return;
  const changed = (rerender = true) => {
    panel._dlDirty = true;
    if (rerender) panel._render();
  };
  r.querySelectorAll("[data-dlp]").forEach((el) =>
    el.addEventListener("change", () => {
      const [idxText, field] = el.dataset.dlp.split("|");
      const ph = plan.phases[Number(idxText)];
      if (!ph) return;
      if (
        ["brightness_pct", "kelvin", "offset_minutes", "horizon_brightness_pct", "horizon_kelvin"].includes(
          field
        )
      ) {
        ph[field] = el.value === "" ? null : Math.round(Number(el.value));
      } else if (["not_before", "not_after", "entity_id"].includes(field)) {
        ph[field] = el.value || null;
      } else {
        ph[field] = el.value;
      }
      changed();
    })
  );
  r.querySelectorAll("[data-dlp-glide]").forEach((el) =>
    el.addEventListener("change", () => {
      const ph = plan.phases[Number(el.dataset.dlpGlide)];
      if (!ph) return;
      ph.glide = el.checked;
      changed();
    })
  );
  r.querySelectorAll("[data-dlp-del]").forEach((el) =>
    el.addEventListener("click", () => {
      if (plan.phases.length <= 1) {
        panel._showToast("Mindestens eine Phase wird gebraucht", true);
        return;
      }
      plan.phases.splice(Number(el.dataset.dlpDel), 1);
      changed();
    })
  );
  r.getElementById("btn-dl-add")?.addEventListener("click", () => {
    plan.phases.push({
      id: newPhaseId(plan.phases),
      name: "Neue Phase",
      start_type: "time",
      time: "12:00",
      offset_minutes: 0,
      not_before: null,
      not_after: null,
      entity_id: null,
      brightness_pct: 80,
      kelvin: 3500,
      glide: true,
      source: "fixed",
      horizon_brightness_pct: 80,
      horizon_kelvin: 3100,
    });
    changed();
  });
  r.getElementById("dl-follow")?.addEventListener("change", (e) => {
    plan.follow = e.target.checked;
    changed(false);
    panel._render();
  });
  r.getElementById("dl-follow-min")?.addEventListener("change", (e) => {
    plan.follow_minutes = Math.max(1, Math.min(60, Math.round(Number(e.target.value) || 5)));
    changed();
  });
  r.getElementById("dl-transition")?.addEventListener("change", (e) => {
    plan.transition_seconds = Math.max(0, Math.min(300, Number(e.target.value) || 0));
    changed();
  });
  r.getElementById("dl-test-room")?.addEventListener("change", (e) => {
    panel._dlTestRoom = e.target.value;
  });
  r.getElementById("btn-dl-reset")?.addEventListener("click", () => {
    panel._dlDraft = null;
    panel._dlDirty = false;
    panel._render();
  });
  r.getElementById("btn-dl-save")?.addEventListener("click", async () => {
    try {
      const res = await callSave(panel._hass, {
        type: "iqlight/daylight/save",
        plan,
        base: draftBase(plan),
      });
      if (res?.state) panel._state = res.state;
      panel._dlDraft = null;
      panel._dlDirty = false;
      panel._showToast("Tagesplan gespeichert");
      panel._render();
    } catch (err) {
      panel._showToast(`Speichern fehlgeschlagen: ${err?.message || err}`, true);
    }
  });
  r.querySelectorAll("[data-dlp-test]").forEach((el) =>
    el.addEventListener("click", async () => {
      const roomId = r.getElementById("dl-test-room")?.value;
      if (!roomId) return;
      if (panel._dlDirty) {
        panel._showToast("Erst speichern, dann testen", true);
        return;
      }
      try {
        const res = await panel._hass.callWS({
          type: "iqlight/daylight/preview",
          room_id: roomId,
          phase_id: el.dataset.dlpTest,
        });
        if (res?.state) panel._state = res.state;
        panel._showToast(`Test ausgeführt · ${res.result?.applied || 0} geschaltet`);
      } catch (err) {
        panel._showToast(`Test fehlgeschlagen: ${err?.message || err}`, true);
      }
    })
  );
}
