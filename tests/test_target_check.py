"""Soll-Ist-Abgleich: lamps that did not follow get the command again, people win."""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from typing import Any

from tests._ha_stub import FakeContext, load_submodule
from tests.test_rooms import Clock, FakeStates
from tests.test_runtime import LIGHT, RuntimeCase

activity_log = load_submodule("activity_log")
target_check = load_submodule("target_check")
delivery_mod = load_submodule("delivery")
models = load_submodule("models")

ZONE = "light.zone"
SPOT = "light.deckenlampe"
CORNER = "light.stehlampe"
PLUG = "switch.steckdose"
SCENE = "scene.abend"

WARM = {"brightness": 3, "color_temp_kelvin": 2200}
DAY = {"brightness": 250, "color_temp_kelvin": 4400}
BASE_LIGHT = {"brightness_pct": 1, "color_temp_kelvin": 2200}


class States(FakeStates):
    def async_all(self) -> list[Any]:
        return list(self._map.values())


class Home:
    """Lamps behind a bridge: a command changes nothing by itself, the tests report."""

    def __init__(self) -> None:
        self.clock = Clock()
        self.states = States()
        self.services = self
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.notes: list[tuple[str, str]] = []
        self.areas: dict[str, str] = {}
        self.check = target_check.TargetCheck(
            self,
            new_context=FakeContext,
            now=self.clock.now,
            call_later=self.clock.call_later,
            on_note=lambda room_id, text: self.notes.append((room_id, text)),
            area_of=self.areas.get,
        )
        self.data = {"iqlight": {"target_check": self.check}}
        self._ent_reg = SimpleNamespace(entities={})
        self.log = activity_log.ActivityLog(now=self.clock.now)
        for eid, name in ((SPOT, "Deckenlampe"), (CORNER, "Stehlampe")):
            self.states.set(eid, "off", friendly_name=name)
        self.states.set(ZONE, "off", entity_id={SPOT, CORNER}, is_hue_group=True)

    async def async_call(
        self, domain: str, service: str, data: dict[str, Any], blocking=False, context=None
    ) -> None:
        self.calls.append((domain, service, dict(data)))
        self.check.service_called(domain, service, data, context)

    async def send(self, service: str = "turn_on", domain: str = "light", **data: Any) -> None:
        data.setdefault("entity_id", ZONE)
        with self.log.action("base", room_id="wohnzimmer", room_name="Wohnzimmer"):
            await activity_log.async_switch(self, domain, service, data)

    async def someone(self, domain: str, service: str, **data: Any) -> None:
        """Another automation, the dashboard or a voice assistant."""
        await self.async_call(domain, service, data, context=FakeContext())
        self.calls.pop()

    def report(self, eid: str, state: str = "on", **attrs: Any) -> None:
        old = self.states.get(eid)
        keep = {k: v for k, v in old.attributes.items() if k in ("friendly_name", "entity_id")}
        if state == "on" and "color_temp_kelvin" in attrs:
            attrs = {"color_mode": "color_temp", **attrs}
        old, new = self.states.set(eid, state, **keep, **attrs)
        if self.check.wants_state(eid, old, new):
            self.check.state_changed(eid, old, new)

    async def wait(self, seconds: float) -> None:
        for _ in range(round(seconds)):
            await self.clock.advance(1)

    @property
    def repeats(self) -> list[tuple[str, str, dict[str, Any]]]:
        return self.calls[1:]


class TargetCheckTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.home = Home()

    async def test_lamps_fall_back_to_daylight(self) -> None:
        """1 % was reported, 98 % was shown. In the order a Hue bridge reports it."""
        home = self.home
        await home.send(**BASE_LIGHT)
        for eid in (SPOT, CORNER):  # first the old values, then what the bridge expects
            home.report(eid, **DAY)
            home.report(eid, **WARM)
        await home.wait(79)
        self.assertEqual(home.repeats, [])  # nothing to see yet: HA shows 1 %
        home.report(CORNER, brightness=250, color_temp_kelvin=2200)
        await home.wait(1)
        home.report(CORNER, **DAY)
        await home.wait(3)
        again = ("light", "turn_on", {**BASE_LIGHT, "entity_id": [CORNER]})
        self.assertEqual(home.repeats, [again])
        home.report(CORNER, **WARM)
        await home.wait(27)
        home.report(SPOT, **DAY)
        await home.wait(3)
        self.assertEqual([c[2]["entity_id"] for c in home.repeats], [[CORNER], [SPOT]])
        home.report(SPOT, **WARM)
        await home.wait(600)
        self.assertEqual(len(home.repeats), 2)
        entry = home.log.query()["entries"][-2]
        self.assertEqual(
            entry["text"],
            "Abgleich: Stehlampe zeigt 98 %, 4400 K statt 1 %, 2200 K → erneut gesendet",
        )
        self.assertEqual((entry["source"], entry["room"]), ("base", "Wohnzimmer"))
        self.assertEqual(home.notes[0], ("wohnzimmer", entry["text"]))

    async def test_old_values_right_after_the_command(self) -> None:
        home = self.home
        await home.send(**BASE_LIGHT)
        home.report(SPOT, **WARM)
        home.report(SPOT, **DAY)  # within the same second
        home.report(CORNER, **WARM)
        await home.wait(6)
        self.assertEqual(home.repeats, [])  # nobody knows yet that these are old values
        await home.wait(10)
        self.assertEqual([c[2]["entity_id"] for c in home.repeats], [[SPOT]])

    async def test_known_old_values_are_not_waited_for(self) -> None:
        home = self.home
        home.report(SPOT, **DAY)
        home.report(SPOT, "off")
        await home.send(**BASE_LIGHT)
        home.report(SPOT, **DAY)
        home.report(CORNER, **WARM)
        await home.wait(6)
        self.assertEqual([c[2]["entity_id"] for c in home.repeats], [[SPOT]])

    async def test_values_from_the_middle_of_the_fade(self) -> None:
        """The right value, then 60 % and seconds later the right one again."""
        home = self.home
        await home.send(**{**BASE_LIGHT, "brightness_pct": 98}, transition=1)
        for eid in (SPOT, CORNER):
            home.report(eid, brightness=250, color_temp_kelvin=2200)
        await home.wait(1)
        home.report(SPOT, brightness=153, color_temp_kelvin=2200)
        await home.wait(13)
        home.report(SPOT, brightness=250, color_temp_kelvin=2200)
        await home.wait(600)
        self.assertEqual(home.repeats, [])

    async def test_lamps_that_follow_get_no_second_command(self) -> None:
        home = self.home
        await home.send(**BASE_LIGHT)
        for eid in (SPOT, CORNER):
            home.report(eid, **WARM)
        await home.wait(100)
        home.report(SPOT, brightness=4, color_temp_kelvin=2198)  # rounding
        await home.wait(600)
        self.assertEqual(home.repeats, [])
        self.assertEqual(home.check._commands, {})

    async def test_gives_up_after_three_tries_and_says_so(self) -> None:
        home = self.home
        for eid in (SPOT, CORNER):
            home.report(eid, **DAY)
        await home.send(**BASE_LIGHT)
        home.report(CORNER, **WARM)
        await home.wait(600)
        self.assertEqual([c[2]["entity_id"] for c in home.repeats], [[SPOT]] * 3)
        entry = home.log.query()["entries"][0]
        self.assertIn("Deckenlampe zeigt 98 %, 4400 K statt 1 %, 2200 K → reagiert", entry["text"])
        self.assertEqual(entry["items"][0]["error"], "reagiert nicht")

    async def test_no_reaction_at_all(self) -> None:
        home = self.home
        await home.send(**BASE_LIGHT)
        home.report(CORNER, **WARM)
        await home.wait(6)
        self.assertEqual([c[2]["entity_id"] for c in home.repeats], [[SPOT]])
        self.assertIn("Deckenlampe zeigt aus statt an", home.notes[0][1])
        await home.wait(60)
        self.assertEqual(len(home.repeats), 3)

    async def test_lamp_that_does_not_go_off(self) -> None:
        home = self.home
        for eid in (SPOT, CORNER):
            home.report(eid, **DAY)
        await home.send("turn_off", transition=2)
        home.report(CORNER, "off")
        await home.wait(8)
        self.assertEqual(
            home.repeats,
            [("light", "turn_off", {"entity_id": [SPOT], "transition": 1.0})],
        )
        home.report(SPOT, "off")
        await home.wait(600)
        self.assertEqual(len(home.repeats), 1)

    async def test_check_ends_although_a_lamp_reports_all_the_time(self) -> None:
        home = self.home
        await home.send(**BASE_LIGHT)
        for second in range(300):
            home.report(SPOT, brightness=3, color_temp_kelvin=2200 + second % 2)
            await home.wait(1)
        old = new = home.states.get(SPOT)
        self.assertFalse(home.check.wants_state(SPOT, old, new))

    async def test_long_fades_are_not_disturbed(self) -> None:
        home = self.home
        for eid in (SPOT, CORNER):
            home.report(eid, **DAY)
        await home.send(**BASE_LIGHT, transition=60)
        for step in range(60):
            home.report(SPOT, brightness=250 - 4 * step, color_temp_kelvin=4400 - 36 * step)
            await home.wait(1)
        home.report(SPOT, **WARM)
        home.report(CORNER, **WARM)
        await home.wait(600)
        self.assertEqual(home.repeats, [])

    async def test_other_service_calls_end_the_check(self) -> None:
        calls = {
            "light": ("light", "turn_on", {"entity_id": SPOT}),
            "group": ("light", "turn_on", {"entity_id": ZONE}),
            "list": ("homeassistant", "turn_on", {"entity_id": [PLUG, SPOT]}),
            "all": ("light", "turn_on", {"entity_id": "all"}),
            "area": ("light", "turn_on", {"area_id": ["wohnzimmer"]}),
            "device": ("light", "turn_on", {"device_id": "abc"}),
            "unknown scene": ("scene", "turn_on", {"entity_id": "scene.irgendwas"}),
            "hue scene": ("scene", "turn_on", {"entity_id": SCENE}),
        }
        for name, (domain, service, data) in calls.items():
            with self.subTest(name):
                home = Home()
                home.areas.update({SPOT: "wohnzimmer", CORNER: "kueche"})
                home.states.set(ZONE, "off", entity_id=[SPOT], is_hue_group=True,
                                friendly_name="Zone")
                home.states.set(SCENE, "unknown", group_name="Zone")
                home.report(SPOT, **DAY)
                await home.send(**BASE_LIGHT)
                home.report(SPOT, **WARM)
                await home.wait(20)
                await home.someone(domain, service, **data)
                home.report(SPOT, **DAY)
                await home.wait(600)
                self.assertEqual(home.repeats, [])

    async def test_calls_that_do_not_concern_the_lamp(self) -> None:
        home = self.home
        home.areas.update({SPOT: "wohnzimmer", CORNER: "wohnzimmer"})
        home.report(SPOT, **DAY)
        home.report(SPOT, "off")
        await home.send(**BASE_LIGHT)
        home.report(SPOT, **WARM)
        home.report(CORNER, **WARM)
        await home.someone("light", "turn_on", entity_id="light.flur")
        await home.someone("light", "turn_on", area_id="kueche")
        await home.someone("climate", "set_temperature", area_id="wohnzimmer")
        await home.someone("homeassistant", "update_entity", entity_id=SPOT)
        home.report(SPOT, **DAY)
        await home.wait(6)
        self.assertEqual([c[2]["entity_id"] for c in home.repeats], [[SPOT]])

    async def test_new_values_from_the_hue_app_stay(self) -> None:
        home = self.home
        for eid in (SPOT, CORNER):
            home.report(eid, **DAY)
        await home.send(**BASE_LIGHT)
        for eid in (SPOT, CORNER):
            home.report(eid, **WARM)
        await home.wait(20)
        home.report(SPOT, brightness=120, color_temp_kelvin=2700)
        home.report(CORNER, brightness=3, color_mode="xy", xy_color=(0.7, 0.3))
        await home.wait(600)
        self.assertEqual(home.repeats, [])

    async def test_group_switched_off_elsewhere_stays_off(self) -> None:
        home = self.home
        await home.send(**BASE_LIGHT)
        for eid in (SPOT, CORNER):
            home.report(eid, **WARM)
        await home.wait(20)
        home.report(SPOT, "off")
        await home.wait(1)
        home.report(CORNER, "off")
        await home.wait(600)
        self.assertEqual(home.repeats, [])

    async def test_single_lamp_switched_off_elsewhere_stays_off(self) -> None:
        for seconds in (2, 40):  # also right after the command
            with self.subTest(seconds):
                home = Home()
                await home.send(**BASE_LIGHT)
                for eid in (SPOT, CORNER):
                    home.report(eid, **WARM)
                await home.wait(seconds)
                home.report(SPOT, "off")
                await home.wait(600)
                self.assertEqual(home.repeats, [])

    async def test_earlier_light_chosen_elsewhere_stays(self) -> None:
        """In the Hue app or at a switch of the bridge: Home Assistant only sees the result."""
        cases = {"one lamp that was on": (False, (SPOT,)), "all lamps": (True, (SPOT, CORNER))}
        for name, (off_before, changed) in cases.items():
            with self.subTest(name):
                home = Home()
                for eid in (SPOT, CORNER):
                    home.report(eid, **DAY)
                    if off_before:
                        home.report(eid, "off")
                await home.send(**BASE_LIGHT)
                for eid in (SPOT, CORNER):
                    home.report(eid, **WARM)
                await home.wait(20)
                for eid in changed:
                    home.report(eid, **DAY)
                    await home.wait(1)
                await home.wait(600)
                self.assertEqual(home.repeats, [])

    async def test_lamp_that_rounds_is_accepted(self) -> None:
        home = self.home
        for _ in range(3):
            await home.send(entity_id=SPOT, brightness_pct=1)
            home.report(SPOT, brightness=26)
            await home.wait(300)
            home.report(SPOT, "off")
        self.assertEqual(len(home.calls), 4)  # repeated once, then known
        home.report(SPOT, **DAY)
        await home.send(entity_id=SPOT, brightness_pct=1)
        await home.wait(6)
        self.assertEqual(len(home.calls), 6)  # 98 % is not what it rounds to

    async def test_range_of_the_lamp(self) -> None:
        home = self.home
        await home.send(entity_id=SPOT, **BASE_LIGHT)
        home.report(
            SPOT,
            brightness=3,
            color_temp_kelvin=2700,
            min_color_temp_kelvin=2700,
            max_color_temp_kelvin=6500,
        )
        await home.wait(600)
        self.assertEqual(home.repeats, [])

    async def test_colours(self) -> None:
        want = target_check.wanted_look
        red = target_check.Look(on=True, brightness=100, rgb=(120, 5, 0), xy=(0.69, 0.3))
        white = target_check.Look(on=True, brightness=100, kelvin=2700, white=True)
        cases = (
            ({"rgb_color": [255, 10, 0]}, red, set()),
            ({"hs_color": [0, 100]}, red, set()),
            ({"xy_color": [0.7, 0.3]}, red, set()),
            ({"rgb_color": [0, 0, 255]}, red, {"color"}),
            ({"color_temp_kelvin": 2700, "brightness": 100}, white, set()),
            ({"color_temp_kelvin": 4000, "brightness_pct": 10}, white, {"color", "brightness"}),
            ({"effect": "candle", "brightness": 10}, red, set()),
            ({"brightness": 0}, target_check.Look(on=False), set()),
            ({}, red, set()),
        )
        for data, look, diff in cases:
            with self.subTest(data):
                self.assertEqual(target_check.differences(want("turn_on", data), look), diff)
        coloured = target_check.Look(on=True, xy=(0.69, 0.3), white=True)
        cold = want("turn_on", {"color_temp_kelvin": 4000})
        self.assertEqual(target_check.differences(cold, coloured), {"color"})

    async def test_a_broken_check_never_stops_the_light(self) -> None:
        self.home.check.sending = None
        with self.assertLogs("custom_components.iqlight.activity_log", "ERROR"):
            await self.home.send(**BASE_LIGHT)
        self.assertEqual(len(self.home.calls), 1)

    async def test_lamp_comes_back_with_its_own_light(self) -> None:
        home = self.home
        await home.send(**BASE_LIGHT)
        home.report(CORNER, **WARM)
        home.report(SPOT, "unavailable")
        await home.wait(60)
        self.assertEqual(home.repeats, [])
        home.report(SPOT, brightness=255, color_temp_kelvin=2700)
        await home.wait(3)
        self.assertEqual([c[2]["entity_id"] for c in home.repeats], [[SPOT]])

    async def test_newer_command_counts(self) -> None:
        home = self.home
        for eid in (SPOT, CORNER):
            home.report(eid, **DAY)
            home.report(eid, "off")
        await home.send(**BASE_LIGHT)
        for eid in (SPOT, CORNER):
            home.report(eid, **WARM)
        await home.wait(10)
        await home.send(brightness_pct=31, color_temp_kelvin=2850)
        home.report(CORNER, brightness=79, color_temp_kelvin=2850)
        home.report(SPOT, brightness=79, color_temp_kelvin=2850)
        await home.wait(60)
        home.report(SPOT, **DAY)  # neither of the two arrived
        await home.wait(3)
        self.assertEqual(
            home.calls[2:],
            [
                (
                    "light",
                    "turn_on",
                    {"brightness_pct": 31, "color_temp_kelvin": 2850, "entity_id": [SPOT]},
                )
            ],
        )

    async def test_old_values_survive_a_night_off(self) -> None:
        home = self.home
        for eid in (SPOT, CORNER):
            home.report(eid, **DAY)
            home.report(eid, "off")
        await home.wait(3600)
        await home.send(**BASE_LIGHT)
        for eid in (SPOT, CORNER):
            home.report(eid, **WARM)
        for _ in range(3):  # only once: after that somebody wants it that way
            await home.wait(60)
            home.report(SPOT, **DAY)
            await home.wait(3)
            home.report(SPOT, **WARM)
        self.assertEqual([c[2]["entity_id"] for c in home.repeats], [[SPOT]])

    async def test_relay(self) -> None:
        home = self.home
        home.states.set(PLUG, "off")
        await home.send(domain="switch", entity_id=PLUG)
        await home.wait(6)
        self.assertEqual(home.repeats, [("switch", "turn_on", {"entity_id": [PLUG]})])
        home.report(PLUG)
        await home.wait(10)
        home.report(PLUG, "off")  # by hand
        await home.wait(600)
        self.assertEqual(len(home.repeats), 1)

    async def test_channels_of_a_combined_light(self) -> None:
        home = self.home
        combined = {"warm_entity_id": "light.ww", "cold_entity_id": "light.kw"}
        home.states.set("light.ww", "off")
        home.states.set("light.iqlight_kombi", "on", brightness=250, **combined)
        await home.send(entity_id="light.iqlight_kombi", brightness=10)
        home.report("light.iqlight_kombi", brightness=10, **combined)
        await home.wait(10)
        await home.someone("light", "turn_on", entity_id="light.ww", brightness=250)
        home.report("light.iqlight_kombi", brightness=250, **combined)
        await home.wait(600)
        self.assertEqual(home.repeats, [])


