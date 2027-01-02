/* IQLight 0.66.0 · pure frontend utilities · zero dependencies */

export const PRESET_ICONS = [
  "mdi:lightbulb-group",
  "mdi:white-balance-sunny",
  "mdi:weather-night",
  "mdi:brightness-auto",
  "mdi:home-lightbulb",
  "mdi:home-outline",
  "mdi:home-variant-outline",
  "mdi:shield-home-outline",
  "mdi:shield-alert-outline",
  "mdi:lightbulb-off-outline",
  "mdi:alarm-light-outline",
  "mdi:account-group",
  "mdi:party-popper",
  "mdi:firework",
  "mdi:cake-variant",
  "mdi:balloon",
  "mdi:gift-outline",
  "mdi:halloween",
  "mdi:ghost-outline",
  "mdi:pine-tree",
  "mdi:pine-tree-variant-outline",
  "mdi:snowflake",
  "mdi:star-outline",
  "mdi:movie-open",
  "mdi:sofa",
  "mdi:candle",
  "mdi:palette-outline",
  "mdi:sparkles",
  "mdi:bed-outline",
  "mdi:sleep",
  "mdi:glass-wine",
  "mdi:silverware-fork-knife",
  "mdi:beach",
  "mdi:airplane",
  "mdi:briefcase-outline",
  "mdi:music-note",
  "mdi:gamepad-variant-outline",
  "mdi:robot",
  "mdi:theme-light-dark",
];

export const PRESET_ICON_LABELS = {
  "mdi:lightbulb-group": "Lichtergruppe",
  "mdi:white-balance-sunny": "Tageslicht",
  "mdi:weather-night": "Nacht",
  "mdi:brightness-auto": "Automatische Helligkeit",
  "mdi:home-lightbulb": "Hauslicht",
  "mdi:home-outline": "Haus",
  "mdi:home-variant-outline": "Zuhause",
  "mdi:shield-home-outline": "Alarm / Schutz",
  "mdi:shield-alert-outline": "Alarm aktiv",
  "mdi:lightbulb-off-outline": "Kein Licht",
  "mdi:alarm-light-outline": "Warnlicht",
  "mdi:account-group": "Besuch / Gäste",
  "mdi:party-popper": "Party / Feier",
  "mdi:firework": "Silvester",
  "mdi:cake-variant": "Geburtstag",
  "mdi:balloon": "Fest / Ballon",
  "mdi:gift-outline": "Geschenk / Fest",
  "mdi:halloween": "Halloween",
  "mdi:ghost-outline": "Grusel / Halloween",
  "mdi:pine-tree": "Weihnachten",
  "mdi:pine-tree-variant-outline": "Winter / Tanne",
  "mdi:snowflake": "Winter",
  "mdi:star-outline": "Stern / Fest",
  "mdi:movie-open": "Kino / Film",
  "mdi:sofa": "Wohnzimmer / Gemütlich",
  "mdi:candle": "Kerzenlicht",
  "mdi:palette-outline": "Farbstimmung",
  "mdi:sparkles": "Effekt",
  "mdi:bed-outline": "Schlafen",
  "mdi:sleep": "Nachtruhe",
  "mdi:glass-wine": "Abend / Wein",
  "mdi:silverware-fork-knife": "Essen",
  "mdi:beach": "Urlaub",
  "mdi:airplane": "Abwesend / Reise",
  "mdi:briefcase-outline": "Arbeit",
  "mdi:music-note": "Musik",
  "mdi:gamepad-variant-outline": "Gaming",
  "mdi:robot": "Automatik",
  "mdi:theme-light-dark": "Tag & Nacht",
};

