"""Gerätelicht: lamps that are bright while a device is running or its door is open."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from typing import Any

from tests._ha_stub import load_submodule
from tests.test_rooms import Clock, FakeHass, models, room_engine, room_models

base_light = load_submodule("base_light")
device_light = load_submodule("device_light")
activity_log = load_submodule("activity_log")

STOVE, OVEN, SINK = "light.spot_herd", "light.spot_ofen", "light.spot_spuele"
SPOTS = [STOVE, OVEN, SINK]
GROUP = "light.kueche"
MOTION = "binary_sensor.kueche_bewegung"
SWITCH = "event.kueche_taster"
DOOR = "binary_sensor.backofen_tuer"
POWER = "sensor.kochfeld_leistung"
COFFEE = "sensor.kaffeemaschine_status"
SCENE = "scene.kueche_abend"
SCENE_LOOK = {STOVE: 80, OVEN: 90, SINK: 100}
OUTSIDE = "light.garage"  # belongs to no room

OVEN_RULE: dict[str, Any] = {
    "id": "backofen",
    "name": "Backofen",
    "triggers": [{"kind": "contact", "entity_id": DOOR}],
    "lights": [OVEN],
}
STOVE_RULE: dict[str, Any] = {
    "id": "herd",
    "name": "Herd",
    "triggers": [{"kind": "power", "entity_id": POWER, "on_watt": 15, "off_watt": 10}],
    "lights": [STOVE],
}
COFFEE_RULE: dict[str, Any] = {
    "id": "kaffee",
    "name": "Kaffeemaschine",
    "triggers": [{"kind": "state", "entity_id": COFFEE, "state": "Bereit, Mahlt"}],
    "lights": [OVEN],
    "brightness_pct": 60,
    "kelvin": 4000,
}
BRIGHT = (255, 6500)


class Context:
    def __init__(self, id: str, parent_id: str | None = None, user_id: str | None = None) -> None:
        self.id, self.parent_id, self.user_id = id, parent_id, user_id


class Kitchen:
    """Three spots that form a Hue room. Lamps remember their last light, as real ones do."""

    def __init__(
        self,
        *rules: dict[str, Any],
        lights: list[str] | None = None,
        base: dict[str, Any] | None = None,
        **settings: Any,
    ) -> None:
        self.cfg = models.Configuration.from_dict(None)
        self.room = room_models.Room.from_dict(
            {
                "id": "kueche",
                "name": "Küche",
                "lights": [GROUP] if lights is None else lights,
                "motion_sensors": [MOTION],
                "switches": [SWITCH],
            }
        )
        self.cfg.rooms["kueche"] = self.room
        self.mode_id = "normal"
        mode = self.cfg.profiles["normal"]
        mode.room_defaults.motion_off_minutes = 2.0
        mode.room_defaults.motion_only_when_dark = False
        mode.room_defaults.motion_daylight = False
        mode.room_defaults.switch_action = "toggle"
        mode.room_defaults.switch_brightness_pct = 50
        mode.room_defaults.switch_kelvin = 2700
        self.settings = {"base_light": base or {}, **settings}
        self.set_rules(*rules)
        self.hass = FakeHass()
        self.hass.states.async_all = lambda domains=(): [
            s
            for s in self.hass.states._map.values()
            if not domains or s.entity_id.split(".")[0] in domains
        ]
        self.clock = Clock()
        self.start = datetime(2026, 12, 30, 17) - timedelta(seconds=self.clock.t)
        self.lamps = {
            lamp: {"brightness": 128, "color_temp_kelvin": 2700} for lamp in [*SPOTS, OUTSIDE]
        }
        self.on: set[str] = set()
        self.offline: set[str] = set()
        for eid in (MOTION, DOOR):
            self.hass.states.set(eid, "off")
        self.hass.states.set(SWITCH, "t0")
        self.hass.states.set(POWER, "0", unit_of_measurement="W")
        self.hass.states.set(COFFEE, "Aus")
        self.hass.states.set(SCENE, "scening", entity_id=list(SPOTS))
        for lamp in self.lamps:
            self._report(lamp)
        self._report_group()
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.events: list[tuple[str, Any, Any]] = []
        self.hass.services.async_call = self._async_call
        self.presses = 0
        self.stored: Any = None
        self.new_engine()

    def new_engine(self) -> None:
        """IQLight starts (again), with what it had saved."""
        self.engine = room_engine.RoomEngine(
            self.hass,
            lambda: self.cfg,
            lambda: self.cfg.profiles[self.mode_id],
            now=self.clock.now,
            now_hm=lambda: self.now().strftime("%H:%M"),
            call_later=self.clock.call_later,
            get_day=lambda: base_light.DayClock(self.now(), 8 * 60, 17 * 60),
        )
        self.devices = self.engine.devices
        self.devices.load(self.stored)

        def save() -> None:
            self.stored = self.devices.dump()

        self.devices.on_changed = save

    async def restart(self) -> None:
        self.engine.stop()
        self.clock.timers.clear()
        self.new_engine()

    def now(self) -> datetime:
        return self.start + timedelta(seconds=self.clock.t)

    def set_rules(self, *rules: dict[str, Any], mode: str = "normal", **settings: Any) -> None:
        profile = self.cfg.profiles[mode]
        profile.rooms["kueche"] = room_models.ModeRoomSettings.from_dict(
            {**self.settings, "device_lights": list(rules), **settings}, profile.room_defaults
        )

    async def day_before(self) -> None:
        """The lamps have been on before, so IQLight knows what they remember."""
        await self.tick()
        for on in (True, False):
            for lamp in SPOTS:
                await self.lamp(lamp, on)
        await self.seconds(20)

    # ------------------------------------------------------------ the bulbs
    def _report(self, lamp: str, context: Any = None) -> tuple[Any, Any]:
        state = "unavailable" if lamp in self.offline else "on" if lamp in self.on else "off"
        attrs: dict[str, Any] = {
            "supported_color_modes": ["color_temp"],
            "min_color_temp_kelvin": 2200,
            "max_color_temp_kelvin": 6500,
        }
        if state == "on":
            attrs |= {**self.lamps[lamp], "color_mode": "color_temp"}
        old, new = self.hass.states.set(lamp, state, **attrs)
        new.context = context
        new.last_changed = old.last_changed if old and old.state == state else self.now()
        return old, new

    def _report_group(self) -> None:
        lit = [lamp for lamp in SPOTS if lamp in self.on]
        attrs: dict[str, Any] = {
            "entity_id": list(SPOTS),
            "is_hue_group": True,
            "friendly_name": "Küche",
            "supported_color_modes": ["color_temp"],
        }
        if lit:
            attrs["brightness"] = round(
                sum(self.lamps[lamp]["brightness"] for lamp in lit) / len(lit)
            )
        self.hass.states.set(GROUP, "on" if lit else "off", **attrs)

    async def _async_call(self, domain, service, data, blocking=False, context=None) -> None:
        self.calls.append((domain, service, dict(data)))
        ids = data["entity_id"]
        for eid in [ids] if isinstance(ids, str) else ids:
            if eid == SCENE:
                for lamp, brightness in SCENE_LOOK.items():
                    await self.lamp(lamp, True, brightness=brightness, color_temp_kelvin=2200)
                continue
            values = {k: data[k] for k in ("brightness", "color_temp_kelvin") if k in data}
            if "brightness_pct" in data:
                values["brightness"] = round(data["brightness_pct"] * 255 / 100)
            for lamp in SPOTS if eid == GROUP else [eid]:
                if lamp in self.lamps:
                    await self.lamp(lamp, service == "turn_on", **values)

    async def lamp(self, lamp: str, on: bool, *, by: Any = None, **values: Any) -> None:
        """The lamp changes, whoever did it."""
        if lamp in self.offline:
            return
        if on:
            self.lamps[lamp].update(values)
            self.on.add(lamp)
        else:
            self.on.discard(lamp)
        await self._changed(lamp, by)

    async def _changed(self, lamp: str, by: Any = None) -> None:
        old, new = self._report(lamp, by)
        self._report_group()
        await self.devices.delivery.async_handle_state_change(lamp, old, new)
        if self.devices.follows_lamp(lamp):
            await self.devices.async_lamp_changed(lamp, old, new)

    async def online(self, lamp: str, online: bool) -> None:
        (self.offline.discard if online else self.offline.add)(lamp)
        await self._changed(lamp)

    # ------------------------------------------------------------ the house
    async def report(self, eid: str, state: str) -> None:
        attrs = self.hass.states.get(eid).attributes
        old, new = self.hass.states.set(eid, state, **attrs)
        await self.engine.async_handle_state_change(eid, old, new)

    async def press(self) -> None:
        self.presses += 1
        await self.seconds(5)
        await self.report(SWITCH, f"t{self.presses}")

    async def motion(self, on: bool = True) -> None:
        await self.report(MOTION, "on" if on else "off")

    async def tick(self) -> None:
        await self.devices.async_tick()
        await self.engine.base.async_tick()

    async def seconds(self, count: float) -> None:
        await self.clock.advance(count)

    async def minutes(self, count: int) -> None:
        for _ in range(count):
            await self.clock.advance(60)
            await self.tick()

    def light(self, lamp: str) -> tuple[int, int] | None:
        if lamp not in self.on:
            return None
        look = self.lamps[lamp]
        return look["brightness"], look["color_temp_kelvin"]

    def all(self) -> list[tuple[int, int] | None]:
        return [self.light(lamp) for lamp in SPOTS]

    def status(self) -> dict[str, Any]:
        return self.engine.room_status(self.room)

    def device(self) -> str:
        return self.status()["devices"][0]["state"]

    def log(self) -> list[tuple[str, str]]:
        """(source, text), the oldest first."""
        entries = self.engine.log.query()["entries"]
        return [(e["source"], e["text"]) for e in reversed(entries)]


class ModelTests(unittest.TestCase):
    def test_device_migration_keeps_mode_assignments_and_behavior(self) -> None:
        def mode(pid, *rules):
            return {
                "id": pid, "name": pid,
                "rooms": {"kueche": {"device_lights": list(rules)}},
            }

        cfg = models.Configuration.from_dict({
            "rooms": {"kueche": {"name": "Küche", "lights": [GROUP]}},
            "profiles": {
                "normal": mode("normal", OVEN_RULE, STOVE_RULE),
                "besuch": mode("besuch", {**OVEN_RULE, "lights": [SINK], "brightness_pct": 45}),
                "abend": mode("abend", {**OVEN_RULE, "lights": [], "enabled": False}),
                "urlaub": mode("urlaub"),
            },
        })
        room = cfg.rooms["kueche"]
        self.assertEqual(len(room.light_devices), 2)
        self.assertEqual(room.device_targets, {"backofen": [OVEN], "herd": [STOVE]})
        self.assertFalse(room.has_targets)
        for pid, lamps, brightness, enabled in (
            ("normal", [OVEN], 100, True),
            ("besuch", [SINK], 45, True),
            ("abend", [], 100, False),
        ):
            settings = cfg.profiles[pid].rooms["kueche"]
            rule = settings.device_lights[0]
            self.assertTrue(rule.room_device)
            self.assertNotIn("lights", rule.to_dict())
            actual = room.device_rule(rule, settings)
            self.assertEqual(actual.lights, lamps)
            self.assertEqual(actual.brightness_pct, brightness)
            self.assertEqual(actual.enabled, enabled)
        self.assertFalse(cfg.profiles["urlaub"].rooms["kueche"].device_lights)
        again = models.Configuration.from_dict(cfg.to_dict())
        self.assertEqual(again.to_dict(), cfg.to_dict())

    def test_legacy_same_id_with_different_inputs_is_not_conflated(self) -> None:
        room = room_models.Room.from_dict({"name": "Küche", "lights": [GROUP]})
        old = room_models.ModeRoomSettings.from_dict({"device_lights": [OVEN_RULE]})
        room.bind_devices(old)
        other = room_models.ModeRoomSettings.from_dict({"device_lights": [
            {**STOVE_RULE, "id": "backofen"}, {**COFFEE_RULE, "id": "backofen_2"}
        ]})
        room.bind_devices(other)
        self.assertEqual(len({d.id for d in room.light_devices}), 3)
        stove, coffee = [room.device_rule(rule, other) for rule in other.device_lights]
        self.assertEqual((stove.triggers[0].entity_id, stove.lights), (POWER, [STOVE]))
        self.assertEqual((coffee.triggers[0].entity_id, coffee.lights), (COFFEE, [OVEN]))
        self.assertEqual(room.device_rule(old.device_lights[0], old).lights, [OVEN])

    def test_sensor_changes_do_not_move_thresholds_or_leave_stale_inputs(self) -> None:
        room = room_models.Room.from_dict({"name": "Küche", "lights": [GROUP]})
        rule = {**STOVE_RULE, "triggers": [
            {"kind": "power", "entity_id": POWER, "on_watt": 400, "off_watt": 80},
            *COFFEE_RULE["triggers"],
        ]}
        rs = room_models.ModeRoomSettings.from_dict({"device_lights": [rule]})
        room.bind_devices(rs)
        room.light_devices[0].name = "Kochfeld"
        room.light_devices[0].triggers.reverse()
        room.light_devices[0].triggers.append(("power", "sensor.neu"))
        room.bind_devices(rs)
        fresh = room.device_rule(rs.device_lights[0], rs)
        self.assertEqual(fresh.name, "Kochfeld")
        status, power, added = fresh.triggers
        self.assertEqual(status.state, "Bereit, Mahlt")
        self.assertEqual((power.on_watt, power.off_watt), (400, 80))
        self.assertEqual((added.on_watt, added.off_watt), (15, 10))
        room.light_devices[0].triggers = [("contact", DOOR)]
        room.bind_devices(rs)
        self.assertEqual([t.entity_id for t in rs.device_lights[0].triggers], [DOOR])
        room.light_devices.clear()
        room.bind_devices(rs)
        self.assertFalse(rs.device_lights)

    def test_device_targets_are_explicit_and_never_switch_presets_or_power(self) -> None:
        room = room_models.Room.from_dict({
            "name": "Küche", "lights": [GROUP, "switch.spot", "wled_device.abc", "select.e"],
            "power_switches": ["switch.strom"],
            "light_devices": [OVEN_RULE],
            "device_targets": {"nonexistent": [OVEN]},
        })
        rs = room_models.ModeRoomSettings.from_dict({
            "device_lights": [{"id": "backofen", "room_device": True, "lights": [OVEN]}]
        })
        room.bind_devices(rs)

        def resolved():
            return room.device_rule(rs.device_lights[0], rs).lights

        self.assertEqual(room.device_targets, {})
        self.assertEqual(resolved(), [])
        room.device_targets["backofen"] = [OVEN, "switch.strom", "select.e"]
        self.assertEqual(resolved(), [OVEN])
        rs.device_targets["backofen"] = "all"
        self.assertEqual(resolved(), [GROUP, "switch.spot", "wled_device.abc"])
        rs.device_targets["backofen"] = []
        self.assertEqual(resolved(), [])
        rs.device_targets.clear()
        room.replace_lights({OVEN}, "light.neu")
        self.assertEqual(resolved(), ["light.neu"])
        room.replace_lights({"light.neu"})
        self.assertEqual(resolved(), [])

    def test_settings_survive_saving(self) -> None:
        raw = {
            **STOVE_RULE,
            "triggers": [*STOVE_RULE["triggers"], *COFFEE_RULE["triggers"], *OVEN_RULE["triggers"]],
            "brightness_pct": 80,
            "kelvin": None,
            "follow_seconds": 60,
            "max_minutes": 120,
            "after": "off",
            "preset": "TV an",
            "time_from": "20:00",
            "time_to": "07:00",
            "sun": "down",
        }
        settings = room_models.ModeRoomSettings.from_dict({"device_lights": [raw]})
        again = room_models.ModeRoomSettings.from_dict(settings.to_dict())
        self.assertEqual(again, settings)
        rule = settings.device_lights[0]
        self.assertEqual([t.kind for t in rule.triggers], ["power", "state", "contact"])
        self.assertIsNone(rule.kelvin)
        self.assertEqual((rule.follow_seconds, rule.max_minutes, rule.after), (60, 120, "off"))
        self.assertEqual(rule.preset, "TV an")
        self.assertEqual((rule.time_from, rule.time_to, rule.sun), ("20:00", "07:00", "down"))

    def test_defaults(self) -> None:
        rule = room_models.DeviceLight.from_dict({})
        self.assertEqual((rule.brightness_pct, rule.kelvin), (100, 6500))
        self.assertEqual((rule.follow_seconds, rule.max_minutes, rule.after), (2, None, "room"))
        self.assertIsNone(rule.sun)
        self.assertIsNone(rule.preset)
        self.assertFalse(rule.usable)
        self.assertEqual(room_models.ModeRoomSettings().device_lights, [])

    def test_rubbish(self) -> None:
        self.assertEqual(
            room_models.ModeRoomSettings.from_dict({"device_lights": "x"}).device_lights, []
        )
        settings = room_models.ModeRoomSettings.from_dict(
            {
                "device_lights": [
                    None,
                    {
                        "id": "a",
                        "lights": ["light.a", "sensor.b", 3],
                        "triggers": [
                            5,
                            {"kind": "contact", "entity_id": "sensor.a"},
                            {"kind": "power", "entity_id": "binary_sensor.a"},
                            {"kind": "power", "entity_id": "sensor.a", "on_watt": 5, "off_watt": 9},
                        ],
                        "sun": "sideways",
                        "preset": " ",
                        "after": "never",
                        "time_from": "25:00",
                        "time_to": "07:00",
                    },
                    {"id": "a"},
                ]
            }
        )
        first, second = settings.device_lights
        self.assertEqual(first.lights, ["light.a"])
        self.assertEqual([(t.on_watt, t.off_watt) for t in first.triggers], [(5, 5)])
        self.assertEqual((first.time_from, first.time_to, first.sun), (None, None, None))
        self.assertEqual((first.preset, first.after), (None, "room"))
        self.assertNotEqual(first.id, second.id)

    def test_off_and_replacing_a_lamp(self) -> None:
        mode = models.LightProfile.from_dict(
            {
                "id": "x",
                "name": "x",
                "rooms": {"kueche": {"device_lights": [OVEN_RULE], "off": ["device_lights"]}},
            }
        )
        self.assertEqual(mode.room_settings("kueche").device_lights, [])
        stored = mode.rooms["kueche"]
        self.assertEqual(stored.to_dict()["off"], ["device_lights"])
        stored.replace_lights({OVEN}, "light.neu")
        self.assertEqual(stored.device_lights[0].lights, ["light.neu"])
        stored.replace_lights({"light.neu"})
        self.assertFalse(stored.device_lights[0].usable)

    def test_copying_only_this_part(self) -> None:
        def mode(name: str, **room: Any):
            return models.LightProfile.from_dict(
                {"id": name, "name": name, "rooms": {"kueche": room} if room else {}}
            )

        source = mode("a", device_lights=[OVEN_RULE], motion_scene=SCENE)
        target = mode("b", motion_scene="scene.b", device_lights=[STOVE_RULE])
        copied = models.copy_mode_rules(source, target, ["kueche"], part="device_lights")
        self.assertEqual([d.id for d in copied.rooms["kueche"].device_lights], ["backofen"])
        self.assertEqual(copied.rooms["kueche"].motion_scene, "scene.b")
        empty = models.copy_mode_rules(source, mode("c"), ["kueche"], part="device_lights")
        self.assertEqual([d.id for d in empty.rooms["kueche"].device_lights], ["backofen"])
        self.assertTrue(empty.rooms["kueche"].use_global_motion)


class TriggerTests(unittest.IsolatedAsyncioTestCase):
    async def test_device_targets_follow_the_mode_and_leave_room_controls_alone(self) -> None:
        home = Kitchen(OVEN_RULE)
        home.cfg.bind_devices(home.cfg.profiles["normal"])
        targets = {"backofen": [SINK]}
        home.set_rules(
            {"id": "backofen", "room_device": True},
            mode="besuch_abends",
            device_targets=targets,
        )
        await home.report(DOOR, "on")
        self.assertEqual(home.all(), [None, BRIGHT, None])
        home.mode_id = "besuch_abends"
        await home.tick()
        self.assertEqual(home.all(), [None, None, BRIGHT])
        self.assertEqual(home.room.lights, [GROUP])
        self.assertFalse(home.room.has_targets)
        settings = home.cfg.profiles[home.mode_id].rooms["kueche"]
        settings.device_targets["backofen"] = "all"
        await home.tick()
        self.assertEqual(home.all(), [BRIGHT] * 3)
        settings.device_targets["backofen"] = []
        await home.tick()
        self.assertEqual(home.all(), [None] * 3)
        self.assertNotIn(DOOR, home.engine.tracked_entities())
        self.assertIn(MOTION, home.engine.tracked_entities())
        self.assertIn(SWITCH, home.engine.tracked_entities())

    async def test_empty_status_never_adds_an_implicit_on_condition(self) -> None:
        home = Kitchen()
        home.room.light_devices = [
            room_models.RoomDevice("kaffee", "Kaffeemaschine", [("state", COFFEE)])
        ]
        home.room.device_targets = {"kaffee": [OVEN]}
        home.set_rules({"id": "kaffee", "room_device": True})
        mode = home.cfg.profiles["normal"]
        home.cfg.bind_devices(mode)
        rule = mode.rooms["kueche"].device_lights[0]
        self.assertEqual(rule.triggers[0].state, "")
        self.assertEqual(room_models.DeviceLight.from_dict(rule.to_dict()), rule)
        await home.report(COFFEE, "on")
        self.assertFalse(home.on)
        rule.triggers[0].state = "Bereit, Mahlt"
        await home.tick()
        self.assertFalse(home.on)
        await home.report(COFFEE, "Mahlt")
        self.assertEqual(home.all(), [None, BRIGHT, None])

    async def test_nested_group_cannot_claim_a_power_switch_as_an_appliance_lamp(self) -> None:
        home = Kitchen()
        home.room.power_switches = ["switch.strom"]
        home.hass.states.set("switch.strom", "on")
        home.hass.states.set("light.links", "off", entity_id=["switch.strom", OVEN])
        home.hass.states.set("light.alle", "off", entity_id=[OVEN, "light.links"])
        rule = room_models.DeviceLight.from_dict({**OVEN_RULE, "lights": ["light.alle"]})
        self.assertEqual(await home.devices.async_test(home.room, rule), 1)
        self.assertEqual(list(home.devices.holds), [OVEN])

    async def test_nothing_happens_without_a_rule(self) -> None:
        home = Kitchen()
        for eid, state in ((DOOR, "on"), (POWER, "1700"), (COFFEE, "Bereit")):
            await home.report(eid, state)
        await home.minutes(2)
        self.assertEqual(home.calls, [])
        self.assertIsNone(home.stored)
        self.assertEqual(home.log(), [])

    async def test_door(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        self.assertEqual(home.all(), [None, BRIGHT, None])
        self.assertEqual(home.device(), "running")
        await home.report(DOOR, "off")
        await home.seconds(1)
        self.assertEqual(home.light(OVEN), BRIGHT)
        self.assertEqual(home.device(), "follow")
        await home.seconds(1)
        self.assertEqual(home.all(), [None] * 3)
        self.assertEqual(home.device(), "waiting")
        self.assertEqual(
            home.log(),
            [
                ("device", "Backofen → Gerätelicht an"),
                ("device", "Backofen: fertig → zurück zum Raumlicht"),
            ],
        )

    async def test_power_with_two_limits(self) -> None:
        home = Kitchen(STOVE_RULE)
        steps = ((14.9, False), (15, True), (12, True), (10, True), (9.9, False), (12, False))
        for watt, bright in steps:
            await home.report(POWER, str(watt))
            await home.seconds(3)
            self.assertEqual(home.light(STOVE), BRIGHT if bright else None, watt)

    async def test_kilowatt(self) -> None:
        home = Kitchen(STOVE_RULE)
        home.hass.states.set(POWER, "0", unit_of_measurement="kW")
        await home.report(POWER, "0.017")
        self.assertEqual(home.light(STOVE), BRIGHT)

    async def test_one_of_several_states(self) -> None:
        home = Kitchen(COFFEE_RULE)
        for state, bright in (("bereit", True), ("Mahlt", True), ("Reinigen", False)):
            await home.report(COFFEE, state)
            await home.seconds(3)
            self.assertEqual(home.light(OVEN), (153, 4000) if bright else None, state)

    async def test_one_of_several_triggers_is_enough(self) -> None:
        both = [*STOVE_RULE["triggers"], *OVEN_RULE["triggers"]]
        home = Kitchen({**STOVE_RULE, "triggers": both})
        await home.report(POWER, "100")
        await home.report(DOOR, "on")
        await home.report(POWER, "0")
        await home.minutes(1)
        self.assertEqual(home.light(STOVE), BRIGHT)
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertIsNone(home.light(STOVE))

    async def test_short_impulse(self) -> None:
        home = Kitchen({**OVEN_RULE, "follow_seconds": 30})
        old, on = home.hass.states.set(DOOR, "on")
        _on, off = home.hass.states.set(DOOR, "off")
        # Both reports arrive when it is already over.
        await home.engine.async_handle_state_change(DOOR, old, on)
        await home.engine.async_handle_state_change(DOOR, on, off)
        self.assertEqual(home.light(OVEN), BRIGHT)
        await home.seconds(29)
        self.assertEqual(home.light(OVEN), BRIGHT)
        await home.seconds(1)
        self.assertIsNone(home.light(OVEN))

    async def test_device_that_pauses_does_not_flicker(self) -> None:
        home = Kitchen({**STOVE_RULE, "follow_seconds": 60})
        await home.report(POWER, "1700")
        for _ in range(5):
            await home.report(POWER, "0")
            await home.seconds(20)
            await home.report(POWER, "1700")
            await home.seconds(20)
        self.assertEqual(len(home.calls), 1)

    async def test_longest_time(self) -> None:
        home = Kitchen({**OVEN_RULE, "max_minutes": 10})
        await home.report(DOOR, "on")
        await home.minutes(9)
        self.assertEqual(home.light(OVEN), BRIGHT)
        await home.seconds(60)
        self.assertIsNone(home.light(OVEN))
        self.assertEqual(home.device(), "blocked")
        self.assertIn("maximale Laufzeit erreicht", home.log()[-1][1])
        await home.minutes(5)
        self.assertIsNone(home.light(OVEN))
        await home.report(DOOR, "off")
        await home.report(DOOR, "on")
        self.assertEqual(home.light(OVEN), BRIGHT)

    async def test_time_of_day(self) -> None:
        home = Kitchen({**OVEN_RULE, "time_from": "17:03", "time_to": "17:05"})
        await home.report(DOOR, "on")
        self.assertIsNone(home.light(OVEN))
        self.assertEqual(home.device(), "outside")
        await home.minutes(3)
        self.assertEqual(home.light(OVEN), BRIGHT)
        await home.minutes(3)
        self.assertIsNone(home.light(OVEN))

    async def test_only_while_the_sun_is_down(self) -> None:
        # The sun sets at 17:00 and rises at 8:00. Stored times do not count any more.
        home = Kitchen({**OVEN_RULE, "sun": "down", "time_from": "10:00", "time_to": "11:00"})
        home.start -= timedelta(minutes=2)
        await home.report(DOOR, "on")
        self.assertIsNone(home.light(OVEN))
        self.assertEqual(home.device(), "outside")
        await home.minutes(3)
        self.assertEqual(home.light(OVEN), BRIGHT)
        home.start += timedelta(hours=14, minutes=50)  # 7:51, past midnight
        await home.minutes(2)
        self.assertEqual(home.light(OVEN), BRIGHT)
        await home.minutes(10)
        self.assertIsNone(home.light(OVEN))
        self.assertIn("Sonne ist aufgegangen", home.log()[-1][1])

    async def test_only_while_the_sun_is_up(self) -> None:
        home = Kitchen({**OVEN_RULE, "sun": "up"})
        home.start -= timedelta(minutes=2)
        await home.report(DOOR, "on")
        self.assertEqual(home.light(OVEN), BRIGHT)
        await home.minutes(3)
        self.assertIsNone(home.light(OVEN))
        self.assertEqual(home.device(), "outside")

    async def test_unknown_sun_does_not_block_the_light(self) -> None:
        for sun in ("up", "down"):
            home = Kitchen({**OVEN_RULE, "sun": sun})
            home.engine.base.get_day = lambda home=home: base_light.DayClock(home.now())
            await home.report(DOOR, "on")
            self.assertEqual(home.light(OVEN), BRIGHT)

    async def test_lost_connection(self) -> None:
        home = Kitchen(STOVE_RULE)
        await home.report(POWER, "1700")
        await home.report(POWER, "unavailable")
        await home.minutes(9)
        self.assertEqual(home.light(STOVE), BRIGHT)
        await home.minutes(3)
        self.assertIsNone(home.light(STOVE))
        await home.report(POWER, "1700")
        self.assertEqual(home.light(STOVE), BRIGHT)


class PriorityTests(unittest.IsolatedAsyncioTestCase):
    """The room goes on as if there was no device."""

    def setups(self) -> tuple[list[str], list[str]]:
        return [GROUP], SPOTS

    async def test_base_light_does_not_take_the_lamp(self) -> None:
        base = {"enabled": True, "start": {"type": "time", "time": "17:02"}, "light": {
            "brightness_pct": 1, "kelvin": 2200}}
        for lights in self.setups():
            with self.subTest(lights=lights):
                home = Kitchen(STOVE_RULE, lights=lights, base=base)
                await home.report(POWER, "1700")
                await home.minutes(3)
                self.assertEqual(home.all(), [BRIGHT, (3, 2200), (3, 2200)])
                status = home.status()
                self.assertTrue(status["lights_on"])
                await home.report(POWER, "0")
                await home.seconds(2)
                self.assertEqual(home.all(), [(3, 2200)] * 3)
                self.assertFalse(home.status()["lights_on"])

    async def test_lamp_without_base_light(self) -> None:
        """Its exception holds before and after, the device lights it in between."""
        base = {"enabled": True, "start": {"type": "time", "time": "17:02"}, "light": {
            "brightness_pct": 1, "kelvin": 2200}, "own": {STOVE: {"mode": "off"}}}
        for lights in self.setups():
            for restart in (False, True):
                with self.subTest(lights=lights, restart=restart):
                    home = Kitchen(STOVE_RULE, lights=lights, base=base)
                    await home.report(POWER, "1700")
                    await home.minutes(3)
                    self.assertEqual(home.all(), [BRIGHT, (3, 2200), (3, 2200)])
                    if restart:
                        await home.restart()
                        await home.minutes(3)
                        self.assertEqual(home.all(), [BRIGHT, (3, 2200), (3, 2200)])
                    await home.report(POWER, "0")
                    await home.seconds(2)
                    self.assertEqual(home.all(), [None, (3, 2200), (3, 2200)])
                    await home.minutes(3)
                    self.assertEqual(home.all(), [None, (3, 2200), (3, 2200)])

    async def test_motion_switches_the_other_lamps(self) -> None:
        for lights in self.setups():
            with self.subTest(lights=lights):
                home = Kitchen(OVEN_RULE, lights=lights, motion_scene=None)
                await home.report(DOOR, "on")
                await home.motion()
                self.assertEqual(home.light(OVEN), BRIGHT)
                self.assertEqual(home.light(STOVE), (128, 2700))
                self.assertEqual(home.status()["groups"][0]["source"], "motion")
                await home.motion(False)
                await home.minutes(2)
                self.assertEqual(home.all(), [None, BRIGHT, None])
                await home.report(DOOR, "off")
                await home.seconds(2)
                self.assertEqual(home.all(), [None] * 3)

    async def test_back_to_the_light_of_now(self) -> None:
        """Motion came while the oven was open: afterwards its spot is like the others."""
        for lights in self.setups():
            with self.subTest(lights=lights):
                home = Kitchen(OVEN_RULE, lights=lights)
                await home.day_before()
                await home.report(DOOR, "on")
                await home.motion()
                await home.report(DOOR, "off")
                await home.seconds(2)
                self.assertEqual(home.all(), [(128, 2700)] * 3)
                await home.motion(False)
                await home.minutes(2)
                self.assertEqual(home.all(), [None] * 3)

    async def test_back_to_the_light_before(self) -> None:
        home = Kitchen({**OVEN_RULE, "after": "before"})
        await home.lamp(OVEN, True, brightness=40, color_temp_kelvin=2300)
        await home.report(DOOR, "on")
        await home.press()  # the other lamps go off ...
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertEqual(home.light(OVEN), (40, 2300))

    async def test_wall_switch(self) -> None:
        for lights in self.setups():
            with self.subTest(lights=lights):
                home = Kitchen(STOVE_RULE, lights=lights)
                await home.report(POWER, "1700")
                await home.press()
                self.assertEqual(home.all(), [BRIGHT, (128, 2700), (128, 2700)])
                await home.press()
                self.assertEqual(home.all(), [BRIGHT, None, None])
                await home.report(POWER, "0")
                await home.seconds(2)
                self.assertEqual(home.all(), [None] * 3)

    async def test_the_light_of_the_device_does_not_stay_in_the_lamp(self) -> None:
        """A plain "on" brings back what a lamp showed last. That was the device."""
        for lights in self.setups():
            with self.subTest(lights=lights):
                home = Kitchen(OVEN_RULE, lights=lights)
                await home.motion()
                await home.motion(False)
                await home.minutes(2)
                await home.report(DOOR, "on")
                await home.report(DOOR, "off")
                await home.seconds(2)
                home.calls.clear()
                await home.motion()
                self.assertEqual(home.all(), [(128, 2700)] * 3)
                await home.motion(False)
                await home.minutes(2)
                home.calls.clear()
                await home.motion()
                self.assertEqual(home.all(), [(128, 2700)] * 3)
                self.assertEqual(len(home.calls), 1)  # nothing special any more

    async def test_lamp_nobody_has_seen_on_yet(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        await home.motion()
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertEqual(home.light(OVEN), (255, 2700))  # bright, but not the white of the device

    async def test_scene_leaves_the_lamp_bright(self) -> None:
        for lights in self.setups():
            with self.subTest(lights=lights):
                home = Kitchen(OVEN_RULE, lights=lights, motion_scene=SCENE)
                await home.report(DOOR, "on")
                await home.motion()
                self.assertEqual(home.all(), [(80, 2200), BRIGHT, (100, 2200)])
                await home.report(DOOR, "off")
                await home.seconds(2)
                self.assertEqual(home.all(), [(80, 2200), (90, 2200), (100, 2200)])

    async def test_scene_is_not_repeated_in_a_dark_room(self) -> None:
        home = Kitchen(OVEN_RULE, motion_scene=SCENE)
        await home.report(DOOR, "on")
        await home.motion()
        for lamp in (STOVE, SINK):  # e.g. in the app
            await home.lamp(lamp, False)
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertEqual(home.all(), [None] * 3)

    async def test_the_whole_group_at_once(self) -> None:
        home = Kitchen({**OVEN_RULE, "lights": [GROUP]})
        await home.day_before()
        await home.report(DOOR, "on")
        self.assertEqual(home.all(), [BRIGHT] * 3)
        self.assertEqual([c[2]["entity_id"] for c in home.calls], [GROUP])
        await home.motion()
        self.assertEqual(len(home.calls), 1)
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertEqual(home.all(), [(128, 2700)] * 3)
        self.assertEqual(len(home.calls), 2)

    async def test_new_mode(self) -> None:
        home = Kitchen(OVEN_RULE)
        home.set_rules(OVEN_RULE, mode="besuch_abends", on_activate="light", behavior={
            "activate_brightness_pct": 30, "activate_kelvin": 2200}, use_global_activate=False)
        await home.report(DOOR, "on")
        home.mode_id = "besuch_abends"
        await home.engine.async_mode_activated(home.cfg.profiles[home.mode_id])
        self.assertEqual(home.all(), [(76, 2200), BRIGHT, (76, 2200)])
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertEqual(home.all(), [(76, 2200)] * 3)

    async def test_mode_without_the_rule(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        for off in ([], ["device_lights"]):
            home.set_rules(*([OVEN_RULE] if off else []), mode="besuch_abends", off=off)
            home.mode_id = "besuch_abends"
            await home.engine.async_mode_activated(home.cfg.profiles[home.mode_id])
            self.assertEqual(home.all(), [None] * 3)
            home.mode_id = "normal"
            await home.engine.async_mode_activated(home.cfg.profiles[home.mode_id])
            self.assertEqual(home.light(OVEN), BRIGHT)

    async def test_iqlight_switched_off(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        home.cfg.settings.enabled = False
        home.engine.reset_disabled()
        await home.tick()
        self.assertEqual(home.all(), [None] * 3)

    async def test_room_status(self) -> None:
        for lights in self.setups():
            with self.subTest(lights=lights):
                home = Kitchen(OVEN_RULE, lights=lights)
                await home.report(DOOR, "on")
                group = home.status()["groups"][0]
                shown = [GROUP] if lights == [GROUP] else [OVEN]
                self.assertEqual(group["lights_on"], shown)
                self.assertEqual(group["device_lights"], shown)
                self.assertEqual(home.status()["devices"][0]["lights"], [OVEN])
                await home.motion()
                group = home.status()["groups"][0]
                self.assertEqual(group["lights_on"], lights)
                # The Hue room as a whole is on by motion now.
                self.assertEqual(group["device_lights"], [] if lights == [GROUP] else [OVEN])


class SharedLampTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_devices_with_the_same_lamp(self) -> None:
        home = Kitchen(OVEN_RULE, COFFEE_RULE)
        await home.lamp(OVEN, True, brightness=40, color_temp_kelvin=2300)
        await home.seconds(20)
        await home.report(DOOR, "on")
        await home.seconds(20)
        await home.report(COFFEE, "Mahlt")
        self.assertEqual(home.light(OVEN), (153, 4000))  # the last one decides
        await home.report(COFFEE, "Aus")
        await home.seconds(2)
        self.assertEqual(home.light(OVEN), BRIGHT)
        await home.report(COFFEE, "Mahlt")
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertEqual(home.light(OVEN), (153, 4000))
        self.assertIn("Licht bleibt an für Kaffeemaschine", home.log()[-1][1])
        await home.report(COFFEE, "Aus")
        await home.seconds(2)
        self.assertEqual(home.light(OVEN), (40, 2300))  # only after the last one

    async def test_dishwasher_with_all_three(self) -> None:
        home = Kitchen(STOVE_RULE, {**OVEN_RULE, "lights": SPOTS, "brightness_pct": 20})
        await home.report(DOOR, "on")
        self.assertEqual(home.all(), [(51, 6500)] * 3)
        await home.seconds(5)
        await home.report(POWER, "100")
        self.assertEqual(home.all(), [BRIGHT, (51, 6500), (51, 6500)])
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertEqual(home.all(), [BRIGHT, None, None])


class AllOffTests(unittest.IsolatedAsyncioTestCase):
    async def test_device_has_to_be_off_once(self) -> None:
        for lights in ([GROUP], SPOTS):
            with self.subTest(lights=lights):
                home = Kitchen(STOVE_RULE, lights=lights)
                await home.report(POWER, "1700")
                await home.engine.async_switch_all(False)
                self.assertEqual(home.all(), [None] * 3)
                self.assertEqual(home.device(), "blocked")
                await home.report(POWER, "1500")
                await home.minutes(3)
                await home.restart()
                await home.minutes(3)
                self.assertEqual(home.all(), [None] * 3)
                await home.report(POWER, "0")
                self.assertEqual(home.device(), "waiting")
                await home.report(POWER, "1700")
                self.assertEqual(home.light(STOVE), BRIGHT)

    async def test_all_on_leaves_the_lamp_to_the_device(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        await home.engine.async_switch_all(True)
        self.assertEqual(home.all(), [(128, 2700), BRIGHT, (128, 2700)])

    async def test_lamp_of_no_room(self) -> None:
        home = Kitchen({**OVEN_RULE, "lights": [OUTSIDE]})
        await home.report(DOOR, "on")
        self.assertEqual(home.light(OUTSIDE), BRIGHT)
        await home.engine.async_switch_all(False)
        self.assertIsNone(home.light(OUTSIDE))

    async def test_blocked_in_every_mode(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        await home.engine.async_switch_all(False)
        home.set_rules({**OVEN_RULE, "id": "anders"}, mode="besuch_abends")
        home.mode_id = "besuch_abends"
        await home.engine.async_mode_activated(home.cfg.profiles[home.mode_id])
        self.assertIsNone(home.light(OVEN))
        # The device goes off while the mode does not even know it.
        home.mode_id = "party"
        home.cfg.profiles["party"] = models.LightProfile.from_dict({"id": "party", "name": "P"})
        await home.report(DOOR, "off")
        home.mode_id = "normal"
        await home.report(DOOR, "on")
        self.assertEqual(home.light(OVEN), BRIGHT)


class RestartTests(unittest.IsolatedAsyncioTestCase):
    BASE = {
        "enabled": True,
        "start": {"type": "time", "time": "17:02"},
        "light": {"brightness_pct": 1, "kelvin": 2200},
    }

    async def test_base_light_does_not_win_after_a_restart(self) -> None:
        for lights in ([GROUP], SPOTS):
            with self.subTest(lights=lights):
                home = Kitchen(STOVE_RULE, lights=lights, base=self.BASE)
                await home.minutes(3)
                await home.report(POWER, "1700")
                self.assertEqual(home.light(STOVE), BRIGHT)
                await home.restart()
                home.hass.states.set(POWER, "unavailable", unit_of_measurement="W")
                home.calls.clear()
                await home.minutes(1)
                self.assertEqual(home.light(STOVE), BRIGHT)
                await home.report(POWER, "1700")
                await home.minutes(5)
                self.assertEqual(home.light(STOVE), BRIGHT)
                self.assertFalse(
                    [c for c in home.calls if STOVE in str(c) or c[2]["entity_id"] == [GROUP]]
                )
                await home.report(POWER, "0")
                await home.seconds(2)
                self.assertEqual(home.light(STOVE), (3, 2200))

    async def test_device_running_before_iqlight(self) -> None:
        home = Kitchen(STOVE_RULE, base=self.BASE)
        home.hass.states.set(POWER, "1700", unit_of_measurement="W")
        await home.minutes(3)
        self.assertEqual(home.all(), [BRIGHT, (3, 2200), (3, 2200)])

    async def test_device_finished_meanwhile(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.lamp(OVEN, True, brightness=40, color_temp_kelvin=2300)
        await home.report(DOOR, "on")
        await home.restart()
        home.hass.states.set(DOOR, "off")
        await home.tick()
        await home.seconds(2)
        self.assertEqual(home.light(OVEN), (40, 2300))

    async def test_follow_up_time_goes_on(self) -> None:
        home = Kitchen({**OVEN_RULE, "follow_seconds": 300})
        await home.report(DOOR, "on")
        await home.report(DOOR, "off")
        await home.minutes(3)
        await home.restart()
        await home.minutes(1)
        self.assertEqual(home.light(OVEN), BRIGHT)
        await home.minutes(1)
        self.assertIsNone(home.light(OVEN))

    async def test_lamps_that_appear_late(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        await home.restart()
        for eid in (*SPOTS, GROUP):
            del home.hass.states._map[eid]
        await home.tick()
        self.assertIn(OVEN, home.devices.holds)
        home.lamps[OVEN] = {"brightness": 10, "color_temp_kelvin": 2200}
        await home.lamp(OVEN, True)
        self.assertEqual(home.light(OVEN), (10, 2200))  # somebody has changed it meanwhile
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertIsNone(home.light(OVEN))

    async def test_lamp_that_has_missed_the_device(self) -> None:
        """It has been unreachable since the oven was opened, also while IQLight starts."""
        home = Kitchen(OVEN_RULE)
        await home.online(OVEN, False)
        await home.report(DOOR, "on")
        await home.restart()
        await home.minutes(3)
        await home.online(OVEN, True)
        self.assertEqual(home.light(OVEN), BRIGHT)
        self.assertEqual(home.log()[-1][1], "Backofen → Gerätelicht nachgeholt")

    async def test_lamp_is_back_before_iqlight(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.online(OVEN, False)
        await home.report(DOOR, "on")
        home.engine.stop()
        home.offline.clear()
        home._report(OVEN)
        await home.restart()
        await home.tick()
        self.assertEqual(home.light(OVEN), BRIGHT)

    async def test_changed_while_iqlight_was_away(self) -> None:
        for on in (True, False):
            with self.subTest(on=on):
                home = Kitchen(OVEN_RULE)
                await home.report(DOOR, "on")
                await home.seconds(60)
                home.engine.stop()
                home.lamps[OVEN]["brightness"] = 30
                (home.on.add if on else home.on.discard)(OVEN)
                home._report(OVEN)
                await home.restart()
                await home.minutes(3)
                self.assertEqual(home.light(OVEN), (30, 6500) if on else None)
                self.assertEqual(OVEN in home.devices.holds, on)

    async def test_unreadable_file(self) -> None:
        for stored in ("x", {"runs": 3}, {"holds": {OVEN: {}}}, {"runs": [{}], "blocked": [1]}):
            home = Kitchen(OVEN_RULE)
            home.stored = stored
            with self.assertLogs(device_light.__name__, "WARNING") if stored != "x" else (
                self.subTest()
            ):
                await home.restart()
            await home.report(DOOR, "on")
            self.assertEqual(home.light(OVEN), BRIGHT)


class OthersTests(unittest.IsolatedAsyncioTestCase):
    """People and other automations use the lamps as well."""

    async def test_switched_off_by_hand(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.day_before()
        await home.report(DOOR, "on")
        await home.seconds(60)
        await home.lamp(OVEN, False, by=Context("app", user_id="someone"))
        self.assertEqual(
            home.log()[-1][1],
            "Backofen: Leuchte wurde woanders ausgeschaltet → bleibt so, bis das Gerät aus war",
        )
        await home.minutes(5)
        self.assertIsNone(home.light(OVEN))
        await home.motion()  # and from now on it is a normal lamp
        self.assertEqual(home.all(), [(128, 2700)] * 3)
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertEqual(home.all(), [(128, 2700)] * 3)
        await home.report(DOOR, "on")
        self.assertEqual(home.light(OVEN), BRIGHT)

    async def test_off_right_after_the_start(self) -> None:
        """In the first seconds a report can still be the old one, the next minute decides."""
        home = Kitchen(OVEN_RULE)
        await home.seconds(20)
        await home.report(DOOR, "on")
        await home.seconds(1)
        await home.lamp(OVEN, False)
        self.assertIn(OVEN, home.devices.holds)
        await home.minutes(1)
        self.assertNotIn(OVEN, home.devices.holds)

    async def test_whole_room_switched_off_outside_iqlight(self) -> None:
        """E.g. in the Hue app: what others do stays, only the wall switch of IQLight
        leaves the lamp to the device."""
        home = Kitchen(OVEN_RULE)
        await home.press()
        await home.report(DOOR, "on")
        await home.seconds(60)
        for lamp in (OVEN, STOVE, SINK):  # the held one may be the first to report
            await home.lamp(lamp, False)
        await home.minutes(5)
        self.assertEqual(home.all(), [None] * 3)

    async def test_others_switch_it_off(self) -> None:
        """An automation, the dashboard or a voice assistant: nobody is overruled."""
        for data in (
            {"entity_id": [OVEN]},
            {"entity_id": [GROUP]},
            {"area_id": ["kueche"]},
            {"entity_id": "all"},
        ):
            with self.subTest(data=data):
                home = Kitchen(OVEN_RULE)
                await home.report(DOOR, "on")
                await home.seconds(60)
                calls = len(home.calls)
                home.devices.service_called("light", "turn_off", data, Context("run"))
                for lamp in SPOTS:  # the bridge reports the lamps of a group without a cause
                    await home.lamp(lamp, False, by=Context("push"))
                await home.minutes(5)
                self.assertEqual(home.all(), [None] * 3)
                self.assertEqual(len(home.calls), calls)

    async def test_others_dim_it(self) -> None:
        """The lamp still belongs to the device, so it goes back when that is finished."""
        home = Kitchen(OVEN_RULE)
        await home.day_before()
        await home.press()
        await home.report(DOOR, "on")
        await home.seconds(60)
        call = ("light", "turn_on", {"entity_id": [OVEN], "brightness": 3})
        home.devices.service_called(*call, Context("step", parent_id="run"))
        await home.lamp(OVEN, True, brightness=3)
        await home.minutes(5)
        self.assertEqual(home.all(), [(128, 2700), (3, 6500), (128, 2700)])
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertEqual(home.all(), [(128, 2700)] * 3)

    async def test_others_switch_a_lamp_that_still_waits(self) -> None:
        """The command of the device is out of date then, as soon as the lamp is there."""
        home = Kitchen(OVEN_RULE)
        await home.online(OVEN, False)
        await home.report(DOOR, "on")
        self.assertEqual(home.devices.delivery.pending_for_scope("kueche:device:backofen"), [OVEN])
        home.devices.service_called("light", "turn_off", {"entity_id": OVEN}, Context("run"))
        await home.online(OVEN, True)  # it has not got the command of the others either
        self.assertEqual(home.light(OVEN), BRIGHT)

    async def test_lamp_without_power(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.online(OVEN, False)
        await home.report(DOOR, "on")
        await home.online(OVEN, True)
        self.assertEqual(home.light(OVEN), BRIGHT)
        # It is gone when the oven is closed: it gets its light back when it is there again.
        await home.online(OVEN, False)
        await home.report(DOOR, "off")
        await home.minutes(2)
        await home.online(OVEN, True)
        self.assertIsNone(home.light(OVEN))
        self.assertNotIn(OVEN, home.devices.holds)

    async def test_lamp_gone_for_long(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        await home.online(OVEN, False)
        await home.report(DOOR, "off")
        await home.minutes(15)
        self.assertEqual(home.devices.holds, {})
        await home.online(OVEN, True)
        self.assertEqual(home.light(OVEN), BRIGHT)  # nobody knows what it should show by now

    async def test_command_on_its_way(self) -> None:
        """Motion switched the lamp on, but it has not reported it yet."""
        home = Kitchen(OVEN_RULE, motion_scene=None)
        await home.press()
        lamps = dict(home.hass.states._map)
        await home.press()  # off
        home.hass.states._map.update({OVEN: lamps[OVEN]})  # still reported as on
        await home.report(DOOR, "on")
        await home.report(DOOR, "off")
        await home.seconds(2)
        self.assertIsNone(home.light(OVEN))


class MoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_test_button(self) -> None:
        home = Kitchen()
        await home.lamp(OVEN, True, brightness=40, color_temp_kelvin=2300)
        rule = room_models.DeviceLight.from_dict(OVEN_RULE)
        self.assertEqual(await home.devices.async_test(home.room, rule), 1)
        self.assertEqual(home.light(OVEN), BRIGHT)
        await home.seconds(10)
        self.assertEqual(home.light(OVEN), (40, 2300))
        self.assertEqual(home.devices.runs, {})
        rule.lights = []
        self.assertEqual(await home.devices.async_test(home.room, rule), 0)

    async def test_edited_while_it_is_running(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        home.set_rules({**OVEN_RULE, "brightness_pct": 50, "lights": [OVEN, SINK]})
        await home.tick()
        self.assertEqual(home.all(), [None, (128, 6500), (128, 6500)])
        home.set_rules({**OVEN_RULE, "lights": [SINK]})
        await home.tick()
        self.assertEqual(home.all(), [None, None, BRIGHT])
        home.set_rules({**OVEN_RULE, "enabled": False})
        await home.tick()
        self.assertEqual(home.all(), [None] * 3)

    async def test_room_deleted(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        del home.cfg.rooms["kueche"]
        home.engine.forget_room("kueche")
        await home.tick()
        self.assertEqual(home.all(), [None] * 3)

    async def test_warmest_and_coldest_white_of_a_lamp(self) -> None:
        home = Kitchen({**OVEN_RULE, "kelvin": 9000})
        await home.report(DOOR, "on")
        self.assertEqual(home.light(OVEN), BRIGHT)

    async def test_relay(self) -> None:
        relay = "switch.abzug"
        home = Kitchen({**OVEN_RULE, "lights": [relay]}, lights=[relay, GROUP])
        home.hass.states.set(relay, "off")
        await home.report(DOOR, "on")
        self.assertEqual(home.calls, [("switch", "turn_on", {"entity_id": relay})])
        await home.motion()
        self.assertEqual([c for c in home.calls if c[0] == "switch"], home.calls[:1])

    async def test_power_of_the_lamp_stays_on(self) -> None:
        plug = "switch.trafo"
        home = Kitchen(OVEN_RULE)
        home.hass.states.set(plug, "off")
        home.room.power_switches = [plug]
        home.room.power_rules = {plug: room_models.PowerRule(off_minutes=1)}

        async def call(domain, service, data, **kwargs):
            await home._async_call(domain, service, data, **kwargs)
            if domain == "switch":
                home.hass.states.set(plug, service.removeprefix("turn_"))
                home.engine.update_power()

        home.hass.services.async_call = call
        await home.report(DOOR, "on")
        self.assertEqual(home.calls[0], ("switch", "turn_on", {"entity_id": [plug]}))
        await home.minutes(5)
        self.assertEqual(home.hass.states.get(plug).state, "on")
        await home.report(DOOR, "off")
        await home.minutes(3)
        self.assertEqual(home.hass.states.get(plug).state, "off")

    async def test_renamed_lamp(self) -> None:
        home = Kitchen(OVEN_RULE)
        await home.report(DOOR, "on")
        home.devices.rename(OVEN, "light.neu")
        self.assertEqual(home.devices.holds["light.neu"].before.entity_id, "light.neu")

    async def test_tracked_entities(self) -> None:
        home = Kitchen(OVEN_RULE, STOVE_RULE, {**COFFEE_RULE, "enabled": False})
        self.assertLessEqual({DOOR, POWER}, set(home.engine.tracked_entities()))
        self.assertNotIn(COFFEE, home.engine.tracked_entities())


if __name__ == "__main__":
    unittest.main()
