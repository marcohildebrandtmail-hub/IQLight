/* IQLight 0.61.4 · live overview tab (rooms with lights on, running timers) */
import { brightnessToPercent, escapeHtml, formatOffDelay, formatTimestamp } from "./iqlight-utils.js?v=0.61.4";

const SOURCE = {
  motion: { label: "Per Bewegungsmelder an", icon: "mdi:motion-sensor" },
  switch: { label: "Per Lichtschalter an", icon: "mdi:light-switch" },
  contact: { label: "An, solange offen ist", icon: "mdi:door-open" },
  mode: { label: "Licht vom Modus", icon: "mdi:palette-outline" },
  scene: { label: "Szene „Natürliches Licht“", icon: "mdi:weather-sunset" },
  base: { label: "Grundlicht", icon: "mdi:weather-night" },
  device: { label: "Gerätelicht", icon: "mdi:stove" },
  other: { label: "Von außen eingeschaltet", icon: "mdi:lightbulb-outline" },
  automation: { label: "Automatisierung aktiv", icon: "mdi:robot" },
};

/**
 * Known automations (linked in any IQLight room) behind lights switched on "from
 * outside": first those whose run context switched one of the lights, else the
 * room's own linked automations that are enabled. Returns their entity ids.
 */
export function automationsBehind(group, room, state, hass) {
  const profile = state?.profiles?.find((p) => p.id === state.active_profile_id);
  const linked = (r) => {
    const choices = profile?.rooms?.[r?.id]?.automation_actions || {};
    const ids = new Set([...Object.keys(r?.automations || {}), ...Object.keys(choices)]);
    return [...ids].filter((eid) => choices[eid] !== "keep");
  };
  const known = new Set((state?.rooms || []).flatMap(linked));
  if (!known.size) return [];
  const ctxIds = new Set();
  for (const id of group.lights_on || []) {
    const ctx = hass?.states?.[id]?.context;
    if (ctx?.id) ctxIds.add(ctx.id);
    if (ctx?.parent_id) ctxIds.add(ctx.parent_id);
  }
  const byContext = [...known].filter((eid) => {
    const ctx = hass?.states?.[eid]?.context;
    return ctx?.id && ctxIds.has(ctx.id);
  });
  if (byContext.length) return byContext;
  return linked(room).filter((eid) => hass?.states?.[eid]?.state === "on");
}

export function entityName(id, hass, catalog) {
  const fn = hass?.states?.[id]?.attributes?.friendly_name;
  if (fn) return fn;
  for (const list of Object.values(catalog || {})) {
    if (!Array.isArray(list)) continue;
    const hit = list.find((e) => e && e.entity_id === id);
    if (hit?.name) return hit.name;
  }
  return id;
}

const OFF_ACTION = {
  scene: "dann Szene",
  restore: "dann Modus-Licht",
  keep: "Licht bleibt an",
};

