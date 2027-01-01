"""„Farbe weitergeben als RGB“: lamps with a white channel that no white LEDs are connected to."""

from __future__ import annotations

import unittest

from tests import test_natural_light_scene as natural_light
from tests._ha_stub import load_submodule
from tests.test_rooms import Harness, _config_with_room
from tests.test_runtime import LIGHT, RuntimeCase, combined

models = load_submodule("models")
target_check = load_submodule("target_check")

STRIP = "light.kueche"
COLOUR = [255, 91, 20]
RGB = combined.LightCalibration(rgb_only=True)


def item(**values):
    return models.ProfileItem(entity_id=STRIP, state="on", **values)


class ConversionTests(unittest.TestCase):
    def test_the_white_channel_stays_off(self) -> None:
        cases = (
            (item(rgb_color=COLOUR, brightness=90), [*COLOUR, 0]),
            (item(color_temp_kelvin=2700), [255, 167, 87, 0]),
            # Captured while Home Assistant still used the white channel.
            (item(rgbw_color=[255, 77, 0, 22]), [*COLOUR, 0]),
            (item(rgbw_color=[0, 0, 0, 255]), [255, 255, 255, 0]),
        )
        for wanted, rgbw in cases:
            with self.subTest(wanted):
                sent = combined.calibrate_profile_item(wanted, RGB, ["rgbw"])
                self.assertEqual(sent.rgbw_color, rgbw)
                self.assertIsNone(sent.rgb_color or sent.color_temp_kelvin)
                self.assertEqual(sent.brightness, wanted.brightness)

    def test_everything_else_stays_as_it_is(self) -> None:
        white = item(color_temp_kelvin=2700)
        for wanted, cal, modes in (
            (item(rgb_color=COLOUR), combined.LightCalibration(), ["rgbw"]),
            (white, RGB, ["color_temp", "rgbw"]),  # the lamp mixes its white itself
            (item(brightness=90), RGB, ["rgbw"]),
            (models.ProfileItem(entity_id=STRIP, state="off"), RGB, ["rgbw"]),
        ):
            with self.subTest(wanted):
                self.assertIs(combined.calibrate_profile_item(wanted, cal, modes), wanted)

    def test_white_is_corrected_first(self) -> None:
        cal = combined.LightCalibration(rgb_only=True, kelvin_offset=-300, brightness_scale=50)
        sent = combined.calibrate_profile_item(item(color_temp_kelvin=3000, brightness=200), cal)
        self.assertEqual((sent.rgbw_color, sent.brightness), ([255, 167, 87, 0], 100))

    def test_stored_values(self) -> None:
        cfg = models.Configuration.from_dict({"light_calibrations": {STRIP: {"rgb_only": True}}})
        again = models.Configuration.from_dict(cfg.to_dict())
        self.assertEqual(again.light_calibrations, {STRIP: RGB})
        self.assertNotIn("rgb_only", combined.LightCalibration().to_dict())


