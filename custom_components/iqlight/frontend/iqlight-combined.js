/* IQLight 0.53.0 · combined CCT lights tab · zero dependencies */
import {
  HIGH_POINT,
  LOW_POINT,
  brightnessToPercent,
  calibrationOf,
  escapeHtml,
  itemSwatchColor,
  lampPercent,
} from "./iqlight-utils.js?v=0.53.0";

const CAL_TEST_KELVINS = [2700, 3500, 4000, 5000, 6500];

/** Short text for a correction, "" if the lamp simply gets the light of the room. */
export function formatCalibrationBadge(raw) {
  const cal = calibrationOf(raw);
  const parts = [];
  if (cal.kelvin_offset !== 0) parts.push(formatOffset(cal.kelvin_offset));
  if (cal.brightness_mode === "points") {
    if (cal.brightness_low !== LOW_POINT || cal.brightness_high !== HIGH_POINT) {
      parts.push(`${cal.brightness_low}–${cal.brightness_high} %`);
    }
  } else if (cal.brightness_scale !== 100) {
    parts.push(`${cal.brightness_scale} %`);
  }
  return parts.join(" · ");
}

/** „Zweipunkt“ is set in the room, next to the test light it needs. */
function pointsNote(raw) {
  const cal = calibrationOf(raw);
  return `<div class="item-meta"><b>Helligkeit: Zweipunkt.</b> Bei ${LOW_POINT} % bekommt die Leuchte ${cal.brightness_low} %, bei ${HIGH_POINT} % ${cal.brightness_high} %. Ändern unter Räume → ⋯ → Bearbeiten → Helligkeit je Lampe angleichen.</div>`;
}

function formatOffset(val) {
  const n = Math.round(Number(val) || 0);
  return `${n > 0 ? "+" : ""}${n} K`;
}

function findMatchingRoom(rooms, eid, areaId) {
  const list = rooms || [];
  const byLight = list.find((r) => (r.lights || []).includes(eid));
  if (byLight) return byLight;
  if (areaId) return list.find((r) => r.area_id === areaId) || null;
  return null;
}

function scheduleCalPreview(panel, eid, draft) {
  if (!panel._calPreviewTimers) panel._calPreviewTimers = {};
  clearTimeout(panel._calPreviewTimers[eid]);
  panel._calPreviewTimers[eid] = setTimeout(async () => {
    try {
      await panel._hass.callWS({
        type: "iqlight/calibration/preview",
        entity_id: eid,
        test_kelvin: Number(draft.test_kelvin || 5000),
        test_brightness_pct: Number(draft.test_brightness_pct || 80),
        ...calibrationOf(draft),
      });
    } catch (err) {
      panel._showToast(`Live-Vorschau fehlgeschlagen: ${err?.message || err}`, true);
    }
  }, 160);
}

function areaName(cat, areaId) {
  if (!areaId) return "kein Bereich";
  return (cat?.areas || []).find((a) => a.area_id === areaId)?.name || areaId;
}

function lightName(cat, eid) {
  return (cat?.lights || []).find((l) => l.entity_id === eid)?.name || eid;
}

function isChannelCandidate(entry) {
  if (!entry || entry.kind === "iqlight_cct" || entry.is_group) return false;
  const modes = Array.isArray(entry.supported_color_modes) ? entry.supported_color_modes : [];
  if (!modes.length) return entry.platform === "shelly";
  const lower = modes.map((m) => String(m).toLowerCase());
  if (lower.some((m) => ["rgb", "rgbw", "rgbww", "hs", "xy", "color_temp"].includes(m))) {
    return false;
  }
  return lower.includes("brightness");
}

function channelOptionsHtml(cat, selectedEid, areaId) {
  const lights = [...(cat?.lights || [])]
    .filter((l) => l.kind !== "iqlight_cct" && !l.is_group)
    .sort((a, b) => {
      const ca = isChannelCandidate(a) ? 0 : 1;
      const cb = isChannelCandidate(b) ? 0 : 1;
      if (ca !== cb) return ca - cb;
      const aa = areaId && a.area_id === areaId ? 0 : 1;
      const bb = areaId && b.area_id === areaId ? 0 : 1;
      if (aa !== bb) return aa - bb;
      return String(a.name).localeCompare(String(b.name), "de");
    });
  const head = `<option value="">Kanal wählen…</option>`;
  const body = lights
    .map((l) => {
      const star = areaId && l.area_id === areaId ? "★ " : "";
      const dim = isChannelCandidate(l) ? "" : " [Farbe/An-Aus]";
      return `<option value="${escapeHtml(l.entity_id)}" ${selectedEid === l.entity_id ? "selected" : ""}>${star}${escapeHtml(l.name)}${l.integration ? ` · ${escapeHtml(l.integration)}` : ""}${dim} (${escapeHtml(l.entity_id)})</option>`;
    })
    .join("");
  const missing =
    selectedEid && !lights.some((l) => l.entity_id === selectedEid)
      ? `<option value="${escapeHtml(selectedEid)}" selected>${escapeHtml(selectedEid)}</option>`
      : "";
  return head + body + missing;
}

