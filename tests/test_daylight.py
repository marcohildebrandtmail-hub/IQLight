"""Tests for the Tagesverlauf (day plan) and its use by the room engine."""

from __future__ import annotations

import unittest
from datetime import UTC

from tests._ha_stub import load_submodule
from tests.test_rooms import Harness, _config_with_room

daylight = load_submodule("daylight")
combined = load_submodule("combined_lights")
models = load_submodule("models")


def _hm(text: str) -> int:
    return daylight.parse_hm(text)


class PlanTests(unittest.TestCase):
    def test_default_plan_winter_day(self) -> None:
        plan = daylight.DaylightPlan()
        sunrise, sunset = _hm("08:20"), _hm("16:07")
        starts = {p.id: daylight.format_hm(m) for m, p in plan.schedule(sunrise, sunset)}
        self.assertEqual(starts["nachmittag"], "16:11")  # sunset + 4
        self.assertEqual(starts["abend"], "20:00")  # max(20:00, sunset + 34)
        cur, _s, nxt, nxt_start = plan.active(_hm("12:00"), sunrise, sunset)
        self.assertEqual((cur.id, nxt.id, nxt_start), ("tag", "nachmittag", _hm("16:11")))
        # Before 06:00 the night phase (started at 00:00) is active.
        self.assertEqual(plan.active(_hm("05:59"), sunrise, sunset)[0].id, "nacht")
        self.assertEqual(plan.active(_hm("23:30"), sunrise, sunset)[0].id, "spaetabend")

    def test_summer_sunset_pushes_evening_later(self) -> None:
        plan = daylight.DaylightPlan()
        starts = {p.id: m for m, p in plan.schedule(_hm("05:00"), _hm("21:40"))}
        self.assertEqual(daylight.format_hm(starts["abend"]), "22:14")

    def test_unknown_sun_falls_back_to_time_and_entity_start(self) -> None:
        plan = daylight.DaylightPlan.from_dict(
            {
                "phases": [
                    {"name": "Morgens", "start_type": "entity",
                     "entity_id": "input_datetime.morgens", "time": "06:00"},
                    {"name": "Abend", "start_type": "sunset", "time": "18:00",
                     "offset_minutes": 10},
                ]
            }
        )
        sched = plan.schedule(None, None, {"input_datetime.morgens": "06:45:00"})
        self.assertEqual([(daylight.format_hm(m), p.id) for m, p in sched],
                         [("06:45", "morgens"), ("18:00", "abend")])
        self.assertEqual(plan.active(_hm("03:00"), None, None)[0].id, "abend")

    def test_plan_roundtrip_and_validation(self) -> None:
        plan = daylight.DaylightPlan.from_dict(
            {"phases": [{"name": "A", "brightness_pct": 500, "kelvin": 99, "time": "25:00"},
                        {"name": "A"}], "follow": False}
        )
        self.assertEqual([p.id for p in plan.phases], ["a", "a_2"])
        self.assertEqual((plan.phases[0].brightness_pct, plan.phases[0].kelvin), (100, 1500))
        self.assertEqual(plan.phases[0].time, "00:00")
        again = daylight.DaylightPlan.from_dict(plan.to_dict())
        self.assertEqual(again.to_dict(), plan.to_dict())
        self.assertFalse(again.follow)
        self.assertEqual(len(daylight.DaylightPlan.from_dict({"phases": []}).phases), 6)

    def test_room_settings_keep_daylight_tweaks(self) -> None:
        cfg = models.Configuration.from_dict(None)
        cfg.profiles["normal"].room_defaults.motion_daylight = True
        raw = {
            "use_global_motion": True,
            "daylight_scale": 50,
            "daylight_phases": {"tag": {"kelvin": 5000, "scene": "scene.x"}, "abend": {}},
        }
        settings = models.ModeRoomSettings.from_dict(raw)
        self.assertEqual(settings.daylight_scale, 50)
        self.assertEqual(list(settings.daylight_phases), ["tag"])
        cfg.profiles["normal"].rooms["r"] = settings
        self.assertTrue(cfg.profiles["normal"].room_behavior("r").motion_daylight)
        data = models.Configuration.from_dict(cfg.to_dict())
        self.assertEqual(data.profiles["normal"].rooms["r"].daylight_phases["tag"].kelvin, 5000)
        self.assertEqual(len(data.daylight.phases), 6)