/** Visual icon picker showing only icons (no raw MDI identifier text). */
export function renderIconPicker(id, icons, current, labels = {}) {
  const list = current && !icons.includes(current) ? [current, ...icons] : icons;
  const selected = current || list[0] || "mdi:lightbulb-group";
  const labelOf = (ic) => labels[ic] || ic.replace(/^mdi:/, "");
  return `<details class="icon-picker" id="${escapeHtml(id)}" data-icon-picker="${escapeHtml(id)}">
    <summary class="icon-picker-trigger" aria-label="Symbol wählen" title="${escapeHtml(labelOf(selected))}">
      <ha-icon icon="${escapeHtml(selected)}"></ha-icon>
      <ha-icon class="icon-picker-arrow" icon="mdi:chevron-down"></ha-icon>
    </summary>
    <div class="icon-picker-grid" role="group" aria-label="Symbole">
      ${list
        .map((ic) => {
          const lbl = labelOf(ic);
          const active = ic === selected;
          return `<button type="button" class="icon-choice${active ? " active" : ""}" data-icon-choice="${escapeHtml(id)}|${escapeHtml(ic)}" aria-pressed="${active}" aria-label="${escapeHtml(lbl)}" title="${escapeHtml(lbl)}">
            <ha-icon icon="${escapeHtml(ic)}"></ha-icon>
          </button>`;
        })
        .join("")}
    </div>
  </details>`;
}

/** Bind clicks inside a `renderIconPicker` instance. */
export function bindIconPicker(root, id, onChange) {
  const picker = root?.querySelector(`[data-icon-picker="${CSS.escape(id)}"]`);
  if (!picker) return;
  picker.querySelectorAll("[data-icon-choice]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const [, chosen] = btn.dataset.iconChoice.split("|");
      const summaryIcon = picker.querySelector("summary ha-icon");
      if (summaryIcon) summaryIcon.setAttribute("icon", chosen);
      const summary = picker.querySelector("summary");
      if (summary && btn.title) summary.title = btn.title;
      picker.querySelectorAll("[data-icon-choice]").forEach((other) => {
        const active = other === btn;
        other.classList.toggle("active", active);
        other.setAttribute("aria-pressed", String(active));
      });
      picker.open = false;
      onChange?.(chosen);
    })
  );
}

export const PRESET_COLORS = [
  "#10b981",
  "#3b82f6",
  "#8b5cf6",
  "#ec4899",
  "#f97316",
  "#eab308",
  "#ef4444",
  "#14b8a6",
];

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function brightnessToPercent(brightness) {
  if (brightness == null || Number.isNaN(Number(brightness))) {
    return null;
  }
  return Math.max(1, Math.min(100, Math.round((Number(brightness) / 255) * 100)));
}

export function percentToBrightness(pct) {
  const num = Number(pct);
  if (Number.isNaN(num)) return 255;
  return Math.max(1, Math.min(255, Math.round((num / 100) * 255)));
}

// The two brightnesses of the room (%) at which „Zweipunkt“ sets a lamp.
export const LOW_POINT = 10;
export const HIGH_POINT = 100;

/** Correction of a lamp with all its values; anything missing gets its default. */
export function calibrationOf(raw) {
  const num = (value, fallback) => Math.round(Number(value ?? fallback));
  return {
    kelvin_offset: num(raw?.kelvin_offset, 0),
    brightness_scale: num(raw?.brightness_scale, 100),
    brightness_mode: raw?.brightness_mode === "points" ? "points" : "percent",
    brightness_low: num(raw?.brightness_low, LOW_POINT),
    brightness_high: num(raw?.brightness_high, HIGH_POINT),
    rgb_only: Boolean(raw?.rgb_only),
  };
}

/** Brightness (%) the lamp gets when the room is at `room` %, like `lamp_brightness` in Python. */
export function lampPercent(raw, room) {
  const cal = calibrationOf(raw);
  let value = (room * cal.brightness_scale) / 100;
  if (cal.brightness_mode === "points") {
    const { brightness_low: low, brightness_high: high } = cal;
    value =
      room <= LOW_POINT
        ? (room * low) / LOW_POINT
        : low + ((room - LOW_POINT) * (high - low)) / (HIGH_POINT - LOW_POINT);
  }
  return Math.max(1, Math.min(100, Math.round(value)));
}