function renderLiveSummary(stateObj) {
  if (!stateObj) return { text: "Wird erstellt…", swatch: "transparent", isOn: false, briPct: 100 };
  if (stateObj.state === "unavailable" || stateObj.state === "unknown") {
    return { text: "Nicht erreichbar", swatch: "transparent", isOn: false, briPct: 100 };
  }
  if (stateObj.state !== "on") {
    return { text: "Aus", swatch: "transparent", isOn: false, briPct: 100 };
  }
  const attrs = stateObj.attributes || {};
  const pct = brightnessToPercent(attrs.brightness) ?? 100;
  const k = attrs.color_temp_kelvin;
  const swatch = itemSwatchColor({ state: "on", color_temp_kelvin: k || 3000 });
  const parts = ["An", `${pct} %`];
  if (k) parts.push(`${Math.round(Number(k))} K`);
  return { text: parts.join(" · "), swatch, isOn: true, briPct: pct };
}

function renderEditorCard(panel) {
  const ed = panel._editCombined;
  if (!ed) return "";
  const cat = panel._catalog || {};
  const isNew = !ed.id;
  return `
    <div class="section" id="cl-editor">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:12px;">
        <h2 style="margin:0;">${isNew ? "Neue Kombi-Leuchte" : `Kombi-Leuchte bearbeiten: ${escapeHtml(ed.name)}`}</h2>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary" id="btn-cl-save"><ha-icon icon="mdi:content-save"></ha-icon> Speichern</button>
          <button type="button" class="btn" id="btn-cl-cancel">Abbrechen</button>
        </div>
      </div>
      <div class="form-grid">
        <label class="field">Name der Leuchte
          <input type="text" id="cl-name" value="${escapeHtml(ed.name || "")}" placeholder="z. B. Arbeitsplatte" />
        </label>
        <label class="field">HA-Bereich
          <select id="cl-area">
            <option value="">Kein Bereich</option>
            ${(cat.areas || [])
              .map(
                (a) =>
                  `<option value="${escapeHtml(a.area_id)}" ${ed.area_id === a.area_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`
              )
              .join("")}
          </select>
        </label>
        <label class="field">Warmweiß-Kanal (WW / W)
          <select id="cl-warm">${channelOptionsHtml(cat, ed.warm_entity_id, ed.area_id)}</select>
        </label>
        <label class="field">Kaltweiß-Kanal (KW / K)
          <select id="cl-cold">${channelOptionsHtml(cat, ed.cold_entity_id, ed.area_id)}</select>
        </label>
        <label class="field">Min. Kelvin (Warmweiß)
          <input type="number" id="cl-min-k" min="1500" max="6500" step="100" value="${ed.min_kelvin ?? 2700}" />
        </label>
        <label class="field">Max. Kelvin (Kaltweiß)
          <input type="number" id="cl-max-k" min="2000" max="10000" step="100" value="${ed.max_kelvin ?? 6500}" />
        </label>
        <label class="field">Kanal-Mischung
          <select id="cl-mix">
            <option value="max" ${(ed.mix_mode || "max") === "max" ? "selected" : ""}>Volle Helligkeit (Mitte: beide Kanäle voll)</option>
            <option value="constant" ${ed.mix_mode === "constant" ? "selected" : ""}>Konstante Leistung (Mitte: beide Kanäle halb)</option>
          </select>
          <span class="item-meta">Volle Helligkeit: 90 % bei 4600 K = 90 % Warm + 90 % Kalt</span>
        </label>
        <label class="field">Farbtemperatur-Korrektur (<span id="cl-k-off-val">${formatOffset(ed.kelvin_offset || 0)}</span>)
          <input type="range" class="cal-range" id="cl-k-off" min="-1500" max="1500" step="50" value="${ed.kelvin_offset ?? 0}" />
          <span class="item-meta">− wärmer · + kälter</span>
        </label>
        ${ed.brightness_mode === "points" ? pointsNote(ed) : `<label class="field">Helligkeits-Faktor (<span id="cl-b-scale-val">${ed.brightness_scale ?? 100} %</span>)
          <input type="range" class="cal-range" id="cl-b-scale" min="25" max="200" step="5" value="${ed.brightness_scale ?? 100}" />
          <span class="item-meta">100 % = unverändert</span>
        </label>`}
      </div>
      <label class="check-row" style="margin-top:10px;">
        <input type="checkbox" id="cl-replace" ${panel._clReplaceInRooms !== false ? "checked" : ""} />
        Einzelkanäle in passenden Räumen automatisch durch diese Kombi-Leuchte ersetzen
      </label>
    </div>`;
}

export function renderCombinedTab(panel) {
  const st = panel._state || {};
  const cat = panel._catalog || {};
  const candidates = cat.combined_candidates || [];
  const combined = st.combined_lights || [];
  const hassStates = panel._hass?.states || {};
  const replaceChecked = panel._clReplaceInRooms !== false;

  const editorHtml = renderEditorCard(panel);

  const candidatesHtml = candidates.length
    ? `<div class="section" id="cl-candidates">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
          <div>
            <h2 style="margin:0;">Automatisch erkannte Kombi-Leuchten (${candidates.length})</h2>
            <div class="item-meta" style="margin-top:3px;">
              Aus deinen Shelly-/Einzelkanal-Leuchten wurden passende Warmweiß- &amp; Kaltweiß-Paare erkannt. Mit einem Klick entsteht daraus eine normale Leuchte mit Helligkeit &amp; Kelvin.
            </div>
          </div>
          <button type="button" class="btn btn-primary" id="btn-cl-adopt-all">
            <ha-icon icon="mdi:auto-fix"></ha-icon> Alle ${candidates.length} übernehmen
          </button>
        </div>
        <label class="check-row" style="margin-bottom:10px;">
          <input type="checkbox" id="cl-replace-top" ${replaceChecked ? "checked" : ""} />
          Einzelkanäle in passenden Räumen automatisch ersetzen
        </label>
        <div class="grid">
          ${candidates
            .map(
              (c, idx) => `
              <div class="card">
                <div class="card-head">
                  <div>
                    <div class="card-name">${escapeHtml(c.name)}</div>
                    <div class="item-meta">${escapeHtml(areaName(cat, c.area_id))} · ${escapeHtml(c.reason || "Erkannt")}</div>
                  </div>
                  <span class="kind-tag" style="--kc:#14b8a6">Neu</span>
                </div>
                <div class="item-meta">
                  <b>Warm:</b> ${escapeHtml(c.warm_name || c.warm_entity_id)}<br />
                  <b>Kalt:</b> ${escapeHtml(c.cold_name || c.cold_entity_id)}
                </div>
                <div class="card-actions">
                  <button type="button" class="btn btn-sm btn-primary" data-cl-adopt="${idx}"><ha-icon icon="mdi:plus"></ha-icon> Übernehmen</button>
                  <button type="button" class="btn btn-sm" data-cl-prefill="${idx}"><ha-icon icon="mdi:pencil-outline"></ha-icon> Anpassen</button>
                </div>
              </div>`
            )
            .join("")}
        </div>
      </div>`
    : "";

  const listHtml = `
    <div class="section">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <div>
          <h2 style="margin:0;">Deine Kombi-Leuchten (${combined.length})</h2>
          <div class="item-meta" style="margin-top:2px;">
            Steuere zwei Kanäle für Warm- und Kaltweiß gemeinsam über Helligkeit und Farbtemperatur.
          </div>
        </div>
        <button type="button" class="btn btn-primary" id="btn-cl-new"><ha-icon icon="mdi:plus"></ha-icon> Manuell anlegen</button>
      </div>
      ${
        combined.length === 0
          ? `<div class="empty-state">
              <ha-icon icon="mdi:lightbulb-multiple-outline"></ha-icon>
              <strong>Noch keine Kombi-Leuchten</strong>
              ${candidates.length ? "Übernimm ein erkanntes Paar oder lege selbst eines an." : "Wähle „Manuell anlegen“, um zwei Lichtkanäle zu verbinden."}
            </div>`
          : `<div class="grid">
              ${combined
                .map((cl) => {
                  const eid = cl.entity_id || `light.iqlight_${cl.id}`;
                  const live = renderLiveSummary(hassStates[eid]);
                  const calBadge = formatCalibrationBadge(cl);
                  const draft = panel._calDrafts?.[eid];
                  const calOpen = Boolean(draft?.open);
                  const matchRoom = findMatchingRoom(st.rooms, eid, cl.area_id);
                  const testK = Number(draft?.test_kelvin || 5000);
                  const effK = Math.max(
                    cl.min_kelvin || 2700,
                    Math.min(cl.max_kelvin || 6500, testK + Math.round(Number(draft?.kelvin_offset || 0)))
                  );
                  const effBri = lampPercent(draft, Number(draft?.test_brightness_pct || 80));
                  return `
                  <div class="card">
                    <div class="card-head">
                      <div class="card-title-row">
                        <span class="swatch" style="width:18px;height:18px;background:${live.swatch};"></span>
                        <div>
                          ${
                            panel._clRename === cl.id
                              ? `<form class="cl-rename" data-cl-rename-form="${escapeHtml(cl.id)}">
                                  <input type="text" id="cl-rename-input" value="${escapeHtml(cl.name)}" aria-label="Name der Kombi-Leuchte" maxlength="80" />
                                  <button type="submit" class="btn btn-sm btn-primary" title="Name speichern"><ha-icon icon="mdi:check"></ha-icon></button>
                                  <button type="button" class="btn btn-sm" data-cl-rename-cancel title="Abbrechen"><ha-icon icon="mdi:close"></ha-icon></button>
                                </form>`
                              : `<div class="card-name cl-name-row">${escapeHtml(cl.name)}
                                  <button type="button" class="icon-btn cl-rename-btn" data-cl-rename="${escapeHtml(cl.id)}" title="Umbenennen" aria-label="${escapeHtml(cl.name)} umbenennen"><ha-icon icon="mdi:pencil-outline"></ha-icon></button>
                                </div>`
                          }
                          <div class="item-meta">${escapeHtml(areaName(cat, cl.area_id))} · <code>${escapeHtml(eid)}</code></div>
                        </div>
                      </div>
                      <div style="display:flex;gap:4px;flex-wrap:wrap;justify-content:flex-end;">
                        ${(() => {
                          const inRooms = roomsWithLight(st.rooms, eid);
                          return inRooms.length
                            ? `<span class="badge badge-open" title="IQLight-Raum"><ha-icon icon="mdi:floor-plan" style="--mdc-icon-size:14px;"></ha-icon> ${escapeHtml(inRooms.map((rm) => rm.name).join(", "))}</span>`
                            : '<span class="badge badge-lock" title="Noch in keinem IQLight-Raum unter „Lichter“ eingetragen">Keinem Raum zugeordnet</span>';
                        })()}
                        ${calBadge ? `<span class="badge badge-info">${escapeHtml(calBadge)}</span>` : ""}
                        <span class="badge ${live.isOn ? "badge-open" : "badge-info"}">${escapeHtml(live.text)}</span>
                      </div>
                    </div>
                    <div class="item-meta">
                      <b>Warm:</b> ${escapeHtml(lightName(cat, cl.warm_entity_id))}<br />
                      <b>Kalt:</b> ${escapeHtml(lightName(cat, cl.cold_entity_id))}<br />
                      <b>Bereich:</b> ${cl.min_kelvin}–${cl.max_kelvin} K · ${cl.mix_mode === "constant" ? "konstante Leistung" : "volle Helligkeit"}
                    </div>
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding-top:4px;border-top:1px solid var(--divider-color, rgba(255,255,255,0.08));">
                      <button type="button" class="btn btn-sm" data-cl-toggle="${escapeHtml(eid)}" data-on="${live.isOn ? "1" : "0"}">${live.isOn ? "Aus" : "An"}</button>
                      <input type="number" min="1" max="100" value="${live.briPct}" style="width:66px;" title="Live-Helligkeit %" data-cl-bri="${escapeHtml(eid)}" />
                      <span class="kelvin-btns">
                        <button type="button" class="btn btn-sm" data-cl-kelvin="${escapeHtml(eid)}|${cl.min_kelvin || 2700}" title="Warmweiß">W</button>
                        <button type="button" class="btn btn-sm" data-cl-kelvin="${escapeHtml(eid)}|${Math.round(((cl.min_kelvin || 2700) + (cl.max_kelvin || 6500)) / 2)}" title="Neutralweiß">N</button>
                        <button type="button" class="btn btn-sm" data-cl-kelvin="${escapeHtml(eid)}|${cl.max_kelvin || 6500}" title="Kaltweiß">K</button>
                      </span>
                    </div>
                    ${
                      calOpen
                        ? `<div class="cal-box" data-cal-box="${escapeHtml(eid)}">
                            <div class="cal-head">
                              <span><ha-icon icon="mdi:tune-variant" style="--mdc-icon-size:15px;"></ha-icon> Korrektur &amp; Live-Abgleich</span>
                              <button type="button" class="btn btn-sm" data-cal-close="${escapeHtml(eid)}">Schließen</button>
                            </div>
                            <div class="filter-row" style="margin-bottom:0;">
                              ${CAL_TEST_KELVINS.map(
                                (k) =>
                                  `<button type="button" class="chip chip-sm ${testK === k ? "selected" : ""}" data-cal-testk="${escapeHtml(eid)}|${k}">${k} K</button>`
                              ).join("")}
                            </div>
                            ${
                              matchRoom
                                ? `<button type="button" class="btn btn-sm" data-cal-room-test="${escapeHtml(matchRoom.id)}|${testK}"><ha-icon icon="mdi:compare"></ha-icon> Raum „${escapeHtml(matchRoom.name)}“ auf ${testK} K</button>`
                                : ""
                            }
                            <div class="cal-slider-row">
                              <span>Kelvin (−/+)</span>
                              <input type="range" class="cal-range" min="-1500" max="1500" step="50" value="${draft.kelvin_offset ?? 0}" data-cal-koff="${escapeHtml(eid)}" />
                              <span class="cal-val" data-cal-koff-val="${escapeHtml(eid)}">${formatOffset(draft.kelvin_offset || 0)}</span>
                            </div>
                            ${draft.brightness_mode === "points" ? pointsNote(draft) : `<div class="cal-slider-row">
                              <span>Helligkeit</span>
                              <input type="range" class="cal-range" min="25" max="200" step="5" value="${draft.brightness_scale ?? 100}" data-cal-bscale="${escapeHtml(eid)}" />
                              <span class="cal-val" data-cal-bscale-val="${escapeHtml(eid)}">${draft.brightness_scale ?? 100} %</span>
                            </div>`}
                            <div class="item-meta" data-cal-eff="${escapeHtml(eid)}">Test ${testK} K / ${draft.test_brightness_pct || 80} % → gesendet: <b>${effK} K</b> · <b>${effBri} %</b> (− wärmer, + kälter)</div>
                            <div class="card-actions">
                              <button type="button" class="btn btn-sm btn-primary" data-cal-save="${escapeHtml(eid)}"><ha-icon icon="mdi:content-save"></ha-icon> Korrektur speichern</button>
                              <button type="button" class="btn btn-sm" data-cal-reset="${escapeHtml(eid)}">Zurücksetzen</button>
                            </div>
                          </div>`
                        : ""
                    }
                    <div class="card-actions">
                      <button type="button" class="btn btn-sm ${calOpen ? "btn-primary" : ""}" data-cl-cal="${escapeHtml(eid)}"><ha-icon icon="mdi:tune-variant"></ha-icon> Korrektur</button>
                      <button type="button" class="btn btn-sm" data-cl-edit="${escapeHtml(cl.id)}"><ha-icon icon="mdi:pencil-outline"></ha-icon> Bearbeiten</button>
                      <button type="button" class="btn btn-sm btn-danger" data-cl-del="${escapeHtml(cl.id)}"><ha-icon icon="mdi:delete-outline"></ha-icon></button>
                    </div>
                  </div>`;
                })
                .join("")}
            </div>`
      }
    </div>`;

  return `${editorHtml}${candidatesHtml}${listHtml}`;
}

/** IQLight rooms that list `eid` among their lights (in room order). */
export function roomsWithLight(rooms, eid) {
  return (rooms || []).filter((room) => (room.lights || []).includes(eid));
}

export function bindCombinedTab(panel) {
  const r = panel.shadowRoot;
  const refreshCatalog = async () => {
    try {
      panel._catalog = await panel._hass.callWS({ type: "iqlight/catalog" });
    } catch {
      // Ignore refresh error; state push still reflects saved items.
    }
  };
  const call = async (msg, okText) => {
    try {
      const res = await panel._hass.callWS(msg);
      if (res?.state) panel._state = res.state;
      await refreshCatalog();
      if (okText) panel._showToast(okText);
      else panel._render();
      return res;
    } catch (err) {
      panel._showToast(`Fehler: ${err?.message || err}`, true);
      return null;
    }
  };

  r.querySelectorAll("[data-cl-rename]").forEach((el) =>
    el.addEventListener("click", () => {
      panel._clRename = el.dataset.clRename;
      panel._render();
      const input = panel.shadowRoot.getElementById("cl-rename-input");
      input?.focus();
      input?.select();
    })
  );
  r.querySelector("[data-cl-rename-cancel]")?.addEventListener("click", () => {
    panel._clRename = null;
    panel._render();
  });
  r.getElementById("cl-rename-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      panel._clRename = null;
      panel._render();
    }
  });
  r.querySelector("[data-cl-rename-form]")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const cl = (panel._state?.combined_lights || []).find((x) => x.id === e.currentTarget.dataset.clRenameForm);
    const name = String(r.getElementById("cl-rename-input")?.value || "").trim();
    if (!cl) return;
    if (!name) {
      panel._showToast("Bitte einen Namen eingeben", true);
      return;
    }
    if (name === cl.name) {
      panel._clRename = null;
      panel._render();
      return;
    }
    const res = await call({ type: "iqlight/combined_light/save", light: { ...cl, name }, replace_in_rooms: false }, null);
    if (res) {
      panel._clRename = null;
      panel._showToast(`Umbenannt in „${res.light.name}“`);
    }
  });

  r.getElementById("cl-replace-top")?.addEventListener("change", (e) => {
    panel._clReplaceInRooms = e.target.checked;
  });

  r.getElementById("btn-cl-adopt-all")?.addEventListener("click", async () => {
    const candidates = panel._catalog?.combined_candidates || [];
    if (!candidates.length) return;
    const res = await call(
      {
        type: "iqlight/combined_light/adopt_all",
        candidates,
        replace_in_rooms: panel._clReplaceInRooms !== false,
      },
      null
    );
    if (res) {
      const count = (res.created || []).length;
      const roomNote = (res.rooms_updated || []).length
        ? ` · ${res.rooms_updated.length} Räume aktualisiert`
        : "";
      panel._showToast(`${count} Kombi-Leuchten angelegt${roomNote}`);
    }
  });

  r.querySelectorAll("[data-cl-adopt]").forEach((el) =>
    el.addEventListener("click", async () => {
      const c = (panel._catalog?.combined_candidates || [])[Number(el.dataset.clAdopt)];
      if (!c) return;
      const res = await call(
        {
          type: "iqlight/combined_light/save",
          light: {
            name: c.name,
            warm_entity_id: c.warm_entity_id,
            cold_entity_id: c.cold_entity_id,
            min_kelvin: c.min_kelvin || 2700,
            max_kelvin: c.max_kelvin || 6500,
            area_id: c.area_id || null,
          },
          replace_in_rooms: panel._clReplaceInRooms !== false,
        },
        null
      );
      if (res) {
        const roomNote = (res.rooms_updated || []).length ? " · im Raum ersetzt" : "";
        panel._showToast(`Kombi-Leuchte „${res.light.name}“ angelegt${roomNote}`);
      }
    })
  );

  r.querySelectorAll("[data-cl-prefill]").forEach((el) =>
    el.addEventListener("click", () => {
      const c = (panel._catalog?.combined_candidates || [])[Number(el.dataset.clPrefill)];
      if (!c) return;
      panel._editCombined = {
        id: "",
        name: c.name,
        warm_entity_id: c.warm_entity_id,
        cold_entity_id: c.cold_entity_id,
        min_kelvin: c.min_kelvin || 2700,
        max_kelvin: c.max_kelvin || 6500,
        area_id: c.area_id || null,
        kelvin_offset: 0,
        brightness_scale: 100,
      };
      panel._scrollTo = "#cl-editor";
      panel._render();
    })
  );

  r.getElementById("btn-cl-new")?.addEventListener("click", () => {
    panel._editCombined = {
      id: "",
      name: "",
      warm_entity_id: "",
      cold_entity_id: "",
      min_kelvin: 2700,
      max_kelvin: 6500,
      area_id: null,
      kelvin_offset: 0,
      brightness_scale: 100,
    };
    panel._scrollTo = "#cl-editor";
    panel._render();
  });

  r.querySelectorAll("[data-cl-edit]").forEach((el) =>
    el.addEventListener("click", () => {
      const cl = (panel._state?.combined_lights || []).find((x) => x.id === el.dataset.clEdit);
      if (!cl) return;
      panel._editCombined = JSON.parse(JSON.stringify(cl));
      panel._scrollTo = "#cl-editor";
      panel._render();
    })
  );

  r.querySelectorAll("[data-cl-del]").forEach((el) =>
    el.addEventListener("click", () => {
      const cl = (panel._state?.combined_lights || []).find((x) => x.id === el.dataset.clDel);
      if (
        !cl ||
        !window.confirm(`Kombi-Leuchte „${cl.name}“ löschen? Die Einzelkanäle bleiben erhalten.`)
      ) {
        return;
      }
      if (panel._editCombined?.id === cl.id) panel._editCombined = null;
      call(
        { type: "iqlight/combined_light/delete", light_id: cl.id },
        `Kombi-Leuchte „${cl.name}“ gelöscht`
      );
    })
  );

  // Live test controls
  r.querySelectorAll("[data-cl-toggle]").forEach((el) =>
    el.addEventListener("click", async () => {
      const eid = el.dataset.clToggle;
      const isOn = el.dataset.on === "1";
      try {
        await panel._hass.callService("light", isOn ? "turn_off" : "turn_on", { entity_id: eid });
        setTimeout(() => panel._render(), 350);
      } catch (err) {
        panel._showToast(`Schalten fehlgeschlagen: ${err?.message || err}`, true);
      }
    })
  );
  r.querySelectorAll("[data-cl-bri]").forEach((el) =>
    el.addEventListener("change", async () => {
      const eid = el.dataset.clBri;
      const pct = Math.max(1, Math.min(100, Math.round(Number(el.value || 100))));
      try {
        await panel._hass.callService("light", "turn_on", {
          entity_id: eid,
          brightness_pct: pct,
        });
        setTimeout(() => panel._render(), 350);
      } catch (err) {
        panel._showToast(`Helligkeit fehlgeschlagen: ${err?.message || err}`, true);
      }
    })
  );
  r.querySelectorAll("[data-cl-kelvin]").forEach((el) =>
    el.addEventListener("click", async () => {
      const [eid, kelvinStr] = el.dataset.clKelvin.split("|");
      try {
        await panel._hass.callService("light", "turn_on", {
          entity_id: eid,
          color_temp_kelvin: Number(kelvinStr),
        });
        setTimeout(() => panel._render(), 350);
      } catch (err) {
        panel._showToast(`Kelvin fehlgeschlagen: ${err?.message || err}`, true);
      }
    })
  );

  // Inline calibration & live preview controls
  const findClByEid = (eid) =>
    (panel._state?.combined_lights || []).find(
      (x) => (x.entity_id || `light.iqlight_${x.id}`) === eid
    );
  const updateCalReadout = (eid, draft, cl) => {
    const kVal = r.querySelector(`[data-cal-koff-val="${CSS.escape(eid)}"]`);
    if (kVal) kVal.textContent = formatOffset(draft.kelvin_offset);
    const bVal = r.querySelector(`[data-cal-bscale-val="${CSS.escape(eid)}"]`);
    if (bVal) bVal.textContent = `${draft.brightness_scale} %`;
    const eff = r.querySelector(`[data-cal-eff="${CSS.escape(eid)}"]`);
    if (eff) {
      const testK = Number(draft.test_kelvin || 5000);
      const effK = Math.max(
        cl?.min_kelvin || 2700,
        Math.min(cl?.max_kelvin || 6500, testK + Math.round(Number(draft.kelvin_offset || 0)))
      );
      const effBri = lampPercent(draft, Number(draft.test_brightness_pct || 80));
      eff.innerHTML = `Test ${testK} K / ${draft.test_brightness_pct || 80} % → gesendet: <b>${effK} K</b> · <b>${effBri} %</b> (− wärmer, + kälter)`;
    }
  };
  r.querySelectorAll("[data-cl-cal]").forEach((el) =>
    el.addEventListener("click", () => {
      const eid = el.dataset.clCal;
      if (!panel._calDrafts) panel._calDrafts = {};
      if (panel._calDrafts[eid]?.open) {
        delete panel._calDrafts[eid];
      } else {
        const cl = findClByEid(eid);
        panel._calDrafts[eid] = {
          ...calibrationOf(cl),
          test_kelvin: panel._calDrafts[eid]?.test_kelvin || 5000,
          test_brightness_pct: panel._calDrafts[eid]?.test_brightness_pct || 80,
          open: true,
        };
      }
      panel._render();
    })
  );
  r.querySelectorAll("[data-cal-close]").forEach((el) =>
    el.addEventListener("click", () => {
      delete panel._calDrafts?.[el.dataset.calClose];
      panel._render();
    })
  );
  r.querySelectorAll("[data-cal-testk]").forEach((el) =>
    el.addEventListener("click", () => {
      const [eid, kStr] = el.dataset.calTestk.split("|");
      const draft = panel._calDrafts?.[eid];
      if (!draft) return;
      draft.test_kelvin = Number(kStr);
      scheduleCalPreview(panel, eid, draft);
      panel._render();
    })
  );
  r.querySelectorAll("[data-cal-room-test]").forEach((el) =>
    el.addEventListener("click", async () => {
      const [roomId, kStr] = el.dataset.calRoomTest.split("|");
      try {
        const res = await panel._hass.callWS({
          type: "iqlight/room/test_kelvin",
          room_id: roomId,
          kelvin: Number(kStr),
          brightness_pct: 80,
        });
        const errNote = (res?.errors || []).length ? ` (${res.errors.length} Fehler)` : "";
        panel._showToast(`${res?.applied || 0} Lichter auf ${kStr} K gesetzt${errNote}`);
      } catch (err) {
        panel._showToast(`Raum-Test fehlgeschlagen: ${err?.message || err}`, true);
      }
    })
  );
  r.querySelectorAll("[data-cal-koff]").forEach((el) =>
    el.addEventListener("input", (e) => {
      const eid = el.dataset.calKoff;
      const draft = panel._calDrafts?.[eid];
      if (!draft) return;
      draft.kelvin_offset = Math.round(Number(e.target.value || 0));
      updateCalReadout(eid, draft, findClByEid(eid));
      scheduleCalPreview(panel, eid, draft);
    })
  );
  r.querySelectorAll("[data-cal-bscale]").forEach((el) =>
    el.addEventListener("input", (e) => {
      const eid = el.dataset.calBscale;
      const draft = panel._calDrafts?.[eid];
      if (!draft) return;
      draft.brightness_scale = Math.round(Number(e.target.value ?? 100));
      updateCalReadout(eid, draft, findClByEid(eid));
      scheduleCalPreview(panel, eid, draft);
    })
  );
  r.querySelectorAll("[data-cal-save]").forEach((el) =>
    el.addEventListener("click", async () => {
      const eid = el.dataset.calSave;
      const draft = panel._calDrafts?.[eid];
      if (!draft) return;
      clearTimeout(panel._calPreviewTimers?.[eid]);
      const res = await call(
        {
          type: "iqlight/calibration/save",
          entity_id: eid,
          ...calibrationOf(draft),
        },
        null
      );
      if (res) {
        delete panel._calDrafts[eid];
        panel._showToast(`Korrektur für „${findClByEid(eid)?.name || eid}“ gespeichert`);
      }
    })
  );
  r.querySelectorAll("[data-cal-reset]").forEach((el) =>
    el.addEventListener("click", async () => {
      const eid = el.dataset.calReset;
      clearTimeout(panel._calPreviewTimers?.[eid]);
      const testK = panel._calDrafts?.[eid]?.test_kelvin || 5000;
      const res = await call(
        {
          type: "iqlight/calibration/save",
          entity_id: eid,
          ...calibrationOf(),
        },
        null
      );
      if (res) {
        scheduleCalPreview(panel, eid, {
          test_kelvin: testK,
          test_brightness_pct: 80,
        });
        delete panel._calDrafts[eid];
        panel._showToast(`Korrektur für „${findClByEid(eid)?.name || eid}“ zurückgesetzt`);
      }
    })
  );

  const ed = panel._editCombined;
  if (!ed) return;
  r.getElementById("cl-name")?.addEventListener("input", (e) => {
    ed.name = e.target.value;
  });
  r.getElementById("cl-area")?.addEventListener("change", (e) => {
    ed.area_id = e.target.value || null;
    panel._render();
  });
  r.getElementById("cl-warm")?.addEventListener("change", (e) => {
    ed.warm_entity_id = e.target.value;
  });
  r.getElementById("cl-cold")?.addEventListener("change", (e) => {
    ed.cold_entity_id = e.target.value;
  });
  r.getElementById("cl-min-k")?.addEventListener("input", (e) => {
    ed.min_kelvin = Number(e.target.value || 2700);
  });
  r.getElementById("cl-max-k")?.addEventListener("input", (e) => {
    ed.max_kelvin = Number(e.target.value || 6500);
  });
  r.getElementById("cl-mix")?.addEventListener("change", (e) => {
    ed.mix_mode = e.target.value === "constant" ? "constant" : "max";
  });
  r.getElementById("cl-k-off")?.addEventListener("input", (e) => {
    ed.kelvin_offset = Math.round(Number(e.target.value || 0));
    const lbl = r.getElementById("cl-k-off-val");
    if (lbl) lbl.textContent = formatOffset(ed.kelvin_offset);
  });
  r.getElementById("cl-b-scale")?.addEventListener("input", (e) => {
    ed.brightness_scale = Math.round(Number(e.target.value ?? 100));
    const lbl = r.getElementById("cl-b-scale-val");
    if (lbl) lbl.textContent = `${ed.brightness_scale} %`;
  });
  r.getElementById("cl-replace")?.addEventListener("change", (e) => {
    panel._clReplaceInRooms = e.target.checked;
  });
  r.getElementById("btn-cl-cancel")?.addEventListener("click", () => {
    panel._editCombined = null;
    panel._render();
  });
  r.getElementById("btn-cl-save")?.addEventListener("click", async () => {
    if (!String(ed.name || "").trim()) {
      panel._showToast("Bitte einen Namen eingeben", true);
      return;
    }
    if (!ed.warm_entity_id || !ed.cold_entity_id) {
      panel._showToast("Bitte Warmweiß- und Kaltweiß-Kanal wählen", true);
      return;
    }
    const res = await call(
      {
        type: "iqlight/combined_light/save",
        light: ed,
        replace_in_rooms: panel._clReplaceInRooms !== false,
      },
      null
    );
    if (res) {
      const roomNote = (res.rooms_updated || []).length
        ? ` · ${res.rooms_updated.length} Raum aktualisiert`
        : "";
      panel._editCombined = null;
      panel._showToast(`Kombi-Leuchte „${res.light.name}“ gespeichert${roomNote}`);
    }
  });
}