class CurveTests(unittest.TestCase):
    def test_solar_elevation_berlin(self) -> None:
        from datetime import datetime

        winter = daylight.max_solar_elevation(52.52, 13.40, datetime(2026, 12, 21, tzinfo=UTC))
        summer = daylight.max_solar_elevation(52.52, 13.40, datetime(2026, 6, 21, tzinfo=UTC))
        self.assertAlmostEqual(winter, 14.0, delta=1.0)
        self.assertAlmostEqual(summer, 61.0, delta=1.0)
        night = daylight.solar_elevation(52.52, 13.40, datetime(2026, 12, 21, 23, tzinfo=UTC))
        self.assertLess(night, 0)
        self.assertEqual(daylight.sun_factor(-3, winter), 0.0)
        self.assertEqual(daylight.sun_factor(winter, winter), 1.0)

    def test_sun_phase_follows_sun_height(self) -> None:
        tag = daylight.DaylightPlan().phase("tag")
        self.assertEqual(tag.source, "sun")
        self.assertEqual(daylight.phase_light_values(tag, None, 100, 1.0), (100, 4600))
        self.assertEqual(daylight.phase_light_values(tag, None, 100, 0.0), (80, 3100))
        bri, kelvin = daylight.phase_light_values(tag, None, 100, 0.5)
        self.assertEqual(bri, 90)
        self.assertTrue(3100 < kelvin < 4600)

    def test_glide_between_fixed_phases_and_night_holds(self) -> None:
        plan = daylight.DaylightPlan()
        sunrise, sunset = _hm("08:20"), _hm("16:07")
        # Abend 20:00 (35 %, 2900 K) → Spätabend 22:00 (20 %, 2700 K): halfway at 21:00.
        m = plan.moment(_hm("21:00"), sunrise, sunset)
        self.assertEqual((m.phase.id, round(m.fraction, 2)), ("abend", 0.5))
        bri, kelvin = daylight.moment_light_values(m)
        self.assertEqual(bri, 28)
        self.assertTrue(2700 < kelvin < 2900)
        night = plan.moment(_hm("03:00"), sunrise, sunset)
        self.assertEqual(daylight.moment_light_values(night), (10, 2700))
        # Older saved plans: night keeps holding, the day follows the sun.
        old = daylight.DaylightPlan.from_dict(
            {"phases": [{"id": "tag", "name": "Tag"}, {"id": "nacht", "name": "Nacht"}]}
        )
        self.assertEqual((old.phases[0].source, old.phases[1].glide), ("sun", False))


class MixTests(unittest.TestCase):
    def test_max_mix_middle_drives_both_channels_fully(self) -> None:
        w, c = combined.cct_to_channels(230, 4600, 2700, 6500, mix_mode="max")
        self.assertEqual((w, c), (230, 230))
        self.assertEqual(combined.cct_to_channels(200, 2700, 2700, 6500, mix_mode="max"), (200, 0))
        self.assertEqual(combined.cct_to_channels(200, 6500, 2700, 6500, mix_mode="max"), (0, 200))

    def test_max_mix_roundtrip(self) -> None:
        for kelvin in (2700, 3000, 3500, 4600, 5200, 6500):
            for bri in (40, 128, 255):
                w, c = combined.cct_to_channels(bri, kelvin, 2700, 6500, mix_mode="max")
                on, b, k = combined.channels_to_cct(
                    w > 0, w, c > 0, c, 2700, 6500, mix_mode="max"
                )
                self.assertTrue(on)
                self.assertLessEqual(abs(b - bri), 1)
                self.assertLessEqual(abs(k - kelvin), 60)

    def test_combined_light_default_and_explicit_mix(self) -> None:
        base = {"name": "Sideboard", "warm_entity_id": "light.a", "cold_entity_id": "light.b"}
        self.assertEqual(combined.CombinedLight.from_dict(base).mix_mode, "max")
        cl = combined.CombinedLight.from_dict({**base, "mix_mode": "constant"})
        self.assertEqual(cl.to_dict()["mix_mode"], "constant")
        bad = combined.CombinedLight.from_dict({**base, "mix_mode": "x"})
        self.assertEqual(bad.mix_mode, "max")


