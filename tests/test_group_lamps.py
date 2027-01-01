"""A lamp that a room only has as part of a Hue group can have its own „Ausnahme“."""

from __future__ import annotations

import itertools
import unittest

from tests.test_base_light import HOME, PERSON, SWITCH, Outside
from tests.test_rooms import models, room_models

GROUP = "light.ankleide"
SPOT_1, SPOT_2, SPOT_3 = SPOTS = [f"light.ankleide_spot_{n}" for n in (1, 2, 3)]
STRIP = "light.led_ankleide"
OFF = {"mode": "off"}
WHITE = {"supported_color_modes": ["color_temp"]}


class Hue:
    """Switches the lamps of a group together, the group is on while one of them is."""

    def __init__(self, hass) -> None:
        self.hass, self.services = hass, hass.services
        self.calls = self.services.calls
        self.members = SPOTS

    def lamp(self, eid: str, state: str, **values) -> None:
        values = values if state == "on" else {}
        self.hass.states.set(eid, state, **WHITE, **values)

    def report(self) -> None:
        on = [s for s in map(self.hass.states.get, self.members) if s.state == "on"]
        levels = [s.attributes.get("brightness", 255) for s in on]
        values = {"brightness": round(sum(levels) / len(levels))} if levels else {}
        self.hass.states.set(
            GROUP, "on" if on else "off", **WHITE, **values,
            entity_id=set(self.members), is_hue_group=True, friendly_name="Ankleide",
        )

    async def async_call(self, domain, service, data, blocking=False, context=None) -> None:
        self.calls.append((domain, service, dict(data)))
        ids = data["entity_id"]
        values = {k: data[k] for k in ("brightness", "color_temp_kelvin") if k in data}
        if "brightness_pct" in data:
            values["brightness"] = round(data["brightness_pct"] * 255 / 100)
        for eid in ids if isinstance(ids, list) else [ids]:
            for lamp in self.members if eid == GROUP else [eid]:
                before = self.hass.states.get(lamp).attributes
                kept = {k: before[k] for k in ("brightness", "color_temp_kelvin") if k in before}
                self.lamp(lamp, "on" if service == "turn_on" else "off", **{**kept, **values})
        self.report()


class Dressing(Outside):
    """Ankleide: a Hue group and a strip. The mode has 1 % Grundlicht for every room."""

    def __init__(self, base: dict | None = None, *, hour: int = 16, room=None, **rules) -> None:
        room = {
            "lights": [GROUP, STRIP], "motion_sensors": [PERSON], "motion_targets": {},
            "windows": [], **(room or {}),
        }
        self.base_look = {"brightness_pct": 1, "kelvin": 2200, **(base or {})}
        super().__init__(hour=hour, room=room)
        self.mode.base_light = room_models.BaseLight.global_from_dict(
            {"enabled": True, "light": self.base_look,
             "conditions": [{"entity_id": HOME, "state": "on"}]}
        )
        self.mode.room_defaults.motion_brightness_pct = 100
        self.mode.room_defaults.switch_action = "toggle"
        self.rules(**rules)
        self.hue = Hue(self.hass)
        for lamp in (*SPOTS, STRIP):
            self.hue.lamp(lamp, "off")
        self.hue.report()
        self.hass.services.async_call = self.hue.async_call

    def rules(self, base: dict | None = None, motion: dict | None = None, **more) -> None:
        raw = {"base_light_overrides": base or {}, "motion_light_overrides": motion or {}, **more}
        self.mode.rooms[self.room.id] = room_models.ModeRoomSettings.from_dict(
            raw, self.mode.room_defaults
        )

    async def save(self, *args, **more) -> None:
        """Like `IQLightRuntime.save_profile`: everything that looks at edited rules."""
        looks = self.engine.live.looks()
        self.rules(*args, **more)
        changed = self.engine.live.changed(looks)
        self.engine.rules_changed()
        await self.engine.live.async_show(changed)
        await self.engine.base.async_tick()

    def shows(self) -> list[int]:
        """Percent of the three spots and the strip, 0 = off."""
        return [round(self.light(lamp) * 100 / 255) for lamp in (*SPOTS, STRIP)]

    def sent(self) -> set[str]:
        ids = [data["entity_id"] for _domain, _service, data in self.hue.calls]
        return {eid for each in ids for eid in (each if isinstance(each, list) else [each])}

    async def press(self) -> None:
        await self.clock.advance(5)
        await self.change(SWITCH, f"t{self.clock.t}")


class BaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_lamp_of_the_group_has_no_grundlicht(self) -> None:
        o = Dressing()
        o.rules({SPOT_1: OFF})
        await o.until(18)
        self.assertEqual(o.shows(), [0, 1, 1, 1])
        self.assertEqual(o.sent(), {SPOT_2, SPOT_3, STRIP})
        await o.until(9)
        self.assertEqual(o.shows(), [0, 0, 0, 0])

    async def test_without_exception_the_group_gets_one_command(self) -> None:
        o = Dressing()
        await o.until(18)
        self.assertEqual(o.shows(), [1, 1, 1, 1])
        self.assertEqual(o.sent(), {GROUP, STRIP})
        self.assertEqual(o.status()["groups"][0]["lights"], [GROUP, STRIP])

    async def test_a_lamp_with_its_own_grundlicht(self) -> None:
        o = Dressing()
        o.rules({SPOT_2: {"brightness_pct": 20, "kelvin": 3000}})
        await o.until(18)
        self.assertEqual(o.shows(), [1, 20, 1, 1])
        kelvin = [o.hass.states.get(s).attributes["color_temp_kelvin"] for s in SPOTS]
        self.assertEqual(kelvin, [2200, 3000, 2200])

    async def test_only_one_lamp_of_the_group_has_grundlicht(self) -> None:
        o = Dressing()
        o.rules({GROUP: OFF, SPOT_3: {"brightness_pct": 5}})
        await o.until(18)
        self.assertEqual(o.shows(), [0, 0, 5, 1])
        group = o.status()["groups"][0]
        self.assertEqual((group["source"], group["base_lights"]), ("base", [SPOT_3, STRIP]))
        self.assertEqual(group["lights_on"], [SPOT_3, STRIP])
        self.assertFalse(o.status()["lights_on"])
        # Motion lights all of them, and afterwards only this lamp stays on.
        await o.pulse(PERSON)
        self.assertEqual(o.shows(), [100, 100, 100, 100])
        o.hue.calls.clear()
        await o.minutes(3)
        self.assertEqual(o.shows(), [0, 0, 5, 1])
        self.assertNotIn(GROUP, o.sent())  # else the lamp would go off in between
        # For the wall switch the Grundlicht counts as off.
        await o.press()
        self.assertEqual(o.shows(), [100, 100, 100, 100])
        await o.press()
        self.assertEqual(o.shows(), [0, 0, 0, 0])

    async def test_motion_and_back(self) -> None:
        o = Dressing()
        o.rules({SPOT_1: OFF})
        await o.until(18)
        await o.pulse(PERSON)
        self.assertEqual(o.shows(), [100, 100, 100, 100])
        group = o.status()["groups"][0]
        self.assertEqual((group["source"], group["lights_on"]), ("motion", [GROUP, STRIP]))
        self.assertEqual(group["off_action"], "base")
        await o.minutes(3)
        self.assertEqual(o.shows(), [0, 1, 1, 1])
        self.assertEqual(o.status()["groups"][0]["base_lights"], [GROUP, STRIP])

    async def test_switch(self) -> None:
        o = Dressing()
        o.rules({SPOT_1: OFF})
        await o.until(18)
        await o.press()
        self.assertEqual(o.shows(), [100, 100, 100, 100])
        await o.press()
        self.assertEqual(o.shows(), [0, 0, 0, 0])

    async def test_edit_while_it_is_on(self) -> None:
        o = Dressing()
        await o.until(18)
        for rules, shown in (
            ({SPOT_1: OFF}, [0, 1, 1, 1]),
            ({SPOT_1: OFF, SPOT_2: {"brightness_pct": 30}}, [0, 30, 1, 1]),
            ({SPOT_1: {"brightness_pct": 8}}, [8, 1, 1, 1]),
            ({}, [1, 1, 1, 1]),
            ({GROUP: OFF}, [0, 0, 0, 1]),
            ({GROUP: OFF, SPOT_3: {"brightness_pct": 5}}, [0, 0, 5, 1]),
            ({GROUP: OFF}, [0, 0, 0, 1]),
            ({SPOT_3: OFF}, [1, 1, 0, 1]),
            ({}, [1, 1, 1, 1]),
        ):
            await o.save(rules)
            self.assertEqual(o.shows(), shown, rules)
        await o.until(9)
        self.assertEqual(o.shows(), [0, 0, 0, 0])

    async def test_edit_does_not_switch_on_what_someone_switched_off(self) -> None:
        o = Dressing()
        await o.until(18)
        for lamp in (*SPOTS, STRIP):
            o.hue.lamp(lamp, "off")
        o.hue.report()
        await o.minutes(1)
        await o.save({SPOT_1: {"brightness_pct": 8}})
        await o.save({SPOT_1: {"brightness_pct": 8}}, {SPOT_2: OFF})
        self.assertEqual(o.shows(), [0, 0, 0, 0])

    async def test_exception_for_motion_only(self) -> None:
        """The Grundlicht of the group also holds for its lamp, and the other way round."""
        o = Dressing()
        o.rules({GROUP: {"brightness_pct": 10}}, {SPOT_1: {"brightness_pct": 40}})
        await o.until(18)
        self.assertEqual(o.shows(), [10, 10, 10, 1])
        await o.pulse(PERSON)
        self.assertEqual(o.shows(), [40, 100, 100, 100])
        await o.minutes(3)
        self.assertEqual(o.shows(), [10, 10, 10, 1])
        o = Dressing()
        o.rules({SPOT_1: {"brightness_pct": 40}}, {GROUP: {"brightness_pct": 10}})
        await o.until(18)
        self.assertEqual(o.shows(), [40, 1, 1, 1])
        await o.pulse(PERSON)
        self.assertEqual(o.shows(), [10, 10, 10, 100])

    async def test_eigene(self) -> None:
        base = {"enabled": True, "always": True, "light": {"brightness_pct": 10}}
        o = Dressing()
        for own, lights, shown in (
            ({SPOT_1: {"brightness_pct": 50}}, [], [50, 10, 10, 10]),
            ({SPOT_1: {"brightness_pct": 50}}, [GROUP], [50, 10, 10, 0]),
            ({SPOT_1: OFF}, [GROUP], [0, 10, 10, 0]),
            ({SPOT_1: {"brightness_pct": 50}}, [STRIP], [0, 0, 0, 10]),
        ):
            mine = {**base, "own": own, "lights": lights}
            await o.save(use_global_base_light=False, base_light=mine)
            self.assertEqual(o.shows(), shown, (own, lights))

    async def test_a_new_mode_without_grundlicht(self) -> None:
        o = Dressing()
        o.rules({GROUP: OFF, SPOT_3: {"brightness_pct": 5}})
        await o.until(18)
        party = models.LightProfile.from_dict({"id": "party", "name": "P"})
        o.cfg.profiles["party"] = party
        o.mode_id = "party"
        await o.engine.async_mode_activated(party)
        self.assertEqual(o.shows(), [0, 0, 0, 0])

    async def test_test_button(self) -> None:
        o = Dressing()
        await o.until(18)
        settings = room_models.ModeRoomSettings.from_dict({
            "use_global_base_light": False,
            "base_light": {
                "enabled": True, "light": {"brightness_pct": 1}, "lights": [GROUP, STRIP],
                "own": {GROUP: OFF, SPOT_1: {"brightness_pct": 60}},
            },
        })
        await o.engine.async_preview_base(o.room, settings, "light")
        self.assertEqual(o.shows()[0], 60)
        await o.clock.advance(31)
        self.assertEqual(o.shows(), [1, 1, 1, 1])


