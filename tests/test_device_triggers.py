"""Unit tests for Home Assistant device-trigger switches in IQLight."""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from tests._ha_stub import load_submodule

load_submodule("const")
dt = load_submodule("device_triggers")
room_models = load_submodule("room_models")
models = load_submodule("models")
load_submodule("engine")
room_engine = load_submodule("room_engine")

from homeassistant.core import State as FakeState  # noqa: E402


class _FakeStates:
    def __init__(self) -> None:
        self._map: dict[str, FakeState] = {}

    def get(self, eid: str) -> FakeState | None:
        return self._map.get(eid)

    def set(self, eid: str, state: str, **attrs: Any) -> tuple[FakeState | None, FakeState]:
        old = self._map.get(eid)
        new = FakeState(eid, state, attrs)
        self._map[eid] = new
        return old, new


class _FakeServices:
    def __init__(self, states: _FakeStates) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self._states = states

    async def async_call(
        self, domain: str, service: str, data: dict[str, Any], blocking: bool = False
    ) -> None:
        self.calls.append((domain, service, dict(data)))
        if domain == "light" and service in ("turn_on", "turn_off"):
            ids = data["entity_id"]
            for eid in ids if isinstance(ids, list) else [ids]:
                self._states.set(eid, "on" if service == "turn_on" else "off")


class _FakeHass:
    def __init__(self) -> None:
        self.states = _FakeStates()
        self.services = _FakeServices(self.states)


