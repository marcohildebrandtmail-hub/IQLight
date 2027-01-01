"""Tests for rooms, per-mode room rules and the room engine."""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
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

    async def async_call(self, domain, service, data, blocking=False, context=None) -> None:
        self.calls.append((domain, service, dict(data)))
        # Mirror light/switch on/off so the engine sees the result.
        if domain in ("light", "switch") and service in ("turn_on", "turn_off"):
            ids = data["entity_id"]
            attrs: dict[str, Any] = {}
            if service == "turn_on" and "brightness" in data:
                attrs["brightness"] = data["brightness"]
            elif service == "turn_on" and "brightness_pct" in data:
                attrs["brightness"] = round(data["brightness_pct"] * 255 / 100)
            for eid in ids if isinstance(ids, list) else [ids]:
                self._states.set(eid, "on" if service == "turn_on" else "off", **attrs)


class FakeHass:
    def __init__(self) -> None:
        self.states = FakeStates()
        self.services = FakeServices(self.states)
        self._ent_reg = None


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
        await self.engine.delivery.async_handle_state_change(eid, old, new)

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
            "Geburtstag",
            "Silvester",
        ):
            self.assertIn(expected, names)
        self.assertEqual(cfg.seed_version, 4)
        self.assertTrue(cfg.profiles["normal"].room_defaults.motion_daylight)

    def test_deleted_starter_mode_stays_deleted(self) -> None:
        cfg = models.Configuration.from_dict(None)
        del cfg.profiles["halloween"]
        again = models.Configuration.from_dict(cfg.to_dict())
        self.assertNotIn("halloween", again.profiles)

    def test_birthday_mode_of_an_older_version_stays_the_only_one(self) -> None:
        raw = models.Configuration.from_dict(None).to_dict()
        old = {**raw["profiles"].pop("geburtstag"), "id": "geburtstag_kind", "name": "Mein Tag"}
        raw["profiles"]["geburtstag_kind"] = old
        again = models.Configuration.from_dict(raw)
        self.assertNotIn("geburtstag", again.profiles)
        self.assertEqual(again.profiles["geburtstag_kind"].name, "Mein Tag")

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
        # Hue dimmer events: only initial_press counts, release/repeat are ignored.
        self.assertTrue(
            press(
                "event.hue",
                S("event.hue", "t1", {"event_type": "short_release"}),
                S("event.hue", "t2", {"event_type": "initial_press"}),
            )
        )
        for ignored in ("short_release", "long_release", "repeat", "press_long_stop", "btn_up"):
            self.assertFalse(
                press(
                    "event.hue",
                    S("event.hue", "t1"),
                    S("event.hue", "t2", {"event_type": ignored}),
                )
            )
        # Shelly input events: btn_down before single_push is ignored; single_push counts.
        shelly_types = ["single_push", "btn_up", "double_push", "long_push", "btn_down"]
        self.assertFalse(
            press(
                "event.shelly",
                S("event.shelly", "t1"),
                S("event.shelly", "t2", {"event_type": "btn_down", "event_types": shelly_types}),
            )
        )
        self.assertTrue(
            press(
                "event.shelly",
                S("event.shelly", "t1"),
                S(
                    "event.shelly",
                    "t2",
                    {"event_type": "single_push", "event_types": shelly_types},
                ),
            )
        )
        # Homematic short press counts.
        self.assertTrue(
            press(
                "event.hm",
                S("event.hm", "t1"),
                S("event.hm", "t2", {"event_type": "press_short"}),
            )
        )
        self.assertTrue(
            press("sensor.t_action", S("sensor.t_action", ""), S("sensor.t_action", "single"))
        )
        self.assertFalse(
            press("sensor.t_action", S("sensor.t_action", "single"), S("sensor.t_action", ""))
        )
        self.assertTrue(
            press("binary_sensor.t", S("binary_sensor.t", "off"), S("binary_sensor.t", "on"))
        )

    def test_v03_models_and_overrides_roundtrip(self) -> None:
        room = room_models.Room.from_dict(
            {
                "name": "Wohnzimmer",
                "color": "#EC4899",
                "lights": ["light.wz", "select.wled_preset", "switch.wz_plug", "sensor.bad"],
            }
        )
        self.assertEqual(room.color, "#ec4899")
        self.assertEqual(room.lights, ["light.wz", "select.wled_preset", "switch.wz_plug"])

        prof = models.LightProfile.from_dict(
            {
                "name": "Alltag",
                "room_defaults": {
                    "motion_only_when_dark": True,
                    "motion_time_from": "18:00",
                    "motion_time_to": "06:30",
                    "switch_action": "off",
                    "window_action": "lights_off_and_block",
                },
                "rooms": {
                    "wohnzimmer": {
                        "sensor_overrides": {
                            "binary_sensor.m1": {
                                "enabled": True,
                                "scene": "scene.nacht",
                                "off_minutes": 2.5,
                                "max_lux": 30,
                                "only_when_dark": False,
                            }
                        },
                        "switch_overrides": {
                            "event.t1": {
                                "enabled": False,
                                "action": "scene",
                                "scene": "scene.hell",
                                "brightness_pct": 120,
                                "pause_minutes": 15,
                            }
                        },
                        "window_overrides": {
                            "binary_sensor.w1": {"action": "lights_off_and_block"},
                            "binary_sensor.w2": {"action": "bogus"},
                        },
                    }
                },
            }
        )
        rs = prof.rooms["wohnzimmer"]
        self.assertEqual(prof.room_defaults.switch_action, "off")
        self.assertEqual(prof.room_defaults.window_action, "lights_off_and_block")
        self.assertEqual(prof.room_defaults.motion_time_from, "18:00")
        self.assertEqual(prof.room_defaults.motion_time_to, "06:30")
        self.assertTrue(prof.room_defaults.motion_only_when_dark)
        self.assertEqual(rs.sensor_overrides["binary_sensor.m1"].off_minutes, 2.5)
        self.assertEqual(rs.sensor_overrides["binary_sensor.m1"].max_lux, 30.0)
        self.assertFalse(rs.sensor_overrides["binary_sensor.m1"].only_when_dark)
        self.assertFalse(rs.switch_overrides["event.t1"].enabled)
        self.assertEqual(rs.switch_overrides["event.t1"].brightness_pct, 100)
        self.assertEqual(rs.window_overrides["binary_sensor.w1"].action, "lights_off_and_block")
        self.assertIsNone(rs.window_overrides["binary_sensor.w2"].action)
        again = models.LightProfile.from_dict(prof.to_dict())
        self.assertEqual(again.to_dict(), prof.to_dict())


    def test_global_with_device_rules_becomes_own(self) -> None:
        prof = models.LightProfile.from_dict(
            {
                "id": "normal",
                "name": "Natürliches Licht",
                "room_defaults": {"switch_action": "bright", "switch_pause_minutes": 10},
                "rooms": {
                    "kinderzimmer": {
                        "use_global_switch": True,
                        "behavior": {"switch_action": "ignore"},
                        "switch_overrides": {"event.t4": {"action": "off"}},
                    }
                },
            }
        )
        rs = prof.rooms["kinderzimmer"]
        self.assertFalse(rs.use_global_switch)
        self.assertTrue(rs.use_global_motion)
        # Same effective rule as before: the global values were copied.
        self.assertEqual(prof.room_behavior("kinderzimmer").switch_action, "bright")
        self.assertEqual(prof.room_behavior("kinderzimmer").switch_pause_minutes, 10)
        self.assertEqual(rs.switch_overrides["event.t4"].action, "off")

    def test_room_time_window_independent_of_global(self) -> None:
        prof = models.LightProfile.from_dict(
            {
                "id": "normal",
                "name": "N",
                "room_defaults": {"motion_time_from": "06:00", "motion_time_to": "22:00"},
                "rooms": {
                    "a": {"motion_time_from": "20:00", "motion_time_to": "07:00"},
                    "b": {},
                    "c": {
                        "use_global_motion": False,
                        "behavior": {"motion_time_from": "18:00", "motion_time_to": "23:00"},
                    },
                    "d": {"motion_time_from": "20:00"},
                },
            }
        )
        a = prof.room_behavior("a")
        self.assertEqual((a.motion_time_from, a.motion_time_to), ("20:00", "07:00"))
        self.assertEqual(prof.room_behavior("b").motion_time_from, "06:00")
        # Legacy own window moves to room level.
        self.assertEqual(prof.rooms["c"].motion_time_from, "18:00")
        self.assertEqual(prof.room_behavior("c").motion_time_to, "23:00")
        # Half a window is ignored.
        self.assertIsNone(prof.rooms["d"].motion_time_from)
        again = models.LightProfile.from_dict(prof.to_dict())
        self.assertEqual(again.rooms["a"].to_dict(), prof.rooms["a"].to_dict())

    def test_shared_room_lux_sensor_becomes_global_once(self) -> None:
        raw = {
            "seed_version": 2,
            "profiles": {"normal": {"id": "normal", "name": "N"}},
            "rooms": {
                "a": {"id": "a", "name": "A", "lux_sensor": "sensor.haus_lux"},
                "b": {"id": "b", "name": "B", "lux_sensor": "sensor.haus_lux"},
                "c": {"id": "c", "name": "C"},
            },
        }
        cfg = models.Configuration.from_dict(raw)
        self.assertEqual(cfg.profiles["normal"].room_defaults.motion_lux_sensor, "sensor.haus_lux")
        # Deleted starter modes are not re-added by the new seed step.
        self.assertNotIn("halloween", cfg.profiles)
        # Cleared on purpose later: stays cleared.
        cfg.profiles["normal"].room_defaults.motion_lux_sensor = None
        again = models.Configuration.from_dict(cfg.to_dict())
        self.assertIsNone(again.profiles["normal"].room_defaults.motion_lux_sensor)
        # Different sensors per room: nothing is guessed.
        raw["rooms"]["b"]["lux_sensor"] = "sensor.other"
        mixed = models.Configuration.from_dict(raw)
        self.assertIsNone(mixed.profiles["normal"].room_defaults.motion_lux_sensor)

    def test_copy_mode_rules(self) -> None:
        src = models.LightProfile.from_dict(
            {
                "id": "normal",
                "name": "N",
                "room_defaults": {"switch_action": "toggle"},
                "rooms": {
                    "a": {"use_global_motion": False, "motion_scene": "scene.a"},
                    "b": {"motion_scene": "scene.b"},
                },
            }
        )
        tgt = models.LightProfile.from_dict(
            {
                "id": "x",
                "name": "X",
                "items": [{"entity_id": "light.x", "state": "on"}],
                "rooms": {"a": {"motion_scene": "scene.old"}, "c": {"motion_scene": "scene.c"}},
            }
        )
        one = models.copy_mode_rules(src, tgt, ["a"])
        self.assertEqual(one.rooms["a"].motion_scene, "scene.a")
        self.assertFalse(one.rooms["a"].use_global_motion)
        self.assertNotIn("b", one.rooms)
        self.assertEqual(one.rooms["c"].motion_scene, "scene.c")
        self.assertEqual(one.room_defaults.switch_action, tgt.room_defaults.switch_action)
        self.assertEqual(one.name, "X")
        self.assertEqual(len(one.items), 1)

        everything = models.copy_mode_rules(src, tgt, None, include_defaults=True)
        self.assertEqual(everything.rooms["b"].motion_scene, "scene.b")
        self.assertEqual(everything.room_defaults.switch_action, "toggle")
        self.assertNotIn("c", everything.rooms)
        # Rooms without rules in the source are removed by a room-scoped copy.
        cleared = models.copy_mode_rules(src, tgt, ["c"])
        self.assertNotIn("c", cleared.rooms)


    def test_parked_own_values_survive_global_roundtrip(self) -> None:
        parked_window = {
            "behavior": {"window_action": "lights_off"},
            "window_overrides": {"binary_sensor.fenster": {"action": "block_motion"}},
        }
        raw = {
            "use_global_window": True,
            "use_global_motion": False,
            "behavior": {"window_action": "normal"},
            "parked": {
                "use_global_window": parked_window,
                # Stale: motion is on "Eigene", so its parked copy is dropped.
                "use_global_motion": {"behavior": {"motion_off_minutes": 3}},
                "bogus": {"x": 1},
            },
        }
        rs = room_models.ModeRoomSettings.from_dict(raw)
        self.assertTrue(rs.use_global_window)
        self.assertEqual(rs.parked, {"use_global_window": parked_window})
        again = room_models.ModeRoomSettings.from_dict(rs.to_dict())
        self.assertEqual(again.parked, {"use_global_window": parked_window})
        # Parked device rules do not count as live rules, so the category stays Global.
        self.assertTrue(again.use_global_window)
        self.assertEqual(again.window_overrides, {})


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

    def test_live_status_shows_source_and_off_timer(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
            behavior=room_models.RoomBehavior(switch_pause_minutes=10)
        )
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            group = h.engine.room_status(room)["groups"][0]
            self.assertEqual(group["source"], "motion")
            self.assertTrue(group["motion"])
            self.assertIsNone(group["off_at"])
            await h.change("binary_sensor.kueche_bewegung", "off")
            group = h.engine.room_status(room)["groups"][0]
            self.assertEqual(group["off_at"], h.clock.t + 5 * 60)
            self.assertEqual(group["off_minutes"], 5)
            self.assertIn("light.kueche", group["lights_on"])
            await h.clock.advance(5 * 60 + 1)
            group = h.engine.room_status(room)["groups"][0]
            self.assertIsNone(group["off_at"])
            self.assertEqual(group["lights_on"], [])
            await h.change("event.kueche_taster", "t1")
            group = h.engine.room_status(room)["groups"][0]
            self.assertEqual(group["source"], "switch")
            self.assertEqual(group["paused_until"], h.clock.t + 10 * 60)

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
        h = Harness(cfg, mode_id="geburtstag")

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

    def test_switch_kelvin_on_switch_on(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].room_defaults.switch_kelvin = 4000
        h = Harness(cfg)

        async def go():
            await h.change("event.kueche_taster", "t1")
            call = h.hass.services.calls[0]
            self.assertEqual(call[1], "turn_on")
            self.assertEqual(call[2]["color_temp_kelvin"], 4000)
            self.assertEqual(call[2]["brightness_pct"], 100)

        run(go())
        again = models.LightProfile.from_dict(cfg.profiles["normal"].to_dict())
        self.assertEqual(again.room_defaults.switch_kelvin, 4000)

    def test_switch_override_kelvin(self) -> None:
        cfg, room = _config_with_room()
        prof = cfg.profiles["normal"]
        prof.room_defaults.switch_kelvin = 4000
        prof.rooms[room.id] = room_models.ModeRoomSettings.from_dict(
            {
                "use_global_switch": False,
                "behavior": {"switch_action": "bright", "switch_kelvin": 4000},
                "switch_overrides": {"event.kueche_taster": {"kelvin": 2700}},
            },
            prof.room_defaults,
        )
        h = Harness(cfg)

        async def go():
            await h.change("event.kueche_taster", "t1")
            self.assertEqual(h.hass.services.calls[0][2]["color_temp_kelvin"], 2700)

        run(go())

    def test_switch_instant_has_no_fade(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].room_defaults.switch_action = "instant"
        h = Harness(cfg)

        async def go():
            await h.change("event.kueche_taster", "t1")
            self.assertEqual(
                h.hass.services.calls[0],
                (
                    "light",
                    "turn_on",
                    {"entity_id": ["light.kueche"], "transition": 0.0, "brightness_pct": 100},
                ),
            )
            h.hass.services.calls.clear()
            h.clock.t += 5
            await h.change("event.kueche_taster", "t2")
            self.assertEqual(
                h.hass.services.calls[0],
                ("light", "turn_off", {"entity_id": ["light.kueche"], "transition": 0.0}),
            )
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

    def test_switch_toggle_turns_motion_light_off_first(self) -> None:
        """Hell / Aus umschalten: light on (any cause) -> off, light off -> bright."""
        cfg, room = _config_with_room()
        cfg.profiles["normal"].room_defaults.switch_action = "toggle"
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            await h.change("event.kueche_taster", "t1")
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")
            h.clock.t += 5
            h.hass.services.calls.clear()
            await h.change("event.kueche_taster", "t2")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            self.assertEqual(h.hass.services.calls[0][2].get("brightness_pct"), 100)

        run(go())

    def test_mode_targets_override_room_assignment(self) -> None:
        """Leuchtenzuordnung je Modus: room default, own list or whole room per mode."""
        cfg, room = _config_with_room(switch_targets={"event.kueche_taster": ["light.kueche"]})
        cfg.profiles["normal"].room_defaults.switch_action = "toggle"
        h = Harness(cfg)

        async def go():
            await h.change("event.kueche_taster", "t1")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            self.assertEqual(h.hass.states.get("switch.kueche_led").state, "off")
            h.clock.t += 5
            await h.change("event.kueche_taster", "t2")

            settings = cfg.profiles["normal"].room_settings(room.id)
            settings.switch_targets = {"event.kueche_taster": ["switch.kueche_led"]}
            cfg.profiles["normal"].rooms[room.id] = settings
            h.clock.t += 5
            await h.change("event.kueche_taster", "t3")
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")
            self.assertEqual(h.hass.states.get("switch.kueche_led").state, "on")
            h.clock.t += 5
            await h.change("event.kueche_taster", "t4")

            settings.switch_targets = {"event.kueche_taster": "all"}
            h.clock.t += 5
            await h.change("event.kueche_taster", "t5")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            self.assertEqual(h.hass.states.get("switch.kueche_led").state, "on")

        run(go())

    def test_mode_targets_roundtrip_and_validation(self) -> None:
        raw = {
            "switch_targets": {
                "event.kueche_taster": ["light.kueche", "select.x"],
                "light.not_a_switch": ["light.kueche"],
            },
            "motion_targets": {"binary_sensor.kueche_bewegung": "all"},
        }
        rs = room_models.ModeRoomSettings.from_dict(raw)
        self.assertEqual(rs.switch_targets, {"event.kueche_taster": ["light.kueche"]})
        self.assertEqual(rs.motion_targets, {"binary_sensor.kueche_bewegung": "all"})
        again = room_models.ModeRoomSettings.from_dict(rs.to_dict())
        self.assertEqual(again.switch_targets, rs.switch_targets)
        self.assertEqual(again.motion_targets, rs.motion_targets)
        rs.replace_lights({"light.kueche"}, "light.kombi")
        self.assertEqual(rs.switch_targets, {"event.kueche_taster": ["light.kombi"]})

    def test_hue_like_dim_before_off_and_motion_restores(self) -> None:
        cfg, room = _config_with_room()
        d = cfg.profiles["normal"].room_defaults
        d.motion_daylight = False
        d.motion_off_minutes = 5
        d.motion_dim_before_off = True
        d.motion_dim_percent = 50
        d.motion_dim_seconds = 30
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            h.hass.states.set("light.kueche", "on", brightness=200)
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(5 * 60 + 1)
            st = h.hass.states.get("light.kueche")
            self.assertEqual((st.state, st.attributes["brightness"]), ("on", 100))
            # Motion during the warning: back to the old brightness.
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("light.kueche").attributes["brightness"], 200)
            # Nobody comes: dim, then off after 30 s.
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(h.hass.states.get("light.kueche").attributes["brightness"], 100)
            await h.clock.advance(31)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_dim_before_off_roundtrip_and_global(self) -> None:
        b = room_models.RoomBehavior.from_dict(
            {"motion_dim_before_off": True, "motion_dim_percent": 99, "motion_dim_seconds": 2}
        )
        self.assertEqual((b.motion_dim_before_off, b.motion_dim_percent), (True, 90))
        self.assertEqual(b.motion_dim_seconds, 5.0)
        again = room_models.RoomBehavior.from_dict(b.to_dict())
        self.assertEqual(again.motion_dim_percent, 90)
        cfg, room = _config_with_room()
        cfg.profiles["normal"].room_defaults.motion_dim_before_off = True
        self.assertTrue(cfg.profiles["normal"].room_behavior(room.id).motion_dim_before_off)

    def test_room_automations_follow_mode(self) -> None:
        """Sonder-Automatisierungen: on in the linked modes, off in all others."""
        cfg, room = _config_with_room(
            automations={
                "automation.wandregal": ["normal"],
                "automation.geisterstunde": ["party", "x"],
                "light.not_an_automation": ["normal"],
            }
        )
        self.assertEqual(
            set(room.automations), {"automation.wandregal", "automation.geisterstunde"}
        )
        again = room_models.Room.from_dict(room.to_dict())
        self.assertEqual(again.automations, room.automations)
        h = Harness(cfg)
        h.hass.states.set("automation.wandregal", "off")
        h.hass.states.set("automation.geisterstunde", "on")

        async def go():
            errors = await h.engine.async_sync_automations(cfg.profiles["normal"])
            self.assertEqual(errors, [])
            self.assertEqual(
                sorted(h.hass.services.calls),
                [
                    ("automation", "turn_off", {"entity_id": "automation.geisterstunde"}),
                    ("automation", "turn_on", {"entity_id": "automation.wandregal"}),
                ],
            )
            h.hass.services.calls.clear()
            h.hass.states.set("automation.wandregal", "on")
            h.hass.states.set("automation.geisterstunde", "off")
            await h.engine.async_sync_automations(cfg.profiles["normal"])
            self.assertEqual(h.hass.services.calls, [])  # already right, nothing toggled

        run(go())

    def test_door_open_turns_light_on_like_motion(self) -> None:
        cfg, room = _config_with_room()
        d = cfg.profiles["normal"].room_defaults
        d.motion_daylight = False
        d.motion_off_minutes = 5
        d.window_action = "light_on"
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_fenster", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            self.assertIn("Tür/Fenster auf", h.engine.room_status(room)["last_event"])
            # Door stays open: light still goes off after the normal delay.
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

            # Outside the time window the door does nothing.
            d.motion_time_from, d.motion_time_to = "08:00", "09:00"
            h.engine._now_hm = lambda: "21:00"
            await h.change("binary_sensor.kueche_fenster", "off")
            await h.change("binary_sensor.kueche_fenster", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_door_close_does_not_extend_timer_but_opening_again_does(self) -> None:
        cfg, room = _config_with_room()
        defaults = cfg.profiles["normal"].room_defaults
        defaults.window_action = "light_on"
        defaults.motion_off_minutes = 6
        defaults.motion_dim_before_off = False
        h = Harness(cfg)

        async def go():
            door = "binary_sensor.kueche_fenster"
            await h.change(door, "on")
            await h.clock.advance(60)
            await h.change(door, "off")
            await h.clock.advance(60)
            await h.change(door, "on")
            second_open = h.clock.now()
            await h.clock.advance(60)
            await h.change(door, "off")
            self.assertEqual(h.engine.room_status(room)["groups"][0]["off_at"], second_open + 360)
            await h.clock.advance(299)
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            await h.clock.advance(1)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_door_override_scene(self) -> None:
        cfg, room = _config_with_room()
        prof = cfg.profiles["normal"]
        prof.room_defaults.motion_daylight = False
        settings = room_models.ModeRoomSettings.from_dict(
            {
                "use_global_window": False,
                "window_overrides": {
                    "binary_sensor.kueche_fenster": {"action": "light_on", "scene": "scene.tuer"}
                },
            },
            prof.room_defaults,
        )
        prof.rooms[room.id] = settings
        self.assertEqual(
            settings.window_overrides["binary_sensor.kueche_fenster"].scene, "scene.tuer"
        )
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_fenster", "on")
            self.assertIn(("scene", "turn_on"), h.services())

        run(go())

    def test_window_delay(self) -> None:
        cfg, room = _config_with_room()
        d = cfg.profiles["normal"].room_defaults
        d.motion_daylight = False
        d.window_action = "lights_off"
        d.window_delay_seconds = 30
        h = Harness(cfg)

        async def go():
            h.hass.states.set("light.kueche", "on")
            await h.change("binary_sensor.kueche_fenster", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            # Closed again within the delay: nothing happens.
            await h.change("binary_sensor.kueche_fenster", "off")
            await h.clock.advance(31)
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            # Stays open: acts after the delay.
            await h.change("binary_sensor.kueche_fenster", "on")
            await h.clock.advance(31)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_window_delay_blocks_motion_only_after_delay(self) -> None:
        cfg, room = _config_with_room()
        d = cfg.profiles["normal"].room_defaults
        d.motion_daylight = False
        d.window_action = "block_motion"
        settings = room_models.ModeRoomSettings.from_dict(
            {
                "use_global_window": False,
                "behavior": {"window_action": "block_motion"},
                "window_overrides": {"binary_sensor.kueche_fenster": {"delay_seconds": 60}},
            },
            d,
        )
        cfg.profiles["normal"].rooms[room.id] = settings
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_fenster", "on")
            self.assertEqual(h.engine.blocking_windows_open(room), [])
            await h.clock.advance(61)
            self.assertEqual(h.engine.blocking_windows_open(room), ["binary_sensor.kueche_fenster"])

        run(go())

    def test_variant_im_bett(self) -> None:
        """Zustandsvariante: in bed motion only switches one light red at 10 % and off at once."""
        cfg, room = _config_with_room()
        prof = cfg.profiles["normal"]
        prof.room_defaults.motion_daylight = False
        prof.room_defaults.motion_off_minutes = 5
        prof.rooms[room.id] = room_models.ModeRoomSettings.from_dict(
            {
                "variants": [
                    {
                        "name": "Im Bett",
                        "match": "any",
                        "conditions": [
                            {"entity_id": "input_boolean.im_bett", "state": "on"},
                            {"entity_id": "alarm_control_panel.iqalarm", "state": "armed_night"},
                        ],
                        "lights": ["light.kueche"],
                        "light_mode": "color",
                        "rgb_color": [255, 0, 0],
                        "brightness_pct": 10,
                        "off_seconds": 0,
                    }
                ]
            },
            prof.room_defaults,
        )
        h = Harness(cfg)
        h.hass.states.set("input_boolean.im_bett", "off")
        h.hass.states.set("alarm_control_panel.iqalarm", "armed_night")

        async def go():
            self.assertEqual(h.engine.active_variant(room).name, "Im Bett")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(
                h.hass.services.calls[0],
                (
                    "light",
                    "turn_on",
                    {"entity_id": "light.kueche", "rgb_color": [255, 0, 0], "brightness": 26},
                ),
            )
            self.assertEqual(h.hass.states.get("switch.kueche_led").state, "off")
            self.assertIn("Im Bett", h.engine.room_status(room)["last_event"])
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(2)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

            # Condition gone: normal behaviour (whole room, normal delay).
            h.hass.states.set("alarm_control_panel.iqalarm", "disarmed")
            self.assertIsNone(h.engine.active_variant(room))
            h.hass.services.calls.clear()
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("switch.kueche_led").state, "on")
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(2)
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")

        run(go())

    def test_variant_all_conditions_and_roundtrip(self) -> None:
        raw = {
            "name": "Beide",
            "match": "all",
            "conditions": [
                {"entity_id": "input_boolean.a", "state": "on"},
                {"entity_id": "switch.b", "state": "on, an"},
                {"entity_id": "kein_entity"},
            ],
            "light_mode": "scene",
            "scene": "scene.nacht",
            "motion_time_from": "22:00",
            "motion_time_to": "06:00",
        }
        v = room_models.RoomVariant.from_dict(raw)
        self.assertEqual(len(v.conditions), 2)
        self.assertEqual(room_models.RoomVariant.from_dict(v.to_dict()), v)
        cfg, room = _config_with_room()
        prof = cfg.profiles["normal"]
        prof.rooms[room.id] = room_models.ModeRoomSettings.from_dict(
            {"variants": [raw]}, prof.room_defaults
        )
        h = Harness(cfg)
        h.hass.states.set("input_boolean.a", "on")
        h.hass.states.set("switch.b", "off")
        self.assertIsNone(h.engine.active_variant(room))
        h.hass.states.set("switch.b", "an")
        self.assertEqual(h.engine.active_variant(room).name, "Beide")
        h.engine._now_hm = lambda: "12:00"
        run(h.change("binary_sensor.kueche_bewegung", "on"))
        self.assertEqual(h.hass.states.get("light.kueche").state, "off")  # outside 22–06

    def test_variant_disables_motion(self) -> None:
        """Zustandsvariante „Bewegungsmelder deaktiviert“: a helper switches motion off."""
        cfg, room = _config_with_room()
        prof = cfg.profiles["normal"]
        prof.rooms[room.id] = room_models.ModeRoomSettings.from_dict(
            {
                "variants": [
                    {
                        "name": "Film",
                        "conditions": [{"entity_id": "input_boolean.film", "state": "on"}],
                        "light_mode": "disabled",
                    }
                ]
            },
            prof.room_defaults,
        )
        v = prof.rooms[room.id].variants[0]
        self.assertEqual(room_models.RoomVariant.from_dict(v.to_dict()).light_mode, "disabled")
        h = Harness(cfg)
        h.hass.states.set("input_boolean.film", "on")

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.services.calls, [])
            self.assertIn("Zustandsvariante", h.engine.room_status(room)["last_event"])
            await h.change("binary_sensor.kueche_bewegung", "off")
            h.hass.states.set("input_boolean.film", "off")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")

        run(go())

    def test_relay_room_uses_relay_defaults(self) -> None:
        """A room with only relays follows the mode's relay defaults on Global."""
        cfg, room = _config_with_room(lights=["switch.kueche_led"])
        d = cfg.profiles["normal"].room_defaults
        d.motion_daylight = True
        d.motion_dim_before_off = True
        d.motion_off_minutes = 5
        d.relay_motion_off_minutes = 1
        d.switch_action = "max_on"
        h = Harness(cfg)
        self.assertTrue(h.engine.relay_only(room))
        b = h.engine._behavior(cfg.profiles["normal"], room)
        self.assertFalse(b.motion_daylight)
        self.assertFalse(b.motion_dim_before_off)
        self.assertEqual(b.motion_off_minutes, 1)
        self.assertEqual(b.switch_action, "toggle")

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("switch.kueche_led").state, "on")
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(61)
            self.assertEqual(h.hass.states.get("switch.kueche_led").state, "off")
            d.relay_motion_enabled = False
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("switch.kueche_led").state, "off")

        run(go())
        # A dimmable light in the room: the normal light defaults apply again.
        cfg2, room2 = _config_with_room()
        self.assertFalse(Harness(cfg2).engine.relay_only(room2))
        raw = d.to_dict()
        self.assertEqual(room_models.RoomBehavior.from_dict(raw).relay_motion_enabled, False)
        bad = room_models.RoomBehavior.from_dict({"relay_switch_action": "max_on"})
        self.assertEqual(bad.relay_switch_action, "toggle")

    def test_automation_room_has_no_devices(self) -> None:
        room = room_models.Room.from_dict(
            {
                "name": "Automatisierungen",
                "automation_room": True,
                "lights": ["light.a"],
                "motion_sensors": ["binary_sensor.m"],
                "lux_sensor": "sensor.lux",
                "automations": {"automation.wandregal": ["normal"]},
            }
        )
        self.assertTrue(room.automation_room)
        self.assertEqual((room.lights, room.motion_sensors, room.lux_sensor), ([], [], None))
        self.assertEqual(room.automation_states("normal"), {"automation.wandregal": True})
        again = room_models.Room.from_dict(room.to_dict())
        self.assertEqual(again, room)
        self.assertFalse(room_models.Room.from_dict({"name": "X"}).automation_room)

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

    def test_per_sensor_off_minutes_lux_and_dark_check(self) -> None:
        cfg, room = _config_with_room(lux_sensor="sensor.kueche_lux")
        cfg.profiles["normal"].room_defaults.motion_only_when_dark = True
        cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
            sensor_overrides={
                "binary_sensor.kueche_bewegung": room_models.SensorOverride(
                    off_minutes=2.0, max_lux=40.0
                ),
                "binary_sensor.kueche_bewegung_2": room_models.SensorOverride(
                    only_when_dark=False, off_minutes=1.0
                ),
            }
        )
        h = Harness(cfg)
        h.hass.states.set("sun.sun", "above_horizon")
        h.hass.states.set("sensor.kueche_lux", "20")

        async def go():
            # Sensor 1 inherits only_when_dark=True → blocked during day.
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.services.calls, [])
            await h.change("binary_sensor.kueche_bewegung", "off")
            # Sensor 2 overrides only_when_dark=False → turns light on with 1 min timeout.
            await h.change("binary_sensor.kueche_bewegung_2", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            await h.change("binary_sensor.kueche_bewegung_2", "off")
            await h.clock.advance(61)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")
            # At night, sensor 1 respects its own max_lux=40.
            h.hass.states.set("sun.sun", "below_horizon")
            h.hass.states.set("sensor.kueche_lux", "60")
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")
            h.hass.states.set("sensor.kueche_lux", "15")
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(60)
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            await h.clock.advance(61)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_motion_time_window_overnight(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].room_defaults.motion_time_from = "22:00"
        cfg.profiles["normal"].room_defaults.motion_time_to = "06:00"
        h = Harness(cfg)
        current_hm = ["14:00"]
        h.engine._now_hm = lambda: current_hm[0]

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.services.calls, [])
            self.assertIn("Zeitfenster", h.engine.states[room.id].last_event)
            current_hm[0] = "23:30"
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")

        run(go())

    def test_per_switch_override_off_action_and_independent_debounce(self) -> None:
        cfg, room = _config_with_room(switches=["event.t1", "event.t2", "event.t3"])
        cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
            switch_overrides={
                "event.t1": room_models.SwitchOverride(enabled=False),
                "event.t2": room_models.SwitchOverride(action="bright", pause_minutes=5),
                "event.t3": room_models.SwitchOverride(action="off", quiet_minutes=15),
            }
        )
        h = Harness(cfg)
        h.hass.states.set("event.t1", "a0")
        h.hass.states.set("event.t2", "b0")
        h.hass.states.set("event.t3", "c0")

        async def go():
            await h.change("event.t1", "a1")
            self.assertEqual(h.hass.services.calls, [])
            # Pressing t2 and immediately t3 must not block t3 (independent debounce).
            await h.change("event.t2", "b1")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            await h.change("event.t3", "c1")
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")
            self.assertTrue(h.engine.is_paused(room.id))
            self.assertAlmostEqual(
                h.engine.room_status(room)["paused_until"], h.clock.now() + 15 * 60
            )

        run(go())

    def test_per_window_override_and_close_notifies(self) -> None:
        cfg, room = _config_with_room(windows=["binary_sensor.w1", "binary_sensor.w2"])
        cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
            window_overrides={
                "binary_sensor.w1": room_models.WindowOverride(action="lights_off_and_block"),
                "binary_sensor.w2": room_models.WindowOverride(action="normal"),
            }
        )
        changes = [0]
        h = Harness(cfg)
        h.engine._on_change = lambda: changes.__setitem__(0, changes[0] + 1)
        h.hass.states.set("binary_sensor.w1", "off")
        h.hass.states.set("binary_sensor.w2", "off")
        h.hass.states.set("light.kueche", "on")

        async def go():
            # w2 is normal → motion status unaffected.
            await h.change("binary_sensor.w2", "on")
            self.assertEqual(h.engine.room_status(room)["status"], "motion")
            # w1 turns lights off AND blocks motion while open.
            await h.change("binary_sensor.w1", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")
            self.assertEqual(h.engine.room_status(room)["status"], "window")
            h.hass.services.calls.clear()
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.services.calls, [])
            # Closing w1 notifies and restores motion status.
            before = changes[0]
            await h.change("binary_sensor.w1", "off")
            self.assertGreater(changes[0], before)
            self.assertEqual(h.engine.room_status(room)["status"], "motion")

        run(go())

    def test_leftover_party_light_times_out_after_switching_to_natural(self) -> None:
        cfg, room = _config_with_room()
        h = Harness(cfg)
        h.hass.states.set("light.kueche", "on")  # left on by the party mode

        async def go():
            await h.engine.async_mode_activated(cfg.profiles["normal"])
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_motion_adopts_light_that_was_already_on(self) -> None:
        cfg, room = _config_with_room()
        h = Harness(cfg)
        h.hass.states.set("light.kueche", "on")  # e.g. switched on via the app

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_mode_scene_is_not_turned_off_by_motion(self) -> None:
        cfg, room = _config_with_room()
        prof = cfg.profiles["besuch_draussen"]  # motion stays on in this mode
        prof.rooms[room.id] = room_models.ModeRoomSettings(
            on_activate="scene", activate_scene="scene.garten"
        )
        h = Harness(cfg, mode_id="besuch_draussen")

        async def go():
            await h.engine.async_mode_activated(prof)
            h.hass.states.set("light.kueche", "on")
            await h.change("binary_sensor.kueche_bewegung", "on")
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(60 * 60)
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")

        run(go())

    def test_mode_activation_and_preview_return_execution_result(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["silvester"].rooms[room.id] = room_models.ModeRoomSettings(
            on_activate="scene", activate_scene="scene.kueche_party"
        )
        h = Harness(cfg)

        async def go():
            res = await h.engine.async_mode_activated(cfg.profiles["silvester"])
            self.assertEqual(res.applied, 1)
            self.assertEqual(res.errors, [])
            prev = await h.engine.async_preview_room(
                room, room_models.ModeRoomSettings(on_activate="off")
            )
            self.assertEqual(prev.applied, 2)  # light + switch
            self.assertEqual(h.hass.states.get("light.kueche").state, "off")

        run(go())

    def test_master_switch_disabled_blocks_events_and_timers(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].room_defaults.window_action = "lights_off_and_block"
        h = Harness(cfg)

        async def go():
            # Start an off-timer while enabled.
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            await h.change("binary_sensor.kueche_bewegung", "off")
            h.hass.services.calls.clear()

            # Disable master switch: timers reset and no events react.
            cfg.settings.enabled = False
            h.engine.reset_disabled()
            self.assertEqual(h.engine.room_status(room)["status"], "disabled")
            self.assertIsNone(h.engine.room_status(room)["paused_until"])

            await h.clock.advance(10 * 60)
            await h.change("binary_sensor.kueche_bewegung", "on")
            await h.change("event.kueche_taster", "t_off")
            await h.change("binary_sensor.kueche_fenster", "on")
            self.assertEqual(h.hass.services.calls, [])
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")

            # Re-enable master switch: open window is detected again, closing returns to motion.
            cfg.settings.enabled = True
            self.assertEqual(h.engine.room_status(room)["status"], "window")
            await h.change("binary_sensor.kueche_fenster", "off")
            self.assertEqual(h.engine.room_status(room)["status"], "motion")
            await h.change("event.kueche_taster", "t_on")
            self.assertTrue(len(h.hass.services.calls) > 0)

        run(go())

    def test_room_switch_controls_single_room_while_master_off(self) -> None:
        cfg, room = _config_with_room()
        other = room_models.Room.from_dict(
            {"name": "Flur", "lights": ["light.flur"], "motion_sensors": ["binary_sensor.flur"]}
        )
        cfg.rooms[other.id] = other
        cfg.settings.enabled = False
        h = Harness(cfg)
        h.hass.states.set("light.flur", "off")
        h.hass.states.set("binary_sensor.flur", "off")

        async def go():
            # Master off, no room switch: nothing reacts.
            self.assertFalse(h.engine.any_enabled())
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.services.calls, [])
            await h.change("binary_sensor.kueche_bewegung", "off")

            # Room switch Küche on: only Küche reacts, Flur stays with the old automations.
            cfg.settings.enabled_rooms = [room.id]
            self.assertTrue(h.engine.any_enabled())
            status = h.engine.room_status(room)
            self.assertEqual(status["status"], "motion")
            self.assertTrue(status["room_switch"])
            self.assertEqual(h.engine.room_status(other)["status"], "disabled")
            await h.change("binary_sensor.flur", "on")
            self.assertEqual(h.hass.states.get("light.flur").state, "off")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")
            await h.change("binary_sensor.kueche_bewegung", "off")

            # Room switch off again: pending off-timer is dropped, light stays as it is.
            cfg.settings.enabled_rooms = []
            h.engine.reset_disabled()
            await h.clock.advance(60 * 60)
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")

            # Master on: every room is controlled regardless of room switches.
            cfg.settings.enabled = True
            await h.change("binary_sensor.flur", "off")
            await h.change("binary_sensor.flur", "on")
            self.assertEqual(h.hass.states.get("light.flur").state, "on")

        run(go())

    def test_power_switches_and_motion_off_models_roundtrip(self) -> None:
        room = room_models.Room.from_dict(
            {
                "name": "Terrasse",
                "lights": ["light.pergola", "switch.pergola", "select.wled"],
                "power_switches": ["switch.pergola", "light.not_a_switch"],
            }
        )
        # Upstream power switch is stripped from lights and non-switches rejected.
        self.assertEqual(room.power_switches, ["switch.pergola"])
        self.assertEqual(room.lights, ["light.pergola", "select.wled"])
        self.assertEqual(room_models.Room.from_dict(room.to_dict()), room)

        prof = models.LightProfile.from_dict(
            {
                "name": "Alltag",
                "room_defaults": {"motion_off_action": "scene"},
                "rooms": {
                    "terrasse": {
                        "motion_scene": "scene.hell",
                        "motion_off_action": "scene",
                        "motion_off_scene": "scene.gedimmt",
                        "sensor_overrides": {
                            "binary_sensor.m": {
                                "enabled": True,
                                "off_action": "restore",
                                "off_scene": "scene.nacht",
                            }
                        },
                    }
                },
            }
        )
        self.assertEqual(prof.room_defaults.motion_off_action, "scene")
        rs = prof.rooms["terrasse"]
        # Legacy room-level off action now lives in the motion category.
        self.assertIsNone(rs.motion_off_action)
        self.assertEqual(prof.room_behavior("terrasse").motion_off_action, "scene")
        self.assertEqual(rs.motion_off_scene, "scene.gedimmt")
        ov = rs.sensor_overrides["binary_sensor.m"]
        self.assertEqual(ov.off_action, "restore")
        self.assertEqual(ov.off_scene, "scene.nacht")
        self.assertEqual(models.LightProfile.from_dict(prof.to_dict()).to_dict(), prof.to_dict())

    def test_power_switches_turn_on_before_lights_and_never_turn_off(self) -> None:
        cfg, room = _config_with_room(
            lights=["light.pergola_licht"],
            power_switches=["switch.pergola"],
        )
        cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
            on_activate="scene",
            activate_scene="scene.terrasse_start",
            motion_scene="scene.terrasse_hell",
        )
        h = Harness(cfg)
        h.hass.states.set("light.pergola_licht", "off")
        h.hass.states.set("switch.pergola", "off")

        async def go():
            # lights_on() ignores power switches.
            h.hass.states.set("switch.pergola", "on")
            self.assertFalse(h.engine.lights_on(room))
            h.hass.states.set("switch.pergola", "off")

            # Motion turns power switch ON before scene.
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(
                h.hass.services.calls[:2],
                [
                    ("switch", "turn_on", {"entity_id": ["switch.pergola"]}),
                    ("scene", "turn_on", {"entity_id": "scene.terrasse_hell"}),
                ],
            )
            h.hass.services.calls.clear()

            # Motion timeout turns off ONLY light.pergola_licht, never switch.pergola.
            h.hass.states.set("light.pergola_licht", "on")
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(
                h.hass.services.calls,
                [("light", "turn_off", {"entity_id": ["light.pergola_licht"]})],
            )
            self.assertEqual(h.hass.states.get("switch.pergola").state, "on")
            h.hass.services.calls.clear()

            # Already ON power switch triggers zero extra switch.turn_on calls.
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(
                h.hass.services.calls,
                [("scene", "turn_on", {"entity_id": "scene.terrasse_hell"})],
            )
            h.hass.services.calls.clear()

            # Window lights_off never touches power_switches.
            cfg.profiles["normal"].room_defaults.window_action = "lights_off"
            h.hass.states.set("light.pergola_licht", "on")
            await h.change("binary_sensor.kueche_fenster", "on")
            self.assertEqual(
                h.hass.services.calls,
                [("light", "turn_off", {"entity_id": ["light.pergola_licht"]})],
            )
            h.hass.services.calls.clear()

            # Wall switch ON turns power switch ON first when off.
            h.hass.states.set("switch.pergola", "off")
            h.clock.t += 10
            await h.change("event.kueche_taster", "2026-12-19T10:01:00")
            self.assertEqual(
                h.hass.services.calls[0],
                ("switch", "turn_on", {"entity_id": ["switch.pergola"]}),
            )
            # Wall switch OFF (second press) never turns power switch off.
            h.hass.services.calls.clear()
            h.clock.t += 10
            await h.change("event.kueche_taster", "2026-12-19T10:02:00")
            self.assertEqual(
                h.hass.services.calls,
                [("light", "turn_off", {"entity_id": ["light.pergola_licht"]})],
            )
            h.hass.services.calls.clear()

            # Mode activation with scene turns power switch ON first.
            h.hass.states.set("switch.pergola", "off")
            await h.engine.async_mode_activated(cfg.profiles["normal"], transition=0.0)
            self.assertEqual(
                h.hass.services.calls,
                [
                    ("switch", "turn_on", {"entity_id": ["switch.pergola"]}),
                    ("scene", "turn_on", {"entity_id": "scene.terrasse_start"}),
                ],
            )
            h.hass.services.calls.clear()

            # Mode activation with items skips power switch if it is already in items,
            # and turns it on first when it is absent from items.
            h.hass.states.set("switch.pergola", "off")
            cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
                on_activate="items",
                items=[{"entity_id": "light.pergola_licht", "state": "on", "brightness": 120}],
            )
            await h.engine.async_mode_activated(cfg.profiles["normal"], transition=0.0)
            self.assertEqual(
                h.hass.services.calls[0],
                ("switch", "turn_on", {"entity_id": ["switch.pergola"]}),
            )
            h.hass.services.calls.clear()

            # Mode activation off never turns off power switches.
            cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(on_activate="off")
            await h.engine.async_mode_activated(cfg.profiles["normal"], transition=0.0)
            self.assertEqual(
                h.hass.services.calls,
                [("light", "turn_off", {"entity_id": ["light.pergola_licht"]})],
            )

        run(go())

    def test_motion_scene_a_to_scene_b_even_when_already_on(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
            use_defaults=False,
            behavior=room_models.RoomBehavior(
                motion_enabled=True,
                motion_off_minutes=3.0,
                motion_off_action="scene",
                switch_action="bright",
                switch_pause_minutes=10.0,
            ),
            motion_scene="scene.haus_vorne_hell",
            motion_off_scene="scene.haus_vorne_gedimmt",
        )
        h = Harness(cfg)
        h.hass.states.set("light.kueche", "on")  # Base scene B already shining.

        async def go():
            # Motion while already ON fires scene A.
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(
                h.hass.services.calls,
                [("scene", "turn_on", {"entity_id": "scene.haus_vorne_hell"})],
            )
            h.hass.services.calls.clear()

            # Second motion while auto_on is active does not re-fire scene A.
            await h.change("binary_sensor.kueche_bewegung_2", "on")
            self.assertEqual(h.hass.services.calls, [])
            await h.change("binary_sensor.kueche_bewegung_2", "off")

            # Motion clears -> timeout returns to scene B (not light.turn_off).
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(3 * 60 + 1)
            self.assertEqual(
                h.hass.services.calls,
                [("scene", "turn_on", {"entity_id": "scene.haus_vorne_gedimmt"})],
            )
            h.hass.services.calls.clear()

            # Subsequent motion while already in scene B fires scene A again.
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(
                h.hass.services.calls,
                [("scene", "turn_on", {"entity_id": "scene.haus_vorne_hell"})],
            )
            h.hass.services.calls.clear()

            # Wall switch pauses motion and prevents overwrite until pause ends.
            await h.change("event.kueche_taster", "2026-12-19T10:05:00")
            h.hass.services.calls.clear()
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.services.calls, [])

            # After pause ends, resume hands light back and timeout drops to scene B.
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(10 * 60 + 1)
            await h.clock.advance(3 * 60 + 1)
            self.assertEqual(
                h.hass.services.calls,
                [("scene", "turn_on", {"entity_id": "scene.haus_vorne_gedimmt"})],
            )

        run(go())

    def test_motion_off_restore_keep_and_sensor_override(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
            use_defaults=False,
            behavior=room_models.RoomBehavior(
                motion_enabled=True,
                motion_off_minutes=2.0,
                motion_off_action="restore",
            ),
            on_activate="items",
            items=[{"entity_id": "light.kueche", "state": "on", "brightness": 80}],
            motion_scene="scene.boost",
            sensor_overrides={
                "binary_sensor.kueche_bewegung_2": room_models.SensorOverride(
                    enabled=True,
                    scene="scene.alt_boost",
                    off_action="scene",
                    off_scene="scene.alt_rest",
                )
            },
        )
        h = Harness(cfg)

        async def go():
            # Mode activation sets items and mode_on=True.
            await h.engine.async_mode_activated(cfg.profiles["normal"], transition=0.0)
            self.assertTrue(h.engine.states[room.id].mode_on)
            h.hass.services.calls.clear()

            # Primary sensor triggers boost despite mode_on, timeout restores mode items.
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(
                h.hass.services.calls,
                [("scene", "turn_on", {"entity_id": "scene.boost"})],
            )
            h.hass.services.calls.clear()
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(2 * 60 + 1)
            self.assertEqual(
                h.hass.services.calls,
                [
                    (
                        "light",
                        "turn_on",
                        {"entity_id": "light.kueche", "brightness": 80, "transition": 1.0},
                    )
                ],
            )
            self.assertTrue(h.engine.states[room.id].mode_on)
            h.hass.services.calls.clear()

            # Secondary sensor override uses its own off_action="scene" + off_scene.
            await h.change("binary_sensor.kueche_bewegung_2", "on")
            self.assertEqual(
                h.hass.services.calls,
                [("scene", "turn_on", {"entity_id": "scene.alt_boost"})],
            )
            h.hass.services.calls.clear()
            await h.change("binary_sensor.kueche_bewegung_2", "off")
            await h.clock.advance(2 * 60 + 1)
            self.assertEqual(
                h.hass.services.calls,
                [("scene", "turn_on", {"entity_id": "scene.alt_rest"})],
            )
            h.hass.services.calls.clear()

            # motion_off_action="keep" never turns light off after timeout.
            cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
                use_defaults=False,
                behavior=room_models.RoomBehavior(
                    motion_enabled=True,
                    motion_off_minutes=2.0,
                    motion_off_action="keep",
                ),
            )
            h.hass.states.set("light.kueche", "off")
            await h.change("binary_sensor.kueche_bewegung", "on")
            h.hass.services.calls.clear()
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(60 * 60)
            self.assertEqual(h.hass.services.calls, [])

        run(go())

    def test_smart_delivery_end_to_end_motion_and_cancel(self) -> None:
        cfg, room = _config_with_room(
            lights=["light.wled_boot"],
            power_switches=["switch.plug_wled"],
        )
        h = Harness(cfg)
        h.hass.states.set("switch.plug_wled", "off")
        h.hass.states.set("light.wled_boot", "unavailable")

        async def go():
            # Motion flips power switch immediately and waits for unavailable light.
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(
                h.hass.services.calls,
                [("switch", "turn_on", {"entity_id": ["switch.plug_wled"]})],
            )
            self.assertEqual(
                h.engine.room_status(room)["pending_entities"], ["light.wled_boot"]
            )
            h.hass.services.calls.clear()

            # Light boots online -> delivered immediately, pending clears.
            await h.change("light.wled_boot", "off")
            self.assertEqual(
                h.hass.services.calls,
                [("light", "turn_on", {"entity_id": "light.wled_boot"})],
            )
            self.assertEqual(h.engine.room_status(room)["pending_entities"], [])
            h.hass.services.calls.clear()

            # Next cycle: light goes unavailable, motion clears & times out before boot.
            h.hass.states.set("light.wled_boot", "unavailable")
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(
                h.engine.room_status(room)["pending_entities"], ["light.wled_boot"]
            )
            h.hass.services.calls.clear()

            # Motion clears and times out -> turns off (cancelling pending ON).
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(h.engine.room_status(room)["pending_entities"], [])
            h.hass.services.calls.clear()

            # Light comes online after timeout -> stays off (no ghost light).
            await h.change("light.wled_boot", "off")
            self.assertEqual(h.hass.services.calls, [])

        run(go())

    def test_per_category_global_inheritance_and_global_lux_sensor(self) -> None:
        # Legacy migration: use_defaults=False -> all 4 use_global_* become False.
        legacy_own = room_models.ModeRoomSettings.from_dict(
            {"use_defaults": False, "behavior": {"motion_off_minutes": 9.0}}
        )
        self.assertFalse(legacy_own.use_defaults)
        self.assertFalse(legacy_own.use_global_motion)
        self.assertFalse(legacy_own.use_global_brightness)
        self.assertFalse(legacy_own.use_global_switch)
        self.assertFalse(legacy_own.use_global_window)

        legacy_def = room_models.ModeRoomSettings.from_dict({"use_defaults": True})
        self.assertTrue(legacy_def.use_defaults)
        self.assertTrue(legacy_def.use_global_motion)
        self.assertTrue(legacy_def.use_global_brightness)
        self.assertTrue(legacy_def.use_global_switch)
        self.assertTrue(legacy_def.use_global_window)

        # Per-category merge: only motion is custom, brightness/switch/window stay global.
        prof = models.LightProfile.from_dict(
            {
                "name": "Natürliches Licht",
                "room_defaults": {
                    "motion_enabled": False,
                    "motion_off_minutes": 5.0,
                    "motion_lux_sensor": "sensor.global_lux",
                    "motion_max_lux": 5000.0,
                    "motion_only_when_dark": False,
                    "switch_action": "scene",
                    "switch_pause_minutes": 15.0,
                    "window_action": "block_motion",
                },
                "rooms": {
                    "kinderzimmer": {
                        "use_global_motion": False,
                        "use_global_brightness": True,
                        "use_global_switch": True,
                        "use_global_window": True,
                        "behavior": {
                            "motion_enabled": True,
                            "motion_off_minutes": 2.0,
                            "motion_max_lux": 100.0,  # ignored while global brightness is on
                            "switch_action": "off",  # ignored while global switch is on
                            "window_action": "normal",  # ignored while global window is on
                        },
                    }
                },
            }
        )
        self.assertFalse(prof.rooms["kinderzimmer"].use_defaults)
        eff = prof.room_behavior("kinderzimmer")
        self.assertTrue(eff.motion_enabled)
        self.assertEqual(eff.motion_off_minutes, 2.0)
        self.assertEqual(eff.motion_lux_sensor, "sensor.global_lux")
        self.assertEqual(eff.motion_max_lux, 5000.0)
        self.assertEqual(eff.switch_action, "scene")
        self.assertEqual(eff.switch_pause_minutes, 15.0)
        self.assertEqual(eff.window_action, "block_motion")

        # Updating global defaults immediately propagates to categories still on Global.
        prof.room_defaults.motion_max_lux = 1200.0
        self.assertEqual(prof.room_behavior("kinderzimmer").motion_max_lux, 1200.0)

        # Engine checks global motion_lux_sensor when room.lux_sensor is None.
        cfg = models.Configuration.from_dict(None)
        room = room_models.Room.from_dict(
            {
                "id": "kinderzimmer",
                "name": "Kinderzimmer",
                "lights": ["light.kinderzimmer"],
                "motion_sensors": ["binary_sensor.m"],
                "lux_sensor": None,
            }
        )
        cfg.rooms[room.id] = room
        cfg.profiles["normal"].room_defaults.motion_lux_sensor = "sensor.global_lux"
        cfg.profiles["normal"].room_defaults.motion_max_lux = 500.0
        h = Harness(cfg)
        h.hass.states.set("light.kinderzimmer", "off")
        h.hass.states.set("binary_sensor.m", "off")
        h.hass.states.set("sensor.global_lux", "800")

        async def go():
            await h.change("binary_sensor.m", "on")
            self.assertEqual(h.hass.services.calls, [])

            # Custom brightness sensor overrides global sensor.
            cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings(
                use_global_motion=True,
                use_global_brightness=False,
                use_global_switch=True,
                use_global_window=True,
                behavior=room_models.RoomBehavior(
                    motion_lux_sensor="sensor.room_lux",
                    motion_max_lux=500.0,
                ),
            )
            h.hass.states.set("sensor.room_lux", "120")
            await h.change("binary_sensor.m", "off")
            await h.change("binary_sensor.m", "on")
            self.assertEqual(
                h.hass.services.calls,
                [("light", "turn_on", {"entity_id": ["light.kinderzimmer"]})],
            )

        run(go())

    def test_mode_activation_in_partial_mode_only_touches_enabled_rooms(self) -> None:
        cfg, room = _config_with_room()
        other = room_models.Room.from_dict({"name": "Flur", "lights": ["light.flur"]})
        cfg.rooms[other.id] = other
        for rid, eid in ((room.id, "light.kueche"), (other.id, "light.flur")):
            cfg.profiles["halloween"].rooms[rid] = room_models.ModeRoomSettings(
                on_activate="items",
                items=[{"entity_id": eid, "state": "on", "rgb_color": [255, 80, 0]}],
            )
        cfg.settings.enabled = False
        cfg.settings.enabled_rooms = [room.id]
        h = Harness(cfg)
        h.hass.states.set("light.flur", "off")

        async def go():
            h.mode_id = "halloween"
            await h.engine.async_mode_activated(cfg.profiles["halloween"], 0)
            touched = {c[2].get("entity_id") for c in h.hass.services.calls}
            self.assertIn("light.kueche", touched)
            self.assertNotIn("light.flur", touched)
            self.assertEqual(h.hass.states.get("light.flur").state, "off")

        run(go())


