/* IQLight · rooms tab and per-mode room rules · zero dependencies */
import {
  brightnessToPercent,
  escapeHtml,
  formatTimestamp,
  itemSummary,
  itemSwatchColor,
  percentToBrightness,
} from "./iqlight-utils.js?v=0.2.0";

export const SWITCH_ACTIONS = [
  ["ignore", "Nichts tun (Schalter gesperrt)"],
  ["toggle", "An / Aus umschalten"],
  ["bright", "Hell schalten (nochmal drücken = aus)"],
  ["scene", "Szene schalten (nochmal drücken = aus)"],
  ["restore", "Licht des Modus wiederherstellen"],
];

export const WINDOW_ACTIONS = [
  ["normal", "Keine Auswirkung"],
  ["block_motion", "Bewegungsmelder ignorieren"],
  ["lights_off", "Licht ausschalten"],
];

export const ACTIVATE_ACTIONS = [
  ["keep", "Nichts ändern"],
  ["off", "Licht ausschalten"],
  ["scene", "Szene aktivieren"],
  ["items", "Feste Lichtstimmung"],
];

export const ROOM_ICONS = [
  "mdi:sofa-outline",
  "mdi:silverware-fork-knife",
  "mdi:bed-outline",
  "mdi:shower",
  "mdi:desk",
  "mdi:door",
  "mdi:stairs",
  "mdi:human-child",
  "mdi:garage-variant",
  "mdi:flower-outline",
  "mdi:balcony",
  "mdi:washing-machine",
];

export const ROOM_SLOTS = [
  {
    key: "lights",
    label: "Lichter",
    hint: "Hue-Gruppen, Einzellampen, WLED, Shelly …",
    icon: "mdi:lightbulb-outline",
  },
  {
    key: "switches",
    label: "Lichtschalter / Taster",
    hint: "Hue-Dimmer, Taster, Zigbee-Aktionen …",
    icon: "mdi:light-switch",
  },
  {
    key: "motion_sensors",
    label: "Bewegungsmelder",
    hint: "Bewegung, Präsenz, Belegung",
    icon: "mdi:motion-sensor",
  },
  {
    key: "windows",
    label: "Fenster / Türen",
    hint: "Kontakte, die das Verhalten ändern können",
    icon: "mdi:window-open-variant",
  },
];

export const DEFAULT_BEHAVIOR = {
  motion_enabled: true,
  motion_off_minutes: 5,
  motion_max_lux: null,
  switch_action: "bright",
  switch_brightness_pct: 100,
  switch_pause_minutes: 10,
  window_action: "normal",
};

export const ROOM_STATUS = {
  motion: { label: "Bewegungsmelder aktiv", cls: "badge-open", icon: "mdi:motion-sensor" },
  paused: { label: "Pausiert", cls: "badge-lock", icon: "mdi:pause-circle-outline" },
  window: { label: "Fenster offen", cls: "badge-lock", icon: "mdi:window-open-variant" },
  manual: { label: "Modus-Licht", cls: "badge-info", icon: "mdi:palette-outline" },
};

const LABEL_CSS = "font-size:12px;font-weight:600;margin-bottom:6px;";

/** Options for one room slot: catalog entries, entities in the room's area first. */
export function slotOptions(catalog, slot, areaId) {
  const cat = catalog || {};
  let list;
  if (slot === "lights") list = [...(cat.lights || []), ...(cat.switches || [])];
  else if (slot === "switches") list = cat.buttons || [];
  else if (slot === "motion_sensors") list = cat.motion || [];
  else if (slot === "windows") list = cat.windows || [];
  else if (slot === "lux_sensor") list = cat.lux || [];
  else list = [];
  const seen = new Set();
  const out = [];
  for (const e of list) {
    if (seen.has(e.entity_id)) continue;
    seen.add(e.entity_id);
    out.push(e);
  }
  return out.sort((a, b) => {
    const aa = areaId && a.area_id === areaId ? 0 : 1;
    const bb = areaId && b.area_id === areaId ? 0 : 1;
    if (aa !== bb) return aa - bb;
    const as = a.secondary ? 1 : 0;
    const bs = b.secondary ? 1 : 0;
    if (as !== bs) return as - bs;
    return String(a.name).localeCompare(String(b.name), "de");
  });
}

