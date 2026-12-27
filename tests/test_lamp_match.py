"""Comparing the lamps of a room with a test light (Raum bearbeiten → Helligkeit je Lampe)."""

from __future__ import annotations

import unittest

from tests._ha_stub import load_submodule
from tests.test_power_switches import BATH, CEILING, MIRROR, PLUG, Harness
from tests.test_rooms import run
from tests.test_runtime import LIGHT, RuntimeCase, combined

models = load_submodule("models")

COLD = "light.streifen_kalt"
WARM = "light.streifen_warm"
STRIP = "light.iqlight_streifen"


def points(low: int, high: int, **more: int) -> combined.LightCalibration:
    return combined.LightCalibration(
        brightness_mode="points", brightness_low=low, brightness_high=high, **more
    )


class TwoPointTests(unittest.TestCase):
    """„Zweipunkt“: what the lamp gets at 10 % and at 100 %, everything else follows."""

    def test_dark_and_bright_are_set_separately(self) -> None:
        lamp = points(1, 100)
        self.assertEqual(
            [lamp.lamp_brightness(room, full=100) for room in (5, 10, 40, 70, 100)],
            [1, 1, 34, 67, 100],
        )
        self.assertEqual([points(8, 60).lamp_brightness(r, 100) for r in (5, 10, 100)], [4, 8, 60])

    def test_every_setting_can_be_read_back(self) -> None:
        for low in range(combined.MIN_LOW, combined.MAX_LOW + 1):
            for high in range(combined.MIN_HIGH, combined.MAX_HIGH + 1):
                cal = points(low, high)
                levels = [cal.lamp_brightness(room) for room in range(1, 256)]
                self.assertEqual(levels, sorted(levels))
                # Shelly dimmers take 1 % (3 of 255) at least and go dark below.
                self.assertGreaterEqual(levels[0], 3)
                for lamp in set(levels):
                    again = cal.lamp_brightness(cal.room_brightness(lamp))
                    self.assertLessEqual(abs(again - lamp), 1, (low, high, lamp))

    def test_stored_values(self) -> None:
        read = combined.LightCalibration.from_dict
        old = read({"kelvin_offset": 0, "brightness_scale": 50})
        self.assertEqual((old.brightness_mode, old.lamp_brightness(200)), ("percent", 100))
        cal = read({"brightness_mode": "points", "brightness_low": 90, "brightness_high": 3})
        self.assertEqual((cal.brightness_low, cal.brightness_high), (20, 25))
        self.assertEqual(read({"brightness_mode": "x"}), combined.LightCalibration())
        self.assertTrue(points(10, 100).is_identity())
        self.assertFalse(points(10, 90).is_identity())

    def test_the_mode_not_in_use_keeps_its_values(self) -> None:
        parked = {"brightness_mode": "percent", "brightness_low": 1, "brightness_high": 100}
        cfg = models.Configuration.from_dict(
            {"light_calibrations": {LIGHT: parked, MIRROR: {"brightness_scale": 100}}}
        )
        self.assertTrue(cfg.light_calibrations[LIGHT].is_identity())
        self.assertEqual(list(cfg.light_calibrations), [LIGHT])
        again = models.Configuration.from_dict(cfg.to_dict())
        self.assertEqual(again.light_calibrations[LIGHT].brightness_low, 1)

    def test_combined_light_reads_back_what_was_sent(self) -> None:
        for mix_mode in combined.MIX_MODES:
            for room in (26, 60, 128, 255):
                with self.subTest(mix_mode=mix_mode, room=room):
                    cal = points(4, 80, kelvin_offset=200)
                    warm, cold = combined.cct_to_channels(room, 3000, cal=cal, mix_mode=mix_mode)
                    _on, bri, _kelvin = combined.channels_to_cct(
                        warm > 0, warm, cold > 0, cold, cal=cal, mix_mode=mix_mode
                    )
                    self.assertLessEqual(abs(bri - room), 3)


