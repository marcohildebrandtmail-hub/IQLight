"""Tagesverlauf („Natürliches Licht“): a global day plan of light phases.

Philips Hue has a dynamic "Natürliches Licht" scene; every other light (Shelly
warm/cold pairs, WLED, dimmers, RGBW strips) does not. IQLight keeps one global
day plan of phases. Each phase starts at a fixed time, relative to sunrise/sunset
(optionally clamped between two times) or at the time of an ``input_datetime``,
and carries default brightness/colour temperature for all non-scene lights.

Rooms switch the plan on per mode ("Bei Bewegung → Tagesverlauf") and may tune
each phase: own brightness/kelvin, an own scene, or fixed per-light values such as
a WLED preset or an RGBW colour.

Everything in this module is pure (no Home Assistant imports) so it is unit tested.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?$")
_ID_RE = re.compile(r"[^a-z0-9_]+")

START_TYPES = ("time", "sunrise", "sunset", "entity")
VALUE_SOURCES = ("fixed", "sun")
MINUTES_PER_DAY = 24 * 60


def parse_hm(raw: Any) -> int | None:
    """'HH:MM' or 'HH:MM:SS' → minutes after midnight (None if invalid)."""
    if not isinstance(raw, str):
        return None
    m = _HHMM_RE.match(raw.strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def format_hm(minutes: int) -> str:
    minutes %= MINUTES_PER_DAY
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _clean_hm(raw: Any) -> str | None:
    value = parse_hm(raw)
    return None if value is None else format_hm(value)


def _int(raw: Any, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(round(float(raw)))))
    except (TypeError, ValueError):
        return default


def _optional_int(raw: Any, lo: int, hi: int) -> int | None:
    if raw in ("", None):
        return None
    try:
        return max(lo, min(hi, int(round(float(raw)))))
    except (TypeError, ValueError):
        return None


def _source(raw: Any) -> str:
    value = str(raw or "").strip().lower()
    return value if value in VALUE_SOURCES else "fixed"


def _slug(text: str, fallback: str) -> str:
    raw = (
        text.strip()
        .lower()
        .replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )
    slug = _ID_RE.sub("_", raw).strip("_")
    return slug[:32] if slug else fallback


@dataclass
class DayPhase:
    """One phase of the day plan with its start rule and default light values."""

    id: str
    name: str
    start_type: str = "time"  # time | sunrise | sunset | entity
    time: str = "00:00"  # start for "time"; fallback when sun/entity are unknown
    offset_minutes: int = 0  # for sunrise / sunset
    not_before: str | None = None  # e.g. Abend: max(20:00, sunset + 34)
    not_after: str | None = None
    entity_id: str | None = None  # input_datetime for "entity"
    brightness_pct: int = 100
    kelvin: int = 3000
    glide: bool = True  # glide smoothly towards the next phase (False = hold, then jump)
    # "sun": brightness/kelvin follow the sun height: `brightness_pct`/`kelvin` when the
    # sun is at its highest today, `horizon_*` when it is at the horizon.
    source: str = "fixed"
    horizon_brightness_pct: int = 80
    horizon_kelvin: int = 3100

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "start_type": self.start_type,
            "time": self.time,
            "offset_minutes": self.offset_minutes,
            "not_before": self.not_before,
            "not_after": self.not_after,
            "entity_id": self.entity_id,
            "brightness_pct": self.brightness_pct,
            "kelvin": self.kelvin,
            "glide": self.glide,
            "source": self.source,
            "horizon_brightness_pct": self.horizon_brightness_pct,
            "horizon_kelvin": self.horizon_kelvin,
        }

    @classmethod
    def from_dict(cls, raw: Any, index: int = 0) -> DayPhase:
        if not isinstance(raw, dict):
            raise ValueError("Tagesphase muss ein Objekt sein")
        name = str(raw.get("name", "")).strip() or f"Phase {index + 1}"
        pid = _slug(str(raw.get("id", "")).strip() or name, f"phase_{index + 1}")
        start_type = str(raw.get("start_type", "time")).strip().lower()
        if start_type not in START_TYPES:
            start_type = "time"
        entity_id = raw.get("entity_id")
        entity_id = (
            entity_id.strip()
            if isinstance(entity_id, str) and entity_id.strip().startswith("input_datetime.")
            else None
        )
        if start_type == "entity" and not entity_id:
            start_type = "time"
        return cls(
            id=pid,
            name=name[:40],
            start_type=start_type,
            time=_clean_hm(raw.get("time")) or "00:00",
            offset_minutes=_int(raw.get("offset_minutes"), 0, -720, 720),
            not_before=_clean_hm(raw.get("not_before")),
            not_after=_clean_hm(raw.get("not_after")),
            entity_id=entity_id,
            brightness_pct=_int(raw.get("brightness_pct"), 100, 1, 100),
            kelvin=_int(raw.get("kelvin"), 3000, 1500, 10000),
            # Plans saved before v0.17 had no glide: the night keeps its value.
            glide=bool(raw.get("glide", pid != "nacht")),
            # Plans saved before v0.17: the day phase follows the sun from now on.
            source=_source(raw.get("source", "sun" if pid == "tag" else "fixed")),
            horizon_brightness_pct=_int(raw.get("horizon_brightness_pct"), 80, 1, 100),
            horizon_kelvin=_int(raw.get("horizon_kelvin"), 3100, 1500, 10000),
        )

    def start_minute(
        self,
        sunrise: int | None,
        sunset: int | None,
        entity_values: dict[str, str] | None = None,
    ) -> int:
        """Start of this phase today in minutes after midnight (local time)."""
        start = parse_hm(self.time) or 0
        if self.start_type == "sunrise" and sunrise is not None:
            start = sunrise + self.offset_minutes
        elif self.start_type == "sunset" and sunset is not None:
            start = sunset + self.offset_minutes
        elif self.start_type == "entity" and self.entity_id:
            value = parse_hm((entity_values or {}).get(self.entity_id))
            if value is not None:
                start = value
        start = max(0, min(MINUTES_PER_DAY - 1, start))
        lo = parse_hm(self.not_before)
        hi = parse_hm(self.not_after)
        if lo is not None and start < lo:
            start = lo
        if hi is not None and start > hi:
            start = hi
        return start


def default_phases() -> list[DayPhase]:
    """Marco's six phases, as his Hue "Natürliches Licht" rebuild in HA used them."""
    return [
        DayPhase("morgens", "Morgens", "time", "06:00", brightness_pct=60, kelvin=3200),
        DayPhase(
            "tag",
            "Tag",
            "time",
            "09:00",
            brightness_pct=100,
            kelvin=4600,
            source="sun",
            horizon_brightness_pct=80,
            horizon_kelvin=3100,
        ),
        DayPhase(
            "nachmittag", "Nachmittag", "sunset", "16:00", 4, brightness_pct=80, kelvin=3100
        ),
        DayPhase(
            "abend",
            "Abend",
            "sunset",
            "20:00",
            34,
            not_before="20:00",
            brightness_pct=35,
            kelvin=2900,
        ),
        DayPhase("spaetabend", "Spätabend", "time", "22:00", brightness_pct=20, kelvin=2700),
        # Night holds its dim value and the morning starts with a clean step at 06:00.
        DayPhase(
            "nacht", "Nacht", "time", "00:00", brightness_pct=10, kelvin=2700, glide=False
        ),
    ]