if __name__ == "__main__":
    unittest.main()


class LightAssignmentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.ceiling, self.left, self.right = "light.ceiling", "light.left", "light.right"
        self.a, self.b = "binary_sensor.motion_a", "binary_sensor.motion_b"
        self.one, self.two, self.both = "event.one", "event.two", "event.both"
        self.cfg, self.room = _config_with_room(
            name="HWR",
            lights=[self.ceiling, self.left, self.right],
            motion_sensors=[self.a, self.b],
            motion_targets={self.a: [self.ceiling], self.b: [self.left]},
            switches=[self.one, self.two, self.both],
            switch_targets={
                self.one: [self.left], self.two: [self.right], self.both: [self.left, self.right]
            },
        )
        self.h = Harness(self.cfg)
        for eid in self.room.lights + self.room.motion_sensors + self.room.switches:
            self.h.hass.states.set(eid, "off")

    def assert_lit(self, *expected) -> None:
        self.assertEqual(
            {e for e in self.room.lights if self.h.hass.states.get(e).state == "on"},
            set(expected),
        )

    def test_roundtrip_invalid_targets_and_combined_light_replacement(self) -> None:
        raw = self.room.to_dict()
        raw["motion_targets"][self.a] += [self.ceiling, "switch.power", "light.unrelated"]
        raw["motion_targets"]["binary_sensor.unknown"] = [self.left]
        raw["switch_targets"][self.two] = ["select.preset", "switch.power"]
        raw["power_switches"] = ["switch.power"]
        room = room_models.Room.from_dict(raw)
        self.assertEqual(room.motion_targets, self.room.motion_targets)
        self.assertEqual(room.switch_targets[self.two], [])
        room.replace_lights({self.left, self.right}, "light.combined")
        self.assertEqual(room.switch_targets[self.both], ["light.combined"])
        self.assertEqual(room.motion_targets[self.b], ["light.combined"])
        room.replace_lights({"light.combined"})
        self.assertEqual(room_models.Room.from_dict(room.to_dict()).motion_targets[self.b], [])

    async def test_hwr_independent_buttons_and_motion_timeout(self) -> None:
        h = self.h
        await h.change(self.two, "press")
        await h.change(self.a, "on")
        self.assert_lit(self.ceiling, self.right)
        await h.change(self.a, "off")
        await h.change(self.one, "press")
        self.assert_lit(self.ceiling, self.left, self.right)
        self.assertTrue(h.engine.room_status(self.room)["partially_paused"])
        await h.clock.advance(300)
        self.assert_lit(self.left, self.right)
        await h.change(self.two, "press2")
        self.assert_lit(self.left)
        await h.change(self.two, "press3")  # debounce
        self.assert_lit(self.left)
        await h.clock.advance(300)
        await h.clock.advance(300)
        self.assert_lit()

    async def test_switch_only_lights_never_adopted_by_motion(self) -> None:
        h = self.h
        await h.change(self.both, "press")
        self.assert_lit(self.left, self.right)
        await h.clock.advance(600)
        await h.clock.advance(300)
        self.assert_lit(self.right)
        await h.engine.async_mode_activated(self.cfg.profiles["normal"])
        await h.clock.advance(300)
        self.assert_lit(self.right)

    async def test_overlapping_sensors_independent_timers_and_manual_takeover(self) -> None:
        self.room.motion_targets[self.a].append(self.left)
        h = self.h
        await h.change(self.a, "on")
        await h.change(self.b, "on")
        await h.change(self.a, "off")
        await h.clock.advance(300)
        self.assert_lit(self.left)
        await h.change(self.b, "off")
        await h.change(self.one, "press")
        await h.clock.advance(300)
        self.assert_lit(self.left)
        await h.change(self.a, "on")
        self.assert_lit(self.ceiling, self.left)

    async def test_empty_assignment_and_unassigned_button(self) -> None:
        self.room.motion_targets[self.a] = []
        self.room.switch_targets[self.one] = []
        del self.room.switch_targets[self.both]
        self.room.power_switches = ["switch.relay"]
        self.h.hass.states.set("switch.relay", "off")
        await self.h.change(self.a, "on")
        await self.h.change(self.one, "press")
        self.assertEqual(self.h.services(), [])
        await self.h.change(self.both, "press")
        self.assert_lit(self.ceiling, self.left, self.right)

    async def test_toggles_and_off_use_selected_lights_only(self) -> None:
        h = self.h
        defaults = self.cfg.profiles["normal"].room_defaults
        defaults.switch_action = "instant"
        defaults.switch_kelvin = 3200
        defaults.switch_brightness_pct = 57
        await h.change(self.a, "on")
        await h.change(self.both, "press")
        self.assert_lit(self.ceiling, self.left, self.right)
        self.assertEqual(h.hass.services.calls[-1][2]["color_temp_kelvin"], 3200)
        self.assertEqual(h.hass.services.calls[-1][2]["brightness_pct"], 57)
        await h.change(self.one, "press")
        self.assert_lit(self.ceiling, self.right)
        defaults.switch_action = "off"
        await h.change(self.two, "press")
        self.assert_lit(self.ceiling)

    async def test_no_room_scene_leak_and_scoped_restore(self) -> None:
        h = self.h
        profile = self.cfg.profiles["normal"]
        profile.rooms[self.room.id] = room_models.ModeRoomSettings(
            motion_scene="scene.all",
            motion_off_scene="scene.all",
            on_activate="items",
            items=[{"entity_id": eid, "state": "on"} for eid in self.room.lights],
        )
        profile.room_defaults.motion_off_action = "scene"
        profile.room_defaults.switch_action = "restore"
        h.hass.states.set("scene.all", "unknown", entity_id=self.room.lights)
        await h.change(self.a, "on")
        self.assert_lit(self.ceiling)
        await h.change(self.a, "off")
        await h.clock.advance(300)
        self.assert_lit()
        await h.change(self.one, "press")
        self.assert_lit(self.left)
        self.assertNotIn(("scene", "turn_on"), h.services())

    async def test_scene_within_selection_and_unknown_scene_fallback(self) -> None:
        h = self.h
        profile = self.cfg.profiles["normal"]
        profile.rooms[self.room.id] = room_models.ModeRoomSettings(
            motion_scene="scene.ceiling", switch_scene="scene.unknown"
        )
        profile.room_defaults.switch_action = "scene"
        h.hass.states.set("scene.ceiling", "unknown", entity_id=[self.ceiling])
        await h.change(self.a, "on")
        self.assertEqual(h.hass.services.calls, [
            ("scene", "turn_on", {"entity_id": "scene.ceiling"})
        ])
        await h.change(self.two, "press")
        self.assertEqual(h.hass.services.calls[-1][2]["entity_id"], [self.right])
        self.assertEqual(h.services().count(("scene", "turn_on")), 1)

    async def test_fixed_on_actions_and_relay_use_assigned_targets(self) -> None:
        h = self.h
        profile = self.cfg.profiles["normal"]
        profile.rooms[self.room.id] = room_models.ModeRoomSettings.from_dict({
            "switch_overrides": {
                self.one: {"action": "scene_on", "scene": "scene.warm"},
                self.two: {"action": "max_on", "brightness_pct": 35},
                self.both: {"action": "off"},
            },
        }, profile.room_defaults)
        h.hass.states.set("scene.warm", "unknown", entity_id=[self.left])
        h.hass.states.set(self.left, "on")
        h.engine._control(next(
            g for g in self.room.control_groups() if self.left in g.lights
        )).switch_on = True
        await h.change(self.one, "first-press")
        self.assertIn(("scene", "turn_on", {"entity_id": "scene.warm"}), h.hass.services.calls)

        await h.change(self.two, "first-press")
        self.assertEqual(h.hass.services.calls[-1][2]["brightness_pct"], 100)
        self.assertEqual(h.hass.services.calls[-1][2]["color_temp_kelvin"], 4000)
        await h.change(self.both, "first-press")
        self.assert_lit()

        h.hass.states.set(self.right, "off", supported_color_modes=["onoff"])
        await h.clock.advance(2)
        await h.change(self.two, "second-press")
        self.assertEqual(h.hass.services.calls[-1], (
            "light", "turn_on", {"entity_id": [self.right]}
        ))

        rule = profile.rooms[self.room.id].switch_overrides[self.two]
        rule.action = "max_toggle"
        await h.clock.advance(2)
        await h.change(self.two, "third-press")
        self.assert_lit()
        h.hass.states.set(self.right, "off", supported_color_modes=["brightness"])
        await h.clock.advance(2)
        await h.change(self.two, "fourth-press")
        self.assertEqual(h.hass.services.calls[-1], (
            "light", "turn_on", {"entity_id": [self.right], "brightness_pct": 100}
        ))

        rule.action = "on"
        await h.clock.advance(2)
        await h.change(self.two, "fifth-press")
        self.assertEqual(h.hass.services.calls[-1], (
            "light", "turn_on", {"entity_id": [self.right]}
        ))

    async def test_scene_button_also_turns_on_assigned_relays(self) -> None:
        h = self.h
        relay = "switch.relay"
        wrapped = "light.wrapped_relay"
        self.room.lights.extend([relay, wrapped])
        self.room.switch_targets[self.one] = [self.ceiling, relay, wrapped]
        profile = self.cfg.profiles["normal"]
        profile.rooms[self.room.id] = room_models.ModeRoomSettings.from_dict({
            "switch_overrides": {
                self.one: {"action": "scene_on", "scene": "scene.cool"},
                self.two: {"action": "off"},
            },
        }, profile.room_defaults)
        h.hass.states.set("scene.cool", "unknown", entity_id=[self.ceiling])
        h.hass.states.set(relay, "off")
        h.hass.states.set(wrapped, "off", supported_color_modes=["onoff"])
        await h.change(self.one, "first-press")
        self.assertIn(("scene", "turn_on", {"entity_id": "scene.cool"}), h.hass.services.calls)
        self.assertEqual(h.hass.states.get(relay).state, "on")
        self.assertEqual(h.hass.states.get(wrapped).state, "on")
        self.assertEqual(h.hass.states.get(self.left).state, "off")

    async def test_mixed_button_saves_and_uses_independent_relay_action(self) -> None:
        h = self.h
        relay = "switch.relay"
        self.room.lights.append(relay)
        self.room.switch_targets[self.one] = [self.ceiling, relay]
        profile = self.cfg.profiles["normal"]
        profile.rooms[self.room.id] = room_models.ModeRoomSettings.from_dict({
            "switch_overrides": {
                self.one: {"action": "scene_on", "scene": "scene.cool", "relay_action": "off"},
            },
        }, profile.room_defaults)
        settings = profile.rooms[self.room.id]
        self.assertEqual(settings.to_dict()["switch_overrides"][self.one]["relay_action"], "off")
        h.hass.states.set("scene.cool", "unknown", entity_id=[self.ceiling])
        h.hass.states.set(relay, "on")
        await h.change(self.one, "first-press")
        self.assertIn(("scene", "turn_on", {"entity_id": "scene.cool"}), h.hass.services.calls)
        self.assertEqual(h.hass.states.get(relay).state, "off")

        override = settings.switch_overrides[self.one]
        override.action, override.relay_action = "off", "on"
        h.hass.states.set(self.ceiling, "on")
        await h.clock.advance(2)
        await h.change(self.one, "second-press")
        self.assertEqual(h.hass.states.get(self.ceiling).state, "off")
        self.assertEqual(h.hass.states.get(relay).state, "on")

    async def test_wled_device_shares_button_with_hue_and_survives_segment_changes(self) -> None:
        h = self.h
        target = "wled_device.strip"
        preset = "select.fitness_preset"
        master = "light.fitness_main"
        segment = "light.fitness_segment_2"
        h.hass._ent_reg = SimpleNamespace(entities={
            eid: SimpleNamespace(
                device_id="strip", platform="wled", entity_id=eid, unique_id=uid
            )
            for eid, uid in [(preset, "mac_preset"), (master, "mac"), (segment, "mac_2")]
        })
        self.room.lights.append(target)
        self.room.switch_targets[self.one] = [self.ceiling, target]
        self.assertIn(target, room_models.Room.from_dict(self.room.to_dict()).lights)
        profile = self.cfg.profiles["normal"]
        profile.rooms[self.room.id] = room_models.ModeRoomSettings.from_dict({
            "switch_overrides": {
                self.one: {
                    "action": "scene_on", "scene": "scene.cool",
                    "wled_actions": {target: {"action": "preset", "preset": "Sport"}},
                },
            },
        }, profile.room_defaults)
        settings = profile.rooms[self.room.id]
        override = settings.switch_overrides[self.one]
        self.assertEqual(override.to_dict()["wled_actions"], override.wled_actions)

        h.hass.states.set("scene.cool", "unknown", entity_id=[self.ceiling])
        h.hass.states.set(preset, "Lesen", options=["Lesen", "Sport"])
        h.hass.states.set(master, "on")
        h.hass.states.set(segment, "on")
        await h.change(self.one, "first-press")
        self.assertIn(("scene", "turn_on", {"entity_id": "scene.cool"}), h.hass.services.calls)
        self.assertIn(
            ("select", "select_option", {"entity_id": preset, "option": "Sport"}),
            h.hass.services.calls,
        )
        self.assertFalse(any(domain == "light" for domain, _, _ in h.hass.services.calls))

        override.wled_actions[target] = {"action": "off"}
        await h.clock.advance(2)
        await h.change(self.one, "second-press")
        self.assertEqual(h.hass.states.get(master).state, "off")
        self.assertEqual(h.hass.states.get(segment).state, "on")

        h.hass.states.set(master, "unavailable")
        await h.clock.advance(2)
        await h.change(self.one, "third-press")
        self.assertEqual(h.hass.states.get(segment).state, "off")

    async def test_hue_scene_fits_matching_hue_group_and_blocks_other_group(self) -> None:
        h = self.h
        profile = self.cfg.profiles["normal"]
        profile.rooms[self.room.id] = room_models.ModeRoomSettings(
            motion_scene="scene.hue_ceiling",
            motion_off_scene="scene.hue_ceiling_dim",
            switch_scene="scene.hue_ceiling",
        )
        profile.room_defaults.motion_off_action = "scene"
        profile.room_defaults.switch_action = "scene"
        h.hass.states.set(
            self.ceiling,
            "off",
            is_hue_group=True,
            friendly_name="Haus Vorne",
            entity_id=["light.bulb_1", "light.bulb_2"],
        )
        h.hass.states.set(
            self.right,
            "off",
            is_hue_group=True,
            friendly_name="Vorne Eingangstür",
            entity_id=["light.bulb_3"],
        )
        h.hass.states.set(
            "scene.hue_ceiling",
            "2026-12-20",
            group_name="Haus Vorne",
            group_type="zone",
            friendly_name="Haus Vorne Hell",
        )
        h.hass.states.set(
            "scene.hue_ceiling_dim",
            "2026-12-20",
            group_name="Haus Vorne",
            group_type="zone",
            friendly_name="Haus Vorne Gedimmt",
        )
        # Sensor A controls self.ceiling ("Haus Vorne") -> Hue motion & motion-off scenes fire!
        await h.change(self.a, "on")
        self.assertEqual(
            h.hass.services.calls,
            [("scene", "turn_on", {"entity_id": "scene.hue_ceiling"})],
        )
        await h.change(self.a, "off")
        await h.clock.advance(300)
        self.assertIn(
            ("scene", "turn_on", {"entity_id": "scene.hue_ceiling_dim"}),
            h.hass.services.calls,
        )

        # Switch two controls self.right ("Vorne Eingangstür") -> Hue scene for Haus Vorne
        # MUST NOT leak onto another selection; falls back to direct light control.
        h.hass.services.calls.clear()
        await h.change(self.two, "press")
        self.assertEqual(h.hass.services.calls[-1][2]["entity_id"], [self.right])
        self.assertEqual(h.services().count(("scene", "turn_on")), 0)

    async def test_standard_scene_with_group_member_bulbs_fits_parent_group(self) -> None:
        h = self.h
        profile = self.cfg.profiles["normal"]
        profile.rooms[self.room.id] = room_models.ModeRoomSettings(motion_scene="scene.bulbs")
        h.hass.states.set(
            self.ceiling,
            "off",
            is_hue_group=True,
            friendly_name="Decke",
            entity_id=["light.bulb_a", "light.bulb_b"],
        )
        h.hass.states.set("scene.bulbs", "2026-12-20", entity_id=["light.bulb_a", "light.bulb_b"])
        await h.change(self.a, "on")
        self.assertEqual(
            h.hass.services.calls,
            [("scene", "turn_on", {"entity_id": "scene.bulbs"})],
        )

    async def test_full_pause_and_reset_include_every_group(self) -> None:
        h = self.h
        h.engine.pause(self.room, 5)
        self.assertTrue(h.engine.is_paused(self.room.id))
        await h.change(self.a, "on")
        await h.change(self.b, "on")
        self.assert_lit()
        await h.engine.async_resume(self.room)
        self.assertFalse(h.engine.is_paused(self.room.id))
        await h.change(self.a, "off")
        await h.change(self.a, "on")
        self.assert_lit(self.ceiling)

    async def test_button_supersedes_only_its_own_pending_mode_lights(self) -> None:
        h = self.h
        profile = self.cfg.profiles["normal"]
        profile.rooms[self.room.id] = room_models.ModeRoomSettings(
            on_activate="items",
            items=[{"entity_id": eid, "state": "on"} for eid in (self.left, self.right)],
        )
        profile.room_defaults.switch_action = "off"
        for eid in (self.left, self.right):
            h.hass.states.set(eid, "unavailable")
        await h.engine.async_mode_activated(profile)
        await h.change(self.one, "press")
        self.assertEqual(h.engine.room_status(self.room)["pending_entities"], [self.right])
        await h.change(self.left, "off")
        await h.change(self.right, "off")
        self.assert_lit(self.right)

    async def test_pending_delivery_survives_other_button_and_cancels_on_reset(self) -> None:
        h = self.h
        h.hass.states.set(self.ceiling, "unavailable")
        await h.change(self.a, "on")
        await h.change(self.two, "press")
        self.assertEqual(h.engine.room_status(self.room)["pending_entities"], [self.ceiling])
        await h.change(self.ceiling, "off")
        self.assert_lit(self.ceiling, self.right)
        await h.change(self.a, "off")
        h.engine.reset_room(self.room.id)
        await h.clock.advance(300)
        self.assert_lit(self.ceiling, self.right)