export function itemSwatchColor(item) {
  if (!item || item.state === "off") return "transparent";
  const rgbSource = Array.isArray(item.rgbww_color)
    ? item.rgbww_color
    : Array.isArray(item.rgbw_color)
      ? item.rgbw_color
      : null;
  if (rgbSource && rgbSource.length >= 4) {
    return `rgb(${rgbSource[0]}, ${rgbSource[1]}, ${rgbSource[2]})`;
  }
  if (Array.isArray(item.rgb_color) && item.rgb_color.length === 3) {
    return `rgb(${item.rgb_color[0]}, ${item.rgb_color[1]}, ${item.rgb_color[2]})`;
  }
  if (item.color_temp_kelvin) {
    const k = Number(item.color_temp_kelvin);
    if (k <= 2700) return "#ffb454";
    if (k <= 3800) return "#ffd89b";
    if (k <= 5000) return "#fff1d6";
    return "#dceeff";
  }
  if (item.entity_id?.startsWith("scene.")) return "#a855f7";
  if (item.entity_id?.startsWith("select.") || item.entity_id?.startsWith("input_select.")) {
    return "#06b6d4";
  }
  return "#fbbf24";
}

export function itemSummary(item) {
  if (!item) return "";
  const dom = (item.entity_id || "").split(".")[0];
  if (dom === "scene") return "Szene aktivieren";
  if (dom === "select" || dom === "input_select") {
    return item.option ? `Preset: ${item.option}` : "Preset";
  }
  if (item.state === "off") return "Aus";
  const parts = ["An"];
  const pct = brightnessToPercent(item.brightness);
  if (pct !== null) parts.push(`${pct} %`);
  if (item.color_temp_kelvin) parts.push(`${item.color_temp_kelvin} K`);
  else if (Array.isArray(item.rgbww_color) && item.rgbww_color.length === 5) {
    parts.push(`RGBWW(${item.rgbww_color.join(",")})`);
  } else if (Array.isArray(item.rgbw_color) && item.rgbw_color.length === 4) {
    parts.push(`RGBW(${item.rgbw_color.join(",")})`);
  } else if (Array.isArray(item.rgb_color) && item.rgb_color.length === 3) {
    parts.push(`RGB(${item.rgb_color.join(",")})`);
  }
  if (item.effect) parts.push(item.effect);
  return parts.join(" · ");
}

export function groupItemsByArea(items, areas) {
  const areaNames = new Map((areas || []).map((a) => [a.area_id, a.name]));
  const groups = new Map();
  for (const item of items || []) {
    const areaId = item.area_id || "_none";
    const label = areaId === "_none" ? "Ohne Bereich" : areaNames.get(areaId) || areaId;
    if (!groups.has(areaId)) {
      groups.set(areaId, { area_id: areaId, label, items: [] });
    }
    groups.get(areaId).items.push(item);
  }
  return Array.from(groups.values()).sort((a, b) => {
    if (a.area_id === "_none") return 1;
    if (b.area_id === "_none") return -1;
    return a.label.localeCompare(b.label, "de");
  });
}

export function formatTimestamp(ts) {
  if (!ts) return "–";
  try {
    const d = new Date(Number(ts) * 1000);
    return d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  } catch {
    return "–";
  }
}

export const LIGHT_KIND_META = {
  hue_group: { label: "Hue-Gruppe", color: "#f59e0b" },
  hue: { label: "Hue", color: "#fbbf24" },
  wled_device: { label: "WLED-Gerät", color: "#0891b2" },
  wled: { label: "WLED", color: "#06b6d4" },
  wled_preset: { label: "Preset", color: "#0ea5e9" },
  shelly: { label: "Shelly", color: "#10b981" },
  matter: { label: "Matter", color: "#8b5cf6" },
  group: { label: "Gruppe", color: "#6366f1" },
  switch: { label: "Schalter", color: "#64748b" },
  power_switch: { label: "Vorschalt", color: "#f97316" },
  iqlight_cct: { label: "Kombi-CCT", color: "#14b8a6" },
  device_trigger: { label: "Event", color: "#06b6d4" },
  scene_select: { label: "Szene", color: "#a855f7" },
  other: { label: "Lampe", color: "#9ca3af" },
};

