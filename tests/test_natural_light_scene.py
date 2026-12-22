"""Scene „Natürliches Licht“ per room: the Tagesverlauf called from an automation."""

from __future__ import annotations

import unittest

from tests._ha_stub import load_submodule
from tests.test_daylight import _phase
from tests.test_rooms import Harness, _config_with_room

models = load_submodule("models")
combined = load_submodule("combined_lights")

LIGHT = "light.kueche"
MOTION = "binary_sensor.kueche_bewegung"
WARM = (255, 162, 77)  # 2600 K, close to the evening values


class SceneTests(unittest.IsolatedAsyncioTestCase):
    def _harness(self, phase_id: str = "abend", *, daylight: bool = True, **room):
        cfg, room = _config_with_room(**room)
        cfg.profiles["normal"].room_defaults.motion_daylight = daylight
        h = Harness(cfg)
        h.phase = _phase(phase_id)
        h.engine._get_phase = lambda: h.phase
        return h, room

    async def _follow(self, h, phase_id: str = "abend", fraction: float = 0.5) -> list[dict]:
        """The next step of the day curve; returns what it sent to lights."""
        h.phase = _phase(phase_id, fraction=fraction)
        h.clock.t += 300
        h.hass.services.calls.clear()
        await h.engine.async_phase_changed()
        return self._sent(h)

    @staticmethod
    def _sent(h) -> list[dict]:
        return [d for dom, s, d in h.hass.services.calls if (dom, s) == ("light", "turn_on")]

    async def test_sets_the_values_of_now_and_logs_the_automation(self) -> None:
        h, room = self._harness()
        await h.engine.async_natural_light(room, transition=3, trigger="automation.abends")
        call = self._sent(h)[-1]
        self.assertEqual((call["brightness"], call["color_temp_kelvin"]), (89, 2900))
        self.assertEqual(call["transition"], 3)
        self.assertIn(("switch", "turn_on"), h.services())
        entry = h.engine.log.query()["entries"][0]
        self.assertEqual((entry["source"], entry["trigger"]), ("daylight", "automation.abends"))
        self.assertIn("Szene „Natürliches Licht“ → Abend (35 %, 2900 K)", entry["text"])
        self.assertEqual(h.engine.room_status(room)["groups"][0]["source"], "scene")

    async def test_works_without_iqlight_controlling_the_room_and_follows(self) -> None:
        h, room = self._harness(daylight=False)
        h.cfg.settings.enabled = False
        await h.engine.async_natural_light(room)
        self.assertEqual(len(self._sent(h)), 1)
        call = (await self._follow(h))[-1]
        self.assertEqual(call["brightness"], round(28 * 255 / 100))
        call = (await self._follow(h, "nacht", 0.0))[-1]
        self.assertEqual((call["brightness"], call["color_temp_kelvin"]), (26, 2700))

    async def test_does_not_follow_if_the_plan_says_so(self) -> None:
        h, room = self._harness()
        h.cfg.daylight.follow = False
        await h.engine.async_natural_light(room)
        self.assertEqual(await self._follow(h), [])

    async def test_other_mode_uses_the_room_values_of_natural_light(self) -> None:
        h, room = self._harness()
        normal = h.cfg.profiles["normal"]
        normal.rooms[room.id] = models.ModeRoomSettings.from_dict(
            {
                "use_global_motion": False,
                "behavior": {"motion_daylight": True},
                "daylight_scale": 50,
            },
            normal.room_defaults,
        )
        h.mode_id = "halloween"
        await h.engine.async_natural_light(room)
        self.assertEqual(self._sent(h)[-1]["brightness"], round(18 * 255 / 100))

    async def test_switched_off_light_stays_off(self) -> None:
        h, room = self._harness()
        await h.engine.async_natural_light(room)
        h.hass.states.set(LIGHT, "off")
        h.hass.states.set("switch.kueche_led", "off")
        self.assertEqual(await self._follow(h), [])
        # On again by someone else: the scene is over.
        h.hass.states.set(LIGHT, "on", brightness=89)
        self.assertEqual(await self._follow(h), [])

    async def test_light_set_differently_is_left_alone(self) -> None:
        lights = [LIGHT, "light.spots", "light.led"]
        for change in (
            {"state": "on", "brightness": 200},
            {"state": "on", "brightness": 89, "rgb_color": (0, 0, 255)},
            {"state": "off"},
        ):
            with self.subTest(change):
                h, room = self._harness(lights=lights)
                for eid in lights:
                    h.hass.states.set(eid, "off")
                await h.engine.async_natural_light(room)
                h.hass.states.set("light.led", "on", brightness=89, rgb_color=WARM)
                h.hass.states.set("light.spots", **change)
                sent = [d["entity_id"] for d in await self._follow(h)]
                self.assertEqual(sent, [LIGHT, "light.led"])
                sent = [d["entity_id"] for d in await self._follow(h, "nacht", 0.0)]
                self.assertEqual(sent, [LIGHT, "light.led"])
                # Calling the scene again takes every light back.
                h.hass.services.calls.clear()
                await h.engine.async_natural_light(room)
                self.assertEqual([d["entity_id"] for d in self._sent(h)], lights)

    async def test_corrected_light_and_limited_kelvin_keep_following(self) -> None:
        h, room = self._harness("nacht", lights=[LIGHT])
        h.engine.delivery._get_calibrations = lambda: {
            LIGHT: combined.LightCalibration(brightness_scale=300)
        }
        await h.engine.async_natural_light(room)
        self.assertEqual(self._sent(h)[-1]["brightness"], 78)
        # The lamp shows its corrected brightness, and 4000 K is the warmest it can do.
        h.hass.states.set(
            LIGHT, "on", brightness=78, rgb_color=(255, 206, 166), min_color_temp_kelvin=4000
        )
        self.assertEqual(len(await self._follow(h, "morgens", 0.0)), 1)

    async def test_no_step_while_the_fade_is_running(self) -> None:
        h, room = self._harness()
        await h.engine.async_natural_light(room, transition=600)
        h.hass.states.set(LIGHT, "on", brightness=5)  # still fading in
        self.assertEqual(await self._follow(h), [])
        h.hass.states.set(LIGHT, "on", brightness=89)
        await self._follow(h)
        self.assertEqual(len(await self._follow(h, "nacht", 0.0)), 1)

    async def test_offline_light_does_not_end_the_scene(self) -> None:
        h, room = self._harness(lights=[LIGHT])
        await h.engine.async_natural_light(room)
        h.hass.states.set(LIGHT, "unavailable")
        self.assertEqual(await self._follow(h, "nacht", 0.0), [])
        h.hass.states.set(LIGHT, "on", brightness=89)
        self.assertEqual(len(await self._follow(h, "nacht", 0.0)), 1)

    async def test_running_off_timer_stays_and_a_dimmed_light_gets_the_full_time(self) -> None:
        h, room = self._harness()
        behavior = h.cfg.profiles["normal"].room_defaults
        behavior.motion_off_minutes = 5
        behavior.motion_dim_before_off = True
        behavior.motion_dim_seconds = 30
        await h.change(MOTION, "on")
        await h.change(MOTION, "off")
        await h.clock.advance(300)
        rs = h.engine.states[room.id]
        self.assertTrue(rs.dim_restore)
        await h.engine.async_natural_light(room)
        self.assertIsNone(rs.dim_restore)
        self.assertEqual(rs.off_at, h.clock.t + 300)
        self.assertEqual(self._sent(h)[-1]["brightness"], 89)

    async def test_motion_takes_the_light_over_and_switches_it_off_later(self) -> None:
        h, room = self._harness(daylight=False)
        await h.engine.async_natural_light(room)
        await h.change(MOTION, "on")
        self.assertEqual(len(await self._follow(h)), 1)  # still the scene's light
        await h.change(MOTION, "off")
        minutes = h.cfg.profiles["normal"].room_defaults.motion_off_minutes
        await h.clock.advance(minutes * 60)
        self.assertEqual(h.hass.states.get(LIGHT).state, "off")
        self.assertIsNone(h.engine.states[room.id].scene_items)

    async def test_wall_switch_ends_the_scene(self) -> None:
        h, room = self._harness()
        await h.engine.async_natural_light(room)
        await h.change("event.kueche_taster", "2026-12-22T10:00:00")
        h.clock.t += 5
        await h.change("event.kueche_taster", "2026-12-22T10:00:05")
        self.assertEqual(await self._follow(h), [])

    async def test_stale_switch_ownership_ends_when_the_light_was_off(self) -> None:
        h, room = self._harness()
        h.engine._control(room).switch_on = True  # pressed yesterday, then off by app
        await h.engine.async_natural_light(room)
        self.assertFalse(h.engine.states[room.id].switch_on)

    async def test_other_room_switch_does_not_end_the_scene(self) -> None:
        h, room = self._harness()
        h.cfg.settings.enabled = False
        await h.engine.async_natural_light(room)
        h.engine.reset_disabled("flur")
        self.assertIsNotNone(h.engine.states[room.id].scene_items)
        h.engine.reset_disabled()
        self.assertNotIn(room.id, h.engine.states)

    async def test_split_room_is_switched_as_a_whole_and_follows_per_group(self) -> None:
        h, room = self._harness(
            lights=[LIGHT, "light.spots"], motion_targets={MOTION: [LIGHT]}
        )
        h.hass.states.set("light.spots", "off")
        await h.engine.async_natural_light(room)
        self.assertEqual({d["entity_id"] for d in self._sent(h)}, {LIGHT, "light.spots"})
        h.hass.states.set("light.spots", "off")
        self.assertEqual([d["entity_id"] for d in await self._follow(h)], [LIGHT])

    async def test_phase_scene_is_not_fired_over_a_light_set_differently(self) -> None:
        h, room = self._harness(lights=[LIGHT, "light.spots"])
        mode = h.cfg.profiles["normal"]
        mode.rooms[room.id] = models.ModeRoomSettings.from_dict(
            {
                "use_global_motion": False,
                "behavior": {"motion_daylight": True},
                "daylight_phases": {"nacht": {"scene": "scene.nacht"}},
            },
            mode.room_defaults,
        )
        h.hass.states.set("light.spots", "off")
        h.hass.states.set("scene.nacht", "scening", entity_id=[LIGHT, "light.spots"])
        await h.engine.async_natural_light(room)
        h.hass.states.set("light.spots", "on", brightness=255)
        sent = await self._follow(h, "nacht", 0.0)
        self.assertEqual([d["entity_id"] for d in sent], [LIGHT])
        self.assertNotIn(("scene", "turn_on"), h.services())


if __name__ == "__main__":
    unittest.main()
