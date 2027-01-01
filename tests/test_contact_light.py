"""Door/window rule "Auf: Licht an, Zu: Licht aus" (light_while_open)."""

from __future__ import annotations

import unittest
from typing import Any

from tests.test_rooms import Harness, _config_with_room, room_models

LIGHT = "light.kueche"
RELAY = "switch.kueche_led"
HATCH = "binary_sensor.kueche_fenster"
OTHER = "binary_sensor.kueche_tuer"
MOTION = "binary_sensor.kueche_bewegung"
BUTTON = "event.kueche_taster"


class Attic(Harness):
    """A room whose contact is set to light_while_open in „Natürliches Licht“."""

    def __init__(self, *, sensors: bool = False, room: dict[str, Any] | None = None) -> None:
        extra = {} if sensors else {"motion_sensors": [], "switches": []}
        cfg, self.room = _config_with_room(**{**extra, **(room or {})})
        self.mode = cfg.profiles["normal"]
        self.rules = self.mode.room_defaults
        self.rules.motion_daylight = False
        self.rules.motion_off_minutes = 5
        super().__init__(cfg)
        self.hass.states.set(OTHER, "off")
        self.set_rule({HATCH: {"action": "light_while_open"}})

    def set_rule(self, overrides: dict[str, Any], mode_id: str = "normal", **extra: Any) -> None:
        mode = self.cfg.profiles[mode_id]
        mode.rooms[self.room.id] = room_models.ModeRoomSettings.from_dict(
            {"use_global_window": False, "window_overrides": overrides, **extra},
            mode.room_defaults,
        )

    @property
    def lit(self) -> tuple[bool, bool]:
        return self.on(LIGHT), self.on(RELAY)

    def on(self, eid: str) -> bool:
        return self.hass.states.get(eid).state == "on"

    def source(self) -> str:
        return self.engine.room_status(self.room)["groups"][0]["source"]


BOTH = (True, True)
NONE = (False, False)