class RoomTests(unittest.IsolatedAsyncioTestCase):
    def _harness(self):
        cfg, room = _config_with_room(lights=[STRIP, "light.decke"])
        cfg.light_calibrations[STRIP] = RGB
        h = Harness(cfg)
        h.engine.delivery._get_calibrations = lambda: cfg.light_calibrations
        for eid in room.lights:
            h.hass.states.set(eid, "off", supported_color_modes=["rgbw"])
        return h, room

    async def test_lamps_switched_together(self) -> None:
        h, room = self._harness()
        await h.engine._lights(room, on=True, brightness_pct=40, rgb=COLOUR)
        sent = {
            d["entity_id"][0]: (d.get("rgb_color"), d.get("rgbw_color"), d["brightness_pct"])
            for _dom, _s, d in h.hass.services.calls if _dom == "light"
        }
        self.assertEqual(
            {eid: [tuple(c) if c else None for c in v[:2]] + [v[2]] for eid, v in sent.items()},
            {STRIP: [None, (*COLOUR, 0), 40], "light.decke": [tuple(COLOUR), None, 40]},
        )

    async def test_test_light_sends_white_without_the_white_channel(self) -> None:
        h, room = self._harness()
        await h.engine.async_test_light(room, 80, 2700)
        sent = {d["entity_id"]: d for dom, _s, d in h.hass.services.calls if dom == "light"}
        self.assertEqual(sent[STRIP]["rgbw_color"], [255, 167, 87, 0])
        self.assertNotIn("color_temp_kelvin", sent[STRIP])
        self.assertEqual(sent["light.decke"]["color_temp_kelvin"], 2700)

    async def test_the_daylight_goes_on_until_someone_sets_a_colour(self) -> None:
        case = natural_light.SceneTests()
        for shown, follows in (((255, 173, 97), True), ((0, 0, 255), False)):
            with self.subTest(shown):
                h, room = case._harness(lights=[STRIP])
                h.engine.delivery._get_calibrations = lambda: {STRIP: RGB}
                await h.engine.async_natural_light(room)
                sent = case._sent(h)[-1]["rgbw_color"]
                self.assertEqual((sent[0], sent[3]), (255, 0))
                h.hass.states.set(
                    STRIP, "on", brightness=89, rgb_color=shown, rgbw_color=(*shown, 0)
                )
                self.assertEqual(bool(await case._follow(h, "nacht", 0.0)), follows)


class CheckTests(unittest.TestCase):
    def test_a_lamp_that_still_uses_its_white_channel_has_not_followed(self) -> None:
        want = target_check.wanted_look("turn_on", {"rgbw_color": [255, 255, 255, 0]})
        for rgbw, diff in (((255, 255, 255, 0), set()), ((0, 0, 0, 255), {"color"})):
            shown = target_check.Look(on=True, rgb=(255, 255, 255), rgbw=rgbw, xy=(0.32, 0.33))
            self.assertEqual(target_check.differences(want, shown), diff)


class RuntimeTests(RuntimeCase):
    def _sent(self) -> list[dict]:
        sent = [d for dom, _s, d in self.hass.services.calls if dom == "light"]
        self.hass.services.calls.clear()
        return sent

    async def test_the_choice_shows_on_the_lamp_at_once(self) -> None:
        shown = {"supported_color_modes": ["rgbw"], "rgb_color": tuple(COLOUR), "brightness": 90}
        self.hass.states.set(LIGHT, "on", **shown)
        await self.rt.save_light_calibration(LIGHT, RGB)
        (sent,) = self._sent()
        self.assertEqual(sent["rgbw_color"], [*COLOUR, 0])
        self.assertNotIn("brightness", sent)
        # A new brightness is no reason to send the colour again.
        both = combined.LightCalibration(rgb_only=True, brightness_scale=50)
        await self.rt.save_light_calibration(LIGHT, both)
        self.assertEqual(self._sent(), [])
        self.hass.states.set(LIGHT, "on", **shown)
        await self.rt.save_light_calibration(LIGHT, combined.LightCalibration())
        self.assertEqual(self._sent()[0]["rgb_color"], COLOUR)

        self.hass.states.set(LIGHT, "off", **shown)
        await self.rt.save_light_calibration(LIGHT, RGB)
        self.assertEqual(self._sent(), [])

    async def test_slider_of_the_correction(self) -> None:
        self.hass.states.set(LIGHT, "on", supported_color_modes=["rgbw"])
        res = await self.rt.preview_calibration(LIGHT, test_kelvin=2700, cal=RGB)
        (sent,) = self._sent()
        self.assertEqual(sent["rgbw_color"], [255, 167, 87, 0])
        self.assertNotIn("color_temp_kelvin", sent)
        self.assertEqual(res["effective_kelvin"], 2700)


if __name__ == "__main__":
    unittest.main()
