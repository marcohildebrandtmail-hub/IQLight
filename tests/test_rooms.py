"""Tests for rooms, per-mode room rules and the room engine."""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from tests._ha_stub import load_submodule

load_submodule("const")
room_models = load_submodule("room_models")
models = load_submodule("models")
load_submodule("engine")
room_engine = load_submodule("room_engine")

from homeassistant.core import State as FakeState  # noqa: E402


class FakeStates:
    def __init__(self) -> None:
        self._map: dict[str, FakeState] = {}

    def get(self, eid: str) -> FakeState | None:
        return self._map.get(eid)

    def set(self, eid: str, state: str, **attrs: Any) -> tuple[FakeState | None, FakeState]:
        old = self._map.get(eid)
        new = FakeState(eid, state, attrs)
        self._map[eid] = new
        return old, new


class FakeServices:
    def __init__(self, states: FakeStates) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self._states = states

    async def async_call(self, domain, service, data, blocking=False) -> None:
        self.calls.append((domain, service, dict(data)))
        # Mirror light/switch on/off so the engine sees the result.
        if domain in ("light", "switch") and service in ("turn_on", "turn_off"):
            ids = data["entity_id"]
            for eid in ids if isinstance(ids, list) else [ids]:
                self._states.set(eid, "on" if service == "turn_on" else "off")


class FakeHass:
    def __init__(self) -> None:
        self.states = FakeStates()
        self.services = FakeServices(self.states)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0
        self.timers: list[list[Any]] = []  # [due, factory, cancelled]

    def now(self) -> float:
        return self.t

    def call_later(self, delay, factory):
        timer = [self.t + delay, factory, False]
        self.timers.append(timer)

        def _cancel() -> None:
            timer[2] = True

        return _cancel

    async def advance(self, seconds: float) -> None:
        self.t += seconds
        for timer in sorted(self.timers, key=lambda t: t[0]):
            if not timer[2] and timer[0] <= self.t:
                timer[2] = True
                await timer[1]()


def _config_with_room(**room_extra: Any):
    cfg = models.Configuration.from_dict(None)
    room = room_models.Room.from_dict(
        {
            "name": "Küche",
            "lights": ["light.kueche", "switch.kueche_led"],
            "switches": ["event.kueche_taster"],
            "motion_sensors": ["binary_sensor.kueche_bewegung", "binary_sensor.kueche_bewegung_2"],
            "windows": ["binary_sensor.kueche_fenster"],
            **room_extra,
        }
    )
    cfg.rooms[room.id] = room
    return cfg, room


class Harness:
    def __init__(self, cfg, mode_id: str = "normal") -> None:
        self.cfg = cfg
        self.mode_id = mode_id
        self.hass = FakeHass()
        self.clock = Clock()
        self.engine = room_engine.RoomEngine(
            self.hass,
            lambda: self.cfg,
            lambda: self.cfg.profiles[self.mode_id],
            now=self.clock.now,
            call_later=self.clock.call_later,
        )
        for eid in (
            "light.kueche",
            "switch.kueche_led",
            "binary_sensor.kueche_bewegung",
            "binary_sensor.kueche_bewegung_2",
            "binary_sensor.kueche_fenster",
        ):
            self.hass.states.set(eid, "off")
        self.hass.states.set("event.kueche_taster", "2026-12-19T10:00:00")

    async def change(self, eid: str, state: str) -> None:
        old, new = self.hass.states.set(eid, state)
        await self.engine.async_handle_state_change(eid, old, new)

    def services(self) -> list[tuple[str, str]]:
        return [(d, s) for d, s, _ in self.hass.services.calls]


def run(coro):
    return asyncio.run(coro)