/** Fill a room's entity slots from a Home Assistant area (keeps existing entries). */
export function fillRoomFromArea(room, catalog, areaId) {
  const next = { ...room, area_id: areaId };
  for (const slot of ["lights", "switches", "motion_sensors", "windows"]) {
    const current = new Set(next[slot] || []);
    for (const e of slotOptions(catalog, slot, areaId)) {
      if (e.area_id !== areaId || e.secondary) continue;
      current.add(e.entity_id);
    }
    next[slot] = Array.from(current);
  }
  const groups = (catalog?.lights || []).filter((l) => l.area_id === areaId && l.is_group);
  if (groups.length) {
    const singles = new Set(
      (catalog?.lights || [])
        .filter((l) => l.area_id === areaId && !l.is_group)
        .map((l) => l.entity_id)
    );
    next.lights = next.lights.filter((eid) => !singles.has(eid) || (room.lights || []).includes(eid));
  }
  if (!next.lux_sensor) {
    const lux = (catalog?.lux || []).find((l) => l.area_id === areaId);
    if (lux) next.lux_sensor = lux.entity_id;
  }
  return next;
}

export function emptyRoomSettings(defaults) {
  return {
    use_defaults: true,
    behavior: { ...DEFAULT_BEHAVIOR, ...(defaults || {}) },
    on_activate: "keep",
    activate_scene: null,
    items: [],
    motion_scene: null,
    switch_scene: null,
    sensor_overrides: {},
  };
}

/** Short German sentence describing what a mode does in a room. */
export function behaviorSummary(behavior) {
  const b = { ...DEFAULT_BEHAVIOR, ...(behavior || {}) };
  const parts = [];
  if (b.motion_enabled) {
    parts.push(
      b.motion_off_minutes > 0
        ? `Bewegung an (aus nach ${b.motion_off_minutes} min)`
        : "Bewegung an (bleibt an)"
    );
  } else {
    parts.push("Bewegung aus");
  }
  const sw = SWITCH_ACTIONS.find(([k]) => k === b.switch_action);
  parts.push(`Schalter: ${sw ? sw[1].split(" (")[0] : b.switch_action}`);
  if (b.motion_enabled && b.switch_action !== "ignore" && b.switch_pause_minutes > 0) {
    parts.push(`Pause ${b.switch_pause_minutes} min`);
  }
  if (b.window_action !== "normal") {
    const w = WINDOW_ACTIONS.find(([k]) => k === b.window_action);
    parts.push(`Fenster: ${w ? w[1] : b.window_action}`);
  }
  return parts.join(" · ");
}

function nameOf(catalog, eid) {
  const cat = catalog || {};
  for (const key of ["lights", "switches", "buttons", "motion", "windows", "lux", "scenes"]) {
    const hit = (cat[key] || []).find((e) => e.entity_id === eid);
    if (hit) return hit.name;
  }
  return eid;
}

function options(list, value) {
  return list
    .map(([k, label]) => `<option value="${k}" ${value === k ? "selected" : ""}>${escapeHtml(label)}</option>`)
    .join("");
}

function sceneSelect(attr, catalog, areaId, value, emptyLabel) {
  const scenes = slotOptionsScenes(catalog, areaId);
  return `<select ${attr}>
    <option value="">${escapeHtml(emptyLabel)}</option>
    ${scenes
      .map(
        (s) =>
          `<option value="${escapeHtml(s.entity_id)}" ${value === s.entity_id ? "selected" : ""}>${escapeHtml(s.name)}</option>`
      )
      .join("")}
    ${
      value && !scenes.some((s) => s.entity_id === value)
        ? `<option value="${escapeHtml(value)}" selected>${escapeHtml(value)}</option>`
        : ""
    }
  </select>`;
}

function slotOptionsScenes(catalog, areaId) {
  return [...(catalog?.scenes || [])].sort((a, b) => {
    const aa = areaId && a.area_id === areaId ? 0 : 1;
    const bb = areaId && b.area_id === areaId ? 0 : 1;
    if (aa !== bb) return aa - bb;
    return String(a.name).localeCompare(String(b.name), "de");
  });
}

/* ------------------------------------------------------------------ rooms tab */