export function roomKindMeta(entry) {
  if (!entry) return LIGHT_KIND_META.other;
  if (entry.kind && LIGHT_KIND_META[entry.kind]) return LIGHT_KIND_META[entry.kind];
  const eid = entry.entity_id || "";
  if (eid.startsWith("device_trigger.")) return LIGHT_KIND_META.device_trigger;
  if (eid.startsWith("select.") || eid.startsWith("input_select.")) {
    return LIGHT_KIND_META.wled_preset;
  }
  if (eid.startsWith("switch.")) return LIGHT_KIND_META.switch;
  if (eid.startsWith("scene.")) return LIGHT_KIND_META.scene_select;
  if (entry.is_group) return LIGHT_KIND_META.hue_group;
  return LIGHT_KIND_META.other;
}

export function countConfiguredRooms(profile) {
  const rooms = profile?.rooms;
  if (!rooms || typeof rooms !== "object") return 0;
  let count = 0;
  for (const rs of Object.values(rooms)) {
    if (!rs || typeof rs !== "object") continue;
    const hasAction = rs.on_activate && rs.on_activate !== "keep";
    const hasScene = Boolean(
      rs.motion_scene || rs.motion_off_scene || rs.motion_off_action || rs.switch_scene
    );
    const hasItems = Array.isArray(rs.items) && rs.items.length > 0;
    const hasCustomBehavior =
      rs.use_defaults === false ||
      rs.use_global_motion === false ||
      rs.use_global_brightness === false ||
      rs.use_global_switch === false ||
      rs.use_global_window === false ||
      rs.use_global_activate === false ||
      rs.use_global_base_light === false ||
      rs.off?.length > 0;
    const hasOverrides =
      Object.keys(rs.sensor_overrides || {}).length > 0 ||
      Object.keys(rs.switch_overrides || {}).length > 0 ||
      Object.keys(rs.window_overrides || {}).length > 0 ||
      Object.keys(rs.motion_light_overrides || {}).length > 0 ||
      Object.keys(rs.base_light_overrides || {}).length > 0 ||
      Object.keys(rs.brightness_overrides || {}).length > 0 ||
      Object.keys(rs.motion_targets || {}).length > 0 ||
      Object.keys(rs.switch_targets || {}).length > 0 ||
      Object.keys(rs.device_targets || {}).length > 0 ||
      Object.keys(rs.power_rules || {}).length > 0 ||
      Object.keys(rs.automation_actions || {}).length > 0 ||
      (Array.isArray(rs.variants) && rs.variants.length > 0);
    if (hasAction || hasScene || hasItems || hasCustomBehavior || hasOverrides) {
      count += 1;
    }
  }
  return count;
}

/** Line under the mode name. `start`: what the mode's global default does (globalStartText). */
export function profileStatsText(profile, start = "") {
  const count = Array.isArray(profile?.items) ? profile.items.length : 0;
  const roomsCount = countConfiguredRooms(profile);
  const lead = profile?.id === "normal" ? ["Standardmodus", start] : [start];
  if (lead.some(Boolean)) {
    if (roomsCount > 0) lead.push(`${roomsCount} ${roomsCount === 1 ? "Raum" : "Räume"}${start ? " mit eigenen Regeln" : ""}`);
    if (count > 0) lead.push(count === 1 ? "1 Element" : `${count} Elemente`);
    return lead.filter(Boolean).join(" · ");
  }
  if (profile?.id === "free_design" && count === 0 && roomsCount === 0) {
    return "Sperrt Automatik ohne Lichtwechsel";
  }
  if (roomsCount > 0 && count > 0) {
    return `${roomsCount} ${roomsCount === 1 ? "Raum" : "Räume"} · ${count} ${count === 1 ? "Element" : "Elemente"}`;
  }
  if (roomsCount > 0) {
    return roomsCount === 1 ? "1 Raum konfiguriert" : `${roomsCount} Räume konfiguriert`;
  }
  if (count === 0) return "Ändert beim Aktivieren kein Licht";
  return count === 1 ? "1 Element" : `${count} Elemente`;
}

