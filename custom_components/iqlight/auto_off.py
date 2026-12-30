"""„Automatisch“: how long light stays on after motion, learned from the room's history.

Somebody who only walks through gets a short time, somebody who stays a longer one. How
long somebody is there already is counted in steps: all motion within one minute is one
step, whichever sensor saw it and how often. So two sensors in a corridor, or one that
triggers three times as often as another, count like a single one.

The steps of the last ten minutes give a level. For each level the room remembers how long
it was quiet until the next motion. The time that wins costs least in total: the minutes of
light nobody needed plus a price for every time it would have gone off too early. The same
rule holds for all rooms, only what they have learned is different.

This module knows nothing about Home Assistant, it only gets told when motion begins and
ends. The engine asks it for the time, the runtime stores what was learned.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from itertools import accumulate
from typing import Any

STEP_SECONDS = 60.0
RECENT_SECONDS = 600.0
# Steps from which on a level begins: once through, twice, several times, stays.
LEVELS = (1, 2, 3, 6)
# What one "off too early" costs, in minutes of light, per level. Darkness is worse for
# somebody who stays than for somebody who is about to leave.
COSTS = (4.0, 6.0, 8.0, 10.0)
WAITS = (60, 90, 120, 150, 180, 240, 300, 360, 480, 600, 720, 900)
# Whoever comes back later is a new visit.
LONGEST = WAITS[-1]
KEEP = 400  # quiet times per level, the oldest make room for new ones
# What every room starts with, until it has seen enough itself: 1, 2, 4 and 6 minutes.
TYPICAL = (
    (90, 170, 340, 700, 900, 900, 900, 900),
    (75, 110, 180, 320, 570, 900, 900, 900, 900),
    (70, 100, 140, 180, 230, 330, 620, 900, 900, 900),
    (65, 80, 100, 130, 170, 230, 340, 700, 900),
)


def best_wait(gaps: Iterable[int], cost: float) -> int:
    """The time with the lowest price for these quiet times (`cost` in minutes)."""
    ordered = sorted(gaps)
    lit = [0, *accumulate(ordered)]
    returned = bisect_left(ordered, LONGEST)

    def price(wait: int) -> float:
        # Quiet times up to `wait` are lit completely, longer ones for `wait` seconds.
        short = bisect_right(ordered, wait)
        burnt = lit[short] + wait * (len(ordered) - short)
        return burnt + cost * 60.0 * max(0, returned - short)

    return min(WAITS, key=price)


@dataclass
class Learned:
    """The quiet times seen after motion, per level."""

    gaps: list[list[int]] = field(default_factory=lambda: [[] for _ in LEVELS])
    # What the history of Home Assistant knew is already in here.
    imported: bool = False
    _waits: list[int] | None = field(default=None, repr=False)

    @property
    def seen(self) -> int:
        return sum(len(gaps) for gaps in self.gaps)

    def add(self, level: int, gap: float) -> bool:
        """Remember one quiet time. False if it says nothing: the light always lasts so long."""
        if gap <= WAITS[0]:
            return False
        self.gaps[level] = [*self.gaps[level], round(min(gap, LONGEST))][-KEEP:]
        self._waits = None
        return True

    def waits(self) -> list[int]:
        """Seconds per level. Staying longer never gives a shorter time."""
        if self._waits is None:
            best = (
                best_wait([*typical, *gaps][-KEEP:], cost)
                for typical, gaps, cost in zip(TYPICAL, self.gaps, COSTS, strict=True)
            )
            self._waits = list(accumulate(best, max))
        return self._waits

    def to_dict(self) -> dict[str, Any]:
        return {"gaps": self.gaps, "imported": self.imported}

    def put_before(self, past: Learned) -> None:
        """`past` was seen earlier, in the history of Home Assistant."""
        self.gaps = [
            [*old, *new][-KEEP:] for old, new in zip(past.gaps, self.gaps, strict=True)
        ]
        self.imported = True
        self._waits = None

    @classmethod
    def from_dict(cls, raw: Any) -> Learned | None:
        """None if the stored values are damaged: the room then learns anew."""
        try:
            gaps = [
                [min(max(int(gap), WAITS[0]), LONGEST) for gap in level][-KEEP:]
                for level in raw["gaps"]
            ]
            return cls(gaps, bool(raw["imported"])) if len(gaps) == len(LEVELS) else None
        except (KeyError, TypeError, ValueError, OverflowError):
            return None


@dataclass
class Track:
    """The motion of some sensors that count as one."""

    learned: Learned
    active: bool = False
    followed: float | None = None  # watched live from here on
    since: float = 0.0  # motion seen, not yet counted as steps up to here
    steps: deque[float] = field(default_factory=deque)  # when each step began
    quiet_at: float | None = None
    quiet_level: int = 0
    sure: bool = True  # False: a sensor was offline, the quiet time says nothing

    def update(self, active: bool, now: float, *, sure: bool = True) -> bool:
        """Motion began, ended, or (`sure` False) a sensor lost its connection.

        True if something was learned from it.
        """
        new = False
        if self.followed is None:
            self.followed = now
        if active and not self.active:
            if self.quiet_at is not None and self.sure and sure:
                new = self.learned.add(self.quiet_level, now - self.quiet_at)
            self.active, self.since, self.quiet_at = True, now, None
        elif self.active and not active:
            self._count(now)
            self.active, self.quiet_at, self.sure = False, now, sure
            self.quiet_level = self.level(now)
        elif not sure:
            self.sure = False
        return new

    def _count(self, now: float) -> None:
        start = max(self.since, self.steps[-1] + STEP_SECONDS) if self.steps else self.since
        # Older steps do not count any more, however long the sensor (or the clock) was stuck.
        start = max(start, now - RECENT_SECONDS)
        while start < now or start == self.since:
            self.steps.append(start)
            start += STEP_SECONDS
        self.since = max(self.since, now)

    def level(self, now: float) -> int:
        if self.active:
            self._count(now)
        while self.steps and not now - RECENT_SECONDS <= self.steps[0] <= now:
            self.steps.popleft()
        return max(0, sum(len(self.steps) >= steps for steps in LEVELS) - 1)


def replay(events: Iterable[tuple[float, str, str]]) -> Learned:
    """Learn from old states (time, sensor, state) as if they had just happened."""
    track = Track(Learned())
    on: set[str] = set()
    known: dict[str, bool] = {}
    for moment, sensor, state in sorted(events):
        valid = state in ("on", "off")
        sure = valid and known.get(sensor, True)
        known[sensor] = valid
        (on.add if state == "on" else on.discard)(sensor)
        track.update(bool(on), moment, sure=sure)
    return track.learned


class AutoOff:
    """What all rooms have learned, by the sensors that belong together."""

    def __init__(self, now: Callable[[], float], is_on: Callable[[str], bool]) -> None:
        self._now = now
        self._is_on = is_on
        self._tracks: dict[str, Track] = {}
        self.on_learned: Callable[[], None] = lambda: None

    @staticmethod
    def key(sensors: Iterable[str]) -> str:
        return ",".join(sorted(set(sensors)))

    def _track(self, key: str) -> Track:
        if (track := self._tracks.get(key)) is None:
            track = self._tracks[key] = Track(Learned())
        if track.followed is None:
            self._update(key, track, sure=False)
        return track

    def _update(self, key: str, track: Track, *, sure: bool) -> None:
        if track.update(any(map(self._is_on, key.split(","))), self._now(), sure=sure):
            self.on_learned()

    def sensor_changed(self, sensor: str, *, sure: bool) -> None:
        """`sensor` has a new state. `sure` False: it lost or found its connection."""
        for key, track in self._tracks.items():
            if sensor in key.split(","):
                self._update(key, track, sure=sure)

    def minutes(self, sensors: Iterable[str]) -> float:
        """How long the light stays on if motion ends now."""
        track = self._track(self.key(sensors))
        return track.learned.waits()[track.level(self._now())] / 60.0

    def status(self, sensors: Iterable[str]) -> dict[str, Any]:
        """What was learned: minutes per level, and from how many quiet times."""
        track = self._tracks.get(self.key(sensors))
        learned = track.learned if track is not None else Learned()
        return {"minutes": [wait / 60.0 for wait in learned.waits()], "seen": learned.seen}

    # ----------------------------------------------------------------- history
    def follow(self, groups: Iterable[Iterable[str]]) -> dict[str, float]:
        """Learn from these sensors from now on.

        Returns those that did not learn from the history of Home Assistant yet, and the
        time from which on they learn by themselves.
        """
        missing = {}
        for key in dict.fromkeys(map(self.key, groups)):
            track = self._track(key)
            if not track.learned.imported and track.followed is not None:
                missing[key] = track.followed
        return missing

    def learn(self, key: str, past: Learned) -> None:
        """Add what `replay` found in the history to what was learned meanwhile."""
        learned = self._track(key).learned
        learned.put_before(past)
        self.on_learned()

    # ----------------------------------------------------------------- storage
    def load(self, raw: Any) -> None:
        if not isinstance(raw, dict):
            return
        for key, value in raw.items():
            if (learned := Learned.from_dict(value)) is not None:
                self._tracks[str(key)] = Track(learned)

    def dump(self, sensors: set[str]) -> dict[str, Any]:
        """Everything learned, without sensors that no longer belong to any room."""
        return {
            key: track.learned.to_dict()
            for key, track in self._tracks.items()
            if (track.learned.seen or track.learned.imported)
            and sensors.issuperset(key.split(","))
        }

    def rename(self, old: str, new: str) -> None:
        """A sensor got a new entity id: it keeps what it has learned."""
        for key in [k for k in self._tracks if old in k.split(",")]:
            track = self._tracks.pop(key)
            self._tracks[self.key(new if s == old else s for s in key.split(","))] = track

