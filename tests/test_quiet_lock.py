"""„Licht aus“ at a wall switch: motion waits until nobody was seen for some minutes."""

from __future__ import annotations

import json
import unittest
from typing import Any

from tests.test_rooms import Harness, _config_with_room, models, room_models

LIGHT = "light.kueche"
RELAY = "switch.kueche_led"
M1 = "binary_sensor.kueche_bewegung"
M2 = "binary_sensor.kueche_bewegung_2"
BUTTON = "event.kueche_taster"
BED = "input_boolean.im_bett"


class Room(Harness):
    def __init__(
        self, *, room: dict[str, Any] | None = None, pause: float = 10, quiet: float = 5
    ) -> None:
        cfg, self.room = _config_with_room(**(room or {}))
        self.mode = cfg.profiles["normal"]
        self.rules = self.mode.room_defaults
        self.rules.motion_daylight = False
        self.rules.motion_off_minutes = 2
        self.rules.switch_action = "toggle"
        self.rules.switch_pause_minutes = pause
        self.rules.switch_quiet_minutes = quiet
        super().__init__(cfg)
        self._presses = 0

    async def press(self, button: str = BUTTON) -> None:
        self._presses += 1
        await self.clock.advance(2)  # debounce
        await self.change(button, f"press{self._presses}")

    async def minutes(self, count: float) -> None:
        """In small steps, so that timers started on the way fire in time, too."""
        for _ in range(int(count * 2)):
            await self.clock.advance(30)

    @property
    def lit(self) -> bool:
        return self.on(LIGHT) or self.on(RELAY)

    def on(self, eid: str) -> bool:
        return self.hass.states.get(eid).state == "on"

    @property
    def status(self) -> dict[str, Any]:
        return self.engine.room_status(self.room)

    def settings(self, **raw: Any) -> None:
        self.mode.rooms[self.room.id] = room_models.ModeRoomSettings.from_dict(raw, self.rules)