class TestDeviceTriggers(unittest.TestCase):
    def test_encode_and_parse_roundtrip_and_safe_chars(self) -> None:
        cases = [
            ("mqtt", "b0eb94aa21d9a68a8099fb9fd302f966", "action", "single_up", "single_up"),
            ("mqtt", "dd2d1c0bad03d8e17291aa7128a1a270", "action", "1_single", "1_single"),
            ("hue", "abc123", "initial_press", 1, 1),
            (
                "zwave_js",
                "zw1",
                "event.value_notification.central_scene",
                "Endpoint 0 Scene 001",
                "Endpoint 0 Scene 001",
            ),
        ]
        for dom, dev, ttype, sub, exp_sub in cases:
            tid = dt.encode_device_trigger(dom, dev, ttype, sub)
            self.assertTrue(tid.startswith("device_trigger."))
            self.assertNotIn("|", tid)
            self.assertNotIn("~", tid)
            self.assertTrue(dt.is_device_trigger_id(tid))
            parsed = dt.parse_device_trigger(tid)
            self.assertEqual(
                parsed,
                {
                    "platform": "device",
                    "domain": dom,
                    "device_id": dev,
                    "type": ttype,
                    "subtype": exp_sub,
                },
            )

        self.assertIsNone(dt.parse_device_trigger("event.hue_button_1"))
        self.assertIsNone(dt.parse_device_trigger("device_trigger.broken"))
        self.assertIsNone(dt.parse_device_trigger("device_trigger.mqtt::action:single_up"))
        with self.assertRaises(ValueError):
            dt.encode_device_trigger("", "dev", "action", "single_up")

    def test_parse_device_trigger_input_yaml_and_errors(self) -> None:
        marco_yaml = """
        device_id: b0eb94aa21d9a68a8099fb9fd302f966
        domain: mqtt
        id: single_up
        metadata: {}
        subtype: single_up
        trigger: device
        type: action
        """
        tid = dt.parse_device_trigger_input(marco_yaml)
        self.assertEqual(
            tid,
            "device_trigger.mqtt:b0eb94aa21d9a68a8099fb9fd302f966:action:single_up",
        )
        list_yaml = """
        - platform: device
          domain: mqtt
          device_id: dd2d1c0bad03d8e17291aa7128a1a270
          type: action
          subtype: 1_single
        """
        self.assertEqual(
            dt.parse_device_trigger_input(list_yaml),
            "device_trigger.mqtt:dd2d1c0bad03d8e17291aa7128a1a270:action:1_single",
        )
        with self.assertRaises(ValueError):
            dt.parse_device_trigger_input("domain: mqtt\ntype: action\n")

    def test_classify_device_trigger(self) -> None:
        self.assertEqual(
            dt.classify_device_trigger(
                {"platform": "device", "domain": "mqtt", "device_id": "d1", "type": "action",
                 "subtype": "single_up"}
            ),
            (True, False),
        )
        self.assertEqual(
            dt.classify_device_trigger(
                {"platform": "device", "domain": "mqtt", "device_id": "d1", "type": "action",
                 "subtype": "1_single"}
            ),
            (True, False),
        )
        self.assertEqual(
            dt.classify_device_trigger(
                {"platform": "device", "domain": "mqtt", "device_id": "d1", "type": "action",
                 "subtype": "release_down"}
            ),
            (True, True),
        )
        self.assertEqual(
            dt.classify_device_trigger(
                {"platform": "device", "domain": "mqtt", "device_id": "d1", "type": "action",
                 "subtype": "vibration"}
            ),
            (True, True),
        )
        self.assertEqual(
            dt.classify_device_trigger(
                {"platform": "device", "domain": "bambu_lab", "device_id": "p1",
                 "type": "event_print_started"}
            ),
            (False, False),
        )
        self.assertEqual(
            dt.classify_device_trigger(
                {"platform": "device", "domain": "sensor", "device_id": "d1",
                 "type": "battery_level"}
            ),
            (False, False),
        )
        self.assertEqual(
            dt.classify_device_trigger(
                {"platform": "device", "domain": "switch", "device_id": "d1",
                 "entity_id": "e1", "type": "turned_on"}
            ),
            (False, False),
        )
        self.assertEqual(
            dt.classify_device_trigger(
                {"platform": "device", "domain": "zwave_js", "device_id": "z1",
                 "type": "zwave_js.value_updated.value"}
            ),
            (False, False),
        )
        self.assertEqual(
            dt.classify_device_trigger(
                {"platform": "device", "domain": "zwave_js", "device_id": "z1",
                 "type": "event.value_notification.central_scene", "subtype": "Endpoint 0"}
            ),
            (True, True),
        )

    def test_room_models_and_engine_dispatch_device_triggers(self) -> None:
        tid_up = dt.encode_device_trigger("mqtt", "aq1", "action", "single_up")
        tid_down = dt.encode_device_trigger("mqtt", "aq1", "action", "single_down")

        cfg = models.Configuration.from_dict(None)
        room = room_models.Room.from_dict(
            {
                "name": "Gäste WC",
                "lights": ["light.gwc_decke", "light.gwc_wand"],
                "switches": [tid_up, tid_down, "device_trigger.broken"],
                "switch_targets": {tid_up: ["light.gwc_decke"], tid_down: ["light.gwc_decke"]},
            }
        )
        self.assertEqual(room.switches, [tid_up, tid_down])
        cfg.rooms[room.id] = room
        cfg.profiles["normal"].rooms[room.id] = room_models.ModeRoomSettings.from_dict(
            {
                "use_global_switch": False,
                "switch_overrides": {
                    tid_up: {"action": "bright", "brightness_pct": 100},
                    tid_down: {"action": "off", "pause_minutes": 0},
                },
            }
        )
        # Roundtrip preserves device_trigger switches, targets and overrides
        restored = models.Configuration.from_dict(cfg.to_dict())
        self.assertEqual(restored.rooms[room.id].switches, [tid_up, tid_down])
        self.assertIn(tid_down, restored.profiles["normal"].rooms[room.id].switch_overrides)

        hass = _FakeHass()
        hass.states.set("light.gwc_decke", "off")
        hass.states.set("light.gwc_wand", "off")
        engine = room_engine.RoomEngine(
            hass,
            lambda: restored,
            lambda: restored.profiles["normal"],
            call_later=lambda _delay, _work: lambda: None,
        )
        self.assertEqual(engine.tracked_entities(), [])
        self.assertEqual(engine.tracked_device_triggers(), sorted([tid_up, tid_down]))

        async def go() -> None:
            await engine.async_device_trigger_fired(tid_up)
            self.assertEqual(hass.states.get("light.gwc_decke").state, "on")
            self.assertEqual(hass.states.get("light.gwc_wand").state, "off")
            await engine.async_device_trigger_fired(tid_down)
            self.assertEqual(hass.states.get("light.gwc_decke").state, "off")

        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
