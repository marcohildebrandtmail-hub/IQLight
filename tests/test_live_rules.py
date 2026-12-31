"""Saved light values reach the light that motion has switched on right away."""

from __future__ import annotations

import asyncio
import itertools
import unittest
from typing import Any

from tests.test_daylight import _phase, models
from tests.test_motion_lamps import (
    CEILING,
    FLOOR,
    LAMPS,
    MOTION,
    MOTION_2,
    OWN,
    RED,
    RELAY,
    SHELF,
    SWITCH,
    WINDOW,
    Kitchen,
)
from tests.test_rooms import FakeServices
from tests.test_runtime import LIGHT, RuntimeCase
from tests.test_runtime import MOTION as SENSOR

BED = "input_boolean.im_bett"
PRESET = "select.regal_preset"
SCENES = {
    "scene.essen": {CEILING: 111, SHELF: 112, FLOOR: 113},
    "scene.film": {CEILING: 21, SHELF: 22, FLOOR: 23},
    "scene.regal": {SHELF: 77},
    "scene.boden": {FLOOR: 78},
}


class Lamps(FakeServices):
    """Lamps that keep their values until they get others, and scenes that set them."""

    def __init__(self, states: Any) -> None:
        super().__init__(states)
        self.slow: asyncio.Event | None = None

    def _show(self, eid: str, state: str, **values: Any) -> None:
        old = self._states.get(eid)
        attrs = dict(getattr(old, "attributes", None) or {})
        if "color_temp_kelvin" in values or "rgb_color" in values:
            attrs = {k: v for k, v in attrs.items() if k not in ("color_temp_kelvin", "rgb_color")}
        self._states.set(eid, state, **{**attrs, **values})

    async def async_call(self, domain, service, data, blocking=False, context=None) -> None:
        self.calls.append((domain, service, dict(data)))
        if self.slow is not None:
            await self.slow.wait()
        if domain == "scene":
            for eid, brightness in SCENES[data["entity_id"]].items():
                self._show(eid, "on", brightness=brightness, color_temp_kelvin=2222)
            return
        if domain == "select":
            self._states.set(data["entity_id"], data["option"])
            return
        ids = data["entity_id"]
        values = {k: data[k] for k in ("brightness", "color_temp_kelvin") if k in data}
        if "brightness_pct" in data:
            values["brightness"] = round(data["brightness_pct"] * 255 / 100)
        if "rgb_color" in data:
            values["rgb_color"] = tuple(data["rgb_color"])
        for eid in ids if isinstance(ids, list) else [ids]:
            self._show(eid, "on" if service == "turn_on" else "off", **values)


class LiveKitchen(Kitchen):
    def __init__(self, own: dict | None = None, **settings) -> None:
        super().__init__(own, **settings)
        self.hass.services = Lamps(self.hass.states)
        self.phase = _phase("tag")
        for scene, lamps in SCENES.items():
            self.hass.states.set(scene, "scening", entity_id=list(lamps))
        self.hass.states.set(BED, "off")

    async def save(self, own: dict | None = None, **settings) -> list[tuple]:
        """Like the runtime does it. Returns the commands this leads to."""
        self.hass.services.calls.clear()
        looks = self.engine.live.looks()
        self.rules(own, **settings)
        changed = self.engine.live.changed(looks)
        self.engine.rules_changed()
        await self.engine.live.async_show(changed)
        return self.hass.services.calls

    def shown(self, lamp: str) -> tuple:
        state = self.hass.states.get(lamp)
        attrs = state.attributes
        return (
            state.state,
            attrs.get("brightness"),
            attrs.get("color_temp_kelvin"),
            attrs.get("rgb_color"),
        )


def _bed(**raw: Any) -> dict:
    return {"variants": [{"name": "Im Bett", "conditions": [{"entity_id": BED}], **raw}]}


def _grundlicht(**motion: Any) -> dict:
    return {"base_light": {"enabled": True, "always": True, "motion": motion}}


