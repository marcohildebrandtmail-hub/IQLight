"""Combined CCT lights: pair separate warm/cold dimmer channels into one kelvin light.

Multi-channel controllers like Shelly Plus RGBW PM expose separate brightness-only
``light.*`` entities for warm white and cold white LED strips. This module provides:

- the persisted ``CombinedLight`` model,
- pure CCT mixing math (``cct_to_channels`` / ``channels_to_cct``) in two modes:
  ``max`` (default: like dual-white CCT controllers, 4600 K at 90 % = 90 % warm + 90 % cold)
  and ``constant`` (constant power: warm + cold = brightness),
- automatic pairing heuristics for common German/English warm/cold naming patterns
  plus adjacent-channel fallback on the same controller.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util.color import color_rgbw_to_rgb, color_temperature_to_rgb

from .group_members import group_members
from .room_models import _domain, _optional_entity, _slug

DEFAULT_MIN_KELVIN = 2700
DEFAULT_MAX_KELVIN = 6500
MIN_KELVIN_OFFSET = -1500
MAX_KELVIN_OFFSET = 1500
MIN_BRIGHTNESS_SCALE = 25
MAX_BRIGHTNESS_SCALE = 200
# Brightness per lamp, either one factor for every brightness ("percent") or what the lamp
# gets at two brightnesses of the room ("points"). The two ranges cover the same as the
# factor and never touch, so more light in the room always means more light on the lamp.
BRIGHTNESS_MODES = ("percent", "points")
LOW_POINT = 10
HIGH_POINT = 100
MIN_LOW, MAX_LOW = 1, 20
MIN_HIGH, MAX_HIGH = 25, 100
_MIN_KELVIN_LO = 1500
_MIN_KELVIN_HI = 6500
_MAX_KELVIN_LO = 2000
_MAX_KELVIN_HI = 10000

MIX_MODES = ("max", "constant")
DEFAULT_MIX_MODE = "max"
_NON_CCT_COLOR_MODES = frozenset({"rgb", "rgbw", "rgbww", "hs", "xy", "color_temp"})
_GENERIC_BASES = frozenset({"light", "licht", "kanal", "channel", "led", "lamp", "lampe", "strip"})

_COMPACT_WARM_RE = re.compile(r"^(.+?)\s+([hvolur])w$", re.I)
_COMPACT_COLD_RE = re.compile(r"^(.+?)\s+([hvolur])k$", re.I)

_WARM_SUFFIX_RE = re.compile(
    r"^(.+?)[\s_-]+(?:warm[-_\s]*wei(?:ss|ß)|warm[-_\s]*white|warm|ww|w)$",
    re.I,
)
_COLD_SUFFIX_RE = re.compile(
    r"^(.+?)[\s_-]+(?:kalt[-_\s]*wei(?:ss|ß)|(?:cool|cold)[-_\s]*white|kalt|cool|cold|kw|cw|k|c)$",
    re.I,
)
_CHANNEL_RE_UID = re.compile(r"light:(\d+)$", re.I)
_CHANNEL_RE_EID = re.compile(r"_light_(\d+)$", re.I)
_TRAILING_SEP_RE = re.compile(r"[\s_\-:]+$")
_EXPAND_POS_RE = re.compile(r"\s+([hv])$", re.I)


def _clamp_int(raw: Any, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(round(float(raw)))))
    except (TypeError, ValueError):
        return default


def new_combined_light_id(name: str, existing: set[str] | dict[str, Any]) -> str:
    """Create a unique slugified ID for a combined light."""
    base = _slug(name, fallback="kombi")
    cid = base
    suffix = 2
    while cid in existing:
        cid = f"{base}_{suffix}"
        suffix += 1
    return cid


@dataclass
class LightCalibration:
    """Per-light kelvin shift, brightness correction and use of the white channel.

    The values of the brightness mode that is not in use are kept, so nothing is lost
    when switching back and forth.
    """

    kelvin_offset: int = 0
    brightness_scale: int = 100
    brightness_mode: str = "percent"
    brightness_low: int = LOW_POINT  # % on the lamp when the room is at LOW_POINT %
    brightness_high: int = HIGH_POINT  # % on the lamp when the room is at HIGH_POINT %
    # The lamp reports a white channel, but no white LEDs are connected to it. Home
    # Assistant would move the white part of every colour there, where it gets lost.
    rgb_only: bool = False

    def keeps_brightness(self) -> bool:
        """True if the lamp simply gets the brightness of the room."""
        if self.brightness_mode == "points":
            return (self.brightness_low, self.brightness_high) == (LOW_POINT, HIGH_POINT)
        return self.brightness_scale == 100

    def is_identity(self) -> bool:
        return self.kelvin_offset == 0 and self.keeps_brightness() and not self.rgb_only

    def lamp_brightness(self, room: float, full: int = 255) -> int:
        """What the lamp gets when the room is at `room` (1..full)."""
        if self.brightness_mode != "points":
            return max(1, min(full, int(round(room * self.brightness_scale / 100.0))))
        x, low, high = self._points(full)
        if room <= x:
            value = room * low / x
        else:
            value = low + (room - x) * (high - low) / (full - x)
        # Below 1 % some dimmers (Shelly) switch the lamp off.
        return max(1, int(round(full / 100.0)), min(full, int(round(value))))

    def room_brightness(self, lamp: float, full: int = 255) -> int:
        """Inverse of `lamp_brightness`: at which brightness the lamp gets `lamp`."""
        if self.brightness_mode != "points":
            value = lamp * 100.0 / self.brightness_scale
        else:
            x, low, high = self._points(full)
            if lamp <= low:
                value = lamp * x / low
            else:
                value = x + (lamp - low) * (full - x) / (high - low)
        return max(1, min(full, int(round(value))))

    def _points(self, full: int) -> tuple[float, float, float]:
        """Room brightness of the low point, and what the lamp gets at both points."""
        low, high = self.brightness_low, self.brightness_high
        return full * LOW_POINT / 100.0, full * low / 100.0, full * high / 100.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "kelvin_offset": self.kelvin_offset,
            "brightness_scale": self.brightness_scale,
            "brightness_mode": self.brightness_mode,
            "brightness_low": self.brightness_low,
            "brightness_high": self.brightness_high,
            **({"rgb_only": True} if self.rgb_only else {}),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> LightCalibration:
        if not isinstance(raw, dict):
            return cls()
        mode = str(raw.get("brightness_mode") or "").strip().lower()
        return cls(
            kelvin_offset=_clamp_int(
                raw.get("kelvin_offset"), 0, MIN_KELVIN_OFFSET, MAX_KELVIN_OFFSET
            ),
            brightness_scale=_clamp_int(
                raw.get("brightness_scale"), 100, MIN_BRIGHTNESS_SCALE, MAX_BRIGHTNESS_SCALE
            ),
            brightness_mode=mode if mode in BRIGHTNESS_MODES else "percent",
            brightness_low=_clamp_int(raw.get("brightness_low"), LOW_POINT, MIN_LOW, MAX_LOW),
            brightness_high=_clamp_int(
                raw.get("brightness_high"), HIGH_POINT, MIN_HIGH, MAX_HIGH
            ),
            rgb_only=raw.get("rgb_only") is True,
        )


def white_without_white_channel(kelvin: float) -> list[int]:
    """`rgbw_color` that shows this white with red, green and blue alone."""
    return [*(round(value) for value in color_temperature_to_rgb(kelvin)), 0]


def _without_white_channel(item: Any, modes: Collection[str]) -> Any:
    """The same colour or white, with the white channel off."""
    if item.color_temp_kelvin is not None:
        if "color_temp" in modes:
            return item  # the lamp mixes its white itself
        rgbw = white_without_white_channel(item.color_temp_kelvin)
    elif item.rgbw_color is not None:
        rgbw = [*color_rgbw_to_rgb(*item.rgbw_color), 0]
    elif item.rgb_color is not None:
        rgbw = [*item.rgb_color, 0]
    else:
        return item
    return replace(item, color_temp_kelvin=None, rgb_color=None, rgbw_color=rgbw)


def calibrate_profile_item(
    item: Any, cal: LightCalibration | None, modes: Collection[str] = ()
) -> Any:
    """Return a copy of a ProfileItem with light calibration applied (never mutates).

    `modes`: the `supported_color_modes` of the lamp.
    """
    if (
        cal is None
        or cal.is_identity()
        or getattr(item, "domain", None) != "light"
        or getattr(item, "state", None) != "on"
    ):
        return item
    updates: dict[str, int] = {}
    if item.brightness is not None and not cal.keeps_brightness():
        updates["brightness"] = cal.lamp_brightness(item.brightness)
    if item.color_temp_kelvin is not None and cal.kelvin_offset != 0:
        updates["color_temp_kelvin"] = max(
            1500, min(10000, int(round(item.color_temp_kelvin + cal.kelvin_offset)))
        )
    item = replace(item, **updates) if updates else item
    return _without_white_channel(item, modes) if cal.rgb_only else item


def uncalibrate_profile_item(item: Any, cal: LightCalibration | None) -> Any:
    """Inverse of `calibrate_profile_item` for values read from the light itself.

    Captured values are calibrated again when they are applied. Without this a light with
    a correction would come back darker or warmer than it was.
    """
    if cal is None or cal.is_identity() or item.domain != "light" or item.state != "on":
        return item
    updates: dict[str, int] = {}
    if item.brightness is not None and not cal.keeps_brightness():
        updates["brightness"] = cal.room_brightness(item.brightness)
    if item.color_temp_kelvin is not None and cal.kelvin_offset != 0:
        updates["color_temp_kelvin"] = max(
            1500, min(10000, int(round(item.color_temp_kelvin - cal.kelvin_offset)))
        )
    return replace(item, **updates) if updates else item


@dataclass
class CombinedLight:
    """A virtual CCT light backed by one warm-white and one cold-white channel."""

    id: str
    name: str
    warm_entity_id: str
    cold_entity_id: str
    min_kelvin: int = DEFAULT_MIN_KELVIN
    max_kelvin: int = DEFAULT_MAX_KELVIN
    area_id: str | None = None
    calibration: LightCalibration = field(default_factory=LightCalibration)
    mix_mode: str = DEFAULT_MIX_MODE

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "warm_entity_id": self.warm_entity_id,
            "cold_entity_id": self.cold_entity_id,
            "min_kelvin": self.min_kelvin,
            "max_kelvin": self.max_kelvin,
            "area_id": self.area_id,
            **self.calibration.to_dict(),
            "mix_mode": self.mix_mode,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CombinedLight:
        if not isinstance(raw, dict):
            raise ValueError("Kombi-Leuchte muss ein Objekt sein")
        name = str(raw.get("name", "")).strip()
        if not name:
            raise ValueError("Name der Kombi-Leuchte darf nicht leer sein")
        warm = _optional_entity(raw.get("warm_entity_id"), ("light",))
        cold = _optional_entity(raw.get("cold_entity_id"), ("light",))
        if not warm or not cold:
            raise ValueError("Warmweiß- und Kaltweiß-Kanal müssen gültige light.-Entitäten sein")
        if warm == cold:
            raise ValueError("Warmweiß- und Kaltweiß-Kanal müssen unterschiedlich sein")
        min_k = _clamp_int(
            raw.get("min_kelvin"), DEFAULT_MIN_KELVIN, _MIN_KELVIN_LO, _MIN_KELVIN_HI
        )
        max_k = _clamp_int(
            raw.get("max_kelvin"), DEFAULT_MAX_KELVIN, _MAX_KELVIN_LO, _MAX_KELVIN_HI
        )
        if max_k < min_k + 100:
            max_k = min(_MAX_KELVIN_HI, min_k + 100)
        area_raw = raw.get("area_id")
        area_id = area_raw.strip() or None if isinstance(area_raw, str) else None
        cid = _slug(str(raw.get("id", "")).strip() or name, fallback="kombi")
        mix_mode = str(raw.get("mix_mode") or DEFAULT_MIX_MODE).strip().lower()
        if mix_mode not in MIX_MODES:
            mix_mode = DEFAULT_MIX_MODE
        return cls(
            id=cid,
            name=name,
            warm_entity_id=warm,
            cold_entity_id=cold,
            min_kelvin=min_k,
            max_kelvin=max_k,
            area_id=area_id,
            calibration=LightCalibration.from_dict(raw),
            mix_mode=mix_mode,
        )


def cct_to_channels(
    brightness: int,
    kelvin: int,
    min_kelvin: int = DEFAULT_MIN_KELVIN,
    max_kelvin: int = DEFAULT_MAX_KELVIN,
    cal: LightCalibration | None = None,
    mix_mode: str = "constant",
) -> tuple[int, int]:
    """Convert target (brightness 0..255, kelvin) into (warm, cold) channel brightness.

    ``constant``: warm + cold = brightness (half of each channel in the middle).
    ``max``: the stronger channel always carries the full brightness, the other one
    fades in towards the middle (4600 K at 90 % → 90 % warm + 90 % cold).
    """
    bri_in = max(0, min(255, int(round(brightness))))
    if bri_in <= 0:
        return 0, 0
    cal = cal or LightCalibration()
    bri = cal.lamp_brightness(bri_in)
    shifted_k = max(min_kelvin, min(max_kelvin, float(kelvin) + float(cal.kelvin_offset)))
    span = max(1, max_kelvin - min_kelvin)
    ratio = max(0.0, min(1.0, (shifted_k - min_kelvin) / span))
    if mix_mode == "max":
        warm = int(round(bri * min(1.0, 2.0 * (1.0 - ratio))))
        cold = int(round(bri * min(1.0, 2.0 * ratio)))
    else:
        warm = int(round(bri * (1.0 - ratio)))
        cold = int(round(bri * ratio))
    if warm == 0 and cold == 0:
        if ratio <= 0.5:
            warm = 1
        else:
            cold = 1
    return min(255, warm), min(255, cold)


def channels_to_cct(
    warm_on: bool,
    warm_bri: int | None,
    cold_on: bool,
    cold_bri: int | None,
    min_kelvin: int = DEFAULT_MIN_KELVIN,
    max_kelvin: int = DEFAULT_MAX_KELVIN,
    cal: LightCalibration | None = None,
    mix_mode: str = "constant",
) -> tuple[bool, int | None, int | None]:
    """Infer (is_on, brightness 1..255, kelvin) from live warm/cold dimmer states."""
    w = max(0, int(round(warm_bri)) if warm_bri is not None else 255) if warm_on else 0
    c = max(0, int(round(cold_bri)) if cold_bri is not None else 255) if cold_on else 0
    total = w + c
    if total <= 0:
        return False, None, None
    if mix_mode == "max":
        level = max(w, c)
        ratio = c / (2.0 * w) if w >= c else 1.0 - w / (2.0 * c)
    else:
        level = total
        ratio = c / total
    raw_kelvin = min_kelvin + ratio * (max_kelvin - min_kelvin)
    cal = cal or LightCalibration()
    kelvin = int(round(raw_kelvin - float(cal.kelvin_offset)))
    kelvin = max(min_kelvin, min(max_kelvin, kelvin))
    return True, cal.room_brightness(level), kelvin


def _parse_single_text(text: str) -> tuple[str, str, bool] | None:
    """Return (base_name, role, from_compact) or None."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return None

    m = _COMPACT_WARM_RE.match(cleaned)
    if m:
        base = _TRAILING_SEP_RE.sub("", f"{m.group(1)} {m.group(2).upper()}")
        if base and base.lower() not in _GENERIC_BASES:
            return base, "warm", True
    m = _COMPACT_COLD_RE.match(cleaned)
    if m:
        base = _TRAILING_SEP_RE.sub("", f"{m.group(1)} {m.group(2).upper()}")
        if base and base.lower() not in _GENERIC_BASES:
            return base, "cold", True

    m = _WARM_SUFFIX_RE.match(cleaned)
    if m:
        base = _TRAILING_SEP_RE.sub("", m.group(1))
        if base and base.lower() not in _GENERIC_BASES:
            return base, "warm", False
    m = _COLD_SUFFIX_RE.match(cleaned)
    if m:
        base = _TRAILING_SEP_RE.sub("", m.group(1))
        if base and base.lower() not in _GENERIC_BASES:
            return base, "cold", False

    return None