class ContactLightTests(unittest.IsolatedAsyncioTestCase):
    async def test_on_while_open_and_off_when_closed(self) -> None:
        a = Attic()
        await a.change(HATCH, "on")
        self.assertEqual(a.lit, BOTH)
        status = a.engine.room_status(a.room)["groups"][0]
        self.assertEqual(status["source"], "contact")
        self.assertIsNone(status["off_at"])
        self.assertIsNone(status["off_minutes"])
        await a.clock.advance(3 * 3600)
        self.assertEqual(a.lit, BOTH)
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)
        self.assertIn("Licht aus", a.engine.room_status(a.room)["last_event"])

    async def test_motion_rules_do_not_matter(self) -> None:
        a = Attic(room={"lux_sensor": "sensor.lux"})
        a.hass.states.set("sensor.lux", "5000")
        a.hass.states.set("sun.sun", "above_horizon")
        a.rules.motion_max_lux = 20
        a.rules.motion_only_when_dark = True
        a.rules.motion_time_from, a.rules.motion_time_to = "02:00", "03:00"
        a.engine._now_hm = lambda: "12:00"
        await a.change(HATCH, "on")
        self.assertEqual(a.lit, BOTH)
        await a.change(HATCH, "off")
        a.rules.motion_enabled = False
        await a.change(HATCH, "on")
        self.assertEqual(a.lit, BOTH)
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)

    async def test_delay_only_counts_when_opening(self) -> None:
        a = Attic()
        a.set_rule({HATCH: {"action": "light_while_open", "delay_seconds": 5}})
        await a.change(HATCH, "on")
        self.assertEqual(a.lit, NONE)
        await a.change(HATCH, "off")
        await a.clock.advance(6)
        self.assertEqual(a.lit, NONE)
        await a.change(HATCH, "on")
        await a.clock.advance(6)
        self.assertEqual(a.lit, BOTH)
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)

    async def test_own_scene(self) -> None:
        a = Attic()
        a.set_rule({HATCH: {"action": "light_while_open", "scene": "scene.dachboden"}})
        await a.change(HATCH, "on")
        self.assertIn(("scene", "turn_on"), a.services())

    async def test_two_contacts(self) -> None:
        a = Attic(room={"windows": [HATCH, OTHER]})
        a.set_rule({HATCH: {"action": "light_while_open"}, OTHER: {"action": "light_while_open"}})
        await a.change(HATCH, "on")
        await a.change(OTHER, "on")
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, BOTH)
        await a.change(OTHER, "off")
        self.assertEqual(a.lit, NONE)

    async def test_other_window_without_rule_changes_nothing(self) -> None:
        a = Attic(room={"windows": [HATCH, OTHER]})
        await a.change(OTHER, "on")
        self.assertEqual(a.lit, NONE)
        await a.change(HATCH, "on")
        await a.change(OTHER, "off")
        self.assertEqual(a.lit, BOTH)
        await a.change(OTHER, "on")
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)

    async def test_reopened_before_the_lamp_reported_off(self) -> None:
        a = Attic()
        await a.change(HATCH, "on")
        await a.change(HATCH, "off")
        a.hass.states.set(LIGHT, "on")  # its "off" is still on the way
        a.hass.services.calls.clear()
        await a.change(HATCH, "on")
        self.assertIn(("light", "turn_on"), a.services())

    async def test_contact_loses_its_connection_while_open(self) -> None:
        a = Attic()
        await a.change(HATCH, "on")
        await a.change(HATCH, "unavailable")
        await a.change(HATCH, "unknown")
        self.assertEqual(a.lit, BOTH)
        await a.change(HATCH, "on")
        self.assertEqual(a.lit, BOTH)
        await a.change(HATCH, "unavailable")
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)

    async def test_restart_while_open(self) -> None:
        a = Attic()
        a.hass.states.set(LIGHT, "on")
        await a.change(HATCH, "unavailable")
        await a.change(HATCH, "on")
        self.assertTrue(a.on(LIGHT))
        await a.change(HATCH, "unavailable")
        self.assertTrue(a.on(LIGHT))
        await a.change(HATCH, "off")
        self.assertFalse(a.on(LIGHT))

    async def test_mode_changes_while_open(self) -> None:
        """The new mode has no rule for the hatch: closing it still ends its light."""
        a = Attic()
        await a.change(HATCH, "on")
        a.mode_id = "halloween"
        await a.engine.async_mode_activated(a.cfg.profiles["halloween"])
        self.assertEqual(a.lit, BOTH)
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)
        await a.change(HATCH, "on")
        self.assertEqual(a.lit, NONE)

    async def test_mode_with_the_same_rule_keeps_the_light(self) -> None:
        a = Attic()
        a.set_rule({HATCH: {"action": "light_while_open"}}, "halloween")
        await a.change(HATCH, "on")
        a.mode_id = "halloween"
        await a.engine.async_mode_activated(a.cfg.profiles["halloween"])
        self.assertEqual(a.source(), "contact")
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)

    async def test_light_of_the_mode_stays(self) -> None:
        a = Attic()
        a.set_rule(
            {HATCH: {"action": "light_while_open"}},
            use_global_activate=False,
            on_activate="light",
        )
        await a.engine.async_mode_activated(a.mode)
        self.assertEqual(a.lit, BOTH)
        a.hass.services.calls.clear()
        await a.change(HATCH, "on")
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, BOTH)
        self.assertEqual(a.hass.services.calls, [])

    async def test_room_not_controlled(self) -> None:
        a = Attic()
        await a.change(HATCH, "on")
        a.cfg.settings.enabled = False
        a.engine.reset_disabled()
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, BOTH)
        self.assertEqual(a.engine._contact_lit, set())

    async def test_motion_timer_waits_until_closed(self) -> None:
        a = Attic(sensors=True)
        await a.change(MOTION, "on")
        await a.change(MOTION, "off")
        await a.clock.advance(60)
        await a.change(HATCH, "on")
        await a.clock.advance(3600)
        self.assertEqual(a.lit, BOTH)
        await a.change(MOTION, "on")
        await a.change(MOTION, "off")
        await a.clock.advance(3600)
        self.assertEqual(a.lit, BOTH)
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)

    async def test_closed_from_the_inside(self) -> None:
        a = Attic(sensors=True)
        await a.change(HATCH, "on")
        await a.change(MOTION, "on")
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, BOTH)
        self.assertEqual(a.source(), "motion")
        await a.change(MOTION, "off")
        await a.clock.advance(5 * 60 + 1)
        self.assertEqual(a.lit, NONE)

    async def test_closed_from_the_inside_where_motion_is_off(self) -> None:
        a = Attic(sensors=True)
        a.rules.motion_enabled = False
        await a.change(HATCH, "on")
        await a.change(MOTION, "on")
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)

    async def test_wall_switch_while_open(self) -> None:
        a = Attic(sensors=True)
        a.rules.switch_action = "toggle"
        a.rules.switch_pause_minutes = 0
        await a.change(HATCH, "on")
        await a.change(BUTTON, "2026-12-23T10:00:00")
        self.assertEqual(a.lit, NONE)
        await a.clock.advance(5)
        await a.change(BUTTON, "2026-12-23T10:00:05")
        self.assertEqual(a.lit, BOTH)
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)

    async def test_wall_switch_light_stays_for_someone_inside(self) -> None:
        a = Attic(sensors=True)
        a.rules.switch_action = "bright"
        a.rules.switch_pause_minutes = 10
        await a.change(HATCH, "on")
        await a.change(MOTION, "on")
        await a.change(BUTTON, "2026-12-23T10:00:00")
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, BOTH)
        await a.clock.advance(10 * 60 + 1)
        await a.change(MOTION, "off")
        await a.clock.advance(5 * 60 + 1)
        self.assertEqual(a.lit, BOTH)
        await a.clock.advance(5 * 60)
        await a.clock.advance(5 * 60 + 1)
        self.assertEqual(a.lit, NONE)

    async def test_rule_saved_while_open_stops_the_timer(self) -> None:
        a = Attic(sensors=True)
        a.set_rule({HATCH: {"action": "light_on"}})
        await a.change(HATCH, "on")
        a.set_rule({HATCH: {"action": "light_while_open"}})
        a.engine.rules_changed()
        await a.clock.advance(3600)
        self.assertEqual(a.lit, BOTH)
        await a.change(HATCH, "off")
        self.assertEqual(a.lit, NONE)

    async def test_log_names_the_contact(self) -> None:
        a = Attic()
        await a.change(HATCH, "on")
        await a.change(HATCH, "off")
        entries = a.engine.log.query()["entries"]
        self.assertEqual([e["source"] for e in entries], ["window", "window"])
        self.assertEqual({e["trigger"] for e in entries}, {HATCH})


if __name__ == "__main__":
    unittest.main()
