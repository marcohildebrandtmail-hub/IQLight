/* IQLight 0.2.0 · pure frontend utilities · zero dependencies */

export const PRESET_ICONS = [
  "mdi:lightbulb-group",
  "mdi:party-popper",
  "mdi:halloween",
  "mdi:pine-tree",
  "mdi:movie-open",
  "mdi:sofa",
  "mdi:weather-night",
  "mdi:candle",
  "mdi:palette-outline",
  "mdi:brightness-auto",
  "mdi:home-lightbulb",
  "mdi:sparkles",
  "mdi:white-balance-sunny",
  "mdi:account-group",
  "mdi:pine-tree-variant-outline",
  "mdi:cake-variant",
];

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

export function profileStatsText(profile) {
  const count = Array.isArray(profile?.items) ? profile.items.length : 0;
  if (profile?.id === "normal") return "Alltags-Automatik aktiv";
  if (profile?.id === "free_design" && count === 0) return "Sperrt Automatik ohne Lichtwechsel";
  if (count === 0) return "Keine Lichter hinterlegt";
  return count === 1 ? "1 Element" : `${count} Elemente`;
}
