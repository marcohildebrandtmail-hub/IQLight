"""Unit tests for combined CCT lights math, validation, detection and catalog."""

from __future__ import annotations

import unittest
from dataclasses import dataclass
from typing import Any

from tests._ha_stub import load_submodule

combined = load_submodule("combined_lights")
models = load_submodule("models")
snapshot = load_submodule("snapshot")


@dataclass
class FakeArea:
    id: str
    name: str


@dataclass
class FakeDevice:
    id: str
    name: str
    area_id: str | None = None
    name_by_user: str | None = None


@dataclass
class FakeEntityEntry:
    entity_id: str
    platform: str = "shelly"
    area_id: str | None = None
    device_id: str | None = None
    config_entry_id: str | None = None
    unique_id: str | None = None
    name: str | None = None
    disabled_by: str | None = None


@dataclass
class FakeState:
    entity_id: str
    state: str
    attributes: dict[str, Any]


class FakeStates:
    def __init__(self, states: list[FakeState]) -> None:
        self._by_id = {s.entity_id: s for s in states}

    def async_all(self) -> list[FakeState]:
        return list(self._by_id.values())

    def get(self, entity_id: str) -> FakeState | None:
        return self._by_id.get(entity_id)


class FakeRegistry:
    def __init__(self, items: dict[str, Any]) -> None:
        self._items = items
        self.entities = items
        self.devices = items

    def async_get(self, key: str) -> Any:
        return self._items.get(key)

    def async_list_areas(self) -> list[Any]:
        return list(self._items.values())


class FakeHass:
    def __init__(
        self,
        states: list[FakeState],
        ent_entries: list[FakeEntityEntry],
        areas: list[FakeArea] | None = None,
        devices: list[FakeDevice] | None = None,
    ) -> None:
        self.states = FakeStates(states)
        self._ent_reg = FakeRegistry({e.entity_id: e for e in ent_entries})
        self._area_reg = FakeRegistry({a.id: a for a in (areas or [])})
        self._dev_reg = FakeRegistry({d.id: d for d in (devices or [])})


