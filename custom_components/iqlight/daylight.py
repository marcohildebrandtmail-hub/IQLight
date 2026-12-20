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

import re
from dataclasses import dataclass, field
from typing import Any

_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?$")
_ID_RE = re.compile(r"[^a-z0-9_]+")

START_TYPES = ("time", "sunrise", "sunset", "entity")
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
        DayPhase("tag", "Tag", "time", "09:00", brightness_pct=100, kelvin=4600),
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
        DayPhase("nacht", "Nacht", "time", "00:00", brightness_pct=10, kelvin=2700),
    ]


@dataclass
class DaylightPlan:
    """Global day plan used by every room/mode that has the Tagesverlauf on."""

    phases: list[DayPhase] = field(default_factory=default_phases)
    follow: bool = True  # lights on by motion follow the next phase
    transition_seconds: float = 30.0  # fade used when following a phase change

    def phase(self, phase_id: str | None) -> DayPhase | None:
        return next((p for p in self.phases if p.id == phase_id), None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "phases": [p.to_dict() for p in self.phases],
            "follow": self.follow,
            "transition_seconds": self.transition_seconds,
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


def phase_light_values(
    phase: DayPhase,
    room_phase: DaylightRoomPhase | None,
    scale_pct: int = 100,
) -> tuple[int, int]:
    """(brightness_pct, kelvin) for a room in a phase: own values win, else plan × scale."""
    if room_phase is not None and room_phase.brightness_pct is not None:
        bri = room_phase.brightness_pct
    else:
        bri = max(1, min(100, int(round(phase.brightness_pct * scale_pct / 100.0))))
    kelvin = (
        room_phase.kelvin
        if room_phase is not None and room_phase.kelvin is not None
        else phase.kelvin
    )
    return bri, kelvin