DAY = {"behavior": {"motion_daylight": True}}
# „Ausnahmen“: a scene for one lamp, another one stays off.
SCENE_AND_OFF = {SHELF: {"mode": "scene", "scenes": ["scene.regal"]}, FLOOR: {"mode": "off"}}
# Every way the rules can say what motion switches on.
RULES: dict[str, dict] = {
    "plain": {},
    "plain, own lamps": {"own": OWN},
    "plain, a colour": {"own": {SHELF: {"brightness_pct": 30, "rgb": list(RED)}}},
    "day curve": DAY,
    "day curve, own lamps": {"own": OWN, **DAY},
    "day curve, darker": {"daylight_scale": 50, **DAY},
    "day curve, fixed values": {
        "daylight_phases": {
            "tag": {
                "items": [
                    {"entity_id": SHELF, "state": "on", "brightness": 5},
                    {"entity_id": FLOOR, "state": "off"},
                    {"entity_id": RELAY, "state": "off"},
                ]
            }
        },
        **DAY,
    },
    "day curve, scene for one lamp": {
        "own": {FLOOR: {"brightness_pct": 9}},
        "daylight_phases": {"tag": {"scene": "scene.regal"}},
        **DAY,
    },
    "scene": {"motion_scene": "scene.essen"},
    "scene of the sensor": {
        "motion_scene": "scene.essen",
        "sensor_overrides": {MOTION: {"scene": "scene.film"}},
    },
    "colour of the sensor in daylight": {
        **DAY,
        "sensor_overrides": {MOTION: {"rgb_color": list(RED), "brightness_pct": 35}},
    },
    "scene of the sensor in daylight": {
        **DAY,
        "sensor_overrides": {MOTION: {"scene": "scene.film"}},
    },
    "scene of the door": {
        "motion_scene": "scene.essen",
        "window_overrides": {WINDOW: {"scene": "scene.film"}},
    },
    "variant with a colour": {
        "own": OWN,
        **_bed(light_mode="color", rgb_color=list(RED), brightness_pct=10),
    },
    "variant with a scene": {"own": OWN, **_bed(light_mode="scene", scene="scene.film")},
    "plain, exceptions": {"own": SCENE_AND_OFF},
    "Global, exceptions": {"own": SCENE_AND_OFF, "use_global_motion": True},
    "Global, own lamps": {"own": OWN, "use_global_motion": True},
    "exceptions, relay stays off": {"own": {RELAY: {"mode": "off"}}},
    "exceptions, scene of other lamps": {
        "own": {CEILING: {"mode": "scene", "scenes": ["scene.essen"]}}
    },
    "day curve, exceptions": {"own": SCENE_AND_OFF, **DAY},
    "day curve, exceptions and fixed values": {
        "own": {SHELF: {"mode": "off"}, FLOOR: {"mode": "scene", "scenes": ["scene.boden"]}},
        "daylight_phases": {
            "tag": {"items": [{"entity_id": SHELF, "state": "on", "brightness": 5}]}
        },
        **DAY,
    },
    "day curve, exceptions and a scene": {
        "own": {SHELF: {"mode": "off"}, FLOOR: {"mode": "scene", "scenes": ["scene.boden"]}},
        "daylight_phases": {"tag": {"scene": "scene.regal"}},
        **DAY,
    },
    "Grundlicht, exceptions": {
        "own": SCENE_AND_OFF,
        **_grundlicht(mode="light", brightness_pct=70, kelvin=3000),
    },
    "Grundlicht, plain motion": _grundlicht(),
    "Grundlicht, plain motion, own lamps": {"own": OWN, **_grundlicht()},
    "Grundlicht, own motion light": {
        "own": OWN,
        **_grundlicht(mode="light", brightness_pct=70, kelvin=3000),
    },
    "Grundlicht, scenes": _grundlicht(mode="scene", scenes=["scene.regal"], brightness_pct=60),
}
# A scene leaves every lamp alone that is not part of it.
ONLY_SCENE = {
    "scene",
    "scene of the sensor",
    "scene of the sensor in daylight",
    "scene of the door",
    "variant with a scene",
}
DOOR = {"use_global_window": False}
ROOMS: dict[str, dict] = {
    "one group": {},
    "two switches": {"switches": [SWITCH, "event.b"], "switch_targets": {"event.b": [SHELF]}},
    "lamps of a sensor": {"motion_targets": {MOTION: LAMPS, MOTION_2: [SHELF]}},
}


