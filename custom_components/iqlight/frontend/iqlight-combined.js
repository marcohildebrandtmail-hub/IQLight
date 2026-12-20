/* IQLight 0.10.0 · combined CCT lights tab · zero dependencies */
import {
  brightnessToPercent,
  escapeHtml,
  itemSwatchColor,
} from "./iqlight-utils.js?v=0.10.0";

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
      return `<option value="${escapeHtml(l.entity_id)}" ${selectedEid === l.entity_id ? "selected" : ""}>${star}${escapeHtml(l.name)}${dim} (${escapeHtml(l.entity_id)})</option>`;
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
    <div class="section" id="cl-editor" style="border-left:4px solid #14b8a6;">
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
    ? `<div class="section" id="cl-candidates" style="border-left:4px solid #14b8a6;">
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
              <div class="card" style="border-left:3px solid #14b8a6;gap:8px;">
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
            Jede Kombi-Leuchte erscheint in Home Assistant als eigene <code>light.iqlight_…</code>-Entität mit Helligkeit &amp; Kelvin – ideal für Räume, Szenen und Modi.
          </div>
        </div>
        <button type="button" class="btn btn-primary" id="btn-cl-new"><ha-icon icon="mdi:plus"></ha-icon> Manuell anlegen</button>
      </div>
      ${
        combined.length === 0
          ? `<div class="item-meta">Noch keine Kombi-Leuchten angelegt.${candidates.length ? " Übernimm oben die automatisch erkannten Paare oder lege manuell eine an." : " Lege über „Manuell anlegen“ ein Warmweiß-/Kaltweiß-Paar an."}</div>`
          : `<div class="grid">
              ${combined
                .map((cl) => {
                  const eid = cl.entity_id || `light.iqlight_${cl.id}`;
                  const live = renderLiveSummary(hassStates[eid]);
                  return `
                  <div class="card" style="border-left:4px solid #14b8a6;gap:8px;">
                    <div class="card-head">
                      <div class="card-title-row">
                        <span class="swatch" style="width:18px;height:18px;background:${live.swatch};"></span>
                        <div>
                          <div class="card-name">${escapeHtml(cl.name)}</div>
                          <div class="item-meta">${escapeHtml(areaName(cat, cl.area_id))} · <code>${escapeHtml(eid)}</code></div>
                        </div>
                      </div>
                      <span class="badge ${live.isOn ? "badge-open" : "badge-info"}">${escapeHtml(live.text)}</span>
                    </div>
                    <div class="item-meta">
                      <b>Warm:</b> ${escapeHtml(lightName(cat, cl.warm_entity_id))}<br />
                      <b>Kalt:</b> ${escapeHtml(lightName(cat, cl.cold_entity_id))}<br />
                      <b>Bereich:</b> ${cl.min_kelvin}–${cl.max_kelvin} K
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
                    <div class="card-actions">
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
