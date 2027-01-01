"""„Grundlicht testen“ and „Licht bei Bewegung testen“ hold a room for 30 seconds at most."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from tests.test_base_light import PERSON, Outside
from tests.test_daylight import _phase
from tests.test_motion_lamps import (
    CEILING,
    FLOOR,
    LAMPS,
    MOTION,
    SHELF,
    SWITCH,
    WINDOW,
    Kitchen,
    room_models,
)

BRIGHT = {"motion_brightness_pct": 70}
BY_HAND = {**BRIGHT, "switch_action": "bright", "switch_brightness_pct": 90}
ONE_PERCENT = {"enabled": True, "always": True, "light": {"brightness_pct": 1}}


class Room(Kitchen):
    """Motion gives 70 %, the tested Grundlicht is 1 % and not saved."""

    def __init__(self, own: dict | None = None, **settings) -> None:
        super().__init__(own, **{"behavior": BRIGHT, **settings})

    async def test(self, part: str = "light", **raw) -> None:
        raw = {"use_global_motion": False, "behavior": BRIGHT, "base_light": ONE_PERCENT, **raw}
        settings = room_models.ModeRoomSettings.from_dict(raw)
        await self.engine.async_preview_base(self.room, settings, part)

    async def pulse(self) -> None:
        await self.change(MOTION, "on")
        await self.change(MOTION, "off")

    def level(self, lamp: str = CEILING) -> int:
        """Brightness in %, 0 = off."""
        state = self.hass.states.get(lamp)
        if state.state != "on":
            return 0
        return round((state.attributes.get("brightness") or 255) * 100 / 255)

    def source(self) -> str:
        return self.engine.room_status(self.room)["groups"][0]["source"]


class AfterTheTest(unittest.IsolatedAsyncioTestCase):
    async def test_light_of_motion_returns_by_itself(self) -> None:
        h = Room()
        await h.change(MOTION, "on")
        await h.test()
        self.assertEqual(h.level(), 1)
        await h.clock.advance(29)
        self.assertEqual(h.level(), 1)
        await h.clock.advance(1)
        self.assertEqual((h.level(), h.source()), (70, "motion"))

    async def test_motion_works_as_always_afterwards(self) -> None:
        h = Room()
        await h.change(MOTION, "on")
        await h.test()
        await h.change(MOTION, "off")
        await h.change(MOTION, "on")
        self.assertEqual(h.level(), 1)  # the test is still running
        await h.clock.advance(30)
        self.assertEqual(h.level(), 70)
        await h.change(MOTION, "off")
        await h.clock.advance(5 * 60)
        self.assertEqual(h.level(), 0)
        await h.change(MOTION, "on")
        self.assertEqual(h.level(), 70)

    async def test_dark_room_is_dark_again(self) -> None:
        h = Room()
        await h.test()
        self.assertEqual(h.level(), 1)
        await h.clock.advance(30)
        self.assertEqual([h.level(lamp) for lamp in LAMPS], [0, 0, 0, 0])
        self.assertFalse(h.engine.motion_owned(h.room.id))
        await h.change(MOTION, "on")
        self.assertEqual(h.level(), 70)

    async def test_motion_during_the_test_counts_afterwards(self) -> None:
        for still_there in (True, False):
            h = Room()
            await h.test()
            await h.change(MOTION, "on")
            if not still_there:
                await h.change(MOTION, "off")
            self.assertEqual(h.level(), 1)
            calls = len(h.hass.services.calls)
            await h.clock.advance(30)
            self.assertEqual((h.level(), h.source()), (70, "motion"))
            services = [service for _d, service, _data in h.hass.services.calls[calls:]]
            self.assertNotIn("turn_off", services)  # no flicker
            await h.change(MOTION, "off")
            await h.clock.advance(5 * 60)
            self.assertEqual(h.level(), 0)

    async def test_light_switched_on_by_hand_returns_and_stays(self) -> None:
        h = Room(behavior=BY_HAND, use_global_switch=False)
        await h.change(SWITCH, "t1")
        self.assertEqual((h.level(), h.source()), (90, "switch"))
        await h.test()
        await h.pulse()
        await h.clock.advance(30)
        self.assertEqual((h.level(), h.source()), (90, "switch"))

    async def test_light_from_an_app_returns_with_its_colour(self) -> None:
        h = Room()
        h.hass.states.set(
            SHELF, "on", brightness=128, color_mode="rgb", rgb_color=(255, 0, 0),
            supported_color_modes=["rgb"],
        )
        await h.test()
        self.assertEqual(h.level(SHELF), 1)
        await h.clock.advance(30)
        self.assertEqual(h.sent(SHELF), (50, None, (255, 0, 0)))
        self.assertEqual(h.level(FLOOR), 0)

    async def test_lamp_motion_leaves_off_goes_off_again(self) -> None:
        h = Room({SHELF: {"mode": "off"}})
        await h.change(MOTION, "on")
        self.assertEqual(h.level(SHELF), 0)
        await h.test()
        self.assertEqual(h.level(SHELF), 1)
        await h.clock.advance(30)
        self.assertEqual((h.level(CEILING), h.level(SHELF)), (70, 0))

    async def test_lamps_of_a_group_get_their_own_light_back(self) -> None:
        group = "light.kueche_gruppe"
        for levels in ((200, 50), (120, 120)):
            h = Room()
            h.room.lights = [group]
            for lamp, level in zip((CEILING, SHELF), levels, strict=True):
                h.hass.states.set(lamp, "on", brightness=level)
            h.hass.states.set(group, "on", brightness=125, entity_id=[CEILING, SHELF])
            await h.test()
            calls = len(h.hass.services.calls)
            await h.clock.advance(30)
            sent = {
                data["entity_id"]: data["brightness"]
                for _domain, _service, data in h.hass.services.calls[calls:]
            }
            own = dict(zip((CEILING, SHELF), levels, strict=True))
            self.assertEqual(sent, own if levels[0] != levels[1] else {group: 120})

    async def test_wled_preset_returns(self) -> None:
        strip, selector = "light.wled", "select.wled_preset"
        h = Room()
        h.room.lights = [strip]
        h.hass._ent_reg = SimpleNamespace(entities={
            eid: SimpleNamespace(entity_id=eid, device_id="d", platform="wled", unique_id=unique)
            for eid, unique in [(strip, "wled"), (selector, "wled_preset")]
        })
        h.hass.states.set(strip, "on", brightness=200)
        h.hass.states.set(selector, "Rot", options=["Rot", "Weiß"])
        await h.test()
        self.assertEqual(h.level(strip), 1)
        calls = len(h.hass.services.calls)
        await h.clock.advance(30)
        back = ("select", "select_option", {"entity_id": selector, "option": "Rot"})
        self.assertEqual(h.hass.services.calls[calls:], [back])

    async def test_the_other_button(self) -> None:
        h = Room()
        await h.test("motion", behavior={"motion_brightness_pct": 40})
        self.assertEqual(h.level(), 40)
        await h.clock.advance(30)
        self.assertEqual(h.level(), 0)

    async def test_plain_on_does_not_bring_the_test_light_back(self) -> None:
        """The rules only say "Licht an", and lamps remember their last light."""
        white = (100, 2700, None)
        for during in (False, True):
            h = Room(behavior={})
            await h.test()
            self.assertEqual(h.sent(CEILING), (1, None, None))
            if during:
                await h.change(MOTION, "on")
            await h.clock.advance(30)
            if not during:
                await h.change(MOTION, "on")
            self.assertEqual(h.sent(CEILING), white)
        # Nothing to put right if the test was only a plain "on" itself.
        h = Room(behavior={})
        await h.test("motion", behavior={})
        await h.clock.advance(30)
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(CEILING), (None, None, None))

    async def test_twice_in_a_row(self) -> None:
        h = Room()
        await h.change(MOTION, "on")
        await h.test()
        await h.clock.advance(20)
        await h.test("motion", behavior={"motion_brightness_pct": 40})
        await h.clock.advance(20)
        self.assertEqual(h.level(), 40)  # the second test has its own 30 seconds
        await h.clock.advance(10)
        self.assertEqual(h.level(), 70)

    async def test_twice_in_a_row_and_then_a_plain_on(self) -> None:
        h = Room(behavior={})
        h.hass.states.set(CEILING, "on", brightness=102)
        for _ in range(2):
            await h.test()
        await h.engine._lights(h.room, on=True)
        self.assertEqual(h.sent(CEILING)[0], 40)

    async def test_lamp_that_comes_online_late(self) -> None:
        h = Room()
        h.hass.states.set(SHELF, "unavailable")
        await h.test()
        await h.clock.advance(30)
        await h.change(SHELF, "off")
        self.assertEqual(h.level(SHELF), 0)
        self.assertEqual(h.sent(SHELF), ())


class DuringTheTest(unittest.IsolatedAsyncioTestCase):
    async def test_wall_switch_goes_first(self) -> None:
        h = Room(behavior=BY_HAND, use_global_switch=False)
        await h.test()
        await h.change(SWITCH, "t1")
        self.assertEqual(h.level(), 90)
        await h.clock.advance(30)
        self.assertEqual((h.level(), h.source()), (90, "switch"))

    async def test_plain_on_at_the_wall_switch(self) -> None:
        h = Room(behavior={"switch_action": "toggle"}, use_global_switch=False)
        h.hass.states.set(
            CEILING, "on", brightness=102, color_mode="color_temp", color_temp_kelvin=3000,
            supported_color_modes=["color_temp"],
        )
        await h.test()
        await h.change(SWITCH, "t1")
        self.assertEqual(h.level(), 0)
        await h.clock.advance(5)
        await h.change(SWITCH, "t2")
        self.assertEqual(h.sent(CEILING), (100, 3000, None))  # the white from before
        await h.clock.advance(30)
        self.assertEqual(h.source(), "switch")

    async def test_window_that_switches_the_light_off(self) -> None:
        h = Room(behavior={**BRIGHT, "window_action": "lights_off_and_block"},
                 use_global_window=False)
        await h.change(MOTION, "on")
        await h.test()
        await h.change(WINDOW, "on")
        self.assertEqual(h.level(), 0)
        await h.clock.advance(30)
        self.assertEqual(h.level(), 0)

    async def test_off_timer_waits(self) -> None:
        h = Room(behavior={**BRIGHT, "motion_off_minutes": 1})
        await h.pulse()
        await h.clock.advance(50)
        await h.test()
        await h.clock.advance(10)
        self.assertEqual(h.level(), 1)
        await h.clock.advance(20)
        self.assertEqual(h.level(), 70)
        await h.clock.advance(5)
        self.assertEqual(h.level(), 0)

    async def test_dim_warning_starts_over(self) -> None:
        warning = {"motion_dim_before_off": True, "motion_dim_percent": 50}
        for motion in (False, True):
            h = Room(behavior={**BRIGHT, **warning, "motion_off_minutes": 1})
            await h.pulse()
            await h.clock.advance(60)
            self.assertEqual(h.level(), 35)
            await h.test()
            if motion:
                await h.change(MOTION, "on")
            await h.clock.advance(30)
            self.assertEqual(h.level(), 70)
            await h.clock.advance(5)
            self.assertEqual(h.level(), 70 if motion else 35)
            await h.clock.advance(30)
            self.assertEqual(h.level(), 70 if motion else 0)

    async def test_day_curve_waits_and_goes_on(self) -> None:
        h = Room(behavior={"motion_daylight": True})
        h.phase = _phase("abend")
        await h.change(MOTION, "on")
        before = h.sent(CEILING)
        sent = h.engine._control(h.room).daylight_sent
        self.assertIsNotNone(sent)
        await h.test()
        await h.engine.async_phase_changed()
        self.assertEqual(h.level(), 1)
        await h.clock.advance(30)
        self.assertEqual(h.level(), before[0])
        self.assertEqual(h.engine._control(h.room).daylight_sent, sent)

    async def test_rules_saved_meanwhile_count_afterwards(self) -> None:
        h = Room({SHELF: {"brightness_pct": 40}})
        await h.change(MOTION, "on")
        await h.test()
        looks = h.engine.live.looks()
        h.rules({SHELF: {"brightness_pct": 25}}, behavior=BRIGHT)
        await h.engine.live.async_show(h.engine.live.changed(looks))
        self.assertEqual(h.level(SHELF), 1)
        await h.clock.advance(30)
        self.assertEqual((h.level(), h.level(SHELF)), (70, 25))

    async def test_a_new_mode_does_not_find_the_test_light(self) -> None:
        h = Room()
        await h.change(MOTION, "on")
        await h.test()
        await h.engine.tests.async_finish_all()
        self.assertEqual(h.level(), 70)
        calls = len(h.hass.services.calls)
        await h.clock.advance(30)
        self.assertEqual(len(h.hass.services.calls), calls)

    async def test_only_the_tested_light_group_waits(self) -> None:
        h = Room(motion_targets={MOTION: [CEILING, SHELF]})
        base = {**ONE_PERCENT, "lights": [FLOOR]}
        await h.test(base_light=base, motion_targets={MOTION: [CEILING, SHELF]})
        self.assertEqual((h.level(CEILING), h.level(FLOOR)), (0, 1))
        await h.change(MOTION, "on")
        self.assertEqual((h.level(CEILING), h.level(FLOOR)), (70, 1))
        await h.clock.advance(30)
        self.assertEqual((h.level(CEILING), h.level(FLOOR)), (70, 0))

    async def test_deleted_room(self) -> None:
        h = Room()
        await h.test()
        h.engine.forget_room(h.room.id)
        del h.cfg.rooms[h.room.id]
        calls = len(h.hass.services.calls)
        await h.clock.advance(30)
        self.assertEqual(len(h.hass.services.calls), calls)


class WithTheRealGrundlicht(unittest.IsolatedAsyncioTestCase):
    """The Grundlicht is on already (20 %), 1 % is tested."""

    async def _evening(self) -> Outside:
        h = Outside()
        await h.until(18)
        self.assertEqual(h.lights(), (51, 51))
        return h

    async def _test(self, h: Outside) -> None:
        raw = {"base_light": ONE_PERCENT}
        settings = room_models.ModeRoomSettings.from_dict(raw)
        await h.engine.async_preview_base(h.room, settings, "light")
        self.assertEqual(h.lights(), (3, 3))

    async def test_it_returns(self) -> None:
        h = await self._evening()
        await self._test(h)
        await h.clock.advance(30)
        self.assertEqual(h.lights(), (51, 51))

    async def test_motion_during_the_test(self) -> None:
        h = await self._evening()
        await self._test(h)
        await h.pulse(PERSON)
        await h.clock.advance(30)
        self.assertEqual(h.lights(), (255, 255))
        await h.minutes(3)
        self.assertEqual(h.lights(), (51, 51))

    async def test_switched_off_completely_during_the_test(self) -> None:
        h = await self._evening()
        await self._test(h)
        await h.engine.async_switch_all(False)
        await h.clock.advance(30)
        self.assertEqual(h.lights(), (0, 0))

    async def test_saved_during_the_test(self) -> None:
        """Motion has the light, then the tested values are saved."""
        h = await self._evening()
        await h.change(PERSON, "on")
        await self._test(h)
        h.set_rules({"light": {"brightness_pct": 1}})
        await h.engine.base.async_tick()
        await h.clock.advance(30)
        self.assertEqual(h.lights(), (255, 255))
        await h.change(PERSON, "off")
        await h.minutes(3)
        self.assertEqual(h.lights(), (3, 3))


if __name__ == "__main__":
    unittest.main()
