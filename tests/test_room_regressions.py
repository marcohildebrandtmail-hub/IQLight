"""Room engine cases found in the project review before v0.28.1."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from tests._ha_stub import load_submodule
from tests.test_rooms import Harness, _config_with_room, models, room_engine, room_models, run

combined = load_submodule("combined_lights")

MOTION = "binary_sensor.kueche_bewegung"
SWITCH = "event.kueche_taster"
LIGHT = "light.kueche"
LED = "switch.kueche_led"


def _settings(cfg, room, **raw):
    prof = cfg.profiles["normal"]
    prof.rooms[room.id] = room_models.ModeRoomSettings.from_dict(raw, prof.room_defaults)
    return prof


def _bed_variant(**extra):
    return {
        "name": "Im Bett",
        "conditions": [{"entity_id": "input_boolean.im_bett", "state": "on"}],
        "lights": [LIGHT],
        "light_mode": "color",
        "rgb_color": [255, 0, 0],
        "brightness_pct": 10,
        "off_seconds": 0,
        **extra,
    }


class LightsGoOffAgainTests(unittest.TestCase):
    def test_variant_starting_while_light_is_on(self) -> None:
        cfg, room = _config_with_room()
        prof = _settings(cfg, room, variants=[_bed_variant()])
        prof.room_defaults.motion_off_minutes = 5.0
        h = Harness(cfg)
        h.hass.states.set("input_boolean.im_bett", "off")

        async def go():
            await h.change(MOTION, "on")
            self.assertEqual(h.hass.states.get(LED).state, "on")
            h.hass.states.set("input_boolean.im_bett", "on")
            await h.change(MOTION, "off")
            for group in h.engine.room_status(room)["groups"]:
                self.assertEqual(group["source"], "motion")
                self.assertIsNotNone(group["off_at"])
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(h.hass.states.get(LIGHT).state, "off")
            self.assertEqual(h.hass.states.get(LED).state, "off")

        run(go())

    def test_variant_ending_while_its_light_is_on(self) -> None:
        cfg, room = _config_with_room()
        _settings(cfg, room, variants=[_bed_variant()])
        h = Harness(cfg)
        h.hass.states.set("input_boolean.im_bett", "on")

        async def go():
            await h.change(MOTION, "on")
            self.assertEqual(h.hass.states.get(LIGHT).state, "on")
            self.assertEqual(h.hass.states.get(LED).state, "off")
            h.hass.states.set("input_boolean.im_bett", "off")
            await h.change(MOTION, "off")
            await h.clock.advance(2)
            self.assertEqual(h.hass.states.get(LIGHT).state, "off")

        run(go())

    def test_variant_applied_at_once_ends_with_its_split_lights(self) -> None:
        cfg, room = _config_with_room()
        prof = _settings(cfg, room, variants=[_bed_variant(apply_immediately=True)])
        prof.room_defaults.motion_off_minutes = 5.0
        h = Harness(cfg)
        h.hass.states.set("input_boolean.im_bett", "off")

        async def go():
            await h.change(MOTION, "on")
            await h.change("input_boolean.im_bett", "on")
            self.assertEqual(h.engine.active_variant(room).name, "Im Bett")
            await h.change("input_boolean.im_bett", "off")
            self.assertEqual(h.hass.states.get(LIGHT).state, "on")
            await h.change(MOTION, "off")
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(h.hass.states.get(LIGHT).state, "off")
            self.assertEqual(h.hass.states.get(LED).state, "off")

        run(go())

    def test_variant_applied_at_once_uses_the_light_of_the_room(self) -> None:
        scene = "scene.kueche_abend"
        cases = {
            "nothing chosen": ({}, None),
            "fixed light": (
                {
                    "base_light": {
                        "enabled": True,
                        "motion": {"mode": "light", "brightness_pct": 40, "kelvin": 3000},
                    }
                },
                102,
            ),
            "scene": ({"motion_scene": scene}, scene),
        }
        for name, (rules, expected) in cases.items():
            with self.subTest(name):
                cfg, room = _config_with_room()
                variant = {"light_mode": "default", "lights": [], "apply_immediately": True}
                prof = _settings(
                    cfg, room, use_global_motion=False, variants=[_bed_variant(**variant)], **rules
                )
                prof.rooms[room.id].behavior.motion_daylight = False
                h = Harness(cfg)
                h.hass.states.set(LIGHT, "off", supported_color_modes=["color_temp"])
                h.hass.states.set(scene, "x", entity_id=[LIGHT])
                h.hass.states.set("input_boolean.im_bett", "off")
                run(h.change("input_boolean.im_bett", "on"))
                calls = h.hass.services.calls
                if expected == scene:
                    self.assertIn(("scene", "turn_on", {"entity_id": scene}), calls)
                    continue
                self.assertEqual(h.hass.states.get(LIGHT).state, "on")
                sent = [d for dom, _s, d in calls if dom == "light"][-1]
                self.assertEqual(sent.get("brightness"), expected)

    def test_hue_scene_of_a_group_made_of_the_lights_of_the_room(self) -> None:
        """Hue scenes only name their Hue group, the room may list the single lamps."""
        scene = "scene.zone_abend"
        for members, fits in (([LIGHT], True), ([LIGHT, "light.flur"], False)):
            with self.subTest(members=members):
                h = Harness(_config_with_room()[0])
                h.hass.states.set(
                    "light.zone", "off", is_hue_group=True, friendly_name="Zone", entity_id=members
                )
                h.hass.states.set(scene, "x", group_name="zone")
                h.hass.states.async_all = lambda states=h.hass.states: list(states._map.values())
                self.assertEqual(h.engine._scene_fits([LIGHT, LED], scene), fits)
                self.assertEqual(h.engine._scene_members(scene), {"light.zone", *members})

    def test_old_group_leaves_light_taken_over_by_the_switch(self) -> None:
        cfg, room = _config_with_room()
        prof = _settings(cfg, room, variants=[_bed_variant()], switch_targets={SWITCH: [LIGHT]})
        prof.room_defaults.motion_off_minutes = 5.0
        prof.room_defaults.switch_action = "on"
        prof.room_defaults.switch_pause_minutes = 0
        h = Harness(cfg)
        h.hass.states.set("input_boolean.im_bett", "off")

        async def go():
            await h.change(MOTION, "on")
            h.hass.states.set("input_boolean.im_bett", "on")
            await h.change(SWITCH, "t1")
            await h.change(MOTION, "off")
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(h.hass.states.get(LIGHT).state, "on")

        run(go())

    def test_restore_without_mode_light_switches_off(self) -> None:
        cfg, room = _config_with_room()
        cfg.profiles["normal"].room_defaults.motion_off_action = "restore"
        cfg.profiles["normal"].room_defaults.motion_off_minutes = 5.0
        h = Harness(cfg)

        async def go():
            await h.change(MOTION, "on")
            await h.change(MOTION, "off")
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(h.hass.states.get(LIGHT).state, "off")

        run(go())


class ModeLightStaysTests(unittest.TestCase):
    def _mode_with_light(self):
        cfg, room = _config_with_room()
        prof = _settings(
            cfg,
            room,
            on_activate="items",
            items=[{"entity_id": LIGHT, "state": "on", "brightness": 80}],
        )
        prof.room_defaults.motion_off_minutes = 5.0
        return cfg, room, prof

    def test_mode_light_survives_a_pause(self) -> None:
        cfg, room, prof = self._mode_with_light()
        h = Harness(cfg)

        async def go():
            await h.engine.async_mode_activated(prof, 0.0)
            h.engine.pause(room, 10)
            await h.clock.advance(10 * 60 + 1)
            await h.clock.advance(60 * 60)
            self.assertEqual(h.hass.states.get(LIGHT).state, "on")

        run(go())

    def test_mode_light_survives_undo(self) -> None:
        cfg, room, prof = self._mode_with_light()
        h = Harness(cfg)
        h.hass.states.set(LIGHT, "on")  # restored from the backup

        async def go():
            await h.engine.async_mode_activated(prof, apply_lights=False)
            await h.change(MOTION, "on")
            await h.change(MOTION, "off")
            await h.clock.advance(60 * 60)
            self.assertEqual(h.hass.states.get(LIGHT).state, "on")

        run(go())


class SwitchingTests(unittest.TestCase):
    def test_closing_a_neutral_window_does_not_switch_the_light_on(self) -> None:
        cfg, _room = _config_with_room()
        prof = cfg.profiles["normal"]
        prof.room_defaults.window_action = "normal"
        prof.room_defaults.switch_action = "toggle"
        prof.room_defaults.switch_pause_minutes = 0
        h = Harness(cfg)

        async def go():
            await h.change(MOTION, "on")
            await h.change("binary_sensor.kueche_fenster", "on")
            await h.change(SWITCH, "t1")
            self.assertEqual(h.hass.states.get(LIGHT).state, "off")
            await h.change("binary_sensor.kueche_fenster", "off")
            self.assertEqual(h.hass.states.get(LIGHT).state, "off")

        run(go())

    def test_letting_go_of_a_zigbee_button_is_no_second_press(self) -> None:
        def press(new):
            idle, state = SimpleNamespace(state=""), SimpleNamespace(state=new)
            return room_engine.is_switch_press("sensor.taster_action", idle, state)

        for action in ("single", "on", "on_press", "1_single", "hold", "brightness_move_up"):
            self.assertTrue(press(action), action)
        for action in (
            "release", "on_hold_release", "on_press_release", "1_long_release",
            "brightness_stop", "on-hold-release", "", "None",
        ):
            self.assertFalse(press(action), action)

    def test_kelvin_calibration_applies_to_the_wall_switch(self) -> None:
        cfg, _room = _config_with_room()
        prof = cfg.profiles["normal"]
        prof.room_defaults.switch_action = "bright"
        prof.room_defaults.switch_brightness_pct = 100
        prof.room_defaults.switch_kelvin = 4000
        cfg.light_calibrations[LIGHT] = combined.LightCalibration(
            kelvin_offset=-300, brightness_scale=50
        )
        h = Harness(cfg)

        async def go():
            await h.change(SWITCH, "t1")
            data = next(d for dom, _s, d in h.hass.services.calls if dom == "light")
            self.assertEqual(data["color_temp_kelvin"], 3700)
            self.assertEqual(data["brightness_pct"], 50)

        run(go())

    def test_variant_colour_switches_the_upstream_relay_and_waits_for_the_light(self) -> None:
        cfg, room = _config_with_room(power_switches=["switch.netzteil"])
        _settings(cfg, room, variants=[_bed_variant()])
        h = Harness(cfg)
        h.hass.states.set("input_boolean.im_bett", "on")
        h.hass.states.set("switch.netzteil", "off")
        h.hass.states.set(LIGHT, "unavailable")

        async def go():
            await h.change(MOTION, "on")
            self.assertEqual(h.hass.states.get("switch.netzteil").state, "on")
            await h.change(LIGHT, "off")
            sent = [d for dom, _s, d in h.hass.services.calls if dom == "light"]
            self.assertEqual(sent[-1]["rgb_color"], [255, 0, 0])

        run(go())

    def test_switch_off_cancels_a_mode_item_still_waiting(self) -> None:
        cfg, _room = _config_with_room()
        cfg.profiles["normal"].room_defaults.switch_action = "off"
        h = Harness(cfg)
        h.hass.states.set(LIGHT, "unavailable")

        async def go():
            await h.engine.delivery.deliver_items(
                "profile", [models.ProfileItem(entity_id=LIGHT, state="on")]
            )
            await h.change(SWITCH, "t1")
            await h.change(LIGHT, "off")
            self.assertEqual(h.hass.states.get(LIGHT).state, "off")

        run(go())

    def test_automation_wanted_by_another_room_stays_on(self) -> None:
        cfg, room = _config_with_room(automations={"automation.lauflicht": []})
        other = room_models.Room.from_dict(
            {"name": "Flur", "automations": {"automation.lauflicht": ["normal"]}}
        )
        cfg.rooms[other.id] = other
        h = Harness(cfg)
        h.hass.states.set("automation.lauflicht", "on")

        async def go():
            await h.engine.async_sync_automations(cfg.profiles["normal"], [room])
            self.assertNotIn(("automation", "turn_off"), h.services())

        run(go())

    def test_edited_variant_delay_reaches_the_running_timer(self) -> None:
        cfg, room = _config_with_room()
        prof = _settings(cfg, room, variants=[_bed_variant(off_seconds=60)])
        prof.room_defaults.motion_off_minutes = 30.0
        h = Harness(cfg)
        h.hass.states.set("input_boolean.im_bett", "on")

        async def go():
            await h.change(MOTION, "on")
            await h.change(MOTION, "off")
            h.engine.rules_changed()
            await h.clock.advance(61)
            self.assertEqual(h.hass.states.get(LIGHT).state, "off")

        run(go())

    def test_stale_dim_warning_does_not_change_a_later_light(self) -> None:
        cfg, room = _config_with_room()
        defaults = cfg.profiles["normal"].room_defaults
        defaults.motion_off_minutes = 5.0
        defaults.motion_dim_before_off = True
        h = Harness(cfg)

        async def go():
            await h.change(MOTION, "on")
            h.hass.states.set(LIGHT, "on", brightness=200)
            await h.change(MOTION, "off")
            await h.clock.advance(5 * 60 + 1)
            self.assertTrue(h.engine.states[room.id].dim_restore)
            h.hass.states.set(LIGHT, "off")  # switched off by app during the warning
            h.hass.states.set(LED, "off")
            await h.change(MOTION, "on")
            self.assertIsNone(h.engine.states[room.id].dim_restore)

        run(go())

    def test_deleted_room_forgets_a_window_still_waiting(self) -> None:
        cfg, room = _config_with_room()
        defaults = cfg.profiles["normal"].room_defaults
        defaults.window_action = "lights_off"
        defaults.window_delay_seconds = 30
        h = Harness(cfg)
        h.hass.states.set(LIGHT, "on")

        async def go():
            await h.change("binary_sensor.kueche_fenster", "on")
            del cfg.rooms[room.id]
            h.engine.forget_room(room.id)
            await h.clock.advance(31)
            self.assertEqual(h.hass.states.get(LIGHT).state, "on")

        run(go())


class VariantLightsTests(unittest.TestCase):
    def test_variant_follows_paired_and_deleted_lights(self) -> None:
        rs = room_models.ModeRoomSettings.from_dict({"variants": [_bed_variant()]})
        rs.replace_lights({LIGHT}, "light.iqlight_kueche")
        self.assertEqual(rs.variants[0].lights, ["light.iqlight_kueche"])
        # Without its last light it must not suddenly switch the whole room.
        rs.replace_lights({"light.iqlight_kueche"})
        self.assertEqual(rs.variants[0].lights, ["light.iqlight_kueche"])


if __name__ == "__main__":
    unittest.main()