class MotionTests(unittest.IsolatedAsyncioTestCase):
    async def test_rules_for_one_lamp(self) -> None:
        for daylight in (False, True):
            for own, shown in (
                ({SPOT_1: OFF}, [0, 100, 100, 100]),
                ({SPOT_1: {"brightness_pct": 30}}, [30, 100, 100, 100]),
                ({GROUP: OFF, SPOT_1: {"brightness_pct": 30}}, [30, 0, 0, 100]),
                ({GROUP: {"brightness_pct": 50}, SPOT_2: OFF}, [50, 0, 50, 100]),
            ):
                o = Dressing()
                o.mode.room_defaults.motion_daylight = daylight
                o.rules(None, own)
                await o.pulse(PERSON)
                self.assertEqual(o.shows(), shown, own)
                await o.minutes(3)
                self.assertEqual(o.shows(), [0, 0, 0, 0], own)

    async def test_rules_of_one_sensor(self) -> None:
        o = Dressing()
        sensor = {PERSON: {"light_overrides": {SPOT_1: {"brightness_pct": 30}, SPOT_2: OFF}}}
        o.rules(sensor_overrides=sensor)
        await o.pulse(PERSON)
        self.assertEqual(o.shows(), [30, 0, 100, 100])

    async def test_edit_while_the_light_is_on(self) -> None:
        o = Dressing()
        await o.change(PERSON, "on")
        for own, shown in (
            ({SPOT_1: {"brightness_pct": 30}}, [30, 100, 100, 100]),
            ({SPOT_1: {"brightness_pct": 30}, SPOT_2: OFF}, [30, 0, 100, 100]),
            ({SPOT_2: OFF}, [100, 0, 100, 100]),
            ({}, [100, 100, 100, 100]),
            ({GROUP: {"brightness_pct": 50}}, [50, 50, 50, 100]),
            ({GROUP: {"brightness_pct": 50}, SPOT_3: {"brightness_pct": 7}}, [50, 50, 7, 100]),
            ({GROUP: OFF, SPOT_3: {"brightness_pct": 7}}, [0, 0, 7, 100]),
            ({}, [100, 100, 100, 100]),
        ):
            await o.save(None, own)
            self.assertEqual(o.shows(), shown, own)
        await o.save(None, {SPOT_1: {"brightness_pct": 30}})
        await o.change(PERSON, "off")
        await o.minutes(3)
        self.assertEqual(o.shows(), [0, 0, 0, 0])

    async def test_dimmed_before_off_leaves_a_dark_lamp_dark(self) -> None:
        o = Dressing()
        o.mode.room_defaults.motion_dim_before_off = True
        o.mode.room_defaults.motion_dim_percent = 50
        o.rules(None, {SPOT_1: OFF})
        await o.pulse(PERSON)
        await o.clock.advance(121)
        self.assertEqual(o.shows(), [0, 50, 50, 50])
        await o.pulse(PERSON)
        self.assertEqual(o.shows(), [0, 100, 100, 100])

    async def test_bright_and_back_keeps_each_lamp(self) -> None:
        o = Dressing(room={"motion_sensors": []})
        o.mode.room_defaults.switch_action = "bright_normal"
        o.rules({SPOT_1: {"brightness_pct": 9}})  # by day, so there is no Grundlicht
        o.hue.lamp(SPOT_2, "on", brightness=51)
        o.hue.report()
        await o.press()
        self.assertEqual(o.shows(), [100, 100, 100, 100])
        await o.press()
        self.assertEqual(o.shows(), [0, 20, 0, 0])

    async def test_correction_of_the_group_also_holds_for_single_lamps(self) -> None:
        cal = models.LightCalibration.from_dict({"brightness_scale": 50})
        for daylight in (False, True):
            o = Dressing()
            o.cfg.light_calibrations[GROUP] = cal
            o.engine.delivery._get_calibrations = lambda o=o: o.cfg.light_calibrations
            o.mode.room_defaults.motion_daylight = daylight
            o.rules(None, {SPOT_1: {"brightness_pct": 30}})
            await o.pulse(PERSON)
            self.assertEqual(o.shows(), [30, 50, 50, 100])

    async def test_sensor_and_switch_for_the_group_only(self) -> None:
        targets = {"motion_targets": {PERSON: [GROUP]}, "switch_targets": {SWITCH: [STRIP]}}
        o = Dressing(room=targets)
        o.rules(None, {SPOT_1: {"brightness_pct": 30}})
        self.assertEqual(
            [g.lights for g in o.engine._eff(o.room).control_groups()], [[GROUP, SPOT_1], [STRIP]]
        )
        await o.pulse(PERSON)
        self.assertEqual(o.shows(), [30, 100, 100, 0])
        await o.press()
        self.assertEqual(o.shows(), [30, 100, 100, 100])
        await o.minutes(3)
        self.assertEqual(o.shows(), [0, 0, 0, 100])

    async def test_all_lights(self) -> None:
        o = Dressing()
        o.rules({SPOT_1: OFF}, {SPOT_2: OFF})
        await o.engine.async_switch_all(True)
        self.assertEqual(o.shows(), [100, 100, 100, 100])
        await o.engine.async_switch_all(False)
        self.assertEqual(o.shows(), [0, 0, 0, 0])


class GroupTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_group_is_unreachable_for_a_while(self) -> None:
        o = Dressing()
        o.rules({SPOT_1: OFF})
        self.assertEqual(o.engine._eff(o.room).lights, [GROUP, SPOT_1, STRIP])
        o.hass.states.set(GROUP, "unavailable", **WHITE)
        self.assertEqual(o.engine._eff(o.room).lights, [GROUP, SPOT_1, STRIP])

    async def test_a_lamp_that_left_the_group(self) -> None:
        o = Dressing()
        o.rules({SPOT_1: OFF, "light.irgendwo": OFF})
        o.hue.members = [SPOT_2, SPOT_3]
        o.hue.report()
        self.assertEqual(o.engine._eff(o.room).lights, [GROUP, STRIP])
        await o.until(18)
        self.assertEqual(o.sent(), {GROUP, STRIP})

    async def test_a_relay_for_the_power_is_no_lamp(self) -> None:
        o = Dressing(room={"power_switches": ["switch.strom"]})
        o.hue.members = [*SPOTS, "switch.strom"]
        o.hue.lamp("switch.strom", "on")
        o.hue.report()
        o.rules({"switch.strom": OFF})
        self.assertEqual(o.engine._eff(o.room).lights, [GROUP, STRIP])

    async def test_the_room_has_the_lamp_itself(self) -> None:
        o = Dressing(room={"lights": [SPOT_1, GROUP, STRIP]})
        o.rules({SPOT_1: OFF})
        self.assertEqual(o.engine._eff(o.room).lights, [SPOT_1, GROUP, STRIP])
        self.assertNotIn("inside", o.status()["groups"][0])

    async def test_any_order_of_events_ends_with_the_rules(self) -> None:
        """Motion, wall switch and edits in every order: afterwards each lamp is right."""
        edits = [
            ({SPOT_1: OFF}, {SPOT_2: {"brightness_pct": 30}}),
            ({GROUP: OFF, SPOT_3: {"brightness_pct": 5}}, {SPOT_1: OFF}),
            ({}, {GROUP: OFF, SPOT_1: {"brightness_pct": 40}}),
            ({}, {}),
        ]

        def expected(own: dict, standard: int) -> list[int]:
            looks = [own.get(s, own.get(GROUP, {})) for s in SPOTS] + [{}]
            return [
                0 if look.get("mode") == "off" else look.get("brightness_pct", standard)
                for look in looks
            ]

        for first, second in itertools.permutations(edits, 2):
            for steps in itertools.product(("motion", "switch", "none"), repeat=2):
                with self.subTest(first=first, second=second, steps=steps):
                    o = Dressing(hour=18)
                    o.rules(*first)
                    await o.minutes(1)
                    self.assertEqual(o.shows(), expected(first[0], 1))
                    for step, rules in zip(steps, (second, first), strict=True):
                        if step == "motion":
                            await o.pulse(PERSON)
                        elif step == "switch":
                            await o.press()
                        await o.save(*rules)
                        if step == "switch":
                            await o.press()  # off again
                            self.assertEqual(o.shows(), [0, 0, 0, 0])
                            await o.press()
                            self.assertEqual(o.shows(), [100, 100, 100, 100])
                            await o.press()
                            await o.minutes(60)
                        else:
                            await o.minutes(5)
                        self.assertEqual(o.shows(), expected(rules[0], 1))


if __name__ == "__main__":
    unittest.main()