def prettify_pair_name(raw_base: str, *, from_compact: bool = False) -> str:
    """Clean up a detected pair base name, expanding HW/HK and VW/VK hints."""
    cleaned = _TRAILING_SEP_RE.sub("", re.sub(r"\s+", " ", (raw_base or "").strip()))
    if not from_compact:
        return cleaned

    def _expand(match: re.Match[str]) -> str:
        letter = match.group(1).upper()
        return " Hinten" if letter == "H" else " Vorne"

    return _EXPAND_POS_RE.sub(_expand, cleaned)


def _iter_registry_entries(reg: Any) -> list[Any]:
    """Iterate entries across both real HA EntityRegistry and unit-test stubs."""
    if reg is None:
        return []
    entities = getattr(reg, "entities", None)
    if entities is not None and hasattr(entities, "values"):
        return list(entities.values())
    items = getattr(reg, "_items", None)
    if items is not None and hasattr(items, "values"):
        return list(items.values())
    return []


def _parse_channel_index(unique_id: str | None, entity_id: str) -> int | None:
    if unique_id:
        m = _CHANNEL_RE_UID.search(unique_id)
        if m:
            return int(m.group(1))
    m = _CHANNEL_RE_EID.search(entity_id)
    if m:
        return int(m.group(1))
    return None