class TestCombinedLights(unittest.TestCase):
    def test_cct_mixing_math_and_roundtrips(self) -> None:
        self.assertEqual(combined.cct_to_channels(0, 4000, 2700, 6500), (0, 0))
        self.assertEqual(combined.cct_to_channels(200, 2700, 2700, 6500), (200, 0))
        self.assertEqual(combined.cct_to_channels(200, 6500, 2700, 6500), (0, 200))
        # Midpoint 4600 K splits evenly
        w, c = combined.cct_to_channels(200, 4600, 2700, 6500)
        self.assertEqual((w, c), (100, 100))
        # Banker's rounding edge case at brightness=1, ratio=0.5 must stay ON
        w1, c1 = combined.cct_to_channels(1, 4600, 2700, 6500)
        self.assertEqual(w1 + c1, 1)

        # Roundtrips back via channels_to_cct
        for target_k in (2700, 4600, 6500):
            wb, cb = combined.cct_to_channels(255, target_k, 2700, 6500)
            is_on, bri, k = combined.channels_to_cct(
                wb > 0, wb, cb > 0, cb, 2700, 6500
            )
            self.assertTrue(is_on)
            self.assertEqual(bri, 255)
            self.assertEqual(k, target_k)

        # Off & clamping when both channels manually set to 255
        self.assertEqual(
            combined.channels_to_cct(False, 100, False, 100),
            (False, None, None),
        )
        is_on, bri, k = combined.channels_to_cct(True, 255, True, 255, 2700, 6500)
        self.assertTrue(is_on)
        self.assertEqual(bri, 255)
        self.assertEqual(k, 4600)

    def test_combined_light_validation(self) -> None:
        with self.assertRaises(ValueError):
            combined.CombinedLight.from_dict(
                {
                    "name": "Gleich",
                    "warm_entity_id": "light.a",
                    "cold_entity_id": "light.a",
                }
            )
        with self.assertRaises(ValueError):
            combined.CombinedLight.from_dict(
                {
                    "name": "Switch",
                    "warm_entity_id": "switch.a",
                    "cold_entity_id": "light.b",
                }
            )
        cl = combined.CombinedLight.from_dict(
            {
                "name": "Test CCT",
                "warm_entity_id": "light.w",
                "cold_entity_id": "light.k",
                "min_kelvin": 3000,
                "max_kelvin": 2900,
            }
        )
        self.assertEqual(cl.min_kelvin, 3000)
        self.assertEqual(cl.max_kelvin, 3100)

    def test_split_channel_role_patterns(self) -> None:
        cases = [
            ("Küchenniesche HW", ("Küchenniesche H", "warm")),
            ("Küchenniesche HK", ("Küchenniesche H", "cold")),
            ("Küchenniesche VW", ("Küchenniesche V", "warm")),
            ("Küchenniesche VK", ("Küchenniesche V", "cold")),
            ("LED HWR Nische O W", ("LED HWR Nische O", "warm")),
            ("LED HWR Nische O K", ("LED HWR Nische O", "cold")),
            ("Sidebourd Wohnzimmer Warm", ("Sidebourd Wohnzimmer", "warm")),
            ("Sidebourd Wohnzimmer Kalt", ("Sidebourd Wohnzimmer", "cold")),
            ("Arbeitsplatte WW", ("Arbeitsplatte", "warm")),
            ("Arbeitsplatte KW", ("Arbeitsplatte", "cold")),
            ("Beet mitte ww", ("Beet mitte", "warm")),
            ("Beet mitte kw", ("Beet mitte", "cold")),
        ]
        for label, expected in cases:
            self.assertEqual(combined._parse_single_text(label)[:2], expected)
        self.assertIsNone(combined._parse_single_text("Light 0"))
        self.assertIsNone(combined._parse_single_text("LED 47"))
        self.assertIsNone(combined._parse_single_text("Duschfach"))

    def test_detect_all_real_shelly_patterns_without_false_positives(self) -> None:
        raw_pairs = [
            # (eid, friendly_name, area, ce, uid, modes)
            ("light.kn_0", "Küchenniesche HW", "kuche", "ce_kueche", "M1-light:0", ["brightness"]),
            ("light.kn_1", "Küchenniesche HK", "kuche", "ce_kueche", "M1-light:1", ["brightness"]),
            ("light.kn_2", "Küchenniesche VW", "kuche", "ce_kueche", "M1-light:2", ["brightness"]),
            ("light.kn_3", "Küchenniesche VK", "kuche", "ce_kueche", "M1-light:3", ["brightness"]),
            ("light.hwr_0", "LED HWR Nische O W", "hwr", "ce_hwr", "M2-light:0", ["brightness"]),
            ("light.hwr_1", "LED HWR Nische O K", "hwr", "ce_hwr", "M2-light:1", ["brightness"]),
            ("light.hwr_2", "LED HWR Decke W", "hwr", "ce_hwr", "M2-light:2", ["brightness"]),
            ("light.hwr_3", "LED HWR Decke K", "hwr", "ce_hwr", "M2-light:3", ["brightness"]),
            ("light.bl_w", "Beet Links W", "draussen", "ce_beet", "M3-light:0", ["brightness"]),
            ("light.bl_k", "Beet Links K", "draussen", "ce_beet", "M3-light:1", ["brightness"]),
            ("light.br_w", "Beet Rechts W", "draussen", "ce_beet", "M3-light:2", ["brightness"]),
            ("light.br_k", "Beet Rechts K", "draussen", "ce_beet", "M3-light:3", ["brightness"]),
            (
                "light.sb_k",
                "Sidebourd Wohnzimmer Kalt",
                "wz",
                "ce_sb",
                "M4-light:0",
                ["brightness"],
            ),
            (
                "light.sb_w",
                "Sidebourd Wohnzimmer Warm",
                "wz",
                "ce_sb",
                "M4-light:2",
                ["brightness"],
            ),
            (
                "light.bu_w",
                "LED Badunterschrank Warm",
                "bad",
                "ce_bad",
                "M5-light:0",
                ["brightness"],
            ),
            (
                "light.bu_k",
                "LED Badunterschrank Kalt",
                "bad",
                "ce_bad",
                "M5-light:2",
                ["brightness"],
            ),
            ("light.ap_w", "Arbeitsplatte WW", "kuche", "ce_ap", "M6-light:2", ["brightness"]),
            ("light.ap_k", "Arbeitsplatte KW", "kuche", "ce_ap", "M6-light:3", ["brightness"]),
            ("light.bm_w", "Beet mitte ww", "draussen", "ce_bm", "M7-light:0", ["brightness"]),
            ("light.bm_k", "Beet mitte kw", "draussen", "ce_bm", "M7-light:1", ["brightness"]),
            ("light.unten_ww", "Unten WW", None, "ce_unten", "M8-light:0", ["brightness"]),
            ("light.unten_kw", "Unten KW", None, "ce_unten", "M8-light:1", ["brightness"]),
            ("light.oben_ww", "Oben WW", None, "ce_unten", "M8-light:2", ["brightness"]),
            ("light.unten_kw_2", "Unten KW", None, "ce_unten", "M8-light:3", ["brightness"]),
            # Non-matching / must NOT produce candidates
            ("light.ap_0", "Light 0", "kuche", "ce_ap", "M6-light:0", ["brightness"]),
            ("light.ap_1", "Light 1", "kuche", "ce_ap", "M6-light:1", ["brightness"]),
            ("light.led_47", "LED 47", None, "ce_misc", "M9-light:3", ["brightness"]),
            ("light.licht_garage", "Licht Garage", "garage", "ce_gar", "M10-light:0", ["onoff"]),
            ("light.duschfach", "Duschfach", "bad", "ce_dusch", "M11-light:0", ["rgbw"]),
        ]
        states = [
            FakeState(eid, "off", {"friendly_name": name, "supported_color_modes": modes})
            for eid, name, _a, _ce, _uid, modes in raw_pairs
        ]
        entries = [
            FakeEntityEntry(eid, platform="shelly", area_id=area, config_entry_id=ce, unique_id=uid)
            for eid, _n, area, ce, uid, _modes in raw_pairs
        ]
        hass = FakeHass(states, entries)
        cands = combined.detect_combined_candidates(hass)
        self.assertEqual(len(cands), 12)
        names = {c["name"] for c in cands}
        expected_names = {
            "Küchenniesche Hinten",
            "Küchenniesche Vorne",
            "LED HWR Nische O",
            "LED HWR Decke",
            "Beet Links",
            "Beet Rechts",
            "Sidebourd Wohnzimmer",
            "LED Badunterschrank",
            "Arbeitsplatte",
            "Beet mitte",
            "Unten",
            "Oben",
        }
        self.assertEqual(names, expected_names)

    def test_catalog_marks_backing_channels_and_snapshot_excludes_them(self) -> None:
        states = [
            FakeState(
                "light.ap_ww",
                "on",
                {
                    "friendly_name": "Arbeitsplatte WW",
                    "brightness": 100,
                    "supported_color_modes": ["brightness"],
                },
            ),
            FakeState(
                "light.ap_kw",
                "on",
                {
                    "friendly_name": "Arbeitsplatte KW",
                    "brightness": 100,
                    "supported_color_modes": ["brightness"],
                },
            ),
            FakeState(
                "light.iqlight_arbeitsplatte",
                "on",
                {
                    "friendly_name": "Arbeitsplatte",
                    "brightness": 200,
                    "color_mode": "color_temp",
                    "color_temp_kelvin": 4600,
                    "supported_color_modes": ["color_temp"],
                    "iqlight_combined_id": "arbeitsplatte",
                },
            ),
        ]
        entries = [
            FakeEntityEntry(
                "light.ap_ww", platform="shelly", area_id="kuche", config_entry_id="ce_ap"
            ),
            FakeEntityEntry(
                "light.ap_kw", platform="shelly", area_id="kuche", config_entry_id="ce_ap"
            ),
            FakeEntityEntry("light.iqlight_arbeitsplatte", platform="iqlight", area_id="kuche"),
        ]
        hass = FakeHass(states, entries, areas=[FakeArea("kuche", "Küche")])
        cl = combined.CombinedLight(
            id="arbeitsplatte",
            name="Arbeitsplatte",
            warm_entity_id="light.ap_ww",
            cold_entity_id="light.ap_kw",
            area_id="kuche",
        )
        cat = snapshot.build_catalog(hass, combined_lights=[cl])
        self.assertEqual(cat["combined_candidates"], [])
        by_eid = {item["entity_id"]: item for item in cat["lights"]}
        self.assertTrue(by_eid["light.ap_ww"]["secondary"])
        self.assertTrue(by_eid["light.ap_ww"]["combined_backing"])
        self.assertTrue(by_eid["light.ap_kw"]["secondary"])
        self.assertEqual(by_eid["light.iqlight_arbeitsplatte"]["kind"], "iqlight_cct")

        items = snapshot.capture_live_items(
            hass,
            exclude_entities={"light.ap_ww", "light.ap_kw"},
        )
        self.assertEqual([i.entity_id for i in items], ["light.iqlight_arbeitsplatte"])

    def test_light_calibration_model_and_clamping(self) -> None:
        ident = combined.LightCalibration()
        self.assertTrue(ident.is_identity())
        self.assertEqual(
            ident.to_dict(),
            {
                "kelvin_offset": 0,
                "brightness_scale": 100,
                "brightness_mode": "percent",
                "brightness_low": 10,
                "brightness_high": 100,
            },
        )

        clamped = combined.LightCalibration.from_dict(
            {"kelvin_offset": 2500, "brightness_scale": 10}
        )
        self.assertEqual(clamped.kelvin_offset, 1500)
        self.assertEqual(clamped.brightness_scale, 25)
        self.assertFalse(clamped.is_identity())

        clamped_neg = combined.LightCalibration.from_dict(
            {"kelvin_offset": -2500, "brightness_scale": 300}
        )
        self.assertEqual(clamped_neg.kelvin_offset, -1500)
        self.assertEqual(clamped_neg.brightness_scale, 200)

    def test_cct_calibration_roundtrips_and_clamping(self) -> None:
        cal = combined.LightCalibration
        # +500 K shift and 50 % brightness scaling
        w, c = combined.cct_to_channels(
            200, 4600, 2700, 6500, cal(kelvin_offset=500, brightness_scale=50)
        )
        self.assertEqual(w + c, 100)
        self.assertGreater(c, w)
        is_on, bri, k = combined.channels_to_cct(
            w > 0, w, c > 0, c, 2700, 6500, cal(kelvin_offset=500, brightness_scale=50)
        )
        self.assertTrue(is_on)
        self.assertEqual(bri, 200)
        self.assertLessEqual(abs(k - 4600), 15)

        # -500 K shift and 150 % brightness scaling
        w2, c2 = combined.cct_to_channels(
            100, 4600, 2700, 6500, cal(kelvin_offset=-500, brightness_scale=150)
        )
        self.assertEqual(w2 + c2, 150)
        self.assertGreater(w2, c2)
        is_on2, bri2, k2 = combined.channels_to_cct(
            w2 > 0, w2, c2 > 0, c2, 2700, 6500, cal(kelvin_offset=-500, brightness_scale=150)
        )
        self.assertTrue(is_on2)
        self.assertEqual(bri2, 100)
        self.assertLessEqual(abs(k2 - 4600), 15)

        # High brightness + 150 % clamps PWM sum to 255; kelvin offset clamps to range
        wc, cc = combined.cct_to_channels(
            200, 6400, 2700, 6500, cal(kelvin_offset=500, brightness_scale=150)
        )
        self.assertEqual((wc, cc), (0, 255))

    def test_calibrate_profile_item_immutable_and_skips(self) -> None:
        item = models.ProfileItem(
            entity_id="light.shelly_cct",
            state="on",
            brightness=200,
            color_temp_kelvin=5000,
        )
        cal = combined.LightCalibration(kelvin_offset=-400, brightness_scale=75)
        out = combined.calibrate_profile_item(item, cal)
        self.assertIsNot(out, item)
        self.assertEqual(out.brightness, 150)
        self.assertEqual(out.color_temp_kelvin, 4600)
        # Original item must never be mutated
        self.assertEqual(item.brightness, 200)
        self.assertEqual(item.color_temp_kelvin, 5000)

        # Skip cases: None, identity, off, non-light
        self.assertIs(combined.calibrate_profile_item(item, None), item)
        self.assertIs(combined.calibrate_profile_item(item, combined.LightCalibration()), item)
        off_item = models.ProfileItem(entity_id="light.a", state="off")
        self.assertIs(combined.calibrate_profile_item(off_item, cal), off_item)
        sw_item = models.ProfileItem(entity_id="switch.a", state="on")
        self.assertIs(combined.calibrate_profile_item(sw_item, cal), sw_item)


if __name__ == "__main__":
    unittest.main()