class SceneTests(unittest.IsolatedAsyncioTestCase):
    """Scenes do not tell their values, so only a fall back to the old light is noticed."""

    def setUp(self) -> None:
        self.home = Home()
        self.home.states.set(SCENE, "unknown", entity_id=[ZONE])
        for eid in (SPOT, CORNER):
            self.home.report(eid, **DAY)
            self.home.report(eid, "off")

    async def _scene(self) -> None:
        await self.home.send(domain="scene", entity_id=SCENE)
        for eid in (SPOT, CORNER):
            self.home.report(eid, brightness=80, color_temp_kelvin=2500)
        await self.home.wait(60)

    async def test_lamp_falls_back(self) -> None:
        await self._scene()
        self.home.report(SPOT, **DAY)
        await self.home.wait(3)
        self.assertEqual(self.home.repeats, [("scene", "turn_on", {"entity_id": SCENE})])

    async def test_mode_scene_repairs_one_lamp_without_recalling_the_scene(self) -> None:
        home = self.home
        with home.log.action("mode", mode="Abend"):
            await activity_log.async_switch(home, "scene", "turn_on", {"entity_id": SCENE})
        for eid in (SPOT, CORNER):
            home.report(eid, brightness=80, color_temp_kelvin=2500)
        await home.wait(60)
        await home.someone("light", "turn_on", entity_id=CORNER, brightness=20)
        home.report(SPOT, **DAY)
        await home.wait(3)
        self.assertEqual(home.repeats, [
            ("light", "turn_on", {"entity_id": SPOT, "brightness": 80, "color_temp_kelvin": 2500}),
        ])

    async def test_other_values_stay(self) -> None:
        await self._scene()
        self.home.report(SPOT, brightness=200, color_temp_kelvin=2500)
        await self.home.wait(600)
        self.assertEqual(self.home.repeats, [])

    async def test_scene_is_not_repeated_over_a_change_by_someone(self) -> None:
        await self._scene()
        await self.home.someone("light", "turn_on", entity_id=CORNER, brightness=20)
        self.home.report(SPOT, **DAY)
        await self.home.wait(600)
        self.assertEqual(self.home.repeats, [])

    async def test_moving_scenes_are_left_alone(self) -> None:
        await self.home.send(domain="scene", entity_id=SCENE)
        for eid in (SPOT, CORNER):
            self.home.report(eid, brightness=80, dynamics="dynamic_palette")
        await self.home.wait(60)
        self.home.report(SPOT, **DAY)
        await self.home.wait(600)
        self.assertEqual(self.home.repeats, [])