class QuietLockTests(unittest.IsolatedAsyncioTestCase):
    async def test_dark_as_long_as_somebody_is_there(self) -> None:
        r = Room()
        await r.change(M1, "on")
        self.assertTrue(r.lit)
        await r.press()
        self.assertFalse(r.lit)
        self.assertEqual(r.status["status"], "paused")
        self.assertIsNone(r.status["paused_until"])
        self.assertEqual(r.status["quiet_minutes"], 5)
        json.dumps(r.status, allow_nan=False)
        await r.minutes(60)
        self.assertTrue(r.engine.is_paused(r.room.id))
        # Sits still for less than the time, moves again: the time starts anew.
        for _ in range(5):
            await r.change(M1, "off")
            self.assertEqual(r.status["paused_until"], r.clock.t + 5 * 60)
            await r.minutes(4)
            await r.change(M1, "on")
            self.assertFalse(r.lit)
            self.assertIsNone(r.status["paused_until"])
        self.assertIn("nach „Licht aus“ gesperrt", r.status["last_event"])
        await r.change(M1, "off")
        await r.minutes(5)
        self.assertEqual(r.status["status"], "motion")
        self.assertIsNone(r.status["quiet_minutes"])
        self.assertIn("5 min keine Bewegung", r.status["last_event"])
        self.assertFalse(r.lit)
        await r.change(M1, "on")
        self.assertTrue(r.lit)

    async def test_nobody_seen_when_pressed_counts_from_the_press(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.change(M1, "off")
        await r.press()
        self.assertEqual(r.status["paused_until"], r.clock.t + 5 * 60)
        await r.minutes(4.5)
        self.assertTrue(r.engine.is_paused(r.room.id))
        await r.minutes(0.5)
        self.assertFalse(r.engine.is_paused(r.room.id))

    async def test_every_sensor_of_the_room_counts(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.press()
        await r.change(M2, "on")
        await r.change(M1, "off")
        await r.minutes(20)
        self.assertTrue(r.engine.is_paused(r.room.id))
        await r.change(M2, "off")
        await r.minutes(5)
        self.assertFalse(r.engine.is_paused(r.room.id))

    async def test_sensor_the_mode_ignores_does_not_count(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.change(M2, "on")
        await r.press()
        await r.change(M1, "off")
        self.assertIsNone(r.status["paused_until"])
        r.settings(use_global_motion=False, sensor_overrides={M2: {"enabled": False}})
        r.engine.rules_changed()
        self.assertEqual(r.status["paused_until"], r.clock.t + 5 * 60)

    async def test_sensor_without_connection_does_not_lock_for_ever(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.press()
        await r.change(M1, "unavailable")
        await r.minutes(4)
        self.assertTrue(r.engine.is_paused(r.room.id))
        await r.change(M1, "on")  # it was only a short gap
        self.assertFalse(r.lit)
        await r.minutes(30)
        self.assertTrue(r.engine.is_paused(r.room.id))
        await r.change(M1, "unavailable")
        await r.minutes(5)
        self.assertFalse(r.engine.is_paused(r.room.id))

    async def test_seen_just_when_the_time_is_up(self) -> None:
        r = Room()
        await r.press()
        await r.press()
        r.hass.states.set(M1, "on")  # the event is still on its way
        await r.minutes(5)
        self.assertTrue(r.engine.is_paused(r.room.id))
        await r.change(M1, "off")
        await r.minutes(5)
        self.assertFalse(r.engine.is_paused(r.room.id))

    async def test_light_on_waits_for_a_full_quiet_period_before_handing_back(self) -> None:
        r = Room(pause=30)
        await r.change(M1, "on")
        await r.press()
        await r.press()
        self.assertTrue(r.lit)
        self.assertIsNone(r.status["paused_until"])
        self.assertIsNone(r.status["quiet_minutes"])
        self.assertEqual(r.status["switch_pause_minutes"], 30)
        self.assertEqual(r.status["groups"][0]["source"], "switch")
        await r.minutes(45)
        self.assertTrue(r.lit)
        self.assertTrue(r.engine.is_paused(r.room.id))

        await r.change(M1, "off")
        self.assertEqual(r.status["paused_until"], r.clock.t + 30 * 60)
        await r.minutes(29.5)
        await r.change(M2, "on")
        self.assertIsNone(r.status["paused_until"])
        await r.minutes(1)
        self.assertTrue(r.engine.is_paused(r.room.id))

        await r.change(M2, "off")
        self.assertEqual(r.status["paused_until"], r.clock.t + 30 * 60)
        await r.minutes(29.5)
        self.assertTrue(r.lit)
        self.assertTrue(r.engine.is_paused(r.room.id))
        await r.minutes(0.5)
        self.assertFalse(r.engine.is_paused(r.room.id))
        self.assertEqual(r.status["groups"][0]["source"], "motion")
        await r.minutes(2)
        self.assertFalse(r.lit)

    async def test_light_on_only_watches_sensors_assigned_to_those_lamps(self) -> None:
        r = Room(pause=30, room={
            "motion_targets": {M1: [LIGHT], M2: [RELAY]},
            "switch_targets": {BUTTON: [LIGHT]},
        })
        await r.press()
        group = next(group for group in r.status["groups"] if group["lights"] == [LIGHT])
        self.assertEqual(group["paused_until"], r.clock.t + 30 * 60)
        await r.change(M2, "on")
        self.assertTrue(r.on(RELAY))
        await r.minutes(30)
        group = next(group for group in r.status["groups"] if group["lights"] == [LIGHT])
        self.assertIsNone(group["switch_pause_minutes"])
        self.assertEqual(group["source"], "motion")

    async def test_light_on_ignores_disabled_sensors_and_zero_disables_the_pause(self) -> None:
        r = Room(pause=30)
        r.settings(sensor_overrides={M2: {"enabled": False}})
        await r.press()
        until = r.status["paused_until"]
        self.assertEqual(until, r.clock.t + 30 * 60)
        await r.minutes(5)
        await r.change(M2, "on")
        self.assertEqual(r.status["paused_until"], until)

        no_pause = Room(pause=0)
        await no_pause.press()
        self.assertTrue(no_pause.lit)
        self.assertIsNone(no_pause.status["switch_pause_minutes"])
        self.assertFalse(no_pause.engine.is_paused(no_pause.room.id))

    async def test_zero_means_motion_stays_active(self) -> None:
        r = Room(quiet=0)
        await r.press()
        self.assertTrue(r.engine.is_paused(r.room.id))
        await r.press()
        self.assertFalse(r.lit)
        self.assertFalse(r.engine.is_paused(r.room.id))
        await r.change(M1, "on")
        self.assertTrue(r.lit)

    async def test_zero_leaves_a_pause_somebody_asked_for(self) -> None:
        r = Room(pause=0, quiet=0)
        r.engine.pause(r.room, 60)
        await r.press()
        await r.press()
        self.assertTrue(r.engine.is_paused(r.room.id))

    async def test_light_on_without_pause_ends_the_lock(self) -> None:
        r = Room(pause=0)
        await r.press()
        await r.press()
        self.assertTrue(r.engine.is_paused(r.room.id))
        await r.press()
        self.assertTrue(r.lit)
        self.assertFalse(r.engine.is_paused(r.room.id))
        await r.minutes(30)
        self.assertTrue(r.lit)
        self.assertEqual(r.status["groups"][0]["source"], "switch")

    async def test_resume_and_pause_by_hand(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.press()
        await r.engine.async_resume(r.room)
        self.assertFalse(r.engine.is_paused(r.room.id))
        await r.change(M1, "off")
        await r.change(M1, "on")
        self.assertTrue(r.lit)
        await r.press()
        r.engine.pause(r.room, 60)
        self.assertEqual(r.status["paused_until"], r.clock.t + 3600)
        self.assertIsNone(r.status["quiet_minutes"])

    async def test_main_switch_on_ends_it_off_does_not(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.press()
        await r.engine.async_switch_all(False)
        self.assertTrue(r.engine.is_paused(r.room.id))
        await r.engine.async_switch_all(True)
        self.assertFalse(r.engine.is_paused(r.room.id))
        await r.minutes(30)
        self.assertTrue(r.lit)

    async def test_light_from_an_app_goes_off_once_the_room_is_empty(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.press()
        r.hass.states.set(LIGHT, "on")
        await r.minutes(30)
        self.assertTrue(r.lit)
        await r.change(M1, "off")
        await r.minutes(7)
        self.assertFalse(r.lit)

    async def test_mode_change_and_room_switch_end_it(self) -> None:
        r = Room()
        await r.change(M1, "on")
        await r.press()
        await r.engine.async_mode_activated(r.mode)
        self.assertFalse(r.engine.is_paused(r.room.id))
        await r.press()
        await r.press()
        self.assertTrue(r.engine.is_paused(r.room.id))
        r.cfg.settings.enabled = False
        r.engine.reset_disabled()
        await r.minutes(10)
        self.assertEqual(r.engine.quiet._locks, [])

    async def test_no_motion_in_this_mode_no_lock(self) -> None:
        r = Room()
        r.rules.motion_enabled = False
        await r.press()
        await r.press()
        self.assertEqual(r.engine.quiet._locks, [])

    async def test_own_time_per_switch(self) -> None:
        r = Room(room={"switches": [BUTTON, "event.t2"]})
        r.hass.states.set("event.t2", "a")
        r.settings(
            use_global_switch=False,
            switch_overrides={"event.t2": {"action": "off", "quiet_minutes": 30}},
        )
        await r.press("event.t2")
        self.assertEqual(r.status["quiet_minutes"], 30)

    async def test_lamps_with_their_own_action(self) -> None:
        """Lights off, relay on: there is light, so it is no „Licht aus“."""
        r = Room()
        r.hass.states.set(LIGHT, "on")
        r.settings(
            use_global_switch=False,
            switch_overrides={BUTTON: {"action": "off", "relay_action": "on"}},
        )
        await r.press()
        self.assertEqual((r.on(LIGHT), r.on(RELAY)), (False, True))
        self.assertIsNone(r.status["quiet_minutes"])
        self.assertEqual(r.status["paused_until"], r.clock.t + 10 * 60)
        r.settings(
            use_global_switch=False,
            switch_overrides={BUTTON: {"action": "off", "relay_action": "off"}},
        )
        await r.press()
        self.assertFalse(r.lit)
        self.assertEqual(r.status["quiet_minutes"], 5)

    async def test_each_light_group_has_its_own_lock(self) -> None:
        r = Room(
            room={
                "motion_targets": {M1: [LIGHT], M2: [RELAY]},
                "switches": [BUTTON, "event.t2"],
                "switch_targets": {BUTTON: [LIGHT], "event.t2": [RELAY]},
            }
        )
        r.hass.states.set("event.t2", "a")
        await r.change(M1, "on")
        await r.change(M2, "on")
        await r.press()
        self.assertEqual((r.on(LIGHT), r.on(RELAY)), (False, True))
        self.assertTrue(r.status["partially_paused"])
        await r.change(M1, "off")
        await r.minutes(5)
        self.assertFalse(r.status["partially_paused"])


class VariantTests(unittest.IsolatedAsyncioTestCase):
    """A Zustandsvariante with own lamps splits the room differently."""

    def _room(self) -> Room:
        r = Room()
        r.hass.states.set(BED, "off")
        r.settings(
            variants=[
                {
                    "name": "Im Bett",
                    "conditions": [{"entity_id": BED, "state": "on"}],
                    "lights": [LIGHT],
                }
            ]
        )
        return r

    async def test_starts_while_locked(self) -> None:
        r = self._room()
        await r.change(M1, "on")
        await r.press()
        await r.change(M1, "off")
        await r.change(BED, "on")
        await r.minutes(2)
        await r.change(M1, "on")
        self.assertFalse(r.lit)
        await r.change(M1, "off")
        await r.minutes(5)
        await r.change(M1, "on")
        self.assertTrue(r.on(LIGHT))

    async def test_ends_while_locked(self) -> None:
        r = self._room()
        await r.change(BED, "on")
        await r.change(M1, "on")
        await r.press()
        await r.change(BED, "off")
        await r.change(M1, "off")
        await r.change(M1, "on")
        self.assertFalse(r.lit)
        await r.press()
        self.assertTrue(r.lit)
        self.assertIsNone(r.status["quiet_minutes"])
        self.assertEqual(r.status["switch_pause_minutes"], 10)


class StoredRulesTests(unittest.TestCase):
    def test_before_v0390_one_time_was_used_for_both(self) -> None:
        mode = models.LightProfile.from_dict(
            {
                "id": "normal",
                "name": "N",
                "room_defaults": {"switch_pause_minutes": 7},
                "rooms": {
                    "bad": {
                        "use_global_switch": False,
                        "behavior": {"switch_pause_minutes": 1},
                        "switch_overrides": {"event.a": {"pause_minutes": 3}, "event.b": {}},
                    },
                    "flur": {
                        "use_global_switch": True,
                        "parked": {
                            "use_global_switch": {"behavior": {"switch_pause_minutes": 4}}
                        },
                    },
                },
            }
        )
        self.assertEqual(mode.room_defaults.switch_quiet_minutes, 7)
        bad = mode.rooms["bad"]
        self.assertEqual(mode.room_behavior("bad").switch_quiet_minutes, 1)
        self.assertEqual(bad.switch_overrides["event.a"].quiet_minutes, 3)
        self.assertIsNone(bad.switch_overrides["event.b"].quiet_minutes)
        self.assertEqual(mode.room_behavior("flur").switch_quiet_minutes, 7)
        parked = mode.rooms["flur"].parked["use_global_switch"]["behavior"]
        self.assertEqual(parked["switch_quiet_minutes"], 4)
        self.assertEqual(models.LightProfile.from_dict(mode.to_dict()).to_dict(), mode.to_dict())

    def test_both_times_are_kept_apart(self) -> None:
        own = room_models.SwitchOverride.from_dict({"pause_minutes": 3, "quiet_minutes": None})
        self.assertIsNone(own.quiet_minutes)
        self.assertTrue(room_models.SwitchOverride(quiet_minutes=0).is_active())
        rules = room_models.RoomBehavior.from_dict(
            {"switch_pause_minutes": 20, "switch_quiet_minutes": 3}
        )
        self.assertEqual((rules.switch_pause_minutes, rules.switch_quiet_minutes), (20, 3))


if __name__ == "__main__":
    unittest.main()