class ModelTests(unittest.TestCase):
    def test_starter_modes_seeded_and_normal_renamed(self) -> None:
        cfg = models.Configuration.from_dict(
            {"profiles": {"normal": {"name": "Normal / Automatik"}}}
        )
        names = {p.name for p in cfg.profiles.values()}
        for expected in (
            "Natürliches Licht",
            "Besuch abends",
            "Besuch draußen",
            "Halloween",
            "Weihnachten",
            "Geburtstag Sophie",
            "Silvester",
        ):
            self.assertIn(expected, names)
        self.assertEqual(cfg.seed_version, 2)

    def test_deleted_starter_mode_stays_deleted(self) -> None:
        cfg = models.Configuration.from_dict(None)
        del cfg.profiles["halloween"]
        again = models.Configuration.from_dict(cfg.to_dict())
        self.assertNotIn("halloween", again.profiles)

    def test_default_behaviour_per_mode(self) -> None:
        cfg = models.Configuration.from_dict(None)
        self.assertTrue(cfg.profiles["normal"].room_defaults.motion_enabled)
        self.assertEqual(cfg.profiles["normal"].room_defaults.switch_action, "bright")
        self.assertFalse(cfg.profiles["silvester"].room_defaults.motion_enabled)
        self.assertEqual(cfg.profiles["silvester"].room_defaults.switch_action, "ignore")

    def test_room_roundtrip_and_validation(self) -> None:
        room = room_models.Room.from_dict(
            {
                "name": "Wohnzimmer",
                "lights": ["light.a", "light.a", "sensor.bad", "switch.b"],
                "motion_sensors": ["binary_sensor.m", "light.x"],
                "lux_sensor": "sensor.lux",
            }
        )
        self.assertEqual(room.id, "wohnzimmer")
        self.assertEqual(room.lights, ["light.a", "switch.b"])
        self.assertEqual(room.motion_sensors, ["binary_sensor.m"])
        self.assertEqual(room_models.Room.from_dict(room.to_dict()), room)

    def test_mode_room_settings_roundtrip(self) -> None:
        prof = models.LightProfile.from_dict(
            {
                "name": "Party",
                "room_defaults": {"motion_enabled": False, "switch_action": "nonsense"},
                "rooms": {
                    "kueche": {
                        "use_defaults": False,
                        "behavior": {"motion_enabled": True, "switch_action": "toggle"},
                        "on_activate": "items",
                        "items": [{"entity_id": "light.kueche", "brightness": 300}],
                        "sensor_overrides": {"binary_sensor.m": {"enabled": False}},
                    },
                    "flur": {"on_activate": "scene"},  # no scene → falls back to keep
                },
            }
        )
        self.assertEqual(prof.room_defaults.switch_action, "ignore")  # event default kept
        self.assertTrue(prof.room_behavior("kueche").motion_enabled)
        self.assertFalse(prof.room_behavior("bad").motion_enabled)
        self.assertEqual(prof.rooms["kueche"].items[0]["brightness"], 255)
        self.assertEqual(prof.rooms["flur"].on_activate, "keep")
        again = models.LightProfile.from_dict(prof.to_dict())
        self.assertEqual(again.to_dict(), prof.to_dict())

    def test_switch_press_detection(self) -> None:
        S = FakeState
        press = room_engine.is_switch_press
        self.assertTrue(press("event.t", S("event.t", "a"), S("event.t", "b")))
        self.assertFalse(press("event.t", S("event.t", "unavailable"), S("event.t", "b")))
        self.assertTrue(
            press("sensor.t_action", S("sensor.t_action", ""), S("sensor.t_action", "single"))
        )
        self.assertFalse(
            press("sensor.t_action", S("sensor.t_action", "single"), S("sensor.t_action", ""))
        )
        self.assertTrue(
            press("binary_sensor.t", S("binary_sensor.t", "off"), S("binary_sensor.t", "on"))
        )