export function renderRoomsTab(panel) {
  const st = panel._state;
  const rooms = st.rooms || [];
  const status = st.room_status || {};
  const cat = panel._catalog || {};
  const areaName = (id) => (cat.areas || []).find((a) => a.area_id === id)?.name;

  const editor = panel._editRoom ? renderRoomEditor(panel) : "";
  const unusedAreas = (cat.areas || []).filter((a) => !rooms.some((r) => r.area_id === a.area_id));

  return `
    ${editor}
    <div class="section">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">
        <h2 style="margin:0;">Räume (${rooms.length})</h2>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          ${
            unusedAreas.length
              ? `<button class="btn" id="btn-room-import"><ha-icon icon="mdi:home-import-outline"></ha-icon> Aus HA-Bereichen anlegen (${unusedAreas.length})</button>`
              : ""
          }
          <button class="btn btn-primary" id="btn-room-new"><ha-icon icon="mdi:plus"></ha-icon> Raum hinzufügen</button>
        </div>
      </div>
      <div class="item-meta" style="margin-top:6px;">
        Jeder Raum bündelt Lichter, Lichtschalter, Bewegungsmelder und Fenster. Was damit passiert, legst du pro Modus fest (Modi → Bearbeiten → Räume).
      </div>
    </div>
    <div class="grid">
      ${rooms
        .map((room) => {
          const s = status[room.id] || {};
          const meta = ROOM_STATUS[s.status] || ROOM_STATUS.motion;
          const pausedText =
            s.status === "paused" && s.paused_until
              ? ` bis ${new Date(s.paused_until * 1000).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}`
              : "";
          return `
          <div class="card room-card">
            <div class="card-head">
              <div class="card-title-row">
                <div class="pill-icon" style="background:${s.lights_on ? "#f59e0b" : "#4b5563"}">
                  <ha-icon icon="${escapeHtml(room.icon)}"></ha-icon>
                </div>
                <div>
                  <div class="card-name">${escapeHtml(room.name)}</div>
                  <div class="item-meta">${escapeHtml(areaName(room.area_id) || "kein HA-Bereich")} · Licht ${s.lights_on ? "an" : "aus"}${s.motion ? " · Bewegung" : ""}</div>
                </div>
              </div>
              <span class="badge ${meta.cls}"><ha-icon icon="${meta.icon}" style="--mdc-icon-size:14px;"></ha-icon> ${meta.label}${pausedText}</span>
            </div>
            <div class="room-slots">
              ${ROOM_SLOTS.map(
                (slot) => `
                <div class="room-slot">
                  <ha-icon icon="${slot.icon}" style="--mdc-icon-size:16px;"></ha-icon>
                  <span>${slot.label}</span>
                  <b>${(room[slot.key] || []).length}</b>
                </div>`
              ).join("")}
            </div>
            ${
              s.last_event
                ? `<div class="item-meta" style="margin-top:8px;">${escapeHtml(s.last_event)} · ${formatTimestamp(s.last_event_at)}</div>`
                : ""
            }
            <div class="card-actions">
              <button class="btn btn-sm" data-room-edit="${escapeHtml(room.id)}"><ha-icon icon="mdi:pencil-outline"></ha-icon> Bearbeiten</button>
              ${
                s.status === "paused"
                  ? `<button class="btn btn-sm" data-room-resume="${escapeHtml(room.id)}"><ha-icon icon="mdi:play"></ha-icon> Fortsetzen</button>`
                  : s.status === "motion"
                    ? `<button class="btn btn-sm" data-room-pause="${escapeHtml(room.id)}"><ha-icon icon="mdi:pause"></ha-icon> 30 min pausieren</button>`
                    : ""
              }
              <button class="btn btn-sm btn-danger" data-room-del="${escapeHtml(room.id)}"><ha-icon icon="mdi:delete-outline"></ha-icon></button>
            </div>
          </div>`;
        })
        .join("")}
    </div>
  `;
}