def _is_brightness_only_light(state: Any, platform: str) -> bool:
    attrs = getattr(state, "attributes", None) or {}
    if attrs.get("is_hue_group") or group_members(state):
        return False
    modes_raw = attrs.get("supported_color_modes")
    if isinstance(modes_raw, (list, tuple)) and modes_raw:
        modes = {str(m).lower() for m in modes_raw}
        if modes & _NON_CCT_COLOR_MODES:
            return False
        if modes == {"onoff"}:
            return False
        return "brightness" in modes
    return platform == "shelly"


def _make_candidate(
    warm: dict[str, Any],
    cold: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    name = prettify_pair_name(warm["base"], from_compact=warm["from_compact"])
    if not name:
        name = prettify_pair_name(cold["base"], from_compact=cold["from_compact"])
    return {
        "name": name,
        "warm_entity_id": warm["entity_id"],
        "warm_name": warm["name"],
        "cold_entity_id": cold["entity_id"],
        "cold_name": cold["name"],
        "area_id": warm["area_id"] or cold["area_id"],
        "min_kelvin": DEFAULT_MIN_KELVIN,
        "max_kelvin": DEFAULT_MAX_KELVIN,
        "reason": reason,
    }


def detect_combined_candidates(
    hass: HomeAssistant,
    existing: list[CombinedLight] | None = None,
) -> list[dict[str, Any]]:
    """Auto-detect unpaired warm/cold brightness-only channel pairs in Home Assistant."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    used_entities: set[str] = set()
    for cl in existing or []:
        used_entities.add(cl.warm_entity_id)
        used_entities.add(cl.cold_entity_id)

    reg_by_eid: dict[str, Any] = {}
    for entry in _iter_registry_entries(ent_reg):
        eid = getattr(entry, "entity_id", None)
        if isinstance(eid, str):
            reg_by_eid[eid] = entry

    channels: list[dict[str, Any]] = []
    for st in sorted(hass.states.async_all(), key=lambda s: s.entity_id):
        eid = st.entity_id
        if _domain(eid) != "light" or eid in used_entities:
            continue
        attrs = getattr(st, "attributes", None) or {}
        if "iqlight_combined_id" in attrs:
            continue
        reg_entry = reg_by_eid.get(eid) or (ent_reg.async_get(eid) if ent_reg else None)
        if reg_entry is not None and getattr(reg_entry, "disabled_by", None):
            continue
        platform = str(getattr(reg_entry, "platform", "") or "").lower()
        if platform == "iqlight":
            continue
        if not _is_brightness_only_light(st, platform):
            continue

        dev = None
        dev_id = getattr(reg_entry, "device_id", None) if reg_entry is not None else None
        if dev_id and dev_reg is not None:
            dev = dev_reg.async_get(dev_id)

        area_id = (
            getattr(reg_entry, "area_id", None)
            or (getattr(dev, "area_id", None) if dev is not None else None)
            or None
        )
        name = str(
            attrs.get("friendly_name")
            or (getattr(reg_entry, "name", None) if reg_entry is not None else None)
            or (getattr(dev, "name_by_user", None) if dev is not None else None)
            or (getattr(dev, "name", None) if dev is not None else None)
            or eid
        ).strip()
        config_entry_id = getattr(reg_entry, "config_entry_id", None) if reg_entry else None
        unique_id = getattr(reg_entry, "unique_id", None) if reg_entry else None
        parsed = _parse_single_text(name)
        if parsed is None:
            slug_part = eid.split(".", 1)[-1].replace("_", " ")
            parsed = _parse_single_text(slug_part)
        if parsed is None:
            continue
        base, role, from_compact = parsed
        channels.append(
            {
                "entity_id": eid,
                "name": name,
                "base": base,
                "base_key": base.lower(),
                "role": role,
                "from_compact": from_compact,
                "area_id": area_id,
                "config_entry_id": config_entry_id,
                "channel_index": _parse_channel_index(unique_id, eid),
            }
        )

    matched: set[str] = set()
    candidates: list[dict[str, Any]] = []

    # Pass 1a: exact base name + warm/cold on the same controller (config_entry_id).
    for ch in channels:
        if ch["role"] != "warm" or ch["entity_id"] in matched or not ch["config_entry_id"]:
            continue
        partner = next(
            (
                other
                for other in channels
                if other["role"] == "cold"
                and other["entity_id"] not in matched
                and other["config_entry_id"] == ch["config_entry_id"]
                and other["base_key"] == ch["base_key"]
            ),
            None,
        )
        if partner is not None:
            matched.add(ch["entity_id"])
            matched.add(partner["entity_id"])
            candidates.append(_make_candidate(ch, partner, "Gleicher Controller"))

    # Pass 1b: exact base name + warm/cold in the same area.
    for ch in channels:
        if ch["role"] != "warm" or ch["entity_id"] in matched or not ch["area_id"]:
            continue
        partner = next(
            (
                other
                for other in channels
                if other["role"] == "cold"
                and other["entity_id"] not in matched
                and other["area_id"] == ch["area_id"]
                and other["base_key"] == ch["base_key"]
            ),
            None,
        )
        if partner is not None:
            matched.add(ch["entity_id"])
            matched.add(partner["entity_id"])
            candidates.append(_make_candidate(ch, partner, "Gleicher Bereich"))

    # Pass 2: adjacent channels (0,1) or (2,3) on the same controller.
    by_ce: dict[str, list[dict[str, Any]]] = {}
    for ch in channels:
        if ch["entity_id"] in matched or not ch["config_entry_id"]:
            continue
        if ch["channel_index"] is None:
            continue
        by_ce.setdefault(ch["config_entry_id"], []).append(ch)

    for ce_items in by_ce.values():
        by_idx = {ch["channel_index"]: ch for ch in ce_items}
        for idx_a, idx_b in ((0, 1), (2, 3)):
            a = by_idx.get(idx_a)
            b = by_idx.get(idx_b)
            if not a or not b:
                continue
            if a["entity_id"] in matched or b["entity_id"] in matched:
                continue
            if {a["role"], b["role"]} == {"warm", "cold"}:
                warm = a if a["role"] == "warm" else b
                cold = b if a["role"] == "warm" else a
                matched.add(warm["entity_id"])
                matched.add(cold["entity_id"])
                candidates.append(_make_candidate(warm, cold, "Gleicher Controller"))

    candidates.sort(key=lambda c: (c["area_id"] or "zzz", c["name"].lower()))
    return candidates