class RuntimeWiringTests(RuntimeCase):
    async def test_bus_events_reach_the_check(self) -> None:
        check = self.rt.target_check
        self.assertIs(self.hass.data["iqlight"]["target_check"], check)
        await self.rt.switch_all_lights(True)
        self.assertIn(LIGHT, check._commands)
        self.hass.bus.fire(
            "call_service",
            {"domain": "light", "service": "turn_off", "service_data": {"entity_id": LIGHT}},
            FakeContext(),
        )
        self.assertEqual(check._commands, {})
        await self.hass.change(LIGHT, "on", brightness=200)
        await self.hass.change(LIGHT, "off")
        self.assertEqual(check._last_on[LIGHT][0][0].brightness, 200)

    async def test_room_switched_off_is_not_corrected_any_more(self) -> None:
        await self.rt.set_room_enabled(self.room.id, True)
        await self.rt.switch_all_lights(True)
        await self.rt.set_enabled(False)
        self.assertIn(LIGHT, self.rt.target_check._commands)
        await self.rt.set_room_enabled(self.room.id, False)
        self.assertEqual(self.rt.target_check._commands, {})

    async def test_nothing_is_left_after_stopping(self) -> None:
        await self.rt.switch_all_lights(True)
        await self.rt.stop()
        self.assertEqual(self.rt.target_check._commands, {})
        self.assertNotIn("target_check", self.hass.data["iqlight"])
        self.assertEqual(self.hass.bus._listeners, [])