function renderRoomEditor(panel) {
  const room = panel._editRoom;
  const cat = panel._catalog || {};
  const isNew = !room.id || !(panel._state.rooms || []).some((r) => r.id === room.id);
  return `
    <div class="section">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:12px;">
        <h2 style="margin:0;">${isNew ? "Neuer Raum" : `Raum bearbeiten: ${escapeHtml(room.name)}`}</h2>
        <div style="display:flex;gap:8px;">
          <button class="btn btn-primary" id="btn-room-save"><ha-icon icon="mdi:content-save"></ha-icon> Speichern</button>
          <button class="btn" id="btn-room-cancel">Abbrechen</button>
        </div>
      </div>
      <div class="form-grid">
        <label class="field">Name
          <input type="text" id="room-name" value="${escapeHtml(room.name || "")}" placeholder="z. B. Küche" />
        </label>
        <label class="field">Symbol
          <select id="room-icon">
            ${ROOM_ICONS.map((ic) => `<option value="${ic}" ${room.icon === ic ? "selected" : ""}>${ic.replace("mdi:", "")}</option>`).join("")}
          </select>
        </label>
        <label class="field">Home-Assistant-Bereich
          <div style="display:flex;gap:6px;">
            <select id="room-area">
              <option value="">Kein Bereich</option>
              ${(cat.areas || [])
                .map((a) => `<option value="${escapeHtml(a.area_id)}" ${room.area_id === a.area_id ? "selected" : ""}>${escapeHtml(a.name)}</option>`)
                .join("")}
            </select>
            <button class="btn btn-sm" id="btn-room-fill" title="Lichter, Melder und Fenster aus dem Bereich übernehmen"><ha-icon icon="mdi:auto-fix"></ha-icon> Übernehmen</button>
          </div>
        </label>
        <label class="field">Helligkeitssensor (optional)
          <select id="room-lux">
            <option value="">Keiner</option>
            ${slotOptions(cat, "lux_sensor", room.area_id)
              .map((e) => `<option value="${escapeHtml(e.entity_id)}" ${room.lux_sensor === e.entity_id ? "selected" : ""}>${escapeHtml(e.name)}</option>`)
              .join("")}
          </select>
        </label>
      </div>
      <div class="room-editor-slots">
        ${ROOM_SLOTS.map((slot) => {
          const selected = room[slot.key] || [];
          const opts = slotOptions(cat, slot.key, room.area_id).filter((e) => !selected.includes(e.entity_id));
          return `
          <div class="room-box">
            <div style="${LABEL_CSS}"><ha-icon icon="${slot.icon}" style="--mdc-icon-size:16px;"></ha-icon> ${slot.label} <span class="item-meta">${slot.hint}</span></div>
            <div class="chips">
              ${
                selected.length
                  ? selected
                      .map(
                        (eid) =>
                          `<span class="chip selected" title="${escapeHtml(eid)}">${escapeHtml(nameOf(cat, eid))} <button class="chip-x" data-room-rm="${slot.key}|${escapeHtml(eid)}">×</button></span>`
                      )
                      .join("")
                  : `<span class="item-meta">Noch nichts zugeordnet</span>`
              }
            </div>
            <div style="display:flex;gap:6px;margin-top:8px;">
              <select data-room-add-sel="${slot.key}">
                <option value="">Hinzufügen…</option>
                ${opts
                  .map((e) => `<option value="${escapeHtml(e.entity_id)}">${escapeHtml(e.name)} (${escapeHtml(e.entity_id)})</option>`)
                  .join("")}
              </select>
              <button class="btn btn-sm" data-room-add="${slot.key}"><ha-icon icon="mdi:plus"></ha-icon></button>
            </div>
          </div>`;
        }).join("")}
      </div>
    </div>`;
}

