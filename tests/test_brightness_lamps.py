"""„Ausnahme für eine Leuchte“ of the card „Helligkeit“: on and stays on, however bright it is."""

from __future__ import annotations

import random
import unittest

from tests.test_base_light import CONTACT, PERSON, SIDE, phase_moment
from tests.test_group_lamps import GROUP, SPOT_1, SPOT_2, SPOT_3, SPOTS, STRIP, Dressing
from tests.test_rooms import room_models

LUX = "sensor.haus_aussenhelligkeit"
LAMPS = (*SPOTS, STRIP)
DARK, BRIGHT = "100", "9000"
ALWAYS = "always"


class Bright(Dressing):
    """The dressing room at noon: light below 5000 lx only, off after 60 s above that."""

    def __init__(self, *always: str, lux: str = BRIGHT, room=None, **rules) -> None:
        super().__init__(hour=12, room=room)
        defaults = self.mode.room_defaults
        defaults.motion_lux_sensor = LUX
        defaults.motion_max_lux = 5000
        defaults.motion_bright_off_seconds = 60
        defaults.motion_off_auto = defaults.motion_dim_before_off = False
        self.hass.states.set(LUX, lux)
        self.always(*always, **rules)

    def always(self, *lamps: str, **rules) -> None:
        self.rules(brightness_overrides=dict.fromkeys(lamps, ALWAYS), **rules)

    async def save_always(self, *lamps: str, **rules) -> None:
        await self.save(brightness_overrides=dict.fromkeys(lamps, ALWAYS), **rules)

    def lit(self) -> set[str]:
        return {lamp for lamp, pct in zip(LAMPS, self.shows(), strict=True) if pct}


class SettingsTests(unittest.TestCase):
    def _read(self, raw) -> room_models.ModeRoomSettings:
        return room_models.ModeRoomSettings.from_dict({"brightness_overrides": raw})

    def test_only_known_choices_of_lamps_are_kept(self) -> None:
        settings = self._read({STRIP: ALWAYS, SPOT_1: "nie", "sensor.x": ALWAYS, 5: ALWAYS})
        self.assertEqual(settings.brightness_overrides, {STRIP: ALWAYS})
        again = room_models.ModeRoomSettings.from_dict(settings.to_dict())
        self.assertEqual(again.brightness_overrides, {STRIP: ALWAYS})
        for odd in (None, [STRIP], "x"):
            self.assertEqual(self._read(odd).brightness_overrides, {})

    def test_a_replaced_or_deleted_lamp(self) -> None:
        settings = self._read({STRIP: ALWAYS, SPOT_1: ALWAYS})
        settings.replace_lights({STRIP}, "light.neu")
        settings.replace_lights({SPOT_1})
        self.assertEqual(settings.brightness_overrides, {"light.neu": ALWAYS})


class MotionTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_lamp_with_the_exception_comes_on_while_it_is_bright(self) -> None:
        for always, lit in (
            ([], set()),
            ([STRIP], {STRIP}),
            ([SPOT_2], {SPOT_2}),  # a lamp inside the Hue group
            ([GROUP], set(SPOTS)),
            ([SPOT_1, STRIP], {SPOT_1, STRIP}),
            ([GROUP, STRIP], set(LAMPS)),
        ):
            with self.subTest(always=always):
                o = Bright(*always)
                await o.change(PERSON, "on")
                self.assertEqual(o.lit(), lit)
                await o.change(PERSON, "off")
                await o.clock.advance(119)
                self.assertEqual(o.lit(), lit)
                await o.clock.advance(1)
                self.assertEqual(o.lit(), set())

    async def test_in_the_dark_the_exception_changes_nothing(self) -> None:
        o = Bright(SPOT_1, lux=DARK)
        await o.change(PERSON, "on")
        self.assertEqual(o.shows(), [100, 100, 100, 100])

    async def test_it_stays_on_when_it_gets_bright(self) -> None:
        for always, lit in (([STRIP], {STRIP}), ([SPOT_2], {SPOT_2}), ([GROUP], set(SPOTS))):
            with self.subTest(always=always):
                o = Bright(*always, lux=DARK)
                await o.change(PERSON, "on")
                await o.change(LUX, BRIGHT)
                await o.clock.advance(59)
                self.assertEqual(o.lit(), set(LAMPS))
                o.hue.calls.clear()
                await o.clock.advance(1)
                self.assertEqual(o.lit(), lit)
                self.assertEqual({service for _d, service, _data in o.hue.calls}, {"turn_off"})
                self.assertTrue(o.sent().isdisjoint(lit))
                # Nothing more happens until nobody is there any more.
                o.hue.calls.clear()
                for lux in ("9100", DARK, "9200"):
                    await o.change(LUX, lux)
                    await o.clock.advance(90)
                self.assertEqual(o.hue.calls, [])
                await o.change(PERSON, "off")
                await o.clock.advance(120)
                self.assertEqual(o.lit(), set())

    async def test_the_others_follow_once_it_is_dark(self) -> None:
        o = Bright(SPOT_1)
        await o.pulse(PERSON)
        await o.change(LUX, DARK)
        self.assertEqual(o.lit(), {SPOT_1})  # as without an exception: with the next motion
        await o.pulse(PERSON)
        self.assertEqual(o.lit(), set(LAMPS))
        await o.clock.advance(120)
        self.assertEqual(o.lit(), set())

    async def test_only_when_dark_and_the_limit_of_a_sensor(self) -> None:
        o = Bright(STRIP, lux=DARK)
        o.hass.states.set("sun.sun", "above_horizon")
        o.mode.room_defaults.motion_only_when_dark = True
        await o.change(PERSON, "on")
        self.assertEqual(o.lit(), {STRIP})

        o = Bright(STRIP, lux="3000", sensor_overrides={PERSON: {"max_lux": 2000}})
        await o.change(PERSON, "on")
        self.assertEqual(o.lit(), {STRIP})

    async def test_lights_assigned_to_different_sensors(self) -> None:
        room = {"motion_sensors": [PERSON, SIDE], "motion_targets": {SIDE: [STRIP]}}
        o = Bright(SPOT_3, STRIP, room=room)
        await o.change(SIDE, "on")
        self.assertEqual(o.lit(), {STRIP})
        await o.change(PERSON, "on")
        self.assertEqual(o.lit(), {SPOT_3, STRIP})
        await o.change(PERSON, "off")
        await o.clock.advance(120)
        self.assertEqual(o.lit(), {STRIP})

    async def test_own_look_of_the_lamp(self) -> None:
        o = Bright(SPOT_1, STRIP, motion={SPOT_1: {"brightness_pct": 30}})
        await o.change(PERSON, "on")
        self.assertEqual(o.shows(), [30, 0, 0, 100])


