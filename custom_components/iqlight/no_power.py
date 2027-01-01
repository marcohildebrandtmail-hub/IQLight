"""Lamps without power, because a Vorschalt-Schalter in front of them is off.

Home Assistant often goes on showing such a lamp as "on": nobody told it otherwise. An
"off" command gets no answer then, although the lamp is dark already.

A room does not say which of its lamps hang on the switch, so a switch that is off proves
nothing. A lamp counts as without power only if it is unavailable, or if it also left an
"off" command unanswered. That holds until the switch is on again or the lamp reports
anything by itself.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant

from .group_members import single_lamps
from .wled_devices import expand_targets

if TYPE_CHECKING:
    from .room_models import Room

# What the Protokoll says about such a lamp.
NO_POWER = "ohne Strom"


class NoPower:
    """Knows which lamps are dark, whatever Home Assistant still shows."""

    def __init__(
        self,
        hass: HomeAssistant,
        get_rooms: Callable[[], Iterable[Room]] = tuple,
        on_found: Callable[[], None] = lambda: None,
        lamps_in: Callable[[str], list[str]] = lambda _light: [],
    ) -> None:
        self.hass = hass
        self._get_rooms = get_rooms
        self._on_found = on_found
        # The lamps of a light group, also while it is unreachable and does not tell.
        self._lamps_in = lamps_in
        # Lamp -> the states it got stuck with and the switches that were off then.
        self._stuck: dict[str, tuple[list[Any], set[str]]] = {}

    def cut_by(self, lamp: str) -> set[str]:
        """Vorschalt-Schalter in the rooms of this lamp that are off. It may hang on them."""
        out: set[str] = set()
        for room in self._get_rooms():
            off = [
                eid for eid in room.power_switches
                if getattr(self.hass.states.get(eid), "state", None) == "off"
            ]
            if off and lamp in self._lamps_of(room):
                out.update(off)
        return out

    def _lamps_of(self, room: Room) -> list[str]:
        lights = expand_targets(self.hass, room.lights)
        members = [lamp for light in lights for lamp in self._lamps_in(light)]
        return single_lamps(self.hass, [*lights, *members])

    def lacks(self, entity_id: str) -> bool:
        """Is this lamp without power? For a group: every lamp in it that is not off."""
        if getattr(self.hass.states.get(entity_id), "state", None) == "on" and not self._stuck:
            return False  # asked all the time, so the usual answer comes first
        lamps = [
            (lamp, state)
            for lamp in single_lamps(self.hass, [entity_id])
            if (state := self.hass.states.get(lamp)).state != "off"
        ]
        return bool(lamps) and all(self._lacks(lamp, state) for lamp, state in lamps)

    def _lacks(self, lamp: str, state: Any) -> bool:
        if state.state == "unavailable":
            return bool(self.cut_by(lamp))
        if lamp not in self._stuck:
            return False
        stuck, switches = self._stuck[lamp]
        if all(
            old is new for old, new in zip(stuck, self._reports(state), strict=False)
        ) and switches <= self.cut_by(lamp):
            return True
        del self._stuck[lamp]
        return False

    def _reports(self, state: Any) -> list[Any]:
        """What the lamp itself has reported last: a new report is a new object.

        A Kombi-Leuchte works its state out again and again, so its two channels count.
        """
        attrs = getattr(state, "attributes", None) or {}
        channels = [attrs.get("warm_entity_id"), attrs.get("cold_entity_id")]
        return [self.hass.states.get(eid) for eid in channels if eid] or [state]

    def dark(self, entity_id: str) -> bool:
        """Is an "off" command that failed for this entity no failure after all?"""
        lamps = single_lamps(self.hass, [entity_id])
        return any(self.cut_by(lamp) for lamp in lamps) and all(
            (state := self.hass.states.get(lamp)).state == "off" or self._lacks(lamp, state)
            for lamp in lamps
        )

    def unanswered(self, entities: Iterable[str]) -> None:
        """These lamps did not follow an "off" command."""
        found = False
        for lamp in single_lamps(self.hass, entities):
            state = self.hass.states.get(lamp)
            if state.state in ("off", "unavailable") or self._lacks(lamp, state):
                continue
            if switches := self.cut_by(lamp):
                self._stuck[lamp] = (self._reports(state), switches)
                found = True
        if found:
            self._on_found()
