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
        self._dev_reg = types.SimpleNamespace(async_get=lambda k: None, devices=[])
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

    def test_engine_applies_every_kind_and_blockers_are_opt_in(self) -> None:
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

        for item in items:
            self.assertEqual(asyncio.run(engine.apply_item(hass, item, 0)), (True, None))
        domains = [c[0] for c in hass.services.calls]
        self.assertEqual(domains, ["light", "select", "scene", "switch"])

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

    def test_engine_says_why_an_item_was_not_applied(self) -> None:
        hass = FakeHass(
            [
                FakeState("light.weg", "unavailable"),
                FakeState("light.kaputt", "on"),
                FakeState("select.leer", "a"),
                FakeState("switch.a", "on"),
            ]
        )

        def apply(**raw: Any) -> tuple[bool, str | None]:
            return asyncio.run(engine.apply_item(hass, models.ProfileItem(**raw), 0))

        self.assertEqual(apply(entity_id="light.x"), (False, "Entität nicht gefunden: light.x"))
        self.assertEqual(
            apply(entity_id="light.weg"), (False, "Entität nicht erreichbar: light.weg")
        )
        self.assertEqual(apply(entity_id="select.leer", state="option"), (False, None))
        self.assertEqual(apply(entity_id="switch.a", state="off"), (True, None))
        self.assertEqual(hass.services.calls[-1][:2], ("switch", "turn_off"))

        async def broken(*_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("Funkstille")

        hass.services.async_call = broken
        self.assertEqual(apply(entity_id="light.kaputt"), (False, "light.kaputt: Funkstille"))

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

        asyncio.run(engine.apply_item(hass, roundtrip, 0))
        self.assertEqual(
            hass.services.calls[-1],
            (
                "light",
                "turn_on",
                {"entity_id": "light.led_band", "brightness": 120, "rgbw_color": [255, 0, 0, 90]},
            ),
        )

    def test_build_catalog_detects_kinds_groups_and_secondary(self) -> None:
        @dataclass
        class _RegEntry:
            area_id: str | None
            device_id: str | None = None
            platform: str | None = None

        hass = FakeHass(
            [
                FakeState("light.hue_grp", "on", {
                    "is_hue_group": True,
                    "friendly_name": "Küche",
                    "entity_id": {"light.hue_two", "light.hue_one"},  # Hue sends a set
                }),
                FakeState("light.hue_one", "on", {"friendly_name": "Spot"}),
                FakeState("light.wled_strip", "on", {"effect_list": ["Solid", "Rainbow"]}),
                FakeState("light.shelly_led", "on", {"friendly_name": "Shelly Strip"}),
                FakeState("light.matter_bulb", "on", {"friendly_name": "Matter"}),
                FakeState("light.ha_grp", "on", {"entity_id": ["light.a"]}),
                FakeState(
                    "select.wled_strip_voreinstellung",
                    "Party",
                    {"options": ["Party", "Aus"]},
                ),
                FakeState("switch.kaffeemaschine", "off", {"friendly_name": "Kaffee"}),
                FakeState(
                    "binary_sensor.motionsensor_gruppe_wz",
                    "off",
                    {"friendly_name": "MotionSensor Gruppe WZ"},
                ),
                FakeState(
                    "binary_sensor.fensterkontakt_alle",
                    "off",
                    {"friendly_name": "Fensterkontakt Alle"},
                ),
                FakeState(
                    "event.backup_auto",
                    "2026-12-19",
                    {"event_types": ["completed", "failed", "in_progress"]},
                ),
                FakeState(
                    "event.hue_wall_switch_1",
                    "2026-12-19",
                    {"event_types": ["initial_press", "short_release"]},
                ),
                FakeState("scene.iqlight_naturliches_licht_kuche", "2026-12-19"),
                FakeState("scene.kueche_abend", "2026-12-19", {"group_name": "Küche"}),
            ]
        )
        reg = {
            "light.hue_grp": _RegEntry("kueche", platform="hue"),
            "light.hue_one": _RegEntry("kueche", platform="hue"),
            "light.wled_strip": _RegEntry("kueche", platform="wled"),
            "light.shelly_led": _RegEntry("kueche", platform="shelly"),
            "light.matter_bulb": _RegEntry("kueche", platform="matter"),
            "light.ha_grp": _RegEntry("kueche", platform="group"),
            "select.wled_strip_voreinstellung": _RegEntry("kueche", platform="wled"),
            "binary_sensor.fensterkontakt_alle": _RegEntry("kueche", platform="zwave_js"),
            "scene.iqlight_naturliches_licht_kuche": _RegEntry(None, platform="iqlight"),
        }
        hass._ent_reg = types.SimpleNamespace(async_get=lambda k: reg.get(k))

        cat = snapshot.build_catalog(hass)
        kinds = {x["entity_id"]: x["kind"] for x in cat["lights"]}
        self.assertEqual(kinds["light.hue_grp"], "hue_group")
        self.assertEqual(kinds["light.hue_one"], "hue")
        self.assertEqual(kinds["light.wled_strip"], "wled")
        self.assertEqual(kinds["light.shelly_led"], "shelly")
        self.assertEqual(kinds["light.matter_bulb"], "matter")
        self.assertEqual(kinds["light.ha_grp"], "group")
        self.assertEqual(cat["presets"][0]["kind"], "wled_preset")
        self.assertTrue(cat["switches"][0]["secondary"])
        self.assertIn(
            "binary_sensor.motionsensor_gruppe_wz", [m["entity_id"] for m in cat["motion"]]
        )
        self.assertIn(
            "binary_sensor.fensterkontakt_alle", [w["entity_id"] for w in cat["windows"]]
        )
        btn_map = {b["entity_id"]: b for b in cat["buttons"]}
        self.assertTrue(btn_map["event.backup_auto"].get("secondary"))
        self.assertFalse(btn_map["event.hue_wall_switch_1"].get("secondary"))
        # Our own scenes are not offered inside IQLight.
        self.assertEqual([s["entity_id"] for s in cat["scenes"]], ["scene.kueche_abend"])
        self.assertEqual(cat["scenes"][0]["group_name"], "Küche")
        # What a group or scene consists of; Hue scenes do not say it.
        self.assertEqual(cat["scenes"][0]["members"], [])
        members = {x["entity_id"]: x["members"] for x in cat["lights"] if x["members"]}
        self.assertEqual(members, {
            "light.ha_grp": ["light.a"],
            "light.hue_grp": ["light.hue_one", "light.hue_two"],
        })
        windows = {w["entity_id"]: w for w in cat["windows"]}
        self.assertEqual(windows["binary_sensor.fensterkontakt_alle"]["platform"], "zwave_js")
        # Without a loaded integration the platform is prettified as fallback.
        self.assertEqual(windows["binary_sensor.fensterkontakt_alle"]["integration"], "Zwave Js")
        integrations = {x["entity_id"]: x["integration"] for x in cat["lights"]}
        self.assertEqual(integrations["light.hue_one"], "Hue")


if __name__ == "__main__":
    unittest.main()


class TestExplicitNoFade(unittest.TestCase):
    def test_explicit_zero_transition_is_sent(self) -> None:
        """'Ohne Fade' must send transition 0, or Shelly dimmers use their own fade."""
        hass = FakeHass([FakeState("light.shelly", "off", {})])
        on = models.ProfileItem(entity_id="light.shelly", state="on", transition=0.0)
        off = models.ProfileItem(entity_id="light.shelly", state="off", transition=0.0)
        asyncio.run(engine.apply_item(hass, on, 1.0))
        asyncio.run(engine.apply_item(hass, off, 1.0))
        self.assertEqual(hass.services.calls[0][2]["transition"], 0.0)
        self.assertEqual(hass.services.calls[1][2]["transition"], 0.0)

    def test_zero_default_transition_is_left_out(self) -> None:
        hass = FakeHass([FakeState("light.shelly", "off", {})])
        item = models.ProfileItem(entity_id="light.shelly", state="on")
        asyncio.run(engine.apply_item(hass, item, 0))
        self.assertNotIn("transition", hass.services.calls[0][2])
