"""Vorschalt-Schalter: Vorwärmen, Strom aus, late light and „Hell / zurück auf normal“.

The bathroom mirror hangs behind a switched plug. After power-on its controller needs
several seconds, and Home Assistant shows it either as unavailable or, worse, still with
its old state.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

from tests._ha_stub import load_submodule
from tests.test_rooms import Clock, FakeStates, run
from tests.test_runtime import FakeHass as RuntimeHass

load_submodule("const")
daylight = load_submodule("daylight")
models = load_submodule("models")
room_models = load_submodule("room_models")
room_engine = load_submodule("room_engine")
runtime_mod = load_submodule("runtime")

PLUG = "switch.badspiegel"
MIRROR = "light.badspiegel"
CEILING = "light.bad_decke"
BATH = "binary_sensor.bad_bewegung"
BED = "binary_sensor.schlafzimmer_bewegung"
BUTTON = "event.spiegeltaster"
ALARM = "alarm_control_panel.iqalarm"
BOOT_SECONDS = 8.0


class PoweredHome:
    """Lamps behind a plug that need BOOT_SECONDS after power-on.

    `stale`: HA does not notice that the mirror is gone and keeps its old state;
    commands to it fail until it runs.
    """

    def __init__(self, *, stale: bool = False, boots_lit: bool = False) -> None:
        self.states = FakeStates()
        self.services = self
        self.clock = Clock()
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.stale = stale
        self.boots_lit = boots_lit
        self.running = False
        self.listener: Any = None
        self._boot = 0

    async def set(self, eid: str, state: str, **attrs: Any) -> None:
        old, new = self.states.set(eid, state, **attrs)
        if self.listener is not None:
            await self.listener(eid, old, new)

    async def _plug(self, on: bool) -> None:
        self._boot += 1
        boot = self._boot
        if not on:
            self.running = False
            await self.set(PLUG, "off")
            if not self.stale:
                await self.set(MIRROR, "unavailable")
            return
        await self.set(PLUG, "on")

        async def _ready() -> None:
            if boot == self._boot:
                self.running = True
                if self.boots_lit:
                    await self.set(MIRROR, "on", brightness=200)
                else:
                    await self.set(MIRROR, "off")

        self.clock.call_later(BOOT_SECONDS, _ready)

    async def async_call(self, domain, service, data, blocking=False, context=None) -> None:
        self.calls.append((domain, service, dict(data)))
        if service not in ("turn_on", "turn_off"):
            return
        ids = data["entity_id"]
        for eid in ids if isinstance(ids, list) else [ids]:
            on = service == "turn_on"
            if eid == PLUG:
                await self._plug(on)
                continue
            if members := self.states.get(eid).attributes.get("entity_id"):
                # HA's light group switches the lamps it can reach, one failing lamp or not.
                for member in members:
                    if member != MIRROR or self.running:
                        await self.async_call(domain, service, {**data, "entity_id": member})
                await self.set(eid, "on" if on else "off", entity_id=members)
                continue
            if eid == MIRROR and not self.running:
                raise RuntimeError("Gerät antwortet nicht")
            attrs = {k: v for k, v in data.items() if k not in ("entity_id", "transition")}
            if "brightness_pct" in attrs:
                attrs["brightness"] = round(attrs.pop("brightness_pct") * 255 / 100)
            if on and "color_temp_kelvin" in attrs:
                attrs["color_mode"] = "color_temp"
            await self.set(eid, "on" if on else "off", **(attrs if on else {}))

    def of(self, eid: str) -> list[tuple[str, dict[str, Any]]]:
        """(service, data) of every command sent to `eid`."""
        return [
            (service, data)
            for _domain, service, data in self.calls
            if eid in data["entity_id"]
        ]


class Harness:
    def __init__(
        self,
        *,
        rule: dict[str, Any] | None = None,
        settings: dict[str, Any] | None = None,
        room: dict[str, Any] | None = None,
        daylight_on: bool = False,
        **home: Any,
    ) -> None:
        self.cfg = models.Configuration.from_dict(None)
        self.bath = room_models.Room.from_dict(
            {
                "id": "bad",
                "name": "Elternbad",
                "lights": [CEILING, MIRROR],
                "power_switches": [PLUG],
                "power_rules": {PLUG: rule or {}},
                "motion_sensors": [BATH],
                "switches": [BUTTON],
                **(room or {}),
            }
        )
        bed = room_models.Room.from_dict(
            {"id": "schlafzimmer", "name": "Schlafzimmer", "motion_sensors": [BED]}
        )
        self.cfg.rooms = {"bad": self.bath, "schlafzimmer": bed}
        self.mode = self.cfg.profiles["normal"]
        self.mode.room_defaults.motion_daylight = daylight_on
        self.mode.room_defaults.motion_off_minutes = 4.0
        if settings is not None:
            self.mode.rooms["bad"] = room_models.ModeRoomSettings.from_dict(
                settings, self.mode.room_defaults
            )
        self.home = PoweredHome(**home)
        self.clock = self.home.clock
        self.time = "20:00"
        phase = daylight.DaylightPlan().phases[0]
        self.engine = room_engine.RoomEngine(
            self.home,
            lambda: self.cfg,
            lambda: self.mode,
            now=self.clock.now,
            now_hm=lambda: self.time,
            call_later=self.clock.call_later,
            get_phase=lambda: daylight.DayMoment(phase, phase, 0.0),
        )
        self.phase = phase
        for eid in (PLUG, CEILING, BATH, BED):
            self.home.states.set(eid, "off")
        self.home.states.set(MIRROR, "off" if self.home.stale else "unavailable")
        self.home.states.set(ALARM, "disarmed")
        self.home.states.set(BUTTON, "2026-12-22T10:00:00")
        self.home.listener = self._changed

    async def _changed(self, eid: str, old: Any, new: Any) -> None:
        """The same listeners as in the runtime."""
        if eid in self.engine.tracked_entities():
            await self.engine.async_handle_state_change(eid, old, new)
        await self.engine.delivery.async_handle_state_change(eid, old, new)
        lights = [*self.engine.tracked_lights(), *self.engine.tracked_power_switches()]
        if eid in lights and str(old.state) != str(new.state):
            self.engine.power_state_changed(eid, old, new)

    async def wait(self, seconds: float) -> None:
        """Let the time pass in small steps, so timers fire in order."""
        for _ in range(round(seconds * 2)):
            await self.clock.advance(0.5)

    async def motion(self, sensor: str) -> None:
        await self.home.set(sensor, "on")
        await self.home.set(sensor, "off")

    async def press(self) -> None:
        self.clock.t += 2
        await self.home.set(BUTTON, f"2026-12-22T10:00:{self.clock.t}")

    def is_on(self, eid: str) -> bool:
        return self.home.states.get(eid).state == "on"

    def brightness(self, eid: str) -> int | None:
        return self.home.states.get(eid).attributes.get("brightness")


class ModelTests(unittest.TestCase):
    def test_rule_roundtrip_and_validation(self) -> None:
        raw = {
            "name": "Bad",
            "power_switches": [PLUG],
            "power_rules": {
                PLUG: {
                    "warm_rooms": ["schlafzimmer", "schlafzimmer", 3, ""],
                    "warm_sensors": [BED, "light.nope"],
                    "block_match": "all",
                    "block_conditions": [{"entity_id": ALARM, "state": "armed_night"}, "x"],
                    "block_from": "00:00",
                    "block_to": "05:00",
                    "off_minutes": "15",
                },
                "switch.gehoert_nicht_dazu": {"off_minutes": 5},
            },
        }
        room = room_models.Room.from_dict(raw)
        self.assertEqual(list(room.power_rules), [PLUG])
        rule = room.power_rules[PLUG]
        self.assertEqual(rule.warm_rooms, ["schlafzimmer"])
        self.assertEqual(rule.warm_sensors, [BED])
        self.assertEqual(len(rule.block_conditions), 1)
        self.assertEqual(rule.off_minutes, 15.0)
        self.assertEqual(room_models.Room.from_dict(room.to_dict()), room)

    def test_empty_values_mean_no_rule(self) -> None:
        for raw in ({}, {"off_minutes": 0}, {"off_minutes": ""}, {"block_from": "22:00"}, None):
            room = room_models.Room.from_dict(
                {"name": "Bad", "power_switches": [PLUG], "power_rules": {PLUG: raw}}
            )
            self.assertEqual(room.power_rules, {}, raw)

    def test_power_goes_off_after_one_minute_at_the_earliest(self) -> None:
        self.assertEqual(room_models.PowerRule.from_dict({"off_minutes": 0.1}).off_minutes, 1.0)


class PrewarmTests(unittest.TestCase):
    def test_motion_in_another_room_switches_only_the_power_on(self) -> None:
        h = Harness(rule={"warm_rooms": ["schlafzimmer"]})

        async def go():
            await h.motion(BED)
            self.assertTrue(h.is_on(PLUG))
            await h.wait(30)
            self.assertEqual([c[:2] for c in h.home.calls if "light" in c[0]], [])
            self.assertEqual(h.home.states.get(MIRROR).state, "off")
            entry = h.engine.log.query(room_id="bad")["entries"][0]
            self.assertEqual((entry["source"], entry["trigger"]), ("power", BED))
            self.assertIn("Vorwärmen", entry["text"])
            # Later motion in the bathroom reaches the mirror at once.
            await h.home.set(BATH, "on")
            self.assertTrue(h.is_on(MIRROR))

        run(go())

    def test_single_sensor_warms_too_and_is_tracked(self) -> None:
        h = Harness(rule={"warm_sensors": ["binary_sensor.flur"]})
        h.home.states.set("binary_sensor.flur", "off")

        async def go():
            self.assertIn("binary_sensor.flur", h.engine.tracked_entities())
            await h.motion(BED)
            self.assertFalse(h.is_on(PLUG))
            await h.motion("binary_sensor.flur")
            self.assertTrue(h.is_on(PLUG))

        run(go())

    def test_a_controller_that_boots_lit_is_switched_off_again(self) -> None:
        h = Harness(rule={"warm_rooms": ["schlafzimmer"]}, boots_lit=True)

        async def go():
            await h.motion(BED)
            await h.wait(BOOT_SECONDS + 0.5)
            self.assertFalse(h.is_on(MIRROR))
            self.assertEqual(
                [s for s, _ in h.home.of(MIRROR) if s != "update_entity"], ["turn_off"]
            )

        run(go())

    def test_light_wanted_while_warming_up_wins(self) -> None:
        for targets in ({}, {"motion_targets": {BATH: [MIRROR]}}):
            with self.subTest(targets=targets):
                h = Harness(rule={"warm_rooms": ["schlafzimmer"]}, room=targets)

                async def go(h=h):
                    await h.motion(BED)
                    await h.wait(3)
                    await h.home.set(BATH, "on")
                    self.assertFalse(h.is_on(MIRROR))
                    await h.wait(BOOT_SECONDS)
                    self.assertTrue(h.is_on(MIRROR))
                    self.assertNotIn("turn_off", [s for s, _ in h.home.of(MIRROR)])

                run(go())

    def test_not_while_condition_and_time_window_hold(self) -> None:
        rule = {
            "warm_rooms": ["schlafzimmer"],
            "block_conditions": [{"entity_id": ALARM, "state": "armed_night"}],
            "block_from": "00:00",
            "block_to": "05:00",
        }
        for alarm, time, warm in (
            ("armed_night", "02:00", False),
            ("armed_night", "06:00", True),
            ("disarmed", "02:00", True),
        ):
            with self.subTest(alarm=alarm, time=time):
                h = Harness(rule=rule)

                async def go(h=h, alarm=alarm, time=time, warm=warm):
                    h.home.states.set(ALARM, alarm)
                    h.time = time
                    await h.motion(BED)
                    self.assertEqual(h.is_on(PLUG), warm)
                    # Real light is never held back.
                    await h.home.set(BATH, "on")
                    self.assertTrue(h.is_on(PLUG))

                run(go())

    def test_condition_or_window_alone_is_enough(self) -> None:
        only_time = room_models.PowerRule.from_dict({"block_from": "23:00", "block_to": "05:00"})
        only_state = room_models.PowerRule.from_dict(
            {"block_conditions": [{"entity_id": ALARM, "state": "armed_night"}]}
        )
        h = Harness()
        h.time = "00:30"
        self.assertTrue(h.engine._warm_blocked(only_time))
        self.assertFalse(h.engine._warm_blocked(only_state))
        h.time = "12:00"
        h.home.states.set(ALARM, "armed_night")
        self.assertFalse(h.engine._warm_blocked(only_time))
        self.assertTrue(h.engine._warm_blocked(only_state))

    def test_nothing_happens_while_iqlight_does_not_control_the_room(self) -> None:
        h = Harness(rule={"warm_rooms": ["schlafzimmer"], "off_minutes": 15})
        h.cfg.settings.enabled = False

        async def go():
            await h.motion(BED)
            self.assertFalse(h.is_on(PLUG))
            await h.home.set(PLUG, "on")
            await h.wait(20 * 60)
            self.assertTrue(h.is_on(PLUG))
            h.cfg.settings.enabled_rooms = ["bad"]
            await h.home.set(PLUG, "off")
            await h.motion(BED)
            self.assertTrue(h.is_on(PLUG))

        run(go())


class PowerOffTests(unittest.TestCase):
    def test_off_after_the_light_went_out(self) -> None:
        h = Harness(rule={"off_minutes": 15})

        async def go():
            await h.motion(BATH)
            await h.wait(4 * 60 + 1)  # motion's own off timer
            self.assertFalse(h.is_on(CEILING))
            self.assertFalse(h.is_on(MIRROR))
            status = h.engine.room_status(h.bath)["power"]
            self.assertTrue(status[0]["on"])
            self.assertAlmostEqual(status[0]["off_at"], h.clock.t + 15 * 60, delta=2)
            await h.wait(14 * 60)
            self.assertTrue(h.is_on(PLUG))
            await h.wait(61)
            self.assertFalse(h.is_on(PLUG))
            entry = h.engine.log.query(room_id="bad")["entries"][0]
            self.assertEqual(entry["source"], "power")
            self.assertEqual(entry["text"], "15 min ohne Licht → Strom aus")

        run(go())

    def test_stays_on_without_the_rule_and_while_light_is_on(self) -> None:
        for rule, light in ((None, False), ({"off_minutes": 15}, True)):
            with self.subTest(rule=rule):
                h = Harness(rule=rule)

                async def go(h=h, light=light):
                    await h.home.set(PLUG, "on")
                    if light:
                        await h.wait(60)
                        await h.home.set(CEILING, "on")  # by app
                    await h.wait(60 * 60)
                    self.assertTrue(h.is_on(PLUG))

                run(go())

    def test_unused_warm_power_goes_off_and_motion_nearby_extends_it(self) -> None:
        h = Harness(rule={"warm_rooms": ["schlafzimmer"], "off_minutes": 15})

        async def go():
            await h.motion(BED)
            await h.wait(10 * 60)
            await h.motion(BED)
            await h.wait(10 * 60)
            self.assertTrue(h.is_on(PLUG))
            await h.wait(5 * 60 + 1)
            self.assertFalse(h.is_on(PLUG))

            # A presence sensor that stays on keeps it warm ...
            await h.home.set(BED, "on")
            await h.wait(40 * 60)
            self.assertTrue(h.is_on(PLUG))
            await h.home.set(BED, "off")
            await h.wait(15 * 60 + 1)
            self.assertFalse(h.is_on(PLUG))

        run(go())

    def test_presence_does_not_keep_it_warm_while_blocked(self) -> None:
        h = Harness(
            rule={
                "warm_rooms": ["schlafzimmer"],
                "off_minutes": 15,
                "block_conditions": [{"entity_id": ALARM, "state": "armed_night"}],
            }
        )

        async def go():
            await h.home.set(BED, "on")
            h.home.states.set(ALARM, "armed_night")
            await h.wait(15 * 60 + 1)
            self.assertFalse(h.is_on(PLUG))

        run(go())

    def test_a_plug_for_two_rooms_waits_for_both(self) -> None:
        h = Harness(rule={"off_minutes": 5})
        shower = room_models.Room.from_dict(
            {
                "id": "dusche",
                "name": "Dusche",
                "lights": ["light.dusche"],
                "power_switches": [PLUG],
                "power_rules": {PLUG: {"off_minutes": 15}},
            }
        )
        h.cfg.rooms["dusche"] = shower
        h.home.states.set("light.dusche", "on")

        async def go():
            await h.home.set(PLUG, "on")
            await h.wait(30 * 60)
            self.assertTrue(h.is_on(PLUG))
            await h.home.set("light.dusche", "off")
            await h.wait(14 * 60)
            self.assertTrue(h.is_on(PLUG))  # the longer time counts
            await h.wait(61)
            self.assertFalse(h.is_on(PLUG))

        run(go())

    def test_light_right_after_the_cut_gets_power_again(self) -> None:
        h = Harness(rule={"off_minutes": 15})

        async def go():
            await h.home.set(PLUG, "on")
            h.home.running = True
            await h.engine.delivery.turn_off_power_switch(PLUG)
            h.home.states.set(PLUG, "on")  # HA has not heard about it yet
            h.home.calls.clear()
            await h.home.set(BATH, "on")
            self.assertEqual(h.home.of(PLUG)[0][0], "turn_on")

        run(go())


class LateLightTests(unittest.TestCase):
    """The mirror gets the light it should have, however HA shows it while it boots."""

    def test_motion_in_a_cold_bathroom(self) -> None:
        for stale in (False, True):
            for boots_lit in (False, True):
                with self.subTest(stale=stale, boots_lit=boots_lit):
                    h = Harness(stale=stale, boots_lit=boots_lit, daylight_on=True)

                    async def go(h=h):
                        await h.home.set(BATH, "on")
                        self.assertTrue(h.is_on(CEILING))
                        await h.wait(BOOT_SECONDS + 4)
                        self.assertTrue(h.is_on(MIRROR))
                        self.assertEqual(h.brightness(MIRROR), h.brightness(CEILING))

                    run(go())

    def test_motion_shortly_after_warming_up(self) -> None:
        for stale in (False, True):
            with self.subTest(stale=stale):
                h = Harness(rule={"warm_rooms": ["schlafzimmer"]}, stale=stale)

                async def go(h=h):
                    await h.motion(BED)
                    await h.wait(3)
                    await h.home.set(BATH, "on")
                    await h.wait(BOOT_SECONDS)
                    self.assertTrue(h.is_on(MIRROR))

                run(go())

    def test_button_and_scene(self) -> None:
        h = Harness(stale=True)

        async def go():
            await h.press()
            await h.wait(BOOT_SECONDS + 4)
            self.assertTrue(h.is_on(MIRROR))
            self.assertEqual(h.brightness(MIRROR), 255)

        run(go())

    def test_mirror_inside_a_light_group(self) -> None:
        for stale in (False, True):
            with self.subTest(stale=stale):
                h = Harness(stale=stale, daylight_on=True, room={"lights": ["light.bad_gruppe"]})
                h.home.states.set("light.bad_gruppe", "off", entity_id=[CEILING, MIRROR])

                async def go(h=h):
                    await h.home.set(BATH, "on")
                    self.assertTrue(h.is_on("light.bad_gruppe"))
                    await h.wait(BOOT_SECONDS + 4)
                    self.assertTrue(h.is_on(MIRROR))

                run(go())

    def test_light_switched_off_meanwhile_stays_off(self) -> None:
        for stale in (False, True):
            with self.subTest(stale=stale):
                h = Harness(stale=stale)
                h.mode.room_defaults.switch_action = "toggle"

                async def go(h=h):
                    await h.home.set(BATH, "on")
                    await h.press()
                    self.assertFalse(h.is_on(CEILING))
                    await h.wait(30)
                    self.assertFalse(h.is_on(MIRROR))
                    self.assertFalse(h.is_on(CEILING))

                run(go())

    def test_no_further_commands_once_the_mirror_runs(self) -> None:
        h = Harness(daylight_on=True)

        async def go():
            await h.home.set(BATH, "on")
            await h.wait(20)
            h.home.calls.clear()
            await h.home.set(MIRROR, "on", brightness=3)  # dimmed by app
            await h.wait(120)
            self.assertEqual(h.home.of(MIRROR), [])

        run(go())


class BrightAndBackTests(unittest.TestCase):
    """Taster „Hell / zurück auf normal“."""

    def _harness(self, **kwargs: Any) -> Harness:
        h = Harness(**kwargs)
        h.mode.room_defaults.switch_action = "bright_normal"
        h.home.states.set(PLUG, "on")
        h.home.states.set(MIRROR, "off")
        h.home.running = True
        return h

    def test_second_press_returns_to_the_day_values_and_the_off_timer(self) -> None:
        h = self._harness(daylight_on=True)

        async def go():
            await h.home.set(BATH, "on")
            normal = h.brightness(MIRROR)
            self.assertLess(normal, 255)
            await h.press()
            self.assertEqual(h.brightness(MIRROR), 255)
            self.assertTrue(h.engine.is_paused("bad"))
            await h.press()
            self.assertTrue(h.is_on(MIRROR))
            self.assertEqual(h.brightness(MIRROR), normal)
            self.assertFalse(h.engine.is_paused("bad"))
            # A third press makes it bright again.
            await h.press()
            self.assertEqual(h.brightness(MIRROR), 255)
            await h.press()
            await h.home.set(BATH, "off")
            await h.wait(4 * 60 + 1)
            self.assertFalse(h.is_on(MIRROR))

        run(go())

    def test_normal_light_also_goes_out_if_nobody_is_there(self) -> None:
        h = self._harness(daylight_on=True)

        async def go():
            await h.press()
            await h.press()
            self.assertTrue(h.is_on(MIRROR))
            await h.wait(4 * 60 + 1)
            self.assertFalse(h.is_on(MIRROR))
            await h.press()
            self.assertEqual(h.brightness(MIRROR), 255)  # starts over with bright

        run(go())

    def test_without_day_values_the_former_brightness_returns(self) -> None:
        h = self._harness()

        async def go():
            await h.home.set(MIRROR, "on", brightness=80)
            await h.home.set(BATH, "on")
            await h.press()
            self.assertEqual(h.brightness(MIRROR), 255)
            self.assertTrue(h.is_on(CEILING))
            await h.press()
            self.assertEqual(h.brightness(MIRROR), 80)
            self.assertFalse(h.is_on(CEILING))

        run(go())

    def test_light_of_the_mode_returns(self) -> None:
        h = self._harness(
            settings={
                "on_activate": "items",
                "items": [{"entity_id": MIRROR, "state": "on", "brightness": 40}],
            }
        )
        h.mode.room_defaults.switch_action = "bright_normal"

        async def go():
            await h.engine.async_mode_activated(h.mode)
            self.assertEqual(h.brightness(MIRROR), 40)
            await h.press()
            self.assertEqual(h.brightness(MIRROR), 255)
            await h.press()
            self.assertEqual(h.brightness(MIRROR), 40)
            self.assertTrue(h.engine.states["bad"].mode_on)

        run(go())

    def test_without_motion_and_mode_light_it_switches_off(self) -> None:
        h = self._harness()
        h.mode.room_defaults.motion_enabled = False

        async def go():
            await h.press()
            self.assertTrue(h.is_on(MIRROR))
            await h.press()
            self.assertFalse(h.is_on(MIRROR))
            self.assertFalse(h.is_on(CEILING))

        run(go())

    def test_first_press_is_bright_even_after_another_switch(self) -> None:
        h = self._harness(daylight_on=True)

        async def go():
            await h.engine.async_switch_all(True)
            self.assertLess(h.brightness(MIRROR), 255)
            await h.press()
            self.assertEqual(h.brightness(MIRROR), 255)

        run(go())

    def test_only_the_assigned_lamps_change(self) -> None:
        h = self._harness(daylight_on=True, room={"switch_targets": {BUTTON: [MIRROR]}})

        async def go():
            await h.home.set(BATH, "on")
            normal = h.brightness(CEILING)
            await h.press()
            self.assertEqual((h.brightness(CEILING), h.brightness(MIRROR)), (normal, 255))
            await h.press()
            self.assertEqual((h.brightness(CEILING), h.brightness(MIRROR)), (normal, normal))

        run(go())


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.hass = RuntimeHass()
        for eid in (PLUG, MIRROR, BATH, BED):
            self.hass.states.set(eid, "off")
        self.rt = runtime_mod.IQLightRuntime(self.hass, SimpleNamespace(entry_id="x"))
        await self.rt.start()
        self.bed = await self.rt.save_room({"name": "Schlafzimmer", "motion_sensors": [BED]})
        self.room = await self.rt.save_room(
            {
                "name": "Bad",
                "lights": [MIRROR],
                "motion_sensors": [BATH],
                "power_switches": [PLUG],
                "power_rules": {PLUG: {"warm_rooms": [self.bed.id], "off_minutes": 15}},
            }
        )

    async def asyncTearDown(self) -> None:
        await self.rt.stop()

    async def test_listeners_warm_up_and_start_the_off_timer(self) -> None:
        await self.hass.change(BED, "on")
        self.assertEqual(self.hass.states.get(PLUG).state, "on")
        self.assertEqual(self.hass.states.get(MIRROR).state, "off")
        await self.hass.change(PLUG, "on")
        await self.hass.change(PLUG, "off")
        self.assertIsNone(self.rt.snapshot()["room_status"][self.room.id]["power"][0]["off_at"])
        await self.hass.change(PLUG, "on")
        self.assertIsNotNone(
            self.rt.snapshot()["room_status"][self.room.id]["power"][0]["off_at"]
        )
        await self.hass.change(MIRROR, "on")
        self.assertIsNone(self.rt.snapshot()["room_status"][self.room.id]["power"][0]["off_at"])

    async def test_power_already_on_at_start_gets_a_timer(self) -> None:
        self.hass.states.set(PLUG, "on")
        self.rt._refresh_room_listener()
        self.assertIn(PLUG, self.rt.rooms._power_off)

    async def test_editing_keeps_or_restarts_the_rules(self) -> None:
        await self.hass.change(PLUG, "on")
        first = self.rt.rooms._power_off[PLUG][1]
        # A client that does not know the field yet must not delete the rules.
        saved = await self.rt.save_room({"id": self.room.id, "name": "Bad", "lights": [MIRROR],
                                         "power_switches": [PLUG]})
        self.assertEqual(saved.power_rules[PLUG].off_minutes, 15.0)
        self.assertEqual(self.rt.rooms._power_off[PLUG][1], first)
        raw = saved.to_dict()
        raw["power_rules"][PLUG]["off_minutes"] = 5
        await self.rt.save_room(raw)
        self.assertLess(self.rt.rooms._power_off[PLUG][1], first)
        raw["power_rules"] = {}
        await self.rt.save_room(raw)
        self.assertNotIn(PLUG, self.rt.rooms._power_off)

    async def test_deleting_the_warm_room_removes_it_from_the_rule(self) -> None:
        await self.rt.delete_room(self.bed.id)
        self.assertEqual(self.rt.config.rooms[self.room.id].power_rules[PLUG].warm_rooms, [])

    async def test_a_mode_with_its_own_lamps_switches_the_power_on_first(self) -> None:
        self.rt.config.profiles["party"] = models.LightProfile.from_dict(
            {"id": "party", "name": "Party", "items": [{"entity_id": MIRROR, "state": "on"}]}
        )
        await self.rt.activate_profile("party")
        self.assertEqual(self.hass.services.calls[0][:2], ("switch", "turn_on"))
        self.assertEqual(self.hass.states.get(PLUG).state, "on")


if __name__ == "__main__":
    unittest.main()