export function bindRoomsTab(panel) {
  const r = panel.shadowRoot;
  const call = async (msg, okText) => {
    try {
      const res = await panel._hass.callWS(msg);
      panel._state = res.state;
      if (okText) panel._showToast(okText);
      else panel._render();
      return res;
    } catch (err) {
      panel._showToast(`Fehler: ${err?.message || err}`, true);
      return null;
    }
  };

  r.getElementById("btn-room-new")?.addEventListener("click", () => {
    panel._editRoom = { name: "", icon: "mdi:sofa-outline", lights: [], switches: [], motion_sensors: [], windows: [] };
    panel._render();
  });
  r.getElementById("btn-room-import")?.addEventListener("click", async () => {
    const rooms = panel._state.rooms || [];
    const areas = (panel._catalog?.areas || []).filter((a) => !rooms.some((x) => x.area_id === a.area_id));
    let created = 0;
    for (const area of areas) {
      const room = fillRoomFromArea({ name: area.name, icon: "mdi:sofa-outline", lights: [], switches: [], motion_sensors: [], windows: [] }, panel._catalog, area.area_id);
      if (!room.lights.length && !room.motion_sensors.length) continue;
      const res = await call({ type: "iqlight/room/save", room });
      if (res) created += 1;
    }
    panel._showToast(created ? `${created} Räume angelegt` : "Keine Bereiche mit Lichtern oder Bewegungsmeldern gefunden");
  });
  r.querySelectorAll("[data-room-edit]").forEach((el) =>
    el.addEventListener("click", () => {
      const room = (panel._state.rooms || []).find((x) => x.id === el.dataset.roomEdit);
      panel._editRoom = JSON.parse(JSON.stringify(room));
      panel._render();
    })
  );
  r.querySelectorAll("[data-room-del]").forEach((el) =>
    el.addEventListener("click", () => {
      const room = (panel._state.rooms || []).find((x) => x.id === el.dataset.roomDel);
      if (!room || !window.confirm(`Raum „${room.name}“ wirklich löschen? Die Raum-Einstellungen in allen Modi gehen verloren.`)) return;
      if (panel._editRoom?.id === room.id) panel._editRoom = null;
      call({ type: "iqlight/room/delete", room_id: room.id }, `Raum „${room.name}“ gelöscht`);
    })
  );
  r.querySelectorAll("[data-room-pause]").forEach((el) =>
    el.addEventListener("click", () => call({ type: "iqlight/room/pause", room_id: el.dataset.roomPause, minutes: 30 }, "Bewegungsmelder 30 Minuten pausiert"))
  );
  r.querySelectorAll("[data-room-resume]").forEach((el) =>
    el.addEventListener("click", () => call({ type: "iqlight/room/resume", room_id: el.dataset.roomResume }, "Bewegungsmelder wieder aktiv"))
  );

  const room = panel._editRoom;
  if (!room) return;
  r.getElementById("room-name")?.addEventListener("input", (e) => {
    room.name = e.target.value;
  });
  r.getElementById("room-icon")?.addEventListener("change", (e) => {
    room.icon = e.target.value;
  });
  r.getElementById("room-lux")?.addEventListener("change", (e) => {
    room.lux_sensor = e.target.value || null;
  });
  r.getElementById("room-area")?.addEventListener("change", (e) => {
    room.area_id = e.target.value || null;
    if (!room.name && room.area_id) {
      room.name = (panel._catalog?.areas || []).find((a) => a.area_id === room.area_id)?.name || "";
    }
    panel._render();
  });
  r.getElementById("btn-room-fill")?.addEventListener("click", () => {
    if (!room.area_id) {
      panel._showToast("Bitte zuerst einen Bereich wählen", true);
      return;
    }
    panel._editRoom = fillRoomFromArea(room, panel._catalog, room.area_id);
    panel._render();
  });
  r.querySelectorAll("[data-room-add]").forEach((el) =>
    el.addEventListener("click", () => {
      const slot = el.dataset.roomAdd;
      const sel = r.querySelector(`[data-room-add-sel="${slot}"]`);
      if (!sel?.value) return;
      room[slot] = [...(room[slot] || []), sel.value];
      panel._render();
    })
  );
  r.querySelectorAll("[data-room-rm]").forEach((el) =>
    el.addEventListener("click", () => {
      const [slot, eid] = el.dataset.roomRm.split("|");
      room[slot] = (room[slot] || []).filter((x) => x !== eid);
      panel._render();
    })
  );
  r.getElementById("btn-room-cancel")?.addEventListener("click", () => {
    panel._editRoom = null;
    panel._render();
  });
  r.getElementById("btn-room-save")?.addEventListener("click", async () => {
    if (!String(room.name || "").trim()) {
      panel._showToast("Bitte einen Raumnamen eingeben", true);
      return;
    }
    const res = await call({ type: "iqlight/room/save", room }, `Raum „${room.name}“ gespeichert`);
    if (res) {
      panel._editRoom = null;
      panel._render();
    }
  });
}

/* ------------------------------------------------- mode editor: room rules */

function behaviorForm(scope, b, hasLux) {
  const motion = b.motion_enabled;
  return `
    <label class="check-row"><input type="checkbox" data-rb="${scope}|motion_enabled" ${motion ? "checked" : ""} /> Bewegungsmelder schalten das Licht</label>
    <div class="form-grid compact">
      ${
        motion
          ? `<label class="field">Licht aus nach … Minuten ohne Bewegung (0 = bleibt an)
              <input type="number" min="0" max="720" step="0.5" value="${b.motion_off_minutes}" data-rb="${scope}|motion_off_minutes" />
            </label>`
          : ""
      }
      ${
        motion && hasLux
          ? `<label class="field">Nur einschalten unter … Lux (leer = immer)
              <input type="number" min="0" step="1" value="${b.motion_max_lux ?? ""}" data-rb="${scope}|motion_max_lux" />
            </label>`
          : ""
      }
      <label class="field">Lichtschalter gedrückt
        <select data-rb="${scope}|switch_action">${options(SWITCH_ACTIONS, b.switch_action)}</select>
      </label>
      ${
        b.switch_action === "bright" || b.switch_action === "toggle"
          ? `<label class="field">Helligkeit beim Einschalten (%)
              <input type="number" min="1" max="100" step="1" value="${b.switch_brightness_pct}" data-rb="${scope}|switch_brightness_pct" />
            </label>`
          : ""
      }
      ${
        motion && b.switch_action !== "ignore"
          ? `<label class="field">Bewegungsmelder danach pausieren (Minuten)
              <input type="number" min="0" max="720" step="1" value="${b.switch_pause_minutes}" data-rb="${scope}|switch_pause_minutes" />
            </label>`
          : ""
      }
      <label class="field">Fenster / Tür offen
        <select data-rb="${scope}|window_action">${options(WINDOW_ACTIONS, b.window_action)}</select>
      </label>
    </div>`;
}