class AfterwardsTests(unittest.IsolatedAsyncioTestCase):
    """Nothing else may switch on the lamps that are dark because it is bright."""

    async def test_day_curve(self) -> None:
        o = Bright(SPOT_1)
        o.mode.room_defaults.motion_daylight = True
        o.engine._get_phase = lambda: o.phase
        o.phase = phase_moment(40, 3000)
        await o.change(PERSON, "on")
        self.assertEqual(o.shows(), [40, 0, 0, 0])
        o.phase = phase_moment(60, 3000)  # another phase
        await o.engine.async_phase_changed()
        self.assertEqual(o.shows(), [60, 0, 0, 0])

    async def test_edits(self) -> None:
        o = Bright(SPOT_1)
        await o.change(PERSON, "on")
        o.mode.room_defaults.motion_brightness_pct = 100
        await o.save_always(SPOT_1, motion={GROUP: {"brightness_pct": 50}})
        self.assertEqual(o.shows(), [50, 0, 0, 0])
        # One more exception counts from the next motion on.
        await o.save_always(SPOT_1, STRIP)
        self.assertEqual(o.lit(), {SPOT_1})
        await o.change(PERSON, "off")
        await o.pulse(PERSON)
        self.assertEqual(o.lit(), {SPOT_1, STRIP})

    async def test_an_exception_that_is_taken_back(self) -> None:
        for lamp in (SPOT_1, STRIP):
            with self.subTest(lamp=lamp):
                o = Bright(lamp)
                await o.change(PERSON, "on")
                await o.save_always()
                await o.clock.advance(60)
                self.assertEqual(o.lit(), set())

    async def test_an_exception_while_the_light_is_about_to_go_off(self) -> None:
        o = Bright(lux=DARK)
        await o.change(PERSON, "on")
        await o.change(LUX, BRIGHT)
        await o.clock.advance(30)
        await o.save_always(SPOT_2)
        await o.clock.advance(30)
        self.assertEqual(o.lit(), {SPOT_2})

    async def test_wall_switch(self) -> None:
        o = Bright(SPOT_1)
        await o.change(PERSON, "on")
        await o.press()
        self.assertEqual(o.lit(), set())
        await o.press()
        self.assertEqual(o.lit(), set(LAMPS))

    async def test_light_that_was_on_before_a_restart(self) -> None:
        o = Bright(SPOT_1)
        o.mode.room_defaults.motion_daylight = True
        o.engine._get_phase = lambda: phase_moment(40, 3000)
        await o.pulse(PERSON)
        o.new_engine()._get_phase = lambda: phase_moment(60, 3000)
        await o.pulse(PERSON)
        await o.engine.async_phase_changed()
        self.assertEqual(o.shows(), [60, 0, 0, 0])
        await o.clock.advance(120)
        self.assertEqual(o.lit(), set())

    async def test_light_left_on_by_another_mode(self) -> None:
        o = Bright(SPOT_1)
        o.mode.room_defaults.motion_daylight = True
        o.engine._get_phase = lambda: phase_moment(60, 3000)
        o.hue.lamp(SPOT_1, "on")
        o.hue.report()
        o.hass.states.set(PERSON, "on")
        o.engine.adopt_leftover_light(o.room, o.mode)
        await o.engine.async_phase_changed()
        self.assertEqual(o.shows(), [60, 0, 0, 0])

    async def test_grundlicht_all_day(self) -> None:
        o = Bright(SPOT_1)
        o.mode.base_light.always = True
        await o.minutes(1)
        self.assertEqual(o.shows(), [1, 1, 1, 1])
        await o.pulse(PERSON)
        self.assertEqual(o.shows(), [100, 1, 1, 1])
        await o.pulse(PERSON)
        self.assertEqual(o.shows(), [100, 1, 1, 1])
        await o.minutes(3)
        self.assertEqual(o.shows(), [1, 1, 1, 1])

    async def test_scene_natural_light_is_for_all_lamps(self) -> None:
        o = Bright(SPOT_1)
        o.engine._get_phase = lambda: phase_moment(40, 3000)
        await o.change(PERSON, "on")
        await o.engine.async_natural_light(o.engine._eff(o.room))
        self.assertEqual(o.shows(), [40, 40, 40, 40])

    async def test_state_variant(self) -> None:
        bed = {
            "name": "Im Bett", "conditions": [{"entity_id": "input_boolean.im_bett"}],
            "light_mode": "color", "brightness_pct": 10, "apply_immediately": True,
        }
        o = Bright(SPOT_1, variants=[bed])
        o.hass.states.set("input_boolean.im_bett", "off")
        await o.change(PERSON, "on")
        self.assertEqual(o.shows(), [100, 0, 0, 0])
        await o.change("input_boolean.im_bett", "on")
        self.assertEqual(o.shows(), [10, 10, 10, 10])