def _phase(pid: str = "tag", sun: float | None = 1.0, fraction: float = 0.0):
    plan = daylight.DaylightPlan()
    ph = plan.phase(pid)
    nxt = plan.phases[(plan.phases.index(ph) + 1) % len(plan.phases)]
    return daylight.DayMoment(ph, nxt, fraction, sun_factor=sun)


class EngineTests(unittest.IsolatedAsyncioTestCase):
    def _harness(self, phase_id: str = "tag", **settings):
        cfg, room = _config_with_room()
        mode = cfg.profiles["normal"]
        mode.room_defaults.motion_daylight = True
        if settings:
            # Room tweaks of the Tagesverlauf only apply under "Eigene".
            mode.rooms[room.id] = models.ModeRoomSettings.from_dict(
                {"use_global_motion": False, **settings}, mode.room_defaults
            )
        h = Harness(cfg)
        h.phase = _phase(phase_id)
        h.engine._get_phase = lambda: h.phase
        h.hass.states.set("light.kueche", "off", supported_color_modes=["color_temp"])
        return h, room

    def _light_calls(self, h):
        return [d for dom, s, d in h.hass.services.calls if dom == "light" and s == "turn_on"]

    async def test_motion_uses_phase_values(self) -> None:
        h, _room = self._harness()
        await h.change("binary_sensor.kueche_bewegung", "on")
        calls = self._light_calls(h)
        self.assertEqual(calls[-1]["entity_id"], "light.kueche")
        self.assertEqual(calls[-1]["brightness"], 255)
        self.assertEqual(calls[-1]["color_temp_kelvin"], 4600)
        self.assertIn(("switch", "turn_on"), h.services())
        self.assertIn("Tag (100 %, 4600 K)", h.engine.room_status(_room)["last_event"])

    async def test_room_scale_and_own_phase_values(self) -> None:
        h, _room = self._harness(
            "abend", daylight_scale=50, daylight_phases={"tag": {"brightness_pct": 70}}
        )
        await h.change("binary_sensor.kueche_bewegung", "on")
        call = self._light_calls(h)[-1]
        self.assertEqual(call["brightness"], round(18 * 255 / 100))  # 35 % × 50 % → 18 %
        self.assertEqual(call["color_temp_kelvin"], 2900)

    async def test_room_tweaks_ignored_under_global(self) -> None:
        """Marco: on "Global" the room follows the global Tagesverlauf, no room tweaks."""
        h, room = self._harness("abend")
        mode = h.cfg.profiles["normal"]
        mode.rooms[room.id] = models.ModeRoomSettings.from_dict(
            {"use_global_motion": True, "daylight_scale": 50}, mode.room_defaults
        )
        await h.change("binary_sensor.kueche_bewegung", "on")
        self.assertEqual(self._light_calls(h)[-1]["brightness"], round(35 * 255 / 100))
        self.assertEqual(mode.rooms[room.id].daylight_scale, 50)  # kept for "Eigene"

    async def test_brightness_only_light_gets_no_kelvin(self) -> None:
        h, _room = self._harness()
        h.hass.states.set("light.kueche", "off", supported_color_modes=["brightness"])
        await h.change("binary_sensor.kueche_bewegung", "on")
        self.assertNotIn("color_temp_kelvin", self._light_calls(h)[-1])

    async def test_phase_scene_covers_its_lights_and_rest_follows_phase(self) -> None:
        cfg, room = _config_with_room(lights=["light.kueche", "light.spots"])
        mode = cfg.profiles["normal"]
        mode.room_defaults.motion_daylight = True
        mode.room_settings(room.id)
        mode.rooms[room.id] = models.ModeRoomSettings.from_dict(
            {
                "use_global_motion": False,
                "motion_scene": "scene.hue_ignored",
                "daylight_phases": {"tag": {"scene": "scene.spots_tag"}},
            },
            mode.room_defaults,
        )
        h = Harness(cfg)
        h.engine._get_phase = lambda: _phase("tag")
        h.hass.states.set("light.spots", "off")
        h.hass.states.set("scene.spots_tag", "scening", entity_id=["light.spots"])
        await h.change("binary_sensor.kueche_bewegung", "on")
        scenes = [d["entity_id"] for dom, s, d in h.hass.services.calls if dom == "scene"]
        self.assertEqual(scenes, ["scene.spots_tag"])
        lit = [d["entity_id"] for d in self._light_calls(h)]
        self.assertEqual(lit, ["light.kueche"])

    async def test_fixed_item_for_a_light_wins(self) -> None:
        h, _room = self._harness(
            daylight_phases={
                "tag": {"items": [{"entity_id": "light.kueche", "rgbw_color": [255, 0, 0, 50],
                                   "brightness": 100}]}
            }
        )
        await h.change("binary_sensor.kueche_bewegung", "on")
        call = self._light_calls(h)[-1]
        self.assertEqual(call.get("rgbw_color"), [255, 0, 0, 50])
        self.assertNotIn("color_temp_kelvin", call)

    async def test_phase_change_follows_only_motion_lights(self) -> None:
        h, room = self._harness()
        await h.change("binary_sensor.kueche_bewegung", "on")
        h.phase = _phase("abend")
        h.hass.services.calls.clear()
        await h.engine.async_phase_changed()
        call = self._light_calls(h)[-1]
        self.assertEqual(call["color_temp_kelvin"], 2900)
        self.assertEqual(call.get("transition"), 30.0)
        # After a wall switch press the light belongs to the switch: no follow.
        await h.change("event.kueche_taster", "2026-12-19T11:00:00")
        await h.change("event.kueche_taster", "2026-12-19T11:00:05")
        h.hass.services.calls.clear()
        h.clock.t += 10
        await h.engine.async_phase_changed()
        self.assertEqual(self._light_calls(h), [])

    async def test_motion_outside_room_window_leaves_external_light_alone(self) -> None:
        h, room = self._harness(
            use_global_motion=True, motion_time_from="08:00", motion_time_to="09:00"
        )
        h.engine._now_hm = lambda: "12:04"
        h.hass.states.set("light.kueche", "on", brightness=13)

        await h.change("binary_sensor.kueche_bewegung", "on")
        await h.change("binary_sensor.kueche_bewegung", "off")
        await h.engine.async_phase_changed()
        await h.clock.advance(6 * 60)

        self.assertEqual(h.hass.services.calls, [])
        self.assertIn("außerhalb Zeitfenster", h.engine.room_status(room)["last_event"])

    async def test_enabling_room_outside_motion_window_does_not_adopt_light(self) -> None:
        h, room = self._harness(motion_time_from="08:00", motion_time_to="09:00")
        h.engine._now_hm = lambda: "12:04"
        h.hass.states.set("light.kueche", "on", brightness=13)

        h.engine.adopt_leftover_light(room, h.cfg.profiles["normal"])
        await h.engine.async_phase_changed()
        await h.clock.advance(6 * 60)

        self.assertEqual(h.hass.services.calls, [])

    async def test_motion_light_stops_following_daylight_when_window_ends(self) -> None:
        h, _room = self._harness(motion_time_from="08:00", motion_time_to="09:00")
        now = "08:59"
        h.engine._now_hm = lambda: now
        await h.change("binary_sensor.kueche_bewegung", "on")
        self.assertTrue(self._light_calls(h))
        await h.change("binary_sensor.kueche_bewegung", "off")
        h.hass.services.calls.clear()

        now = "09:01"
        h.phase = _phase("abend")
        await h.engine.async_phase_changed()
        self.assertEqual(h.hass.services.calls, [])
        await h.clock.advance(6 * 60)
        self.assertIn(("light", "turn_off"), h.services())

    async def test_curve_nudges_only_noticeable_changes(self) -> None:
        h, _room = self._harness("abend")
        h.phase = _phase("abend", fraction=0.0)
        await h.change("binary_sensor.kueche_bewegung", "on")
        h.hass.services.calls.clear()
        h.phase = _phase("abend", fraction=0.05)  # 35 → 34 %: too small
        await h.engine.async_phase_changed()
        self.assertEqual(self._light_calls(h), [])
        h.phase = _phase("abend", fraction=0.5)
        await h.engine.async_phase_changed()
        call = self._light_calls(h)[-1]
        self.assertEqual(call["brightness"], round(28 * 255 / 100))

    async def test_without_daylight_motion_is_unchanged(self) -> None:
        h, _room = self._harness()
        h.cfg.profiles["normal"].room_defaults.motion_daylight = False
        await h.change("binary_sensor.kueche_bewegung", "on")
        call = self._light_calls(h)[-1]
        self.assertNotIn("color_temp_kelvin", call)
        self.assertNotIn("brightness", call)