export function renderModeRooms(panel) {
  const p = panel._editProfile;
  const rooms = panel._state.rooms || [];
  const cat = panel._catalog || {};
  const defaults = { ...DEFAULT_BEHAVIOR, ...(p.room_defaults || {}) };
  const anyLux = rooms.some((r) => r.lux_sensor);

  if (!rooms.length) {
    return `
      <div class="section">
        <h2>Räume in diesem Modus</h2>
        <div class="item-meta">Lege zuerst im Tab <b>Räume</b> deine Räume mit Lichtern, Schaltern, Bewegungsmeldern und Fenstern an. Danach stellst du hier pro Raum ein, was in diesem Modus passiert.</div>
      </div>`;
  }

  return `
    <div class="section">
      <h2>Standard für alle Räume in „${escapeHtml(p.name)}“</h2>
      <div class="item-meta" style="margin-bottom:8px;">Gilt für jeden Raum, der unten keine eigenen Regeln hat.</div>
      ${behaviorForm("default", defaults, anyLux)}
    </div>
    <div class="section">
      <h2>Räume in diesem Modus</h2>
      ${rooms
        .map((room) => {
          const rs = { ...emptyRoomSettings(defaults), ...((p.rooms || {})[room.id] || {}) };
          const b = rs.use_defaults ? defaults : { ...DEFAULT_BEHAVIOR, ...rs.behavior };
          const open = panel._openModeRooms.has(room.id);
          const activate = ACTIVATE_ACTIONS.find(([k]) => k === rs.on_activate)?.[1] || "";
          return `
          <details class="room-box" data-mr-details="${escapeHtml(room.id)}" ${open ? "open" : ""}>
            <summary>
              <ha-icon icon="${escapeHtml(room.icon)}" style="--mdc-icon-size:18px;"></ha-icon>
              <b>${escapeHtml(room.name)}</b>
              <span class="item-meta">Beim Aktivieren: ${escapeHtml(activate)}${rs.on_activate === "scene" && rs.activate_scene ? ` (${escapeHtml(nameOf(cat, rs.activate_scene))})` : ""} · ${escapeHtml(behaviorSummary(b))}${rs.use_defaults ? "" : " · eigene Regeln"}</span>
            </summary>
            <div class="room-box-body">
              <div class="form-grid compact">
                <label class="field">Beim Aktivieren des Modus
                  <select data-mr="${escapeHtml(room.id)}|on_activate">${options(ACTIVATE_ACTIONS, rs.on_activate)}</select>
                </label>
                ${
                  rs.on_activate === "scene"
                    ? `<label class="field">Szene
                        ${sceneSelect(`data-mr="${escapeHtml(room.id)}|activate_scene"`, cat, room.area_id, rs.activate_scene, "Szene wählen…")}
                      </label>`
                    : ""
                }
                ${
                  b.motion_enabled
                    ? `<label class="field">Szene bei Bewegung
                        ${sceneSelect(`data-mr="${escapeHtml(room.id)}|motion_scene"`, cat, room.area_id, rs.motion_scene, "Keine Szene – Lichter einfach an")}
                      </label>`
                    : ""
                }
                ${
                  b.switch_action === "scene"
                    ? `<label class="field">Szene für den Lichtschalter
                        ${sceneSelect(`data-mr="${escapeHtml(room.id)}|switch_scene"`, cat, room.area_id, rs.switch_scene, "Keine Szene – hell schalten")}
                      </label>`
                    : ""
                }
              </div>
              ${rs.on_activate === "items" ? renderRoomItems(room, rs, cat) : ""}
              ${
                b.motion_enabled && room.motion_sensors.length > 1
                  ? `<div style="margin-top:12px;">
                      <div style="${LABEL_CSS}">Bewegungsmelder einzeln</div>
                      ${room.motion_sensors
                        .map((eid) => {
                          const ov = rs.sensor_overrides?.[eid] || { enabled: true, scene: null };
                          return `
                          <div class="item-row">
                            <label class="check-row" style="margin:0;"><input type="checkbox" data-mro="${escapeHtml(room.id)}|${escapeHtml(eid)}|enabled" ${ov.enabled !== false ? "checked" : ""} /> ${escapeHtml(nameOf(cat, eid))}</label>
                            <div style="min-width:220px;">${sceneSelect(`data-mro="${escapeHtml(room.id)}|${escapeHtml(eid)}|scene"`, cat, room.area_id, ov.scene, "Raum-Szene verwenden")}</div>
                          </div>`;
                        })
                        .join("")}
                    </div>`
                  : ""
              }
              <label class="check-row" style="margin-top:12px;"><input type="checkbox" data-mr-own="${escapeHtml(room.id)}" ${rs.use_defaults ? "" : "checked"} /> Eigene Regeln für diesen Raum (statt Standard des Modus)</label>
              ${rs.use_defaults ? "" : behaviorForm(room.id, b, Boolean(room.lux_sensor))}
            </div>
          </details>`;
        })
        .join("")}
    </div>`;
}