def _rules(name: str, trigger: str) -> dict:
    rules = {**DOOR, **RULES[name]}
    window = "light_while_open" if trigger == WINDOW else "normal"
    rules["behavior"] = {"window_action": window, **rules.get("behavior", {})}
    return rules


class LikeTheNextMotionTests(unittest.IsolatedAsyncioTestCase):
    """After saving the lamps show what the next motion would give, for every rule."""

    async def test_one_sensor_can_change_the_colour_of_existing_motion_light(self) -> None:
        k = LiveKitchen(
            use_global_motion=True,
            sensor_overrides={MOTION_2: {"rgb_color": list(RED), "brightness_pct": 25}},
        )
        mode = k.cfg.profiles["normal"]
        mode.room_defaults.motion_daylight = True
        settings = mode.room_settings(k.room.id)
        self.assertTrue(settings.use_global_motion)
        self.assertEqual(
            settings.from_dict(settings.to_dict()).sensor_overrides, settings.sensor_overrides
        )

        await k.change(MOTION, "on")
        self.assertNotEqual(k.hass.states.get(CEILING).attributes.get("rgb_color"), RED)
        await k.change(MOTION_2, "on")
        self.assertEqual(k.hass.states.get(CEILING).attributes.get("rgb_color"), RED)
        self.assertEqual(k.hass.states.get(CEILING).attributes.get("brightness"), 64)

        k.hass.services.calls.clear()
        await k.engine.async_phase_changed()
        self.assertEqual(k.hass.services.calls, [])
        self.assertEqual(k.hass.states.get(CEILING).attributes.get("rgb_color"), RED)

    async def _compare(self, room: str, trigger: str) -> None:
        for before, after in itertools.permutations(RULES, 2):
            with self.subTest(room=room, trigger=trigger, before=before, after=after):
                h = LiveKitchen(room=ROOMS[room], **_rules(before, trigger))
                fresh = LiveKitchen(room=ROOMS[room], **_rules(after, trigger))
                for house in (h, fresh):
                    house.hass.states.set(BED, "on")
                    await house.change(trigger, "on")
                await h.save(**_rules(after, trigger))
                for lamp in LAMPS[:3] if after in ONLY_SCENE else LAMPS:
                    state, *want = fresh.shown(lamp)
                    got = h.shown(lamp)
                    self.assertEqual(got[0], state, lamp)
                    for is_, wanted in zip(got[1:], want, strict=True):
                        if wanted is not None:  # None: the rules leave it as it was
                            self.assertEqual(is_, wanted, lamp)

    async def test_one_group(self) -> None:
        await self._compare("one group", MOTION)

    async def test_two_groups_with_one_sensor(self) -> None:
        await self._compare("two switches", MOTION)

    async def test_lamps_of_a_sensor(self) -> None:
        await self._compare("lamps of a sensor", MOTION)

    async def test_light_of_an_open_door(self) -> None:
        await self._compare("one group", WINDOW)

    async def test_saving_the_same_rules_switches_nothing(self) -> None:
        for name, room in itertools.product(RULES, ROOMS):
            with self.subTest(rules=name, room=room):
                h = LiveKitchen(room=ROOMS[room], **_rules(name, MOTION))
                h.hass.states.set(BED, "on")
                await h.change(MOTION, "on")
                self.assertEqual(await h.save(**_rules(name, MOTION)), [])


class WhatStaysTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_edited_lamp_gets_a_command(self) -> None:
        h = LiveKitchen(OWN)
        await h.change(MOTION, "on")
        h.hass.states.set(CEILING, "on", brightness=33)  # dimmed in an app
        calls = await h.save({**OWN, SHELF: {"brightness_pct": 60, "kelvin": 2700}})
        self.assertEqual([data["entity_id"] for _d, _s, data in calls], [SHELF])
        self.assertEqual(h.shown(SHELF)[:3], ("on", 153, 2700))
        self.assertEqual(h.shown(CEILING)[1], 33)

    async def test_only_the_lamp_with_a_new_exception(self) -> None:
        h = LiveKitchen(use_global_motion=True)
        await h.change(MOTION, "on")
        h.hass.states.set(CEILING, "on", brightness=33)  # dimmed in an app
        h.hass.states.set(FLOOR, "on", brightness=44)
        scene = {SHELF: SCENE_AND_OFF[SHELF]}
        calls = await h.save(scene, use_global_motion=True)
        self.assertEqual(calls, [("scene", "turn_on", {"entity_id": "scene.regal"})])
        calls = await h.save(SCENE_AND_OFF, use_global_motion=True)
        self.assertEqual([(s, data["entity_id"]) for _d, s, data in calls], [("turn_off", FLOOR)])
        self.assertEqual((h.shown(CEILING)[1], h.shown(SHELF)[1]), (33, 77))
        # Without the exception the lamp is one of the others again.
        await h.save(scene, use_global_motion=True)
        self.assertTrue(h.is_on(FLOOR))

    async def test_other_edits_leave_the_light_alone(self) -> None:
        h = LiveKitchen(OWN, **DAY)
        await h.change(MOTION, "on")
        for lamp in LAMPS[:3]:
            h.hass.states.set(lamp, "on", brightness=12)
        behavior = {"motion_daylight": True, "motion_off_minutes": 1.0, "switch_action": "toggle"}
        self.assertEqual(await h.save(OWN, behavior=behavior), [])

    async def test_light_of_the_wall_switch(self) -> None:
        h = LiveKitchen(OWN)
        h.mode.room_defaults.switch_action = "bright"
        await h.change(SWITCH, "t1")
        self.assertEqual(await h.save({SHELF: {"brightness_pct": 5}}), [])
        await h.change(MOTION, "on")
        self.assertEqual(await h.save(OWN), [])

    async def test_light_of_the_mode(self) -> None:
        h = LiveKitchen(OWN)
        h.engine._control(h.room).mode_on = True
        h.hass.states.set(SHELF, "on", brightness=200)
        await h.change(MOTION, "on")
        self.assertEqual(await h.save({SHELF: {"brightness_pct": 5}}), [])

    async def test_dark_room_stays_dark(self) -> None:
        h = LiveKitchen(OWN)
        self.assertEqual(await h.save({SHELF: {"brightness_pct": 5}}), [])
        await h.change(MOTION, "on")
        await h.change(MOTION, "off")
        await h.clock.advance(5 * 60)
        self.assertEqual(await h.save(OWN), [])
        self.assertFalse(any(h.is_on(lamp) for lamp in LAMPS))

    async def test_lamp_switched_off_by_hand(self) -> None:
        h = LiveKitchen(OWN, **DAY)
        await h.change(MOTION, "on")
        h.hass.states.set(CEILING, "off")
        await h.save(OWN, daylight_scale=50, **DAY)
        self.assertFalse(h.is_on(CEILING))
        self.assertEqual(h.sent(FLOOR), ())  # its brightness is its own at any time
        await h.save({SHELF: {"brightness_pct": 5}}, daylight_scale=50, **DAY)
        self.assertEqual((h.is_on(CEILING), h.shown(SHELF)[1]), (False, 13))

    async def test_while_the_motion_sensors_are_paused(self) -> None:
        h = LiveKitchen(OWN)
        await h.change(MOTION, "on")
        h.engine.pause(h.room, 10)
        self.assertEqual(await h.save({SHELF: {"brightness_pct": 5}}), [])

    async def test_while_the_dim_warning_runs(self) -> None:
        dim = {"motion_dim_before_off": True}
        h = LiveKitchen(OWN, behavior=dim)
        await h.change(MOTION, "on")
        await h.change(MOTION, "off")
        await h.clock.advance(5 * 60)
        self.assertTrue(h.engine._control(h.room).dim_restore)
        self.assertEqual(await h.save({SHELF: {"brightness_pct": 5}}, behavior=dim), [])

    async def test_while_a_test_light_is_on(self) -> None:
        h = LiveKitchen(OWN)
        await h.change(MOTION, "on")
        await h.engine.async_test_light(h.room, 40, 3000)
        self.assertEqual(await h.save({SHELF: {"brightness_pct": 5}}), [])

    async def test_while_a_state_switches_the_sensors_off(self) -> None:
        h = LiveKitchen(OWN)
        await h.change(MOTION, "on")
        h.hass.states.set(BED, "on")
        off = _bed(light_mode="disabled")
        self.assertEqual(await h.save({SHELF: {"brightness_pct": 5}}, **off), [])

    async def test_scene_natural_light(self) -> None:
        h = LiveKitchen(OWN, **DAY)
        await h.change(MOTION, "on")
        await h.engine.async_natural_light(h.room)
        self.assertEqual(await h.save({SHELF: {"brightness_pct": 5}}, **DAY), [])

    async def test_other_group_of_the_room(self) -> None:
        targets = {"motion_targets": {MOTION: [SHELF], MOTION_2: [CEILING, FLOOR]}}
        h = LiveKitchen(OWN, room=targets)
        h.mode.room_defaults.switch_action = "bright"
        await h.change(MOTION, "on")
        await h.save({lamp: {"brightness_pct": 50} for lamp in LAMPS[:3]})
        self.assertEqual(h.shown(SHELF)[1], 128)
        self.assertEqual((h.is_on(CEILING), h.is_on(FLOOR)), (False, False))