/** Minutes for display: "5 min", "30 s", "sofort" (variant with 0 s, kept as 1 s). */
export function formatOffDelay(minutes) {
  const secs = Math.round(Number(minutes) * 60);
  if (minutes == null || !Number.isFinite(secs)) return "?";
  if (secs <= 1) return "sofort";
  if (secs < 60) return `${secs} s`;
  return `${(Math.round((secs / 60) * 10) / 10).toLocaleString("de-DE")} min`;
}

export const clone = (value) => JSON.parse(JSON.stringify(value));

const draftBases = new WeakMap();

/** Editable copy of something saved. Remembers how it looked when it was opened. */
export function openDraft(saved) {
  const draft = clone(saved);
  draftBases.set(draft, clone(saved));
  return draft;
}

/** What the draft looked like when it was opened (undefined for something new). */
export const draftBase = (draft) => draftBases.get(draft);

/** A form replaced its draft object: the new one still belongs to the same saved thing. */
export function moveDraft(from, to) {
  if (draftBases.has(from)) draftBases.set(to, draftBases.get(from));
  return to;
}

/** Save a draft. Asks before it replaces what another window changed in the same place. */
export async function callSave(hass, msg) {
  try {
    return await hass.callWS(msg);
  } catch (err) {
    if (err?.code !== "conflict") throw err;
    if (!window.confirm(`${err.message} Trotzdem deine Änderungen speichern?`)) {
      throw new Error("Deine Änderungen sind noch nicht gespeichert.");
    }
    return hass.callWS({ ...msg, overwrite: true });
  }
}

/** The state after `msg`: a whole one, or what changed since the message before. */
export function nextState(state, msg) {
  if (msg.state) return msg.state;
  const next = { ...state, ...msg.changes };
  if (msg.room_status) next.room_status = { ...next.room_status, ...msg.room_status };
  return next;
}

/**
 * Live state updates that survive a Home Assistant restart.
 *
 * After a restart the browser reconnects before IQLight is loaded. The connection's
 * own resubscribe then fails once and never tries again, which would leave an open
 * page with old values. So subscribe anew after every reconnect, until it works.
 *
 * `onOpen` runs after each successful subscription. Returns a function that stops it.
 */
export function liveSubscription(connection, { onState, onOpen, onError, retryMs = 3000 }) {
  let stopped = false;
  let unsub = null;
  let timer = null;
  let run = 0;
  const drop = () => {
    const old = unsub;
    unsub = null;
    if (old) Promise.resolve().then(old).catch(() => {});
  };
  const open = async () => {
    const mine = ++run;
    let failures = 0;
    let state = null; // what IQLight thinks this page has
    clearTimeout(timer);
    const attempt = async () => {
      try {
        const sub = await connection.subscribeMessage(
          (msg) => {
            if (stopped || mine !== run) return;
            state = nextState(state, msg);
            onState(state);
          },
          { type: "iqlight/subscribe", changes: true },
          { resubscribe: false }
        );
        if (stopped || mine !== run) {
          Promise.resolve().then(sub).catch(() => {});
          return;
        }
        unsub = sub;
        await onOpen?.();
      } catch (err) {
        if (stopped || mine !== run) return;
        drop();
        failures += 1;
        if (failures === 1) onError?.(err);
        if (err?.code === "unauthorized") return; // trying again does not help
        timer = setTimeout(attempt, retryMs);
      }
    };
    await attempt();
  };
  const onReady = () => {
    unsub = null; // the old subscription died with the old connection
    open();
  };
  connection.addEventListener?.("ready", onReady);
  open();
  return () => {
    stopped = true;
    clearTimeout(timer);
    connection.removeEventListener?.("ready", onReady);
    drop();
  };
}