class EngineTests(unittest.TestCase):
    def test_motion_triggers_room_scene_and_turns_off_later(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
            behavior=room_models.RoomBehavior(), motion_scene="scene.kueche_natuerlich"
        )
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(
                h.hass.services.calls[-1],
                ("scene", "turn_on", {"entity_id": "scene.kueche_natuerlich"}),
            )
            h.hass.states.set("light.kueche", "on")
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(4 * 60)
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            await h.clock.advance(61)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_per_sensor_override_scene_and_disable(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
            motion_scene="scene.default",
            sensor_overrides={
                "binary_sensor.kueche_bewegung": room_models.SensorOverride(scene="scene.nacht"),
                "binary_sensor.kueche_bewegung_2": room_models.SensorOverride(enabled=False),
            },
        )
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_bewegung_2", "on")
            self.assertEqual(h.hass.services.calls, [])
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.services.calls[-1][2], {"entity_id": "scene.nacht"})

        run(go())

    def test_party_mode_ignores_motion_and_switches(self) -> None:
        cfg, room = _config_with_room()
        h = Harness(cfg, mode_id="geburtstag_sophie")

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            await h.change("event.kueche_taster", "2026-12-19T10:00:05")
            self.assertEqual(h.hass.services.calls, [])
            self.assertIn("gesperrt", h.engine.states[room.id].last_event)
            self.assertEqual(h.engine.room_status(room)["status"], "manual")

        run(go())

    def test_switch_bright_pauses_motion_then_hands_back(self) -> None:
        cfg, room = _config_with_room()
        h = Harness(cfg)

        async def go():
            await h.change("event.kueche_taster", "2026-12-19T10:00:05")
            self.assertEqual(
                h.hass.services.calls[0],
                ("light", "turn_on", {"entity_id": ["light.kueche"], "brightness_pct": 100}),
            )
            self.assertTrue(h.engine.is_paused(room.id))
            # Motion during the pause does nothing.
            h.hass.services.calls.clear()
            await h.change("binary_sensor.kueche_bewegung", "on")
            await h.change("binary_sensor.kueche_bewegung", "off")
            self.assertEqual(h.hass.services.calls, [])
            # After 10 minutes motion takes over and the light times out after 5 more.
            await h.clock.advance(10 * 60)
            self.assertFalse(h.engine.is_paused(room.id))
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            await h.clock.advance(5 * 60)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_switch_second_press_turns_off_and_debounce(self) -> None:
        cfg, room = _config_with_room()
        h = Harness(cfg)

        async def go():
            await h.change("event.kueche_taster", "t1")
            await h.change("event.kueche_taster", "t2")  # same physical press → ignored
            self.assertEqual(len(h.hass.services.calls), 2)  # light + switch on
            h.clock.t += 5
            await h.change("event.kueche_taster", "t3")
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_window_blocks_motion_or_turns_off(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].room_defaults.window_action = "block_motion"
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_fenster", "on")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.services.calls, [])
            self.assertEqual(h.engine.room_status(room)["status"], "window")
            cfg.profiles["normal"].room_defaults.window_action = "lights_off"
            h.hass.states.set("light.kueche", "on")
            await h.change("binary_sensor.kueche_fenster", "off")
            await h.change("binary_sensor.kueche_fenster", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_lux_threshold(self) -> None:
        cfg, room = _config_with_room(lux_sensor="sensor.kueche_lux")
        cfg.profiles["normal"].room_defaults.motion_max_lux = 50
        h = Harness(cfg)
        h.hass.states.set("sensor.kueche_lux", "120")

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.services.calls, [])
            await h.change("binary_sensor.kueche_bewegung", "off")
            h.hass.states.set("sensor.kueche_lux", "10")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(len(h.hass.services.calls), 2)

        run(go())

    def test_mode_activation_applies_room_light_and_resets_pause(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["silvester"].rooms[room.id] = room_models.ModeRoomSettings(
            on_activate="scene", activate_scene="scene.kueche_party"
        )
        cfg.profiles["halloween"].rooms[room.id] = room_models.ModeRoomSettings(
            on_activate="items",
            items=[{"entity_id": "light.kueche", "state": "on", "rgb_color": [255, 80, 0]}],
        )
        h = Harness(cfg)

        async def go():
            await h.change("event.kueche_taster", "t1")
            self.assertTrue(h.engine.is_paused(room.id))
            h.mode_id = "silvester"
            await h.engine.async_mode_activated(cfg.profiles["silvester"])
            self.assertFalse(h.engine.is_paused(room.id))
            self.assertEqual(
                h.hass.services.calls[-1], ("scene", "turn_on", {"entity_id": "scene.kueche_party"})
            )
            h.mode_id = "halloween"
            await h.engine.async_mode_activated(cfg.profiles["halloween"], 0)
            self.assertEqual(h.hass.services.calls[-1][2]["rgb_color"], [255, 80, 0])

        run(go())

    def test_restore_switch_reapplies_mode_scene(self) -> None:
        cfg, room = _config_with_room()
        prof = cfg.profiles["weihnachten"]
        prof.room_defaults.switch_action = "restore"
        prof.rooms[room.id] = room_models.ModeRoomSettings(
            on_activate="scene", activate_scene="scene.kueche_xmas"
        )
        h = Harness(cfg, mode_id="weihnachten")

        async def go():
            await h.change("event.kueche_taster", "t1")
            self.assertEqual(h.hass.services.calls[-1][2], {"entity_id": "scene.kueche_xmas"})
            self.assertFalse(h.engine.is_paused(room.id))  # motion off in this mode

        run(go())


if __name__ == "__main__":
    unittest.main()