class TimingTests(unittest.IsolatedAsyncioTestCase):
    async def test_timer_and_day_curve_go_on(self) -> None:
        h = LiveKitchen(**DAY)
        await h.change(MOTION, "on")
        await h.change(MOTION, "off")
        await h.save(daylight_scale=50, **DAY)
        self.assertEqual(h.shown(CEILING)[1], 128)
        rs = h.engine._control(h.room)
        self.assertEqual(rs.daylight_sent, (50, 4600, "tag"))
        h.hass.services.calls.clear()
        await h.engine.async_phase_changed()
        self.assertEqual(h.hass.services.calls, [])  # nothing left to do
        await h.clock.advance(5 * 60)
        self.assertFalse(any(h.is_on(lamp) for lamp in LAMPS))

    async def test_one_lamp_does_not_stop_the_next_phase(self) -> None:
        h = LiveKitchen(OWN, **DAY)
        await h.change(MOTION, "on")
        h.phase = _phase("abend")
        await h.save({**OWN, SHELF: {"brightness_pct": 5}}, **DAY)
        await h.engine.async_phase_changed()
        self.assertEqual(h.shown(CEILING)[2], 2900)

    async def test_lamp_that_is_still_offline_gets_the_new_values(self) -> None:
        h = LiveKitchen(OWN)
        h.hass.states.set(SHELF, "unavailable")
        await h.change(MOTION, "on")
        self.assertEqual(await h.save({**OWN, SHELF: {"brightness_pct": 70}}), [])
        await h.change(SHELF, "off")
        self.assertEqual(h.shown(SHELF)[:2], ("on", 178))

    async def test_wled_preset_of_the_day_phase(self) -> None:
        def rules(preset: str) -> dict:
            item = {"entity_id": PRESET, "state": "option", "option": preset}
            return {"daylight_phases": {"tag": {"items": [item]}}, **DAY}

        h = LiveKitchen(**DAY)
        h.hass.states.set(PRESET, "Aus")
        await h.change(MOTION, "on")
        for preset in ("Kerze", "Feuer"):
            calls = await h.save(**rules(preset))
            self.assertEqual([(d["entity_id"], d["option"]) for _, _, d in calls],
                             [(PRESET, preset)])
        self.assertEqual(await h.save(**rules("Feuer")), [])
        self.assertEqual(await h.save(**DAY), [])

    async def test_someone_uses_the_switch_before_the_light_changes(self) -> None:
        h = LiveKitchen(OWN)
        h.mode.room_defaults.switch_action = "bright"
        await h.change(MOTION, "on")
        looks = h.engine.live.looks()
        h.rules({SHELF: {"brightness_pct": 5}})
        changed = h.engine.live.changed(looks)
        self.assertEqual(changed, {h.room.id: {SHELF}})
        await h.change(SWITCH, "t1")
        h.hass.services.calls.clear()
        await h.engine.live.async_show(changed)
        self.assertEqual(h.hass.services.calls, [])


