"""„Licht aus“ at a wall switch: motion stays off until nobody was seen for a while.

A fixed pause would switch the light on again while somebody still is in the room. This
lock ends only after the motion sensors of the lamps saw nobody for some minutes in a row;
every motion starts the time again.

A lock belongs to lamps, not to a light group: a Zustandsvariante can split the room
differently while the lock runs, and the lamps somebody switched off must stay off.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .room_models import Room

if TYPE_CHECKING:
    from .room_engine import RoomEngine


@dataclass(eq=False)
class QuietLock:
    group: Room  # whose motion sensors are watched
    lights: set[str]  # the lamps it (still) holds
    minutes: float
    until: float = math.inf  # inf while there is motion
    cancel: Callable[[], None] | None = None


class QuietLocks:
    """The running locks of all rooms."""

    def __init__(self, engine: RoomEngine) -> None:
        self.engine = engine
        self._locks: list[QuietLock] = []

    def start(self, group: Room, minutes: float) -> None:
        """Somebody switched this light group off: that counts as seeing them, too."""
        self.release(group.id, group.lights)
        lock = QuietLock(group, set(group.lights), minutes)
        self._locks.append(lock)
        self._follow(lock)

    def lock_for(self, group: Room) -> QuietLock | None:
        """The lock that holds lamps of this group, the longest one if there are several."""
        found = [
            lock
            for lock in self._locks
            if lock.group.id == group.id and lock.lights.intersection(group.lights)
        ]
        return max(found, key=lambda lock: lock.until, default=None)

    def follow(self, room_id: str | None = None) -> None:
        """A motion sensor (or the rules about them) changed: wait anew or count down."""
        changed = [
            self._follow(lock) for lock in self._locks if room_id in (None, lock.group.id)
        ]
        if any(changed):
            self.engine._on_change()

    def _follow(self, lock: QuietLock) -> bool:
        if self.engine.motion_active(lock.group):
            if lock.cancel is None:
                return False
            self._stop(lock)
            return True
        if lock.cancel is not None:
            return False
        seconds = lock.minutes * 60.0
        lock.until = self.engine._now() + seconds
        lock.cancel = self.engine._call_later(seconds, lambda: self._expired(lock))
        return True

    async def _expired(self, lock: QuietLock) -> None:
        if self.engine.motion_active(lock.group):
            self._stop(lock)  # seen right now, that event just has not arrived yet
            return
        self._locks.remove(lock)
        room = self.engine.effective_room(lock.group.id)
        unlocked: list[str] = []
        for group in room.control_groups() if room is not None else ():
            if lock.lights.intersection(group.lights) and self.lock_for(group) is None:
                self.engine._resume_group(group)
                unlocked.extend(t for t in group.lights if t in lock.lights)
        self.engine._note(
            lock.group, f"{lock.minutes:g} min keine Bewegung → Bewegungsmelder wieder aktiv"
        )
        if room is not None and unlocked:
            await self.engine.base.async_after_quiet(room, unlocked)

    @staticmethod
    def _stop(lock: QuietLock) -> None:
        if lock.cancel is not None:
            lock.cancel()
        lock.cancel = None
        lock.until = math.inf

    def release(self, room_id: str, lights: Iterable[str]) -> None:
        """These lamps are free again: switched on by hand, or motion may have them back."""
        for lock in [k for k in self._locks if k.group.id == room_id]:
            lock.lights.difference_update(lights)
            if not lock.lights:
                self._stop(lock)
                self._locks.remove(lock)

    def clear(self, room_id: str | None = None) -> None:
        for lock in [k for k in self._locks if room_id in (None, k.group.id)]:
            self._stop(lock)
            self._locks.remove(lock)
