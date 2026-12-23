"""The small button in the overview: the off timer runs only 5 more seconds, one time."""

from __future__ import annotations

import json
import unittest
from typing import Any

from tests.test_rooms import Harness, _config_with_room, room_models

LIGHT = "light.kueche"
RELAY = "switch.kueche_led"
M1 = "binary_sensor.kueche_bewegung"
M2 = "binary_sensor.kueche_bewegung_2"
BUTTON = "event.kueche_taster"
BED = "input_boolean.im_bett"


class Room(Harness):
    def __init__(self, *, room: dict[str, Any] | None = None) -> None:
        cfg, self.room = _config_with_room(**(room or {}))
        self.mode = cfg.profiles["normal"]
        self.rules = self.mode.room_defaults
        self.rules.motion_daylight = False
        self.rules.motion_off_minutes = 10
        super().__init__(cfg)

    def on(self, eid: str) -> bool:
        return self.hass.states.get(eid).state == "on"

    def group(self, light: str = LIGHT) -> dict[str, Any]:
        groups = self.engine.room_status(self.room)["groups"]
        return next(g for g in groups if light in g["lights"])

    def left(self, light: str = LIGHT) -> float | None:
        off_at = self.group(light)["off_at"]
        return None if off_at is None else round(off_at - self.clock.t, 3)

    def shorten(self, light: str = LIGHT) -> bool:
        return self.engine.shorten_off(self.room, light)


class ShortenOffTests(unittest.IsolatedAsyncioTestCase):
    async def test_running_timer_ends_in_five_seconds_once(self) -> None:
        r = Room()
        self.assertFalse(r.group()["can_shorten"])
        await r.change(M1, "on")
        await r.change(M1, "off")
        self.assertEqual(r.left(), 600)
        self.assertTrue(r.group()["can_shorten"])
        self.assertTrue(r.shorten())
        self.assertEqual(r.left(), 5)
        self.assertFalse(r.group()["can_shorten"])
        self.assertIn("5 s", r.engine.room_status(r.room)["last_event"])
        json.dumps(r.group(), allow_nan=False)
        await r.clock.advance(4)
        self.assertTrue(r.on(LIGHT))
        self.assertFalse(r.shorten())  # a second tap does not start the seconds again
        await r.clock.advance(1)
        self.assertFalse(r.on(LIGHT))
        self.assertFalse(r.on(RELAY))
        # The rules kept their time.
        await r.change(M1, "on")
        self.assertTrue(r.on(LIGHT))
        await r.change(M1, "off")
        self.assertEqual(r.left(), 600)
        self.assertTrue(r.group()["can_shorten"])

    async def test_motion_in_the_last_seconds_brings_the_normal_time_back(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.change(M1, "off")
        r.shorten()
        await r.clock.advance(3)
        await r.change(M1, "on")
        self.assertIn("wieder normal", r.engine.room_status(r.room)["last_event"])
        await r.clock.advance(60)
        self.assertTrue(r.on(LIGHT))
        await r.change(M1, "off")
        self.assertEqual(r.left(), 600)

    async def test_never_makes_the_timer_longer(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.change(M1, "off")
        await r.clock.advance(598)
        r.shorten()
        self.assertEqual(r.left(), 2)

    async def test_while_the_sensor_still_sees_somebody(self) -> None:
        r = Room()
        await r.change(M1, "on")
        self.assertTrue(r.group()["can_shorten"])
        r.shorten()
        self.assertIsNone(r.left())
        self.assertAlmostEqual(r.group()["off_minutes"] * 60, 5)
        self.assertFalse(r.group()["can_shorten"])
        await r.clock.advance(60)
        self.assertTrue(r.on(LIGHT))
        await r.change(M1, "off")
        self.assertEqual(r.left(), 5)
        await r.clock.advance(5)
        self.assertFalse(r.on(LIGHT))

    async def test_another_sensor_afterwards_counts_as_new_motion(self) -> None:
        r = Room()
        await r.change(M1, "on")
        r.shorten()
        await r.change(M2, "on")
        self.assertEqual(r.group()["off_minutes"], 10)
        await r.change(M1, "off")
        await r.change(M2, "off")
        self.assertEqual(r.left(), 600)

    async def test_no_dim_warning_on_top_of_the_five_seconds(self) -> None:
        r = Room()
        r.rules.motion_dim_before_off = True
        r.rules.motion_dim_seconds = 30
        await r.change(M1, "on")
        await r.change(M1, "off")
        r.shorten()
        await r.clock.advance(5)
        self.assertFalse(r.on(LIGHT))
        # Next time the warning is there again, and tapping during it ends it early.
        await r.change(M1, "on")
        r.hass.states.set(LIGHT, "on", brightness=200)
        await r.change(M1, "off")
        await r.clock.advance(600)
        self.assertTrue(r.on(LIGHT))
        self.assertEqual(r.left(), 30)
        r.shorten()
        self.assertEqual(r.left(), 5)
        await r.clock.advance(5)
        self.assertFalse(r.on(LIGHT))

    async def test_saved_rules_do_not_bring_the_long_time_back(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.change(M1, "off")
        r.shorten()
        r.rules.motion_off_minutes = 20
        r.engine.rules_changed()
        self.assertEqual(r.left(), 5)

    async def test_only_the_tapped_light_group(self) -> None:
        r = Room(room={"motion_targets": {M1: [LIGHT], M2: [RELAY]}})
        for sensor in (M1, M2):
            await r.change(sensor, "on")
            await r.change(sensor, "off")
        r.shorten(RELAY)
        self.assertEqual((r.left(LIGHT), r.left(RELAY)), (600, 5))
        await r.clock.advance(5)
        self.assertTrue(r.on(LIGHT))
        self.assertFalse(r.on(RELAY))

    async def test_group_from_before_a_variant_split_the_room(self) -> None:
        r = Room()
        r.hass.states.set(BED, "off")
        r.mode.rooms[r.room.id] = room_models.ModeRoomSettings.from_dict(
            {
                "variants": [
                    {
                        "name": "Im Bett",
                        "conditions": [{"entity_id": BED, "state": "on"}],
                        "lights": [RELAY],
                    }
                ]
            },
            r.rules,
        )
        await r.change(M1, "on")
        await r.change(M1, "off")
        await r.change(BED, "on")
        self.assertTrue(r.group()["can_shorten"])
        r.shorten()
        self.assertEqual(r.left(), 5)
        await r.clock.advance(5)
        self.assertFalse(r.on(LIGHT))

    async def test_refused_where_no_timer_runs(self) -> None:
        r = Room()
        with self.assertRaises(ValueError):
            r.shorten()  # light is off
        with self.assertRaises(ValueError):
            r.shorten("light.fremd")
        await r.change(BUTTON, "press1")  # on by the wall switch: stays on
        self.assertTrue(r.on(LIGHT))
        self.assertFalse(r.group()["can_shorten"])
        with self.assertRaises(ValueError):
            r.shorten()
        r = Room()
        r.rules.motion_off_action = "keep"
        await r.change(M1, "on")
        self.assertFalse(r.group()["can_shorten"])
        with self.assertRaises(ValueError):
            r.shorten()

    async def test_not_while_the_sensors_are_paused(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.change(M1, "off")
        r.engine.pause(r.room, 30)
        self.assertFalse(r.group()["can_shorten"])
        with self.assertRaises(ValueError):
            r.shorten()


if __name__ == "__main__":
    unittest.main()