@dataclass
class DaylightPlan:
    """Global day plan used by every room/mode that has the Tagesverlauf on."""

    phases: list[DayPhase] = field(default_factory=default_phases)
    follow: bool = True  # lights on by motion follow the day curve
    transition_seconds: float = 30.0  # fade used when following a phase change
    follow_minutes: int = 5  # how often running lights are nudged along the curve

    def phase(self, phase_id: str | None) -> DayPhase | None:
        return next((p for p in self.phases if p.id == phase_id), None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "phases": [p.to_dict() for p in self.phases],
            "follow": self.follow,
            "transition_seconds": self.transition_seconds,
            "follow_minutes": self.follow_minutes,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> DaylightPlan:
        if not isinstance(raw, dict):
            return cls()
        phases: list[DayPhase] = []
        raw_phases = raw.get("phases")
        if isinstance(raw_phases, list):
            seen: set[str] = set()
            for idx, entry in enumerate(raw_phases[:12]):
                try:
                    phase = DayPhase.from_dict(entry, idx)
                except ValueError:
                    continue
                base, n = phase.id, 2
                while phase.id in seen:
                    phase.id = f"{base}_{n}"
                    n += 1
                seen.add(phase.id)
                phases.append(phase)
        try:
            transition = max(0.0, min(300.0, float(raw.get("transition_seconds", 30.0))))
        except (TypeError, ValueError):
            transition = 30.0
        return cls(
            phases=phases or default_phases(),
            follow=bool(raw.get("follow", True)),
            transition_seconds=transition,
            follow_minutes=_int(raw.get("follow_minutes"), 5, 1, 60),
        )

    def schedule(
        self,
        sunrise: int | None,
        sunset: int | None,
        entity_values: dict[str, str] | None = None,
    ) -> list[tuple[int, DayPhase]]:
        """Today's phases sorted by start minute (stable for equal starts)."""
        starts = [
            (p.start_minute(sunrise, sunset, entity_values), i, p)
            for i, p in enumerate(self.phases)
        ]
        starts.sort(key=lambda t: (t[0], t[1]))
        return [(m, p) for m, _i, p in starts]

    def active(
        self,
        now_minute: int,
        sunrise: int | None,
        sunset: int | None,
        entity_values: dict[str, str] | None = None,
    ) -> tuple[DayPhase, int, DayPhase, int] | None:
        """(active phase, its start, next phase, next start) for `now_minute`.

        Before the first start of the day the last phase of the day is still active
        (it began yesterday). Start minutes are minutes after today's midnight.
        """
        sched = self.schedule(sunrise, sunset, entity_values)
        if not sched:
            return None
        idx = -1
        for i, (start, _p) in enumerate(sched):
            if start <= now_minute:
                idx = i
        cur_start, cur = sched[idx]
        nxt_start, nxt = sched[(idx + 1) % len(sched)]
        return cur, cur_start, nxt, nxt_start

    def moment(
        self,
        now_minute: float,
        sunrise: int | None,
        sunset: int | None,
        entity_values: dict[str, str] | None = None,
        sun_factor: float | None = None,
    ) -> DayMoment | None:
        """Where we are on the day curve: phase, next phase and progress in between.

        `sun_factor` is today's sun height (0 = horizon or below, 1 = highest today).
        """
        active = self.active(int(now_minute), sunrise, sunset, entity_values)
        if active is None:
            return None
        cur, start, nxt, nxt_start = active
        fraction = 0.0
        if cur.glide and nxt is not cur:
            span = (nxt_start - start) % MINUTES_PER_DAY or MINUTES_PER_DAY
            elapsed = (now_minute - start) % MINUTES_PER_DAY
            fraction = max(0.0, min(1.0, elapsed / span))
        return DayMoment(cur, nxt, fraction, start, nxt_start, sun_factor)


@dataclass
class DayMoment:
    """A point on the day curve: `fraction` of the way from `phase` to `next_phase`."""

    phase: DayPhase
    next_phase: DayPhase
    fraction: float = 0.0
    start: int = 0
    next_start: int = 0
    sun_factor: float | None = None

    @property
    def id(self) -> str:
        return self.phase.id

    @property
    def name(self) -> str:
        return self.phase.name


@dataclass
class DaylightRoomPhase:
    """A room's tweak for one phase (all optional; empty = plan defaults)."""

    brightness_pct: int | None = None
    kelvin: int | None = None
    scene: str | None = None
    # Fixed per-light values (ProfileItem dicts): WLED preset, RGBW colour, …
    items: list[dict[str, Any]] = field(default_factory=list)

    def is_empty(self) -> bool:
        return (
            self.brightness_pct is None
            and self.kelvin is None
            and not self.scene
            and not self.items
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "brightness_pct": self.brightness_pct,
            "kelvin": self.kelvin,
            "scene": self.scene,
            "items": [dict(i) for i in self.items],
        }

    @classmethod
    def from_dict(cls, raw: Any) -> DaylightRoomPhase:
        if not isinstance(raw, dict):
            return cls()
        scene = raw.get("scene")
        scene = (
            scene.strip()
            if isinstance(scene, str) and scene.strip().startswith("scene.")
            else None
        )
        items = raw.get("items")
        return cls(
            brightness_pct=_optional_int(raw.get("brightness_pct"), 1, 100),
            kelvin=_optional_int(raw.get("kelvin"), 1500, 10000),
            scene=scene,
            items=[i for i in items if isinstance(i, dict)] if isinstance(items, list) else [],
        )


def _mix_kelvin(k_a: float, k_b: float, f: float) -> int:
    """Kelvin glides in mired (perceptually even)."""
    mired = (1e6 / k_a) + ((1e6 / k_b) - (1e6 / k_a)) * f
    return int(round(1e6 / mired))


def plan_phase_values(phase: DayPhase, sun_factor: float | None = None) -> tuple[float, int]:
    """Plan values of a phase right now (sun phases follow the sun height)."""
    if phase.source == "sun":
        f = 0.0 if sun_factor is None else max(0.0, min(1.0, sun_factor))
        lo, hi = phase.horizon_brightness_pct, phase.brightness_pct
        bri = lo + (hi - lo) * f
        return bri, _mix_kelvin(phase.horizon_kelvin, phase.kelvin, f)
    return float(phase.brightness_pct), phase.kelvin


def phase_light_values(
    phase: DayPhase,
    room_phase: DaylightRoomPhase | None,
    scale_pct: int = 100,
    sun_factor: float | None = None,
) -> tuple[int, int]:
    """(brightness_pct, kelvin) for a room in a phase: own values win, else plan × scale."""
    plan_bri, plan_kelvin = plan_phase_values(phase, sun_factor)
    if room_phase is not None and room_phase.brightness_pct is not None:
        bri = room_phase.brightness_pct
    else:
        bri = max(1, min(100, int(round(plan_bri * scale_pct / 100.0))))
    kelvin = (
        room_phase.kelvin
        if room_phase is not None and room_phase.kelvin is not None
        else plan_kelvin
    )
    return bri, kelvin


def moment_light_values(
    moment: DayMoment,
    room_phases: dict[str, DaylightRoomPhase] | None = None,
    scale_pct: int = 100,
) -> tuple[int, int]:
    """(brightness_pct, kelvin) at this exact moment, glided between the two phases.

    Room tweaks of both phases count, so a room with its own evening values glides
    into its own evening, not the plan's.
    """
    phases = room_phases or {}
    sun = moment.sun_factor
    bri_a, k_a = phase_light_values(
        moment.phase, phases.get(moment.phase.id), scale_pct, sun
    )
    # A sun phase already is the curve: it hands over to the next phase at its start.
    if moment.fraction <= 0 or moment.phase.source == "sun":
        return bri_a, k_a
    bri_b, k_b = phase_light_values(
        moment.next_phase, phases.get(moment.next_phase.id), scale_pct, sun
    )
    f = moment.fraction
    bri = int(round(bri_a + (bri_b - bri_a) * f))
    return max(1, min(100, bri)), _mix_kelvin(k_a, k_b, f)


def solar_elevation(latitude: float, longitude: float, when_utc: datetime) -> float:
    """Sun height above the horizon in degrees (NOAA approximation, ±0.5°)."""
    day = when_utc.timetuple().tm_yday
    hour = when_utc.hour + when_utc.minute / 60.0 + when_utc.second / 3600.0
    gamma = 2.0 * math.pi / 365.0 * (day - 1 + (hour - 12) / 24.0)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )
    true_solar_minutes = hour * 60.0 + eqtime + 4.0 * longitude
    hour_angle = math.radians(true_solar_minutes / 4.0 - 180.0)
    lat = math.radians(latitude)
    cos_zenith = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(
        hour_angle
    )
    zenith = math.acos(max(-1.0, min(1.0, cos_zenith)))
    return 90.0 - math.degrees(zenith)


def max_solar_elevation(latitude: float, longitude: float, day_start_utc: datetime) -> float:
    """Highest sun height of the 24 h starting at `day_start_utc` (10-minute steps)."""
    return max(
        solar_elevation(latitude, longitude, day_start_utc + timedelta(minutes=10 * i))
        for i in range(144)
    )


def sun_factor(elevation: float, max_elevation: float) -> float:
    """0 at/below the horizon, 1 at today's highest sun (curved like daylight)."""
    if max_elevation <= 0 or elevation <= 0:
        return 0.0
    ratio = math.sin(math.radians(elevation)) / math.sin(math.radians(max_elevation))
    return max(0.0, min(1.0, ratio))