function renderRoomItems(room, rs, cat) {
  const items = rs.items || [];
  const missing = (room.lights || []).filter((eid) => !items.some((i) => i.entity_id === eid));
  return `
    <div style="margin-top:12px;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
        <div style="${LABEL_CSS}">Feste Lichtstimmung (${items.length})</div>
        <button class="btn btn-sm" data-mr-capture="${escapeHtml(room.id)}"><ha-icon icon="mdi:camera-outline"></ha-icon> Aktuelles Licht des Raums übernehmen</button>
      </div>
      ${
        items.length === 0
          ? `<div class="item-meta">Stelle das Licht im Raum live ein und übernimm es mit einem Klick.</div>`
          : items
              .map((item, idx) => {
                item.name = item.name || nameOf(cat, item.entity_id);
                const isLight = item.entity_id.startsWith("light.");
                const pct = brightnessToPercent(item.brightness);
                const rgb = Array.isArray(item.rgb_color) ? item.rgb_color : null;
                const hex = rgb ? `#${rgb.map((c) => Number(c).toString(16).padStart(2, "0")).join("")}` : "#ffffff";
                return `
                <div class="item-row">
                  <div class="item-left">
                    <span class="swatch" style="background:${itemSwatchColor(item)}"></span>
                    <div>
                      <div style="font-size:13px;font-weight:600;">${escapeHtml(item.name || item.entity_id)}</div>
                      <div class="item-meta">${escapeHtml(itemSummary(item))}</div>
                    </div>
                  </div>
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    ${
                      isLight || item.entity_id.startsWith("switch.")
                        ? `<button class="btn btn-sm" data-mri="${escapeHtml(room.id)}|${idx}|toggle">${item.state === "on" ? "An" : "Aus"}</button>`
                        : ""
                    }
                    ${
                      isLight && item.state === "on"
                        ? `<input type="number" min="1" max="100" value="${pct ?? 100}" style="width:70px;" data-mri="${escapeHtml(room.id)}|${idx}|bri" title="Helligkeit %" />
                           <input type="color" value="${hex}" data-mri="${escapeHtml(room.id)}|${idx}|color" title="Farbe" />`
                        : ""
                    }
                    <button class="btn btn-sm btn-danger" data-mri="${escapeHtml(room.id)}|${idx}|del"><ha-icon icon="mdi:close"></ha-icon></button>
                  </div>
                </div>`;
              })
              .join("")
      }
      ${
        missing.length
          ? `<div style="display:flex;gap:6px;margin-top:8px;">
              <select data-mr-additem-sel="${escapeHtml(room.id)}">
                ${missing.map((eid) => `<option value="${escapeHtml(eid)}">${escapeHtml(nameOf(cat, eid))}</option>`).join("")}
              </select>
              <button class="btn btn-sm" data-mr-additem="${escapeHtml(room.id)}"><ha-icon icon="mdi:plus"></ha-icon> Licht hinzufügen</button>
            </div>`
          : ""
      }
    </div>`;
}

function parseBehaviorValue(field, el) {
  if (field === "motion_enabled") return el.checked;
  if (field === "switch_action" || field === "window_action") return el.value;
  if (field === "motion_max_lux") return el.value === "" ? null : Number(el.value);
  return Number(el.value || 0);
}

function hexToRgb(hex) {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex || "");
  return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)] : null;
}

export function bindModeRooms(panel) {
  const r = panel.shadowRoot;
  const p = panel._editProfile;
  if (!p) return;
  p.rooms = p.rooms || {};
  p.room_defaults = { ...DEFAULT_BEHAVIOR, ...(p.room_defaults || {}) };
  const settingsFor = (rid) => {
    if (!p.rooms[rid]) p.rooms[rid] = emptyRoomSettings(p.room_defaults);
    return p.rooms[rid];
  };
  const rerenderFields = new Set(["motion_enabled", "switch_action"]);

  r.querySelectorAll("[data-mr-details]").forEach((el) =>
    el.addEventListener("toggle", () => {
      if (el.open) panel._openModeRooms.add(el.dataset.mrDetails);
      else panel._openModeRooms.delete(el.dataset.mrDetails);
    })
  );
  r.querySelectorAll("[data-rb]").forEach((el) =>
    el.addEventListener("change", () => {
      const [scope, field] = el.dataset.rb.split("|");
      const target = scope === "default" ? p.room_defaults : settingsFor(scope).behavior;
      target[field] = parseBehaviorValue(field, el);
      if (rerenderFields.has(field) || el.tagName === "SELECT") panel._render();
    })
  );
  r.querySelectorAll("[data-mr]").forEach((el) =>
    el.addEventListener("change", () => {
      const [rid, field] = el.dataset.mr.split("|");
      settingsFor(rid)[field] = el.value || (field === "on_activate" ? "keep" : null);
      panel._render();
    })
  );
  r.querySelectorAll("[data-mr-own]").forEach((el) =>
    el.addEventListener("change", () => {
      const rs = settingsFor(el.dataset.mrOwn);
      rs.use_defaults = !el.checked;
      if (el.checked) rs.behavior = { ...p.room_defaults };
      panel._render();
    })
  );
  r.querySelectorAll("[data-mro]").forEach((el) =>
    el.addEventListener("change", () => {
      const [rid, eid, field] = el.dataset.mro.split("|");
      const rs = settingsFor(rid);
      rs.sensor_overrides = rs.sensor_overrides || {};
      const ov = rs.sensor_overrides[eid] || { enabled: true, scene: null };
      if (field === "enabled") ov.enabled = el.checked;
      else ov.scene = el.value || null;
      rs.sensor_overrides[eid] = ov;
    })
  );
  r.querySelectorAll("[data-mri]").forEach((el) => {
    const [rid, idxText, action] = el.dataset.mri.split("|");
    const evt = action === "toggle" || action === "del" ? "click" : "change";
    el.addEventListener(evt, () => {
      const rs = settingsFor(rid);
      const idx = Number(idxText);
      const item = rs.items[idx];
      if (!item) return;
      if (action === "toggle") item.state = item.state === "on" ? "off" : "on";
      else if (action === "del") rs.items.splice(idx, 1);
      else if (action === "bri") item.brightness = percentToBrightness(el.value);
      else if (action === "color") {
        const rgb = hexToRgb(el.value);
        if (rgb) {
          item.rgb_color = rgb;
          for (const k of ["color_temp_kelvin", "hs_color", "xy_color", "rgbw_color", "rgbww_color"]) delete item[k];
        }
      }
      panel._render();
    });
  });
  r.querySelectorAll("[data-mr-additem]").forEach((el) =>
    el.addEventListener("click", () => {
      const rid = el.dataset.mrAdditem;
      const sel = r.querySelector(`[data-mr-additem-sel="${rid}"]`);
      if (!sel?.value) return;
      const eid = sel.value;
      const item = { entity_id: eid, state: "on", name: nameOf(panel._catalog, eid) };
      if (eid.startsWith("light.")) item.brightness = 200;
      settingsFor(rid).items.push(item);
      panel._render();
    })
  );
  r.querySelectorAll("[data-mr-capture]").forEach((el) =>
    el.addEventListener("click", async () => {
      const rid = el.dataset.mrCapture;
      const room = (panel._state.rooms || []).find((x) => x.id === rid);
      if (!room?.lights?.length) {
        panel._showToast("Dem Raum sind noch keine Lichter zugeordnet", true);
        return;
      }
      try {
        const res = await panel._hass.callWS({
          type: "iqlight/preview_capture",
          entities: room.lights,
          include_off: true,
          include_presets: true,
          skip_light_groups: false,
        });
        const rs = settingsFor(rid);
        rs.items = res.items || [];
        rs.on_activate = "items";
        panel._showToast(`${rs.items.length} Lichter aus „${room.name}“ übernommen – Speichern nicht vergessen`);
      } catch (err) {
        panel._showToast(`Übernehmen fehlgeschlagen: ${err?.message || err}`, true);
      }
    })
  );
}