class BrightOffTests(unittest.IsolatedAsyncioTestCase):
    room_lux = "sensor.flur_helligkeit"
    global_lux = "sensor.haus_aussenhelligkeit"
    motion = "binary_sensor.kueche_bewegung"
    light = "light.kueche"

    def _harness(self, seconds=20):
        cfg, room = _config_with_room(
            lux_sensor=self.room_lux,
            motion_targets={self.motion: [self.light]},
        )
        profile = cfg.profiles["normal"]
        profile.room_defaults.motion_lux_sensor = self.global_lux
        profile.room_defaults.motion_max_lux = 5000
        profile.room_defaults.motion_bright_off_seconds = seconds
        profile.rooms[room.id] = models.ModeRoomSettings.from_dict({
            "sensor_overrides": {self.motion: {"max_lux": 2000}},
        }, profile.room_defaults)
        h = Harness(cfg)
        h.hass.states.set(self.global_lux, "1900")
        h.hass.states.set(self.room_lux, "1800")
        return h, room

    async def test_bright_off_uses_effective_sensor_and_limit_continuously(self):
        h, room = self._harness()
        self.assertIn(self.global_lux, h.engine.tracked_entities())
        self.assertNotIn(self.room_lux, h.engine.tracked_entities())
        await h.change(self.motion, "on")
        self.assertEqual(h.hass.states.get(self.light).state, "on")
        h.hass.states.set("switch.kueche_led", "on")
        h.hass.services.calls.clear()

        await h.change(self.room_lux, "3000")
        await h.clock.advance(25)
        await h.change(self.global_lux, "2100")
        await h.clock.advance(10)
        await h.change(self.global_lux, "unavailable")
        await h.clock.advance(10)
        await h.change(self.global_lux, "2200")
        await h.clock.advance(10)
        await h.change(self.global_lux, "2300")
        await h.clock.advance(9)
        self.assertEqual(h.hass.services.calls, [])
        await h.clock.advance(1)

        self.assertEqual(
            h.hass.services.calls, [("light", "turn_off", {"entity_id": [self.light]})]
        )
        self.assertEqual(h.hass.states.get("switch.kueche_led").state, "on")
        entry = h.engine.log.query(room_id=room.id)["entries"][0]
        self.assertEqual(entry["trigger"], self.global_lux)
        self.assertIn("20 s über 2000 lx", entry["text"])

    async def test_bright_off_leaves_manually_switched_light_alone(self):
        h, room = self._harness()
        h.cfg.profiles["normal"].room_defaults.switch_action = "on"
        room.switch_targets["event.kueche_taster"] = [self.light]
        await h.change(self.motion, "on")
        await h.change(self.global_lux, "3000")
        await h.engine.async_switch_pressed(room, "event.kueche_taster")
        self.assertEqual(h.hass.states.get(self.light).state, "on")
        h.hass.services.calls.clear()
        await h.clock.advance(20)
        self.assertEqual(h.hass.services.calls, [])

    async def test_bright_off_can_use_room_fallback_and_zero_delay(self):
        h, room = self._harness()
        prof = h.cfg.profiles["normal"]
        settings = prof.rooms[room.id]
        settings.use_global_brightness = False
        settings.behavior.motion_lux_sensor = None
        settings.behavior.motion_bright_off_seconds = 0
        await h.change(self.motion, "on")
        await h.change(self.room_lux, "2000")
        await h.clock.advance(1)
        self.assertEqual(h.hass.states.get(self.light).state, "on")
        await h.change(self.room_lux, "2001")
        await h.clock.advance(0)
        self.assertEqual(h.hass.states.get(self.light).state, "off")

    async def test_bright_off_is_disabled_without_seconds(self):
        h, _room = self._harness(seconds=None)
        await h.change(self.motion, "on")
        self.assertNotIn(self.global_lux, h.engine.tracked_entities())
        await h.change(self.global_lux, "3000")
        await h.clock.advance(60)
        self.assertEqual(h.hass.states.get(self.light).state, "on")


if __name__ == "__main__":
    unittest.main()