/** "4:05" for 245 s, "1:02:05" past an hour. */
export function formatCountdown(seconds) {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

function clock(ts) {
  return new Date(ts * 1000).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
}

function countdown(ts, nowSec) {
  return `<b class="ov-countdown" data-until="${ts}">${formatCountdown(ts - nowSec)}</b>`;
}

/** Live values of one light from hass: "70 % · 2700 K" or a colour dot. */
function lightDetail(stateObj) {
  const a = stateObj?.attributes || {};
  const parts = [];
  if (a.brightness != null) parts.push(`${brightnessToPercent(a.brightness)} %`);
  let swatch = "";
  if (a.color_mode === "color_temp" && a.color_temp_kelvin) {
    parts.push(`${a.color_temp_kelvin} K`);
  } else if (Array.isArray(a.rgb_color) && a.color_mode && a.color_mode !== "color_temp") {
    swatch = `<span class="swatch" style="background:rgb(${a.rgb_color.map(Number).join(",")})"></span>`;
  }
  return { text: parts.join(" · "), swatch };
}

/** The lit groups of a room. Lamps on the Grundlicht are a group of their own, also when
 *  something else has switched on another lamp of the same group. So are the lamps of a device. */
function litGroups(status) {
  const devices = (status.devices || [])
    .filter((device) => device.lights?.length)
    .map((device) => ({ lights: device.lights, lights_on: device.lights, source: "device", device }));
  const groups = (status.display_groups ?? status.groups ?? []).flatMap((group) => {
    const own = group.device_lights || [];
    const on = (group.lights_on || []).filter((id) => !own.includes(id));
    const base = on.filter((id) => (group.base_lights || []).includes(id));
    const rest = on.filter((id) => !base.includes(id));
    if (!on.length) return [];
    if (!base.length) {
      return [own.length ? { ...group, lights: group.lights.filter((id) => !own.includes(id)), lights_on: rest } : group];
    }
    if (!rest.length) return [{ ...group, lights_on: base, source: "base", can_shorten: false, daylight: null }];
    return [
      {
        ...group,
        lights: group.lights.filter((id) => !base.includes(id) && !own.includes(id)),
        lights_on: rest,
        source: group.source === "base" ? "other" : group.source,
      },
      { lights: base, lights_on: base, source: "base" },
    ];
  });
  return [...groups, ...devices];
}

function roomsWith(state, test) {
  const status = state?.room_status || {};
  return (state?.rooms || [])
    .map((room) => ({ room, s: status[room.id] || {} }))
    .filter(({ s }) => litGroups(s).some(test));
}

/** Rooms with at least one light on, as shown in the overview (pure, testable).
 *  The Grundlicht counts as off, those rooms are listed by `baseRooms`. */
export function litRooms(state) {
  return roomsWith(state, (group) => group.source !== "base");
}

/** All rooms where the Grundlicht is on, also those with other light besides it. */
export function baseRooms(state) {
  return roomsWith(state, (group) => group.source === "base");
}

function baseRoomsHtml(rooms) {
  if (!rooms.length) return "";
  const names = rooms.map(({ room, s }) => {
    const until = s.base?.until ? ` <span class="item-meta">bis ${escapeHtml(s.base.until)}</span>` : "";
    return `<span class="badge badge-info">${escapeHtml(room.name)}${until}</span>`;
  });
  return `<section class="section ov-base"><ha-icon icon="mdi:weather-night"></ha-icon> <b>Grundlicht an:</b> ${names.join(" ")}</section>`;
}

/** How many lights of all rooms exist and are on; a light in two rooms counts once. So does a
 *  light group, also if the rules treat some of its lamps on their own (`inside`). */
export function lightTotals(state) {
  const all = new Set();
  const on = new Set();
  for (const room of state?.rooms || []) {
    for (const group of state.room_status?.[room.id]?.groups || []) {
      const whole = (id) => group.inside?.[id] || id;
      (group.lights || []).forEach((id) => all.add(whole(id)));
      (group.lights_on || []).forEach((id) => on.add(whole(id)));
    }
  }
  return { on: on.size, total: all.size };
}

/** Signature of all room lights' on/off and values, to re-render on hass changes. */
export function lightSignature(state, hass) {
  const ids = new Set(
    (state?.rooms || []).flatMap((r) => [
      ...(r.lights || []),
      ...(state.room_status?.[r.id]?.groups || []).flatMap((group) => Object.keys(group.inside || {})),
    ])
  );
  return [...ids]
    .sort()
    .map((id) => {
      const st = hass?.states?.[id];
      const a = st?.attributes || {};
      return `${id}=${st?.state}/${a.brightness ?? ""}/${a.color_temp_kelvin ?? ""}/${(a.rgb_color || []).join(",")}`;
    })
    .join("|");
}

/** Small icon-only button: this light goes off in 5 seconds instead of the full time. */
function shortenButton(room, group) {
  const label = `Timer auf 5 Sekunden verkürzen${group.motion ? ", sobald keine Bewegung mehr ist" : ""}`;
  return `<button class="ov-shorten" data-ov-shorten="${escapeHtml(group.control_room_id || room.id)}" data-light="${escapeHtml(group.lights[0])}" title="${label}" aria-label="${label}"><ha-icon icon="mdi:motion-sensor-off"></ha-icon></button>`;
}

function groupHtml(group, ctx) {
  const { hass, nowSec, phases, multi, room, state, catalog } = ctx;
  const control = group.control_room_id ? state.rooms.find((r) => r.id === group.control_room_id) : room;
  const autos = group.source === "other" ? automationsBehind(group, control, state, hass) : [];
  const src = autos.length ? SOURCE.automation : SOURCE[group.source] || SOURCE.other;
  const lines = [];
  if (control && control.id !== room.id) {
    lines.push(`<ha-icon icon="mdi:tune"></ha-icon> Steuerung über ${escapeHtml(control.name)}`);
  }
  if (autos.length) {
    lines.push(`<ha-icon icon="mdi:robot-outline"></ha-icon> ${autos.map((eid) => escapeHtml(entityName(eid, hass, catalog))).join(", ")}`);
  }
  if (group.source === "motion") {
    if (group.motion) {
      lines.push(`<ha-icon icon="mdi:run"></ha-icon> Bewegung erkannt · Timer startet, sobald keine Bewegung mehr (${formatOffDelay(group.off_minutes)}${group.off_auto ? ", automatisch" : ""})`);
    } else if (group.off_at) {
      const back = group.off_action === "base";
      const notes = [];
      if (!back && group.off_action && group.off_action !== "off") notes.push(OFF_ACTION[group.off_action] || group.off_action);
      if (group.off_auto) notes.push("automatisch");
      const after = notes.length ? ` (${notes.join(", ")})` : "";
      lines.push(`<ha-icon icon="mdi:timer-outline"></ha-icon> ${back ? "Zurück auf Grundlicht" : "Aus"} in ${countdown(group.off_at, nowSec)} · um ${clock(group.off_at)}${after}`);
    } else if (group.off_action === "keep") {
      lines.push('<ha-icon icon="mdi:timer-off-outline"></ha-icon> Kein Aus-Timer (Licht bleibt an)');
    }
  } else if (group.source === "switch" && group.switch_pause_minutes == null) {
    lines.push('<ha-icon icon="mdi:timer-off-outline"></ha-icon> Kein Aus-Timer, bleibt an bis zum nächsten Schalterdruck');
  } else if (group.source === "contact") {
    lines.push('<ha-icon icon="mdi:timer-off-outline"></ha-icon> Kein Aus-Timer, geht beim Schließen aus');
  }
  if (group.device) {
    const { state: now, since, until, ends_at: ends } = group.device;
    if (now === "follow" && until) lines.push(`<ha-icon icon="mdi:timer-outline"></ha-icon> Gerät ist fertig, Licht aus in ${countdown(until, nowSec)}`);
    else if (since) lines.push(`<ha-icon icon="mdi:play-circle-outline"></ha-icon> Seit ${clock(since)}${ends ? ` · höchstens bis ${clock(ends)}` : ""}`);
  }
  if (group.quiet_minutes != null) {
    lines.push(`<ha-icon icon="mdi:motion-sensor-off"></ha-icon> Nach „Licht aus“ gesperrt, ${group.paused_until ? `frei in ${countdown(group.paused_until, nowSec)} ohne Bewegung` : `bis ${group.quiet_minutes} min niemand gesehen wurde`}`);
  } else if (group.switch_pause_minutes != null) {
    lines.push(`<ha-icon icon="mdi:motion-sensor-off"></ha-icon> Nach „Licht an“ pausiert, ${group.paused_until ? `wieder aktiv in ${countdown(group.paused_until, nowSec)} ohne Bewegung` : `bis ${group.switch_pause_minutes} min niemand gesehen wurde`}`);
  } else if (group.paused_until) {
    lines.push(`<ha-icon icon="mdi:motion-sensor-off"></ha-icon> Bewegungsmelder gesperrt noch ${countdown(group.paused_until, nowSec)} · bis ${clock(group.paused_until)}`);
  }
  if (group.daylight) {
    const phase = phases[group.daylight.phase] || group.daylight.phase;
    lines.push(`<ha-icon icon="mdi:weather-sunset"></ha-icon> Tagesverlauf ${escapeHtml(phase)} · ${group.daylight.brightness_pct} % · ${group.daylight.kelvin} K`);
  }
  const lights = (group.lights_on || []).map((id) => {
    const st = hass?.states?.[id];
    const name = entityName(id, hass, catalog);
    const d = lightDetail(st);
    return `<div class="ov-light">${d.swatch || '<ha-icon icon="mdi:lightbulb-on" style="--mdc-icon-size:16px;color:#f59e0b;"></ha-icon>'}
      <span>${escapeHtml(name)}</span>${d.text ? `<span class="item-meta">${escapeHtml(d.text)}</span>` : ""}</div>`;
  });
  const off = (group.lights || []).length - (group.lights_on || []).length;
  return `<div class="ov-group ${multi ? "multi" : ""}">
    <div class="ov-source"><ha-icon icon="${src.icon}"></ha-icon> ${src.label}${group.device ? `: ${escapeHtml(group.device.name || "Gerät")}` : ""}${group.can_shorten ? shortenButton(room, group) : ""}</div>
    ${lines.map((l) => `<div class="ov-line">${l}</div>`).join("")}
    <div class="ov-lights">${lights.join("")}${off > 0 ? `<div class="item-meta">${off} weitere aus</div>` : ""}</div>
  </div>`;
}

export function renderOverviewTab(panel) {
  const st = panel._state;
  const hass = panel._hass;
  const nowSec = Date.now() / 1000;
  const phases = Object.fromEntries((st.daylight?.phases || []).map((p) => [p.id, p.name]));
  const lit = litRooms(st);
  const base = baseRoomsHtml(baseRooms(st));
  const enabled = st.enabled !== false;

  if (!lit.length) {
    return `${base}<section class="section ov-empty">
      <ha-icon icon="mdi:lightbulb-off-outline"></ha-icon>
      <div><b>${base ? "Sonst ist gerade" : "Gerade ist"} in keinem Raum Licht an.</b>
      <div class="item-meta">Sobald ein Licht angeht, erscheint der Raum hier mit Auslöser und Timer.</div></div>
    </section>`;
  }

  return `${base}<div class="grid ov-grid">
    ${lit.map(({ room, s }) => {
      const groups = litGroups(s);
      const multi = groups.length > 1;
      const controlled = enabled || s.room_switch;
      return `<div class="card room-card ov-card" style="--accent:${escapeHtml(room.color || "#3b82f6")};">
        <div class="card-title-row">
          <div class="iq-icon lit"><ha-icon icon="${escapeHtml(room.icon || "mdi:sofa-outline")}"></ha-icon></div>
          <div>
            <div class="card-name">${escapeHtml(room.name)}</div>
            <div class="item-meta">${controlled ? `Modus ${escapeHtml(st.active_profile_name || "")}` : "IQLight steuert diesen Raum gerade nicht"}${(s.windows_open || []).length ? " · Fenster offen" : ""}</div>
          </div>
        </div>
        ${groups.map((g) => groupHtml(g, { hass, nowSec, phases, multi, room, state: st, catalog: panel._catalog })).join("")}
        ${s.last_event ? `<div class="item-meta ov-last">${escapeHtml(s.last_event)} · ${formatTimestamp(s.last_event_at)}</div>` : ""}
        ${s.status === "paused" || s.partially_paused
          ? `<div class="card-actions"><button class="btn btn-sm" data-ov-resume="${escapeHtml(room.id)}"><ha-icon icon="mdi:play"></ha-icon> Bewegungsmelder wieder freigeben</button></div>`
          : ""}
      </div>`;
    }).join("")}
  </div>`;
}

export function bindOverviewTab(panel) {
  panel.shadowRoot.querySelectorAll("[data-ov-resume]").forEach((el) =>
    el.addEventListener("click", async () => {
      try {
        const res = await panel._hass.callWS({ type: "iqlight/room/resume", room_id: el.dataset.ovResume });
        if (res?.state) panel._state = res.state;
        panel._showToast("Bewegungsmelder wieder aktiv");
      } catch (err) {
        panel._showToast(`Fehler: ${err?.message || err}`, true);
      }
    })
  );
  panel.shadowRoot.querySelectorAll("[data-ov-shorten]").forEach((el) =>
    el.addEventListener("click", async () => {
      el.disabled = true;
      try {
        // The new countdown arrives with the live update.
        await panel._hass.callWS({ type: "iqlight/room/shorten_off", room_id: el.dataset.ovShorten, light: el.dataset.light });
      } catch (err) {
        el.disabled = false;
        panel._showToast(`Fehler: ${err?.message || err}`, true);
      }
    })
  );
}

/** Updates only the countdown numbers, once a second, without a re-render. */
export function tickOverview(root) {
  const nowSec = Date.now() / 1000;
  let expired = false;
  root.querySelectorAll(".ov-countdown[data-until]").forEach((el) => {
    const left = Number(el.dataset.until) - nowSec;
    if (left <= 0) expired = true;
    el.textContent = formatCountdown(left);
  });
  return expired;
}

export const OVERVIEW_CSS = `
.ov-grid { margin-top: 0; }
.ov-card .card-title-row { margin-bottom: 10px; }
.ov-group { display: grid; gap: 6px; }
.ov-group.multi { border-top: 1px solid var(--iq-line, rgba(127,127,127,0.2)); padding-top: 10px; margin-top: 10px; }
.ov-group.multi:first-of-type { border-top: 0; padding-top: 0; margin-top: 0; }
.ov-source { font-weight: 700; font-size: 13px; display: flex; align-items: center; gap: 6px; }
.ov-shorten {
  position: relative;
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  margin: -6px 0 -6px 6px;
  padding: 0;
  border: 1px solid var(--iq-line);
  border-radius: 8px;
  background: transparent;
  color: var(--iq-ink);
  cursor: pointer;
}
.ov-shorten::after { content: ""; position: absolute; inset: -8px; } /* easier to hit with a finger */
.ov-shorten:hover { background: var(--iq-soft); }
.ov-shorten:disabled { opacity: 0.5; cursor: default; }
.ov-line { font-size: 13px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ov-source ha-icon, .ov-line ha-icon { --mdc-icon-size: 16px; opacity: 0.8; }
.ov-countdown { font-variant-numeric: tabular-nums; }
.ov-lights { display: grid; gap: 4px; margin-top: 2px; }
.ov-light { display: flex; align-items: center; gap: 8px; font-size: 13px; }
.ov-light .item-meta { margin-left: auto; }
.ov-last { margin-top: 10px; }
.ov-base { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 13px; }
.ov-empty { display: flex; align-items: center; gap: 12px; }
.ov-empty > ha-icon { --mdc-icon-size: 32px; opacity: 0.6; }
`;
