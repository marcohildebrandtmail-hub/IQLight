"""Mode-wide start light: „Beim Aktivieren des Modus“ in the Globale Vorgaben."""

from __future__ import annotations

import unittest
from typing import Any

from tests.test_rooms import Harness, _config_with_room, models, room_models

RED = [255, 0, 0]


def _mode(room_defaults: dict[str, Any], rooms: dict[str, Any] | None = None) -> Any:
    return models.LightProfile.from_dict(
        {"id": "alarm", "name": "Alarm", "room_defaults": room_defaults, "rooms": rooms or {}}
    )


class ModelTests(unittest.TestCase):
    def test_rooms_saved_before_the_update_keep_their_start_light(self) -> None:
        raw = {
            "aus": {"on_activate": "off"},
            "szene": {"on_activate": "scene", "activate_scene": "scene.party"},
            "ohne": {"on_activate": "keep"},
        }
        before = _mode({}, raw)
        self.assertEqual(
            {rid: before.room_settings(rid).on_activate for rid in (*raw, "neu")},
            {"aus": "off", "szene": "scene", "ohne": "keep", "neu": "keep"},
        )
        after = _mode({"activate_action": "off"}, before.to_dict()["rooms"])
        self.assertEqual(
            {rid: after.room_settings(rid).on_activate for rid in (*raw, "neu")},
            {"aus": "off", "szene": "scene", "ohne": "off", "neu": "off"},
        )

    def test_own_keep_stays_out_of_the_global_default(self) -> None:
        mode = _mode(
            {"activate_action": "off"},
            {"flur": {"use_global_activate": False, "on_activate": "keep"}},
        )
        again = models.LightProfile.from_dict(mode.to_dict())
        self.assertEqual(again.room_settings("flur").on_activate, "keep")
        self.assertFalse(again.room_settings("flur").use_global_activate)

    def test_global_light_values_win_only_under_global(self) -> None:
        defaults = {
            "activate_action": "light",
            "activate_brightness_pct": 30,
            "activate_kelvin": 2700,
        }
        own = {
            "use_global_activate": False,
            "on_activate": "light",
            "behavior": {"activate_brightness_pct": 80, "activate_rgb": RED},
        }
        mode = _mode(defaults, {"flur": own, "bad": {**own, "use_global_activate": True}})
        flur = mode.room_settings("flur").behavior
        self.assertEqual((flur.activate_brightness_pct, flur.activate_rgb), (80, RED))
        self.assertIsNone(flur.activate_kelvin)  # colour and white exclude each other
        bad = mode.room_settings("bad").behavior
        self.assertEqual(
            (bad.activate_brightness_pct, bad.activate_kelvin, bad.activate_rgb), (30, 2700, None)
        )
        # The room keeps its own values for the way back to "Eigene".
        self.assertEqual(mode.rooms["bad"].behavior.activate_brightness_pct, 80)

    def test_room_only_actions_are_not_a_global_default(self) -> None:
        for action in ("scene", "items", "quatsch", None):
            self.assertEqual(
                _mode({"activate_action": action}).room_defaults.activate_action, "keep"
            )

    def test_own_choice_is_parked_only_under_global(self) -> None:
        parked = {"use_global_activate": {"on_activate": "scene"}}
        self.assertEqual(
            room_models.ModeRoomSettings.from_dict({"parked": parked}).parked, parked
        )
        own = {"parked": parked, "use_global_activate": False}
        self.assertEqual(room_models.ModeRoomSettings.from_dict(own).parked, {})


class EngineTests(unittest.IsolatedAsyncioTestCase):
    def _harness(self, defaults: dict[str, Any], rooms: dict[str, Any] | None = None) -> Any:
        cfg, self.room = _config_with_room()
        cfg.profiles["alarm"] = _mode(defaults, rooms)
        h = Harness(cfg, mode_id="alarm")
        h.hass.states.set("light.kueche", "on", supported_color_modes=["color_temp", "xy"])
        return h

    async def test_global_off_switches_every_global_room_off(self) -> None:
        h = self._harness({"activate_action": "off"})
        empty = room_models.Room.from_dict({"name": "Automatik", "automation_room": True})
        h.cfg.rooms[empty.id] = empty
        await h.engine.async_mode_activated(h.cfg.profiles["alarm"])
        self.assertIn(
            ("light", "turn_off", {"entity_id": ["light.kueche"]}), h.hass.services.calls
        )
        self.assertFalse(h.engine.lights_on(self.room))
        self.assertFalse(any(s == "turn_on" for _d, s in h.services()))
        self.assertEqual(h.engine.room_status(empty)["last_event"], "")

    async def test_room_with_own_rule_is_left_alone(self) -> None:
        cfg, room = _config_with_room()
        own = {room.id: {"use_global_activate": False, "on_activate": "keep"}}
        h = self._harness({"activate_action": "off"}, own)
        await h.engine.async_mode_activated(h.cfg.profiles["alarm"])
        self.assertEqual(h.hass.services.calls, [])

    async def test_master_off_reaches_only_rooms_with_their_switch_on(self) -> None:
        h = self._harness({"activate_action": "off"})
        h.cfg.settings.enabled = False
        await h.engine.async_mode_activated(h.cfg.profiles["alarm"])
        self.assertEqual(h.hass.services.calls, [])
        h.cfg.settings.enabled_rooms = [self.room.id]
        await h.engine.async_mode_activated(h.cfg.profiles["alarm"])
        self.assertIn(("light", "turn_off"), h.services())

    async def test_global_light_is_the_modes_light(self) -> None:
        h = self._harness(
            {
                "activate_action": "light",
                "activate_brightness_pct": 40,
                "activate_kelvin": 2700,
                "motion_enabled": True,
            }
        )
        mode = h.cfg.profiles["alarm"]
        await h.engine.async_mode_activated(mode, 0)
        sent = [d for dom, s, d in h.hass.services.calls if (dom, s) == ("light", "turn_on")]
        self.assertEqual(
            sent, [{"entity_id": "light.kueche", "brightness": 102, "color_temp_kelvin": 2700}]
        )
        rs = h.engine.states[self.room.id]
        self.assertTrue(rs.mode_on)
        self.assertIsNone(rs.off_at)  # motion does not switch it off again

    async def test_global_colour(self) -> None:
        h = self._harness({"activate_action": "light", "activate_rgb": RED})
        await h.engine.async_mode_activated(h.cfg.profiles["alarm"], 0)
        data = next(d for dom, _s, d in h.hass.services.calls if dom == "light")
        self.assertEqual((data["rgb_color"], data["brightness"]), (RED, 255))

    async def test_switch_restores_the_global_light(self) -> None:
        h = self._harness(
            {
                "activate_action": "light",
                "activate_brightness_pct": 20,
                "switch_action": "restore",
            }
        )
        await h.change("event.kueche_taster", "t1")
        data = next(d for dom, _s, d in h.hass.services.calls if dom == "light")
        self.assertEqual(data["brightness"], 51)


if __name__ == "__main__":
    unittest.main()