class RuntimeTests(RuntimeCase):
    """Saving in the panel."""

    async def _settle(self) -> None:
        for _ in range(30):
            await asyncio.sleep(0)

    async def _save(self, **settings: Any) -> None:
        normal = self.cfg.profiles["normal"].to_dict()
        normal["rooms"] = {self.room.id: {"use_global_motion": False, **settings}}
        await self.rt.save_profile(normal)
        await self._settle()

    def _brightness(self) -> int | None:
        return self.hass.states.get(LIGHT).attributes.get("brightness")

    def _own(self, pct: int) -> dict:
        return {"motion_light_overrides": {LIGHT: {"brightness_pct": pct}}}

    async def test_saving_the_active_mode(self) -> None:
        await self._save(**self._own(40))
        await self.hass.change(SENSOR, "on")
        self.assertEqual(self._brightness(), 102)
        await self._save(**self._own(20))
        self.assertEqual(self._brightness(), 51)
        entry = self.rt.query_log(source="manual")["entries"][0]
        self.assertIn("Neue Einstellungen → 20 %", str(entry))

    async def test_saving_another_mode(self) -> None:
        await self._save(**self._own(40))
        self._add_mode("party")
        await self.hass.change(SENSOR, "on")
        self.hass.services.calls.clear()
        party = self.cfg.profiles["party"].to_dict()
        party["rooms"] = {self.room.id: {"use_global_motion": False, **self._own(5)}}
        await self.rt.save_profile(party)
        await self._settle()
        self.assertEqual(self.hass.services.calls, [])

    async def test_copying_rules_into_the_active_mode(self) -> None:
        await self._save(**self._own(40))
        self._add_mode("party", {"use_global_motion": False, **self._own(5)})
        await self.hass.change(SENSOR, "on")
        await self.rt.copy_mode_rules("party", ["normal"])
        await self._settle()
        self.assertEqual(self._brightness(), 13)

    async def test_saving_does_not_wait_for_slow_lamps(self) -> None:
        await self._save(**self._own(40))
        await self.hass.change(SENSOR, "on")
        lamps = Lamps(self.hass.states)
        lamps.slow = asyncio.Event()
        self.hass.services = lamps
        await self._save(**self._own(20))
        self.assertEqual((len(lamps.calls), self._brightness()), (1, 102))
        lamps.slow.set()
        await self._settle()
        self.assertEqual(self._brightness(), 51)

    async def _save_day(self, pct: int, **raw: Any) -> None:
        phase = {"id": "immer", "name": "Immer", "brightness_pct": pct, "kelvin": 3000}
        await self.rt.save_daylight({"phases": [phase], **raw})
        await self._settle()

    async def test_saving_the_day_plan(self) -> None:
        await self._save(behavior={"motion_daylight": True})
        for follow in (True, False):
            with self.subTest(follow=follow):
                await self._save_day(40, follow=follow)
                self.hass.states.set(LIGHT, "off")
                self.hass.states.set(SENSOR, "off")
                await self.hass.change(SENSOR, "on")
                self.hass.services.calls.clear()
                await self._save_day(60, follow=follow)
                sent = [data for _d, _s, data in self.hass.services.calls]
                self.assertEqual([(d["brightness"], d["transition"]) for d in sent], [(153, 1.0)])

    async def test_mode_defaults(self) -> None:
        await self.hass.change(SENSOR, "on")
        self.hass.services.calls.clear()
        normal = self.cfg.profiles["normal"].to_dict()
        normal["room_defaults"]["motion_daylight"] = not normal["room_defaults"]["motion_daylight"]
        await self.rt.save_profile(normal)
        await self._settle()
        # Without the Tagesverlauf the rules only say "Licht an": it stays as it is.
        self.assertEqual(self.hass.services.calls, [])
        normal = models.LightProfile.from_dict(normal).to_dict()
        normal["room_defaults"]["motion_daylight"] = True
        await self.rt.save_profile(normal)
        await self._settle()
        self.assertEqual(len(self.hass.services.calls), 1)


if __name__ == "__main__":
    unittest.main()