class BugfixTests(unittest.TestCase):
    def test_legacy_room_off_action_does_not_hide_global_change(self) -> None:
        prof = models.LightProfile.from_dict(
            {
                "name": "Alltag",
                "room_defaults": {"motion_off_action": "off"},
                "rooms": {
                    "a": {"motion_off_action": "off"},
                    "b": {"motion_off_action": "keep"},
                },
            }
        )
        # Same as global: room stays on Global and follows later global changes.
        self.assertTrue(prof.rooms["a"].use_global_motion)
        prof.room_defaults.motion_off_action = "restore"
        self.assertEqual(prof.room_behavior("a").motion_off_action, "restore")
        # Different from global: kept, but visibly under "Eigene".
        self.assertFalse(prof.rooms["b"].use_global_motion)
        self.assertEqual(prof.room_behavior("b").motion_off_action, "keep")

    def test_window_closed_while_motion_still_on_switches_light(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].room_defaults.window_action = "block_motion"
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_fenster", "on")
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.services.calls, [])
            await h.change("binary_sensor.kueche_fenster", "off")
            self.assertIn(("light", "turn_on"), h.services())
            self.assertTrue(h.engine.states[room.id].auto_on)

        run(go())

    def test_first_press_of_new_event_button_counts(self) -> None:
        old = type("S", (), {"state": "unknown", "attributes": {}})()
        new = type("S", (), {"state": "2026-12-20T10:00:00", "attributes": {}})()
        self.assertTrue(room_engine.is_switch_press("event.taster", old, new))
        self.assertTrue(room_engine.is_switch_press("button.taster", old, new))
        offline = type("S", (), {"state": "unavailable", "attributes": {}})()
        self.assertFalse(room_engine.is_switch_press("event.taster", offline, new))
        self.assertFalse(room_engine.is_switch_press("sensor.aktion", old, new))

    def test_global_change_reaches_running_motion_timer(self) -> None:
        cfg, room = _config_with_room()
        mode = cfg.profiles["normal"]
        mode.room_defaults.motion_off_minutes = 30.0
        h = Harness(cfg)

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            await h.change("binary_sensor.kueche_bewegung", "off")
            h.hass.services.calls.clear()
            mode.room_defaults.motion_off_minutes = 2.0
            h.engine.rules_changed()
            await h.clock.advance(3 * 60)
            self.assertIn(("light", "turn_off"), h.services())

        run(go())

    def test_variant_apply_immediately_roundtrip_and_default(self) -> None:
        v_default = room_models.RoomVariant.from_dict({"name": "Standard"})
        self.assertFalse(v_default.apply_immediately)
        self.assertFalse(v_default.to_dict()["apply_immediately"])

        v_imm = room_models.RoomVariant.from_dict({"name": "Sofort", "apply_immediately": True})
        self.assertTrue(v_imm.apply_immediately)
        self.assertTrue(v_imm.to_dict()["apply_immediately"])
        self.assertEqual(room_models.RoomVariant.from_dict(v_imm.to_dict()), v_imm)

    def test_variant_apply_immediately_kinderbad_lifecycle(self) -> None:
        cfg = models.Configuration.from_dict(None)
        room = room_models.Room.from_dict(
            {
                "name": "Kinderbad",
                "lights": ["light.kinderbad", "switch.kinderbad_spiegel"],
                "switches": ["event.hue_wall_switch_module_13_button_1"],
                "motion_sensors": ["binary_sensor.kinderbad_bewegung"],
                "motion_targets": {
                    "binary_sensor.kinderbad_bewegung": ["light.kinderbad"]
                },
                "lux_sensor": "sensor.haus_aussen",
            }
        )
        cfg.rooms[room.id] = room
        prof = cfg.profiles["normal"]
        prof.rooms[room.id] = room_models.ModeRoomSettings.from_dict(
            {
                "use_global_motion": False,
                "use_global_brightness": False,
                "use_global_switch": False,
                "use_global_window": False,
                "motion_scene": "scene.kinderbad_farben_natur",
                "behavior": {
                    "motion_enabled": True,
                    "motion_off_minutes": 2.0,
                    "motion_max_lux": 5000.0,
                    "motion_daylight": False,
                    "switch_action": "toggle",
                },
                "switch_overrides": {
                    "event.hue_wall_switch_module_13_button_1": {
                        "enabled": True,
                        "action": "toggle",
                        "relay_action": "off",
                    }
                },
                "variants": [
                    {
                        "name": "Spiegel an",
                        "conditions": [
                            {"entity_id": "switch.kinderbad_spiegel", "state": "on"}
                        ],
                        "light_mode": "scene",
                        "scene": "scene.kinderbad_kuhl_hell",
                        "off_seconds": 1800.0,
                        "apply_immediately": True,
                    }
                ],
            },
            prof.room_defaults,
        )
        h = Harness(cfg)
        h.hass.states.set("light.kinderbad", "off")
        h.hass.states.set("switch.kinderbad_spiegel", "off")
        h.hass.states.set("event.hue_wall_switch_module_13_button_1", "unknown")
        h.hass.states.set("binary_sensor.kinderbad_bewegung", "off")
        h.hass.states.set("sensor.haus_aussen", "100")
        h.hass.states.set(
            "scene.kinderbad_farben_natur", "scening", entity_id=["light.kinderbad"]
        )
        h.hass.states.set("scene.kinderbad_kuhl_hell", "scening", entity_id=["light.kinderbad"])

        async def go():
            # 1. Motion turns on normal scene (mirror untouched).
            await h.change("binary_sensor.kinderbad_bewegung", "on")
            self.assertEqual(h.hass.states.get("switch.kinderbad_spiegel").state, "off")
            self.assertEqual(
                h.hass.services.calls[-1][2]["entity_id"], "scene.kinderbad_farben_natur"
            )
            h.hass.states.set("light.kinderbad", "on")

            # 2. Mirror switches ON -> immediately switches to Kuehl hell, extends timeout to 1800s.
            h.hass.services.calls.clear()
            await h.change("binary_sensor.kinderbad_bewegung", "off")
            await h.change("switch.kinderbad_spiegel", "on")
            self.assertEqual(
                [c for c in h.hass.services.calls if c[0] == "scene"],
                [("scene", "turn_on", {"entity_id": "scene.kinderbad_kuhl_hell"})],
            )
            self.assertEqual(h.hass.states.get("switch.kinderbad_spiegel").state, "on")
            await h.clock.advance(5 * 60)
            self.assertEqual(h.hass.states.get("light.kinderbad").state, "on")

            # 3. Mirror OFF while light is on -> back to Farben der Natur + 2 min off.
            h.hass.services.calls.clear()
            await h.change("switch.kinderbad_spiegel", "off")
            self.assertEqual(
                [c for c in h.hass.services.calls if c[0] == "scene"],
                [("scene", "turn_on", {"entity_id": "scene.kinderbad_farben_natur"})],
            )
            await h.clock.advance(2 * 60 + 1)
            self.assertEqual(h.hass.states.get("light.kinderbad").state, "off")

            # 4. Daytime (lux > max_lux) & light off: mirror ON switches Kuehl hell.
            h.hass.states.set("sensor.haus_aussen", "20000")
            h.hass.services.calls.clear()
            await h.change("switch.kinderbad_spiegel", "on")
            self.assertEqual(
                [c for c in h.hass.services.calls if c[0] == "scene"],
                [("scene", "turn_on", {"entity_id": "scene.kinderbad_kuhl_hell"})],
            )
            h.hass.states.set("light.kinderbad", "on")

            # 5. Wall switch turns light + mirror OFF -> mirror off must NOT turn light on!
            h.hass.services.calls.clear()
            await h.change("event.hue_wall_switch_module_13_button_1", "2026-12-22T10:00:00")
            self.assertEqual(h.hass.states.get("light.kinderbad").state, "off")
            self.assertEqual(h.hass.states.get("switch.kinderbad_spiegel").state, "off")
            h.hass.services.calls.clear()
            old_m, new_m = type("S", (), {"state": "on", "attributes": {}})(), type(
                "S", (), {"state": "off", "attributes": {}}
            )()
            await h.engine.async_handle_state_change("switch.kinderbad_spiegel", old_m, new_m)
            self.assertEqual(h.hass.services.calls, [])
            self.assertEqual(h.hass.states.get("light.kinderbad").state, "off")

            # 6. Externally turned off light -> mirror OFF must NOT turn light back on.
            await h.change("switch.kinderbad_spiegel", "on")
            h.hass.states.set("light.kinderbad", "off")
            h.hass.services.calls.clear()
            await h.change("switch.kinderbad_spiegel", "off")
            self.assertEqual(h.hass.services.calls, [])

            # 7. Unavailable / startup / attribute-only update must NOT trigger variant.
            h.hass.states.set("switch.kinderbad_spiegel", "unavailable")
            h.hass.services.calls.clear()
            await h.change("switch.kinderbad_spiegel", "on")
            self.assertEqual(h.hass.services.calls, [])
            old_a, new_a = h.hass.states.set("switch.kinderbad_spiegel", "on", extra_attr=1)
            await h.engine.async_handle_state_change("switch.kinderbad_spiegel", old_a, new_a)
            self.assertEqual(h.hass.services.calls, [])

        run(go())

    def test_variant_without_apply_immediately_does_not_react_without_motion(self) -> None:
        cfg, room = _config_with_room()
        prof = cfg.profiles["normal"]
        prof.rooms[room.id] = room_models.ModeRoomSettings.from_dict(
            {
                "variants": [
                    {
                        "name": "Im Bett",
                        "conditions": [{"entity_id": "input_boolean.im_bett", "state": "on"}],
                        "light_mode": "color",
                        "rgb_color": [255, 0, 0],
                        "brightness_pct": 10,
                        "off_seconds": 0,
                    }
                ]
            },
            prof.room_defaults,
        )
        h = Harness(cfg)
        h.hass.states.set("input_boolean.im_bett", "off")

        async def go():
            self.assertNotIn("input_boolean.im_bett", h.engine.tracked_entities())
            await h.change("input_boolean.im_bett", "on")
            self.assertEqual(h.hass.services.calls, [])

        run(go())

    def test_variant_apply_immediately_respects_time_window(self) -> None:
        cfg, room = _config_with_room()
        prof = cfg.profiles["normal"]
        prof.rooms[room.id] = room_models.ModeRoomSettings.from_dict(
            {
                "variants": [
                    {
                        "name": "Nacht",
                        "conditions": [{"entity_id": "input_boolean.nacht", "state": "on"}],
                        "light_mode": "color",
                        "rgb_color": [255, 0, 0],
                        "brightness_pct": 10,
                        "motion_time_from": "22:00",
                        "motion_time_to": "06:00",
                        "apply_immediately": True,
                    }
                ]
            },
            prof.room_defaults,
        )
        h = Harness(cfg)
        h.engine._now_hm = lambda: "12:00"
        h.hass.states.set("input_boolean.nacht", "off")

        async def go():
            await h.change("input_boolean.nacht", "on")
            self.assertEqual(h.hass.services.calls, [])
            self.assertIn("außerhalb Zeitfenster", h.engine.room_status(room)["last_event"])

        run(go())

    def test_motion_fixed_brightness_and_color_without_daylight(self) -> None:
        cfg, room = _config_with_room()
        prof = cfg.profiles["normal"]
        prof.room_defaults.motion_daylight = False
        prof.room_defaults.motion_brightness_pct = 65
        prof.room_defaults.motion_kelvin = 2700
        h = Harness(cfg)
        h.hass.states.set("light.kueche", "off", supported_color_modes=["color_temp", "rgb"])

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            data = [
                d for dom, svc, d in h.hass.services.calls if dom == "light" and svc == "turn_on"
            ][-1]
            self.assertEqual(data["brightness_pct"], 65)
            self.assertEqual(data["color_temp_kelvin"], 2700)

            # Room override with RGB wins over global kelvin.
            prof.rooms[room.id] = room_models.ModeRoomSettings.from_dict(
                {
                    "use_global_motion": False,
                    "behavior": {
                        "motion_daylight": False,
                        "motion_brightness_pct": 30,
                        "motion_rgb": [255, 80, 10],
                    },
                },
                prof.room_defaults,
            )
            await h.change("binary_sensor.kueche_bewegung", "off")
            await h.clock.advance(400)
            await h.change("binary_sensor.kueche_bewegung", "on")
            data = [
                d for dom, svc, d in h.hass.services.calls if dom == "light" and svc == "turn_on"
            ][-1]
            self.assertEqual(data["brightness_pct"], 30)
            self.assertEqual(list(data["rgb_color"]), [255, 80, 10])
            self.assertNotIn("color_temp_kelvin", data)

        run(go())

    def test_motion_only_when_dark_ignores_leftover_max_lux(self) -> None:
        cfg, room = _config_with_room(lux_sensor="sensor.kueche_lux")
        prof = cfg.profiles["normal"]
        prof.room_defaults.motion_only_when_dark = True
        prof.room_defaults.motion_max_lux = 100.0
        h = Harness(cfg)
        h.hass.states.set("sun.sun", "below_horizon")
        h.hass.states.set("sensor.kueche_lux", "500")

        async def go():
            await h.change("binary_sensor.kueche_bewegung", "on")
            self.assertEqual(h.hass.states.get("light.kueche").state, "on")

        run(go())