class DoorTests(unittest.IsolatedAsyncioTestCase):
    """„Auf: Licht an, Zu: Licht aus“ goes before the brightness, until the door is closed."""

    def _room(self, *always: str) -> Bright:
        o = Bright(*always, room={"windows": [CONTACT]})
        o.mode.room_defaults.window_action = "light_while_open"
        return o

    async def test_open_door_lights_all_lamps(self) -> None:
        o = self._room(SPOT_1)
        await o.change(PERSON, "on")
        await o.change(CONTACT, "on")
        self.assertEqual(o.lit(), set(LAMPS))

    async def test_closed_while_somebody_is_there(self) -> None:
        for always in ([], [SPOT_1], [STRIP], [GROUP, STRIP]):
            with self.subTest(always=always):
                o = self._room(*always)
                await o.change(CONTACT, "on")
                await o.change(PERSON, "on")
                await o.change(CONTACT, "off")
                lit = {*always} - {GROUP} | (set(SPOTS) if GROUP in always else set())
                self.assertEqual(o.lit(), lit)
                await o.change(PERSON, "off")
                await o.clock.advance(120)
                self.assertEqual(o.lit(), set())


class EachLampByItsRulesTests(unittest.IsolatedAsyncioTestCase):
    """In any order of events a lamp with the exception does what it would do in a room
    without brightness rules, and the others what they would do in a room without exception."""

    STEPS = {
        "motion": lambda o: o.change(PERSON, "on"),
        "quiet": lambda o: o.change(PERSON, "off"),
        "side": lambda o: o.pulse(SIDE),
        "bright": lambda o: o.change(LUX, BRIGHT),
        "dark": lambda o: o.change(LUX, DARK),
        "10 s": lambda o: o.clock.advance(10),
        "70 s": lambda o: o.clock.advance(70),
        "130 s": lambda o: o.clock.advance(130),
        "day": lambda o: o.next_phase(),
    }

    def _room(self, *always: str, daylight: bool, targets: dict, **rules) -> Bright:
        room = {"motion_sensors": [PERSON, SIDE], "motion_targets": targets}
        o = Bright(*always, room=room, **rules)
        o.mode.room_defaults.motion_daylight = daylight
        o.levels = [40, 60, 80]

        async def next_phase() -> None:
            o.levels.append(o.levels.pop(0))
            await o.engine.async_phase_changed()

        o.next_phase = next_phase
        o.engine._get_phase = lambda: phase_moment(o.levels[0], 3000)
        return o

    async def test_random_orders(self) -> None:
        dice = random.Random(7)
        choices = ([STRIP], [SPOT_1], [GROUP], [SPOT_1, STRIP], [GROUP, STRIP])
        for number in range(250):
            always, daylight = choices[number % len(choices)], number % 3 > 0
            targets = {SIDE: [STRIP]} if number % 2 else {}
            steps = dice.choices(list(self.STEPS), k=14)
            setup = {"daylight": daylight, "targets": targets}
            o = self._room(*always, **setup)
            no_rules = self._room(off=["use_global_brightness"], **setup)
            no_exception = self._room(**setup)
            for count, step in enumerate(steps, 1):
                for room in (o, no_rules, no_exception):
                    await self.STEPS[step](room)
                free = o.engine._with_members(always)
                expected = [
                    a if lamp in free else b
                    for lamp, a, b in zip(
                        LAMPS, no_rules.shows(), no_exception.shows(), strict=True
                    )
                ]
                self.assertEqual(o.shows(), expected, (always, setup, steps[:count]))


if __name__ == "__main__":
    unittest.main()
