"""Comparing the lamps of a room with a test light (Raum bearbeiten → Helligkeit je Lampe)."""

from __future__ import annotations

import unittest

from tests.test_power_switches import BATH, CEILING, MIRROR, PLUG, Harness
from tests.test_rooms import run
from tests.test_runtime import LIGHT, RuntimeCase, combined

COLD = "light.streifen_kalt"
WARM = "light.streifen_warm"
STRIP = "light.iqlight_streifen"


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
            STRIP, test_kelvin=2700, test_brightness_pct=100, brightness_scale=50
        )
        self.assertEqual((res["warm_bri"], res["cold_bri"]), (128, 0))


if __name__ == "__main__":
    unittest.main()
