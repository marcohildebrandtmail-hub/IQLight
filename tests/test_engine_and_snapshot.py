"""Async tests for IQLight engine and snapshot logic with lightweight HA stubs."""

from __future__ import annotations

import asyncio
import types
import unittest
from dataclasses import dataclass
from typing import Any

from tests._ha_stub import load_submodule

load_submodule("const")
models = load_submodule("models")
engine = load_submodule("engine")
snapshot = load_submodule("snapshot")

from homeassistant.core import State as FakeState  # noqa: E402


class FakeStates:
    def __init__(self, items: list[FakeState]) -> None:
        self._map = {s.entity_id: s for s in items}

    def get(self, eid: str) -> FakeState | None:
        return self._map.get(eid)

    def async_all(self) -> list[FakeState]:
        return list(self._map.values())


class FakeServices:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def async_call(
        self, domain: str, service: str, data: dict[str, Any], blocking: bool = False
    ) -> None:
        self.calls.append((domain, service, dict(data)))


class FakeHass:
    def __init__(self, states: list[FakeState], ent_areas: dict[str, str] | None = None) -> None:
        self.states = FakeStates(states)
        self.services = FakeServices()

        @dataclass
        class _Entry:
            area_id: str | None
            device_id: str | None = None

        @dataclass
        class _Area:
            id: str
            name: str

        ent_map = {eid: _Entry(area_id=aid) for eid, aid in (ent_areas or {}).items()}
        area_map = {aid: _Area(id=aid, name=aid.title()) for aid in set((ent_areas or {}).values())}
        self._ent_reg = types.SimpleNamespace(async_get=lambda k: ent_map.get(k))
        self._dev_reg = types.SimpleNamespace(async_get=lambda k: None)
        self._area_reg = types.SimpleNamespace(async_list_areas=lambda: list(area_map.values()))


class TestEngineAndSnapshot(unittest.TestCase):
    def test_capture_live_items_filters_groups_and_areas(self) -> None:
        hass = FakeHass(
            [
                FakeState(
                    "light.wz_spot",
                    "on",
                    {
                        "friendly_name": "WZ Spot",
                        "color_mode": "color_temp",
                        "brightness": 180,
                        "color_temp_kelvin": 2700,
                    },
                ),
                FakeState(
                    "light.wz_gruppe",
                    "on",
                    {
                        "friendly_name": "Wohnzimmer",
                        "is_hue_group": True,
                    },
                ),
                FakeState("light.flur_aus", "off", {"friendly_name": "Flur"}),
                FakeState(
                    "select.treppe_2_voreinstellung",
                    "TV_AN",
                    {"friendly_name": "Treppe-2 Voreinstellung", "options": ["TV_AN", "On0"]},
                ),
            ],
            ent_areas={
                "light.wz_spot": "wohnzimmer",
                "light.wz_gruppe": "wohnzimmer",
                "light.flur_aus": "flur",
                "select.treppe_2_voreinstellung": "flur",
            },
        )
        items = snapshot.capture_live_items(
            hass, areas=["wohnzimmer"], include_off=False, include_presets=True
        )
        self.assertEqual([i.entity_id for i in items], ["light.wz_spot"])
        self.assertEqual(items[0].brightness, 180)
        self.assertEqual(items[0].color_temp_kelvin, 2700)

        all_items = snapshot.capture_live_items(hass, include_off=True, include_presets=True)
        eids = [i.entity_id for i in all_items]
        self.assertIn("light.flur_aus", eids)
        self.assertIn("select.treppe_2_voreinstellung", eids)
        self.assertNotIn("light.wz_gruppe", eids)

    def test_engine_staged_order_and_blocker_opt_in(self) -> None:
        hass = FakeHass(
            [
                FakeState("switch.pergola", "off"),
                FakeState("scene.terrasse_schleierkraut", "2026-12-19"),
                FakeState("select.treppe_2_voreinstellung", "On0"),
                FakeState("light.pergola_licht", "off"),
                FakeState("input_boolean.houseparty", "off"),
            ]
        )
        items = [
            models.ProfileItem(entity_id="light.pergola_licht", state="on", brightness=26),
            models.ProfileItem(
                entity_id="select.treppe_2_voreinstellung", state="option", option="TV_AN"
            ),
            models.ProfileItem(entity_id="scene.terrasse_schleierkraut", state="activate"),
            models.ProfileItem(entity_id="switch.pergola", state="on"),
        ]

        res = asyncio.run(
            engine.apply_items(hass, "party", items, transition=0, switch_settle_seconds=0)
        )
        self.assertEqual(res.applied, 4)
        self.assertEqual(res.errors, [])
        domains = [c[0] for c in hass.services.calls]
        self.assertEqual(domains, ["switch", "scene", "select", "light"])

        prof = models.LightProfile(
            id="party",
            name="Party",
            lock_automations=True,
            sync_blockers=["input_boolean.houseparty"],
        )
        errs_off = asyncio.run(
            engine.sync_external_blockers(
                hass, prof, models.GlobalSettings(sync_blockers_enabled=False)
            )
        )
        self.assertEqual(errs_off, [])
        self.assertFalse(any(c[0] == "input_boolean" for c in hass.services.calls))

        errs_on = asyncio.run(
            engine.sync_external_blockers(
                hass, prof, models.GlobalSettings(sync_blockers_enabled=True)
            )
        )
        self.assertEqual(errs_on, [])
        self.assertIn(
            ("input_boolean", "turn_on", {"entity_id": "input_boolean.houseparty"}),
            hass.services.calls,
        )

    def test_affected_entities_expands_scene_members_for_undo(self) -> None:
        hass = FakeHass(
            [
                FakeState(
                    "scene.terrasse",
                    "2026-12-19",
                    {"entity_id": ["light.terrasse_1", "switch.pergola", "light.spot"]},
                ),
                FakeState("light.spot", "on"),
            ]
        )
        items = [
            models.ProfileItem(entity_id="light.spot", state="on"),
            models.ProfileItem(entity_id="scene.terrasse", state="activate"),
            models.ProfileItem(entity_id="scene.unbekannt", state="activate"),
        ]
        self.assertEqual(
            snapshot.affected_entities(hass, items),
            ["light.spot", "light.terrasse_1", "switch.pergola"],
        )

    def test_rgbw_light_keeps_white_channel(self) -> None:
        hass = FakeHass(
            [
                FakeState(
                    "light.led_band",
                    "on",
                    {
                        "color_mode": "rgbw",
                        "brightness": 120,
                        "rgb_color": [255, 120, 80],
                        "rgbw_color": [255, 0, 0, 90],
                    },
                ),
            ]
        )
        items = snapshot.capture_live_items(hass, entities=["light.led_band"])
        self.assertEqual(items[0].rgbw_color, [255, 0, 0, 90])
        self.assertIsNone(items[0].rgb_color)

        roundtrip = models.ProfileItem.from_dict(items[0].to_dict())
        self.assertEqual(roundtrip.rgbw_color, [255, 0, 0, 90])

        asyncio.run(engine.apply_items(hass, "p", [roundtrip], transition=0))
        self.assertEqual(
            hass.services.calls[-1],
            (
                "light",
                "turn_on",
                {"entity_id": "light.led_band", "brightness": 120, "rgbw_color": [255, 0, 0, 90]},
            ),
        )


if __name__ == "__main__":
    unittest.main()
