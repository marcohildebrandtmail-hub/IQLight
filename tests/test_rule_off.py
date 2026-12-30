"""„Aus“ next to „Global“ and „Eigene“: one kind of rule does nothing in a room and mode."""

from __future__ import annotations

import unittest

from tests.test_daylight import _phase, models
from tests.test_motion_lamps import CEILING, LAMPS, MOTION, OWN, SHELF, SWITCH, WINDOW, Kitchen
from tests.test_rooms import room_models

LUX = "sensor.kueche_lux"
OWN_RULES = {
    "use_global_motion": False,
    "use_global_brightness": False,
    "use_global_switch": False,
    "use_global_window": False,
    "use_global_activate": False,
    "use_global_base_light": False,
}
GLOBAL_RULES = dict.fromkeys(OWN_RULES, True)


class ModelTests(unittest.TestCase):
    def _mode(self, defaults: dict | None = None, **settings) -> models.LightProfile:
        raw = {"id": "m", "name": "M", "room_defaults": defaults or {}, "rooms": {"r": settings}}
        return models.LightProfile.from_dict(raw)

    def test_settings_survive_saving(self) -> None:
        settings = room_models.ModeRoomSettings.from_dict(
            {"off": ["use_global_window", "use_global_motion", "sonstwas", 3]}
        )
        self.assertEqual(settings.off, ["use_global_motion", "use_global_window"])
        self.assertEqual(room_models.ModeRoomSettings.from_dict(settings.to_dict()), settings)
        for raw in ({}, {"off": None}, {"off": "use_global_motion"}):
            self.assertEqual(room_models.ModeRoomSettings.from_dict(raw).off, [])

    def test_nothing_else_is_stored_differently(self) -> None:
        own = {
            **OWN_RULES,
            "behavior": {"motion_off_minutes": 12, "switch_action": "bright"},
            "on_activate": "light",
            "switch_overrides": {SWITCH: {"action": "toggle"}},
            "window_overrides": {WINDOW: {"action": "light_on"}},
            "base_light": {"enabled": True, "light": {"brightness_pct": 7}},
        }
        parked = {"use_global_motion": {"behavior": {"motion_enabled": True}}}
        for rules in (own, {"parked": parked}):
            before = room_models.ModeRoomSettings.from_dict(rules).to_dict()
            after = room_models.ModeRoomSettings.from_dict({**before, "off": [*OWN_RULES]})
            self.assertEqual({**after.to_dict(), "off": []}, before)

    def test_what_it_means(self) -> None:
        defaults = {
            "motion_enabled": True,
            "motion_max_lux": 30,
            "motion_bright_off_seconds": 60,
            "motion_only_when_dark": True,
            "switch_action": "toggle",
            "window_action": "block_motion",
            "window_delay_seconds": 9,
            "activate_action": "off",
            "relay_motion_enabled": True,
            "relay_switch_action": "toggle",
        }
        own = {
            "behavior": defaults,
            "on_activate": "light",
            "base_light": {"enabled": True},
            "switch_overrides": {SWITCH: {"action": "toggle"}},
            "window_overrides": {WINDOW: {"action": "light_on"}},
        }
        for flags in (GLOBAL_RULES, {**OWN_RULES, **own}):
            for relay in (False, True):
                with self.subTest(own=flags is not GLOBAL_RULES, relay=relay):
                    on = self._mode(defaults, **flags).room_behavior("r", relay)
                    self.assertTrue(on.motion_enabled)
                    mode = self._mode(defaults, **flags, off=[*OWN_RULES])
                    b = mode.room_behavior("r", relay)
                    self.assertFalse(b.motion_enabled)
                    self.assertEqual(
                        (b.motion_max_lux, b.motion_bright_off_seconds, b.motion_only_when_dark),
                        (None, None, False),
                    )
                    self.assertEqual(b.switch_action, "ignore")
                    self.assertEqual((b.window_action, b.window_delay_seconds), ("normal", 0))
                    settings = mode.room_settings("r")
                    self.assertEqual(settings.on_activate, "keep")
                    self.assertFalse(settings.base_light.enabled)
                    self.assertEqual(settings.switch_overrides, {})
                    self.assertEqual(settings.window_overrides, {})
                    # Only the answer changes, never what is stored.
                    fresh = self._mode(defaults, **flags, off=[*OWN_RULES])
                    self.assertEqual(mode.rooms["r"], fresh.rooms["r"])

    def test_one_kind_of_rule_leaves_the_others_alone(self) -> None:
        for flag in OWN_RULES:
            with self.subTest(flag=flag):
                raw = {"motion_enabled": True, "switch_action": "toggle", "motion_max_lux": 30}
                b = self._mode(raw, off=[flag]).room_behavior("r")
                self.assertEqual(b.motion_enabled, flag != "use_global_motion")
                self.assertEqual(b.motion_max_lux is None, flag == "use_global_brightness")
                self.assertEqual(b.switch_action == "ignore", flag == "use_global_switch")

    def test_copying_the_rules_of_a_mode(self) -> None:
        source = self._mode(off=["use_global_switch"], motion_light_overrides=OWN)
        copy = models.copy_mode_rules(source, self._mode(), ["r"])
        self.assertEqual(copy.rooms["r"].off, ["use_global_switch"])
        self.assertEqual(list(copy.rooms["r"].motion_light_overrides), [*OWN])


