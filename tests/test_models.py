"""Unit tests for IQLight models and serialization."""

from __future__ import annotations

import unittest

from tests._ha_stub import load_submodule

combined = load_submodule("combined_lights")
const = load_submodule("const")
models = load_submodule("models")


class TestModels(unittest.TestCase):
    def test_slugify_german(self) -> None:
        self.assertEqual(models.slugify_id("Gemütlich & Küche"), "gemuetlich_kueche")
        self.assertEqual(models.slugify_id("Draußen Spaß"), "draussen_spass")
        self.assertEqual(models.slugify_id("   "), "profil")

    def test_normalize_hex_color(self) -> None:
        self.assertEqual(models.normalize_hex_color("#AAbbCC"), "#aabbcc")
        self.assertEqual(models.normalize_hex_color("invalid"), "#3b82f6")

    def test_profile_item_roundtrip_and_clamping(self) -> None:
        item = models.ProfileItem.from_dict(
            {
                "entity_id": "light.wohnzimmer_1",
                "state": "on",
                "brightness": 300,
                "rgb_color": [260, -5, 128],
                "transition": 1.5,
            }
        )
        self.assertEqual(item.brightness, 255)
        self.assertEqual(item.rgb_color, [255, 0, 128])
        restored = models.ProfileItem.from_dict(item.to_dict())
        self.assertEqual(restored.to_dict(), item.to_dict())

    def test_profile_item_rejects_unsupported_domain(self) -> None:
        with self.assertRaises(ValueError):
            models.ProfileItem.from_dict({"entity_id": "climate.wohnzimmer", "state": "on"})

    def test_every_colour_survives_and_wrong_ones_are_refused(self) -> None:
        for key, value in {
            "rgb_color": [1, 2, 3],
            "rgbw_color": [1, 2, 3, 4],
            "rgbww_color": [1, 2, 3, 4, 5],
            "hs_color": [120.0, 50.0],
            "xy_color": [0.3, 0.4],
        }.items():
            with self.subTest(key):
                raw = {"entity_id": "light.a", "state": "on", key: value}
                self.assertEqual(models.ProfileItem.from_dict(raw).to_dict(), raw)
                for wrong in (value[:-1], "rot"):
                    with self.assertRaisesRegex(ValueError, f"{key} für light.a"):
                        models.ProfileItem.from_dict({**raw, key: wrong})

    def test_damaged_stored_values_do_not_stop_loading(self) -> None:
        self.assertIsNone(models.UndoSnapshot.from_dict("kaputt"))
        undo = models.UndoSnapshot.from_dict(
            {"items": [{"entity_id": "climate.a"}, {"entity_id": "light.a"}]}
        )
        self.assertEqual([i.entity_id for i in undo.items], ["light.a"])
        cfg = models.Configuration.from_dict(
            {
                "seed_version": "alt",
                "rooms": {"flur": "kaputt"},
                "light_calibrations": {"light.a": 5, "switch.b": {"brightness_scale": 50}},
            }
        )
        self.assertEqual(cfg.rooms, {})
        self.assertEqual(cfg.light_calibrations, {})
        for raw in ("kaputt", {"name": " "}):
            with self.assertRaises(ValueError):
                models.LightProfile.from_dict(raw)
        self.assertEqual(
            models.LightProfile.from_dict({"name": "A", "icon": "fa:sun"}).icon,
            "mdi:lightbulb-group",
        )

    def test_scene_and_select_state_normalization(self) -> None:
        sc = models.ProfileItem.from_dict({"entity_id": "scene.wohnzimmer_santorini"})
        self.assertEqual(sc.state, "activate")
        sel = models.ProfileItem.from_dict(
            {"entity_id": "select.treppe_2_voreinstellung", "option": "TV_AN"}
        )
        self.assertEqual(sel.state, "option")
        self.assertEqual(sel.option, "TV_AN")

    def test_configuration_ensures_builtins(self) -> None:
        cfg = models.Configuration.from_dict({"profiles": {}})
        self.assertIn(const.NORMAL_PROFILE_ID, cfg.profiles)
        self.assertIn(const.FREE_DESIGN_PROFILE_ID, cfg.profiles)
        self.assertFalse(cfg.profiles[const.NORMAL_PROFILE_ID].lock_automations)
        self.assertTrue(cfg.profiles[const.FREE_DESIGN_PROFILE_ID].lock_automations)
        self.assertFalse(cfg.settings.sync_blockers_enabled)
        self.assertTrue(cfg.settings.enabled)

    def test_global_settings_enabled_roundtrip(self) -> None:
        settings = models.GlobalSettings.from_dict({"enabled": False})
        self.assertFalse(settings.enabled)
        restored = models.GlobalSettings.from_dict(settings.to_dict())
        self.assertFalse(restored.enabled)
        self.assertTrue(models.GlobalSettings.from_dict({}).enabled)
        raw = {"enabled_rooms": ["kueche", "kueche", 3, " flur "]}
        rooms = models.GlobalSettings.from_dict(raw)
        self.assertEqual(rooms.enabled_rooms, ["kueche", "flur"])
        self.assertEqual(
            models.GlobalSettings.from_dict(rooms.to_dict()).enabled_rooms, ["kueche", "flur"]
        )
        self.assertEqual(models.GlobalSettings.from_dict({}).enabled_rooms, [])

    def test_builtin_profiles_never_hold_items(self) -> None:
        stored_item = {"entity_id": "light.wz", "state": "on"}
        cfg = models.Configuration.from_dict(
            {
                "profiles": {
                    "free_design": {"name": "Freies Design", "items": [stored_item]},
                    "normal": {"name": "Normal", "items": [stored_item]},
                }
            }
        )
        self.assertEqual(cfg.profiles[const.FREE_DESIGN_PROFILE_ID].items, [])
        self.assertEqual(cfg.profiles[const.NORMAL_PROFILE_ID].items, [])

    def test_deleted_free_design_stays_deleted(self) -> None:
        # Stored by v0.32.2: seeded long ago, still marked as protected.
        cfg = models.Configuration.from_dict(
            {
                "profiles": {"free_design": {"name": "Freies Design", "builtin": True}},
                "seed_version": const.SEED_VERSION,
            }
        )
        self.assertFalse(cfg.profiles[const.FREE_DESIGN_PROFILE_ID].builtin)
        self.assertTrue(cfg.profiles[const.NORMAL_PROFILE_ID].builtin)
        del cfg.profiles[const.FREE_DESIGN_PROFILE_ID]
        restored = models.Configuration.from_dict(cfg.to_dict())
        self.assertEqual(list(restored.profiles), [const.NORMAL_PROFILE_ID])

    def test_custom_profile_roundtrip(self) -> None:
        prof = models.LightProfile.from_dict(
            {
                "name": "Halloween",
                "icon": "mdi:halloween",
                "color": "#f97316",
                "lock_automations": True,
                "sync_blockers": ["input_boolean.houseparty", "invalid.thing"],
                "repeat_count": 2,
                "items": [
                    {"entity_id": "scene.halloween_susses_oder_saures"},
                    {
                        "entity_id": "select.treppe_2_voreinstellung",
                        "option": "Halloween",
                    },
                ],
            }
        )
        self.assertNotIn("repeat_count", prof.to_dict())
        self.assertEqual(prof.id, "halloween")
        self.assertEqual(prof.sync_blockers, ["input_boolean.houseparty"])
        self.assertEqual(len(prof.items), 2)
        cfg = models.Configuration.from_dict(
            {
                "profiles": {"halloween": prof.to_dict()},
                "settings": models.GlobalSettings(sync_blockers_enabled=False).to_dict(),
            }
        )
        ordered = [p.id for p in cfg.ordered_profiles()]
        self.assertEqual(ordered[0], const.NORMAL_PROFILE_ID)
        self.assertIn("halloween", ordered)

    def test_undo_snapshot_roundtrip(self) -> None:
        snap = models.UndoSnapshot(
            captured_at=1234.5,
            previous_profile_id="normal",
            target_profile_id="party",
            items=[models.ProfileItem(entity_id="light.test", state="off")],
        )
        loaded = models.UndoSnapshot.from_dict(snap.to_dict())
        assert loaded is not None
        self.assertEqual(loaded.previous_profile_id, "normal")
        self.assertEqual(len(loaded.items), 1)

    def test_versions_and_panel_tag_in_sync(self) -> None:
        import json
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent / "custom_components" / "iqlight"
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        version = const.VERSION
        expected_tag = f"iqlight-panel-{version.replace('.', '-')}"
        self.assertEqual(manifest["version"], version)
        self.assertEqual(const.PANEL_WEBCOMPONENT, expected_tag)

        panel_js = (root / "frontend" / "iqlight-panel.js").read_text(encoding="utf-8")
        self.assertIn(f'const FRONTEND_VERSION = "{version}";', panel_js)
        self.assertIn(f'const PANEL_TAG = "{expected_tag}";', panel_js)
        self.assertIn(f"./iqlight-utils.js?v={version}", panel_js)
        self.assertIn(f"./iqlight-combined.js?v={version}", panel_js)
        self.assertIn(f"./iqlight-rooms.js?v={version}", panel_js)

    def test_configuration_combined_lights_roundtrip(self) -> None:
        cfg = models.Configuration.from_dict(
            {
                "combined_lights": {
                    "arbeitsplatte": {
                        "name": "Arbeitsplatte",
                        "warm_entity_id": "light.arbeitsplatte_ww",
                        "cold_entity_id": "light.arbeitsplatte_kw",
                        "min_kelvin": 2700,
                        "max_kelvin": 6500,
                        "area_id": "kuche",
                    },
                    "invalid": {
                        "name": "Kaputt",
                        "warm_entity_id": "light.same",
                        "cold_entity_id": "light.same",
                    },
                }
            }
        )
        self.assertEqual(list(cfg.combined_lights.keys()), ["arbeitsplatte"])
        cl = cfg.combined_lights["arbeitsplatte"]
        self.assertEqual(cl.area_id, "kuche")
        restored = models.Configuration.from_dict(cfg.to_dict())
        self.assertEqual(restored.combined_lights["arbeitsplatte"].to_dict(), cl.to_dict())

    def test_configuration_light_calibrations_and_combined_offset_roundtrip(self) -> None:
        cfg = models.Configuration.from_dict(
            {
                "combined_lights": {
                    "arbeitsplatte": {
                        "name": "Arbeitsplatte",
                        "warm_entity_id": "light.ap_ww",
                        "cold_entity_id": "light.ap_kw",
                        "kelvin_offset": -350,
                        "brightness_scale": 120,
                    },
                    "clamped": {
                        "name": "Clamped",
                        "warm_entity_id": "light.c_ww",
                        "cold_entity_id": "light.c_kw",
                        "kelvin_offset": 9999,
                        "brightness_scale": 5,
                    },
                },
                "light_calibrations": {
                    "light.hue_kueche": {"kelvin_offset": 400, "brightness_scale": 80},
                    "light.identity": {"kelvin_offset": 0, "brightness_scale": 100},
                    "switch.not_a_light": {"kelvin_offset": 200, "brightness_scale": 90},
                },
            }
        )
        cl = cfg.combined_lights["arbeitsplatte"]
        self.assertEqual(cl.calibration.kelvin_offset, -350)
        self.assertEqual(cl.calibration.brightness_scale, 120)
        self.assertEqual(cfg.combined_lights["clamped"].calibration.kelvin_offset, 1500)
        self.assertEqual(cfg.combined_lights["clamped"].calibration.brightness_scale, 25)
        self.assertEqual(list(cfg.light_calibrations.keys()), ["light.hue_kueche"])

        restored = models.Configuration.from_dict(cfg.to_dict())
        self.assertEqual(
            restored.light_calibrations["light.hue_kueche"],
            combined.LightCalibration(kelvin_offset=400, brightness_scale=80),
        )
        self.assertEqual(
            restored.combined_lights["arbeitsplatte"].calibration,
            combined.LightCalibration(kelvin_offset=-350, brightness_scale=120),
        )


if __name__ == "__main__":
    unittest.main()
