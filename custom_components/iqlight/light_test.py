"""„Grundlicht testen“ and „Licht bei Bewegung testen“: a light for a few seconds.

Motion and the Tagesverlauf leave the tested lamps alone for that time. After TEST_SECONDS
at the latest the room goes on as if nobody had tested: the lamps show what they showed
before, and motion seen meanwhile gives its light now. A wall switch, a window or a new mode
ends the test at once for the lamps it switches.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from .activity_log import Action, current_action
from .combined_lights import uncalibrate_profile_item
from .models import ProfileItem
from .room_models import Room
from .snapshot import _state_to_item
from .target_check import single_lamps
from .wled_devices import target_preset

if TYPE_CHECKING:
    from .live_rules import Look
    from .room_engine import RoomEngine

_LOGGER = logging.getLogger(__name__)

TEST_SECONDS = 30.0


@dataclass(eq=False)
class LightTest:
    """The test that is running in one room."""

    action: Action  # what is switched inside it belongs to the test itself
    until: float
    # Lamp -> what it showed before, only lamps nobody else has switched since.
    before: dict[str, list[ProfileItem]] = field(default_factory=dict)
    # Light group -> values of the Tagesverlauf it had.
    daylight: dict[str, tuple[int, int, str] | None] = field(default_factory=dict)
    # What motion gave by the rules of that time, they may be edited during the test.
    looks: dict[str, Look] = field(default_factory=dict)
    sensors: dict[str, None] = field(default_factory=dict)  # saw motion meanwhile
    over: bool = False
    cancel: Callable[[], None] = lambda: None

    def was_dark(self, lamp: str) -> bool:
        return lamp in self.before and all(item.state == "off" for item in self.before[lamp])


class LightTests:
    """The running tests of all rooms; the engine does the switching."""

    def __init__(self, engine: RoomEngine) -> None:
        self.engine = engine
        self._tests: dict[str, LightTest] = {}

    # ------------------------------------------------------------- start and end
    def start(self, room_id: str, lamps: Iterable[str], action: Action) -> None:
        """Call this right before the test light is switched on for `lamps`."""
        engine, lamps = self.engine, set(lamps)
        last = self._tests.pop(room_id, None)
        if last is not None:  # its lamps still show the last test
            last.cancel()
            lamps -= last.before.keys()
        if (room := engine.effective_room(room_id)) is None:
            return
        # Also those with an exception that is not saved yet, see `RoomEngine.with_lamps`.
        room = engine.with_lamps(room, lamps)
        test = LightTest(
            action,
            engine._now() + TEST_SECONDS,
            looks=engine.live.looks().get(room_id, {}),
        )
        for group in room.control_groups():
            rs = engine._control(group)
            mine = [lamp for lamp in group.lights if lamp in lamps]
            dimmed = rs.dim_restore or {}
            if mine and dimmed:
                # The warning before "off" has to start over after the test.
                mine, rs.dim_restore = list(group.lights), None
            test.before.update((lamp, self._shown(lamp, dimmed)) for lamp in mine)
            test.daylight[engine._scope(group)] = rs.daylight_sent
        if last is not None:
            test.before.update(last.before)
            test.daylight.update(last.daylight)
            test.looks.update(last.looks)
            test.sensors.update(last.sensors)
        self._tests[room_id] = test
        test.cancel = engine._call_later(TEST_SECONDS, lambda: self._finish(room_id, test))

    def light_is_on(self, room_id: str) -> None:
        """Call this once the test light was sent."""
        if (test := self._tests.get(room_id)) is not None:
            self.engine.devices.test_light_shown(
                entity for lamp in test.before if (entity := self.engine._light_entity(lamp))
            )

    def _shown(self, target: str, dimmed: dict[str, int]) -> list[ProfileItem]:
        """What a lamp shows right now, for a light group what each of its lamps shows."""
        engine, hass = self.engine, self.engine.hass
        entity = engine._light_entity(target)
        lamps = single_lamps(hass, [entity]) if entity else []
        items = []
        for lamp in lamps:
            item = _state_to_item(hass.states.get(lamp)) or ProfileItem(lamp, state="off")
            if item.state == "on" and (bri := dimmed.get(entity, dimmed.get(lamp))):
                item.brightness = bri
            if lamp not in engine.devices.stale:
                engine.devices.remember(lamp, item)
            items.append(replace(item, name="", area_id=None))
        alike = [replace(item, entity_id=entity) for item in items]
        if len(items) > 1 and all(item == alike[0] for item in alike):
            items = alike[:1]
        if any(item.state == "on" for item in items):
            selector = target_preset(hass, target)
            state = hass.states.get(selector) if selector else None
            if state is not None and (preset := _state_to_item(state)) is not None:
                return [preset]  # brings its own brightness and colours
        calibrations = engine._get_config().light_calibrations
        return [uncalibrate_profile_item(i, calibrations.get(i.entity_id)) for i in items]

    async def _finish(self, room_id: str, test: LightTest) -> None:
        engine = self.engine
        room = engine.effective_room(room_id)
        if self._tests.get(room_id) is not test:
            return
        test.over = True
        self.light_is_on(room_id)  # also in lamps that came online late
        # First motion, so that a lamp it switches on does not go off in between.
        try:
            for sensor in test.sensors if room is not None else ():
                await engine.async_motion_detected(room, sensor)
                if not engine._is_on(sensor):
                    await engine.async_motion_cleared(room, sensor)
        except Exception:  # whatever happens, a test must never stay for good
            _LOGGER.exception("IQLight: Bewegung nach dem Test nicht möglich")
        if self._tests.get(room_id) is not test:
            return  # somebody tests again, that test ends this one too
        del self._tests[room_id]
        if room is None or not test.before:
            return
        with engine._action("manual", room):
            engine._note(room, "Test beendet → Licht wieder wie vorher")
            await self._restore(room, test)
        if changed := engine.live.changed({room_id: test.looks}):
            await engine.live.async_show(changed)  # rules saved during the test

    async def _restore(self, room: Room, test: LightTest) -> None:
        engine = self.engine
        items = [item for lamp in test.before.values() for item in lamp]
        # A lamp that comes online only now must not get the test light any more.
        lamps = {*test.before, *(item.entity_id for item in items)}
        lamps.update(p for t in test.before if (p := target_preset(engine.hass, t)))
        for scope in engine._room_scopes(room.id):
            engine.delivery.cancel_items(scope, sorted(lamps))
        for group in room.control_groups():
            rs = engine._control(group)
            if rs.daylight_sent is None and not test.before.keys().isdisjoint(group.lights):
                rs.daylight_sent = test.daylight.get(engine._scope(group))
        await engine.delivery.deliver_items(
            room.id,
            [item for item in items if item.state != "off" or engine._is_on(item.entity_id)],
            cancel_existing=False,
        )

    async def async_finish_all(self) -> None:
        """A new mode begins: it must not find a test light."""
        for room_id, test in list(self._tests.items()):
            test.cancel()
            await self._finish(room_id, test)

    def clear(self, room_id: str | None = None) -> None:
        for key in [k for k in self._tests if room_id in (None, k)]:
            self._tests.pop(key).cancel()

    # --------------------------------------------- questions of the room engine
    def running(self, room_id: str) -> bool:
        return room_id in self._tests

    def _holding(self, group: Room) -> LightTest | None:
        """The test that holds lamps of this light group right now."""
        test = self._tests.get(group.id)
        if test is None or test.over or test.before.keys().isdisjoint(group.lights):
            return None
        return test

    def seconds_left(self, group: Room) -> float | None:
        test = self._holding(group)
        return None if test is None else max(0.0, test.until - self.engine._now())

    def holds_motion(self, group: Room, sensor: str) -> bool:
        """Motion has to wait for the end of the test, see `_finish`."""
        test = self._holding(group)
        if test is None or sensor not in group.motion_sensors:
            return False
        test.sensors[sensor] = None
        return True

    def only_light(self, group: Room) -> bool:
        """Is the test the only reason why this light group is on?"""
        test = self._tests.get(group.id)
        lit = [lamp for lamp in group.lights if self.engine._is_on(lamp)]
        return test is not None and bool(lit) and all(test.was_dark(lamp) for lamp in lit)

    def taken(self, room_id: str, lamps: Iterable[str] | None = None) -> None:
        """Somebody decides about these lamps (default: all), the test is over for them."""
        test = self._tests.get(room_id)
        if test is None or current_action() is test.action:
            return
        for lamp in list(test.before) if lamps is None else lamps:
            test.before.pop(lamp, None)