class TestLightTests(unittest.TestCase):
    def test_lamps_without_power_follow_with_their_correction(self) -> None:
        h = Harness()
        cals = {MIRROR: combined.LightCalibration(brightness_scale=50)}
        h.engine.delivery._get_calibrations = lambda: cals

        async def go():
            await h.engine.async_test_light(h.bath, 80, 5000)
            self.assertTrue(h.is_on(PLUG))
            self.assertEqual(h.brightness(CEILING), 204)
            self.assertFalse(h.is_on(MIRROR))
            self.assertEqual(h.engine.delivery.pending_for_scope("bad"), [MIRROR])
            await h.wait(10)
            self.assertEqual(h.brightness(MIRROR), 102)

        run(go())

    def test_two_points_at_the_test_light_and_the_wall_switch(self) -> None:
        h = Harness()
        cals = h.cfg.light_calibrations
        cals[CEILING] = points(1, 90)
        h.engine.delivery._get_calibrations = lambda: cals

        async def go():
            for level, lamp in ((10, 3), (100, 230)):
                await h.engine.async_test_light(h.bath, level, 5000)
                self.assertEqual(h.brightness(CEILING), lamp)
            await h.engine._lights(h.bath, on=True, brightness_pct=10)
            sent = [d for _dom, _s, d in h.home.calls if CEILING in d["entity_id"]]
            self.assertEqual(sent[-1]["brightness_pct"], 1)
            # What is read from the lamp is the brightness of the room again.
            shown = {item.entity_id: item for item in h.engine._shown_items(h.bath)}
            self.assertAlmostEqual(shown[CEILING].brightness, 26, delta=1)

        run(go())

    def test_nothing_pulls_a_lamp_back_while_its_slider_moves(self) -> None:
        h = Harness()

        async def go():
            await h.engine.async_test_light(h.bath, 80, 5000)
            await h.wait(9)
            h.engine.hold_test_light(h.bath, [MIRROR])
            await h.home.set(MIRROR, "on", brightness=60)
            await h.wait(40)
            self.assertEqual(h.brightness(MIRROR), 60)

        run(go())

    def test_daylight_waits_for_the_comparison_and_then_takes_over_again(self) -> None:
        h = Harness(daylight_on=True)

        async def go():
            await h.motion(BATH)
            normal = h.brightness(CEILING)
            await h.engine.async_test_light(h.bath, 80, 5000)
            self.assertNotEqual(normal, 204)
            await h.wait(60)
            await h.engine.async_phase_changed()
            self.assertEqual(h.brightness(CEILING), 204)
            h.engine.hold_test_light(h.bath, [CEILING])  # the slider moved once more
            await h.wait(100)
            await h.engine.async_phase_changed()
            self.assertEqual(h.brightness(CEILING), 204)
            await h.wait(30)
            await h.engine.async_phase_changed()
            self.assertEqual(h.brightness(CEILING), normal)

        run(go())


class RuntimeMatchTests(RuntimeCase):
    async def test_result_names_the_lamps_that_wait_for_power(self) -> None:
        self.hass.states.set(LIGHT, "unavailable", friendly_name="Spiegel")
        res = await self.rt.preview_room_kelvin(self.room.id, kelvin=4000, brightness_pct=40)
        self.assertEqual(res["waiting"], ["Spiegel"])
        with self.assertRaisesRegex(ValueError, "nicht erreichbar: Spiegel"):
            await self.rt.preview_calibration(LIGHT, test_kelvin=4000)

    async def test_white_stays_within_what_the_lamp_can_do(self) -> None:
        self.hass.states.set(
            LIGHT, "off", supported_color_modes=["color_temp"], max_color_temp_kelvin=4500
        )
        await self.rt.preview_room_kelvin(self.room.id, kelvin=6500, brightness_pct=40)
        self.assertEqual(self.hass.services.calls[-1][2]["color_temp_kelvin"], 4500)

    async def test_combined_strip_without_power_is_an_error(self) -> None:
        for eid in (WARM, COLD):
            self.hass.states.set(eid, "unavailable")
        self.cfg.combined_lights["streifen"] = combined.CombinedLight(
            "streifen", "Streifen", WARM, COLD
        )
        with self.assertRaisesRegex(ValueError, "nicht erreichbar: Streifen"):
            await self.rt.preview_calibration(STRIP, test_kelvin=4000)
        for eid in (WARM, COLD):
            self.hass.states.set(eid, "off")
        res = await self.rt.preview_calibration(
            STRIP,
            test_kelvin=2700,
            test_brightness_pct=100,
            cal=combined.LightCalibration(brightness_scale=50),
        )
        self.assertEqual((res["warm_bri"], res["cold_bri"]), (128, 0))

    async def test_the_check_leaves_a_combined_strip_alone_while_its_slider_moves(self) -> None:
        for eid in (WARM, COLD):
            self.hass.states.set(eid, "off")
        self.hass.states.set(STRIP, "off", warm_entity_id=WARM, cold_entity_id=COLD)
        self.cfg.combined_lights["streifen"] = combined.CombinedLight(
            "streifen", "Streifen", WARM, COLD
        )
        await self.rt.save_room({**self.room.to_dict(), "lights": [STRIP]})
        await self.rt.preview_room_kelvin(self.room.id, kelvin=2700, brightness_pct=10)
        self.assertIn(STRIP, self.rt.target_check._commands)
        res = await self.rt.preview_calibration(
            STRIP, test_kelvin=2700, test_brightness_pct=10, cal=points(1, 100)
        )
        self.assertEqual((res["warm_bri"], res["effective_brightness_pct"]), (3, 1))
        self.assertNotIn(STRIP, self.rt.target_check._commands)
        self.assertIn(WARM, self.rt.target_check._commands)

    async def test_saving_and_resetting_a_correction(self) -> None:
        self.cfg.combined_lights["streifen"] = combined.CombinedLight(
            "streifen", "Streifen", WARM, COLD
        )
        for eid in (LIGHT, STRIP):
            await self.rt.save_light_calibration(eid, points(1, 100))
        state = self.rt.snapshot()
        for stored in (state["light_calibrations"][LIGHT], state["combined_lights"][0]):
            self.assertEqual(
                [stored[f"brightness_{key}"] for key in ("mode", "low", "high")],
                ["points", 1, 100],
            )
        self.assertNotIn(STRIP, self.cfg.light_calibrations)
        await self.rt.save_light_calibration(LIGHT, combined.LightCalibration())
        self.assertNotIn(LIGHT, self.cfg.light_calibrations)


if __name__ == "__main__":
    unittest.main()