class PowerOnCheckTests(unittest.TestCase):
    def test_white_outside_the_range_of_the_lamp_is_not_an_error(self) -> None:
        item = models.ProfileItem(entity_id=LIGHT, brightness=3, color_temp_kelvin=2200)
        attrs = {"brightness": 3, "color_temp_kelvin": 2700, "min_color_temp_kelvin": 2700}
        state = SimpleNamespace(state="on", attributes=attrs)
        self.assertTrue(delivery_mod._item_matches_state(item, state))
        attrs["color_temp_kelvin"] = 4000
        self.assertFalse(delivery_mod._item_matches_state(item, state))


STRIP, PRESET, DEVICE = "light.streifen", "select.streifen_preset", "wled_device.strip"


class PresetTests(unittest.IsolatedAsyncioTestCase):
    """A preset counts as loaded once the strip has shown it, later changes stay."""

    def setUp(self) -> None:
        home = self.home = Home()
        home._ent_reg.entities.update(
            (eid, SimpleNamespace(entity_id=eid, device_id="strip", platform="wled", unique_id=uid))
            for eid, uid in ((STRIP, "mac_0"), (PRESET, "mac_preset"))
        )
        home.states.set(STRIP, "off", friendly_name="Streifen")
        home.states.set(PRESET, "unknown")

    async def _load(self, option: str = "Kino") -> None:
        await self.home.send("select_option", "select", entity_id=PRESET, option=option)

    async def test_loaded(self) -> None:
        home = self.home
        await self._load()
        home.report(PRESET, "Kino")
        home.report(STRIP, brightness=200, rgb_color=(255, 0, 0))
        self.assertFalse(home.check.presets)
        await home.wait(5)
        home.report(PRESET, "Balken")  # somebody else
        await home.wait(300)
        self.assertEqual(home.repeats, [])
        self.assertEqual(home.notes, [])

    async def test_command_got_lost(self) -> None:
        home = self.home
        await self._load()
        await home.wait(5)
        self.assertEqual(home.repeats, [])
        await home.wait(2)
        again = ("select", "select_option", {"entity_id": PRESET, "option": "Kino"})
        self.assertEqual(home.repeats, [again])
        self.assertEqual(
            home.notes,
            [("wohnzimmer", "Abgleich: Streifen zeigt kein Preset statt Preset Kino → "
              "erneut gesendet")],
        )
        home.report(PRESET, "Kino")
        await home.wait(300)
        self.assertEqual(home.repeats, [again])

    async def test_strip_falls_back(self) -> None:
        """It keeps the preset it had before the command."""
        home = self.home
        home.report(PRESET, "Abend")
        await self._load()
        await home.wait(60)
        self.assertEqual(len(home.repeats), 3)
        self.assertEqual(
            home.notes[-1],
            ("wohnzimmer", "Abgleich: Streifen zeigt Preset Abend statt Preset Kino → "
             "reagiert nicht"),
        )
        await home.wait(600)
        self.assertEqual(len(home.repeats), 3)

    async def test_something_else_happened(self) -> None:
        """Another preset, or a light that reports no preset: not the old state, so the
        command has arrived and somebody came afterwards."""
        for preset, light in (("Balken", {}), ("unknown", {"brightness": 90})):
            with self.subTest(preset=preset):
                self.setUp()
                home = self.home
                await self._load()
                home.report(PRESET, preset)
                home.report(STRIP, **light)
                await home.wait(300)
                self.assertEqual(home.repeats, [])

    async def test_strip_is_away(self) -> None:
        """It gets the preset as soon as it is there again, for four minutes."""
        for seconds, again in ((100, 1), (300, 0)):
            with self.subTest(seconds=seconds):
                self.setUp()
                home = self.home
                await self._load()
                home.report(PRESET, "unavailable")
                home.report(STRIP, "unavailable")
                await home.wait(seconds)
                self.assertEqual(home.repeats, [])
                home.report(STRIP, "off")
                home.report(PRESET, "unknown")
                await home.wait(5)
                self.assertEqual(len(home.repeats), again)

    async def test_others_decide(self) -> None:
        """Whoever switches the strip in Home Assistant ends the check, at once."""
        for domain, service, data in (
            ("select", "select_option", {"entity_id": PRESET, "option": "Balken"}),
            ("select", "select_option", {"device_id": "strip", "option": "Balken"}),
            ("light", "turn_off", {"entity_id": STRIP}),
            ("light", "turn_off", {"area_id": "wohnzimmer"}),
            ("light", "turn_on", {"device_id": ["strip"]}),
        ):
            with self.subTest(service=service, data=data):
                self.setUp()
                home = self.home
                await self._load()
                await home.someone(domain, service, **data)
                await home.wait(300)
                self.assertEqual(home.repeats, [])

    async def test_last_command_counts(self) -> None:
        """Preset and light switch the same strip, IQLight only checks the last one."""
        home = self.home
        await self._load()
        await home.send(entity_id=STRIP, brightness=100)
        self.assertFalse(home.check.presets)
        home.report(STRIP, brightness=100)
        await home.wait(10)
        await self._load()
        home.report(PRESET, "Kino")
        home.report(STRIP, brightness=255)
        await home.wait(300)
        self.assertEqual(len(home.calls), 3)

    async def test_mode_is_over(self) -> None:
        home = self.home
        for source, left in (("mode", False), ("motion", True)):
            with home.log.action(source, mode="Abend"):
                await activity_log.async_switch(
                    home, "select", "select_option", {"entity_id": PRESET, "option": "Kino"}
                )
            home.check.release_mode_commands()
            self.assertEqual(bool(home.check.presets), left)

    async def test_other_selectors(self) -> None:
        """Only WLED presets are checked."""
        home = self.home
        home.states.set("select.modus", "a")
        await home.send("select_option", "select", entity_id="select.modus", option="b")
        self.assertFalse(home.check.presets)


if __name__ == "__main__":
    asyncio.run(unittest.main())