class EngineTests(unittest.IsolatedAsyncioTestCase):
    def _kitchen(self, *off: str, **settings) -> Kitchen:
        h = Kitchen(**{**GLOBAL_RULES, "off": list(off), **settings})
        h.phase = _phase("tag")
        return h

    async def test_motion(self) -> None:
        h = self._kitchen("use_global_motion")
        await h.change(MOTION, "on")
        self.assertEqual(h.hass.services.calls, [])
        # The light of the switch does not go off by itself either.
        h.mode.room_defaults.switch_action = "toggle"
        await h.change(SWITCH, "t1")
        self.assertTrue(h.is_on(CEILING))
        await h.change(MOTION, "off")
        await h.clock.advance(3600)
        self.assertTrue(h.is_on(CEILING))
        # And back: as before.
        h = self._kitchen()
        await h.change(MOTION, "on")
        self.assertTrue(all(h.is_on(lamp) for lamp in LAMPS))

    async def test_motion_with_rules_of_a_sensor_and_a_variant(self) -> None:
        bed = "input_boolean.im_bett"
        h = self._kitchen(
            "use_global_motion",
            use_global_motion=False,
            sensor_overrides={MOTION: {"off_minutes": 1}},
            motion_light_overrides=OWN,
            variants=[{"name": "Im Bett", "conditions": [{"entity_id": bed}]}],
        )
        h.hass.states.set(bed, "on")
        await h.change(MOTION, "on")
        self.assertEqual(h.hass.services.calls, [])

    async def test_brightness(self) -> None:
        for off, lit in (((), False), (("use_global_brightness",), True)):
            with self.subTest(off=off):
                h = self._kitchen(*off)
                h.mode.room_defaults.motion_lux_sensor = LUX
                h.mode.room_defaults.motion_max_lux = 30
                h.hass.states.set(LUX, "500")
                await h.change(MOTION, "on")
                self.assertEqual(h.is_on(CEILING), lit)

    async def test_switch(self) -> None:
        for off, lit in (((), True), (("use_global_switch",), False)):
            with self.subTest(off=off):
                h = self._kitchen(*off)
                h.mode.room_defaults.switch_action = "toggle"
                await h.change(SWITCH, "t1")
                self.assertEqual(h.is_on(CEILING), lit)
                self.assertFalse(h.engine.group_paused(h.room) and off)

    async def test_switch_with_a_rule_of_its_own(self) -> None:
        h = self._kitchen(
            "use_global_switch",
            use_global_switch=False,
            switch_overrides={SWITCH: {"action": "toggle"}},
        )
        await h.change(SWITCH, "t1")
        self.assertEqual(h.hass.services.calls, [])

    async def test_window(self) -> None:
        for off, lit in (((), False), (("use_global_window",), True)):
            with self.subTest(off=off):
                h = self._kitchen(*off)
                h.mode.room_defaults.window_action = "block_motion"
                await h.change(WINDOW, "on")
                await h.change(MOTION, "on")
                self.assertEqual(h.is_on(CEILING), lit)

    async def test_door_that_gives_light(self) -> None:
        h = self._kitchen(
            "use_global_window",
            use_global_window=False,
            window_overrides={WINDOW: {"action": "light_while_open"}},
        )
        await h.change(WINDOW, "on")
        self.assertEqual(h.hass.services.calls, [])

    async def test_start_of_the_mode(self) -> None:
        for off, lit in (((), False), (("use_global_activate",), True)):
            with self.subTest(off=off):
                h = self._kitchen(*off)
                h.mode.room_defaults.activate_action = "off"
                h.hass.states.set(SHELF, "on")
                await h.engine.async_mode_activated(h.mode)
                self.assertEqual(h.is_on(SHELF), lit)

    async def test_grundlicht(self) -> None:
        raw = {"enabled": True, "always": True, "light": {"brightness_pct": 1, "kelvin": 2200}}
        for off, lit in (((), True), (("use_global_base_light",), False)):
            with self.subTest(off=off):
                h = self._kitchen(*off)
                h.mode.base_light = room_models.BaseLight.from_dict(raw)
                await h.engine.base.async_tick()
                self.assertEqual(h.is_on(CEILING), lit)


if __name__ == "__main__":
    unittest.main()
