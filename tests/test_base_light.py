"""Grundlicht: dimmed light without motion, e.g. in front of the house at night."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from tests._ha_stub import load_submodule
from tests.test_rooms import Clock, FakeHass, models, room_engine, room_models

base_light = load_submodule("base_light")
daylight = load_submodule("daylight")

FRONT = "light.haus_vorne"
DOOR = "light.vorne_eingangstur"
PERSON = "binary_sensor.haustur_person"
SIDE = "binary_sensor.nebentur_person"
CONTACT = "binary_sensor.haustuer_kontakt"
SWITCH = "event.taster_vorne"
HOME = "input_boolean.zuhause"
PARTY = "input_boolean.houseparty"
STAIRS = "binary_sensor.treppe_bewegung"

DIM = "scene.vorne_gedimmt"
DIM_DOOR = "scene.eingangstur_gedimmt"
COOL = "scene.vorne_hell"
COOL_DOOR = "scene.eingangstur_hell"
SCENES = {DIM: (FRONT, 39), DIM_DOOR: (DOOR, 25), COOL: (FRONT, 255), COOL_DOOR: (DOOR, 255)}

SUNRISE, SUNSET = 8 * 60, 17 * 60
DEFAULTS = {
    "enabled": True,
    "light": {"brightness_pct": 20},
    "motion": {"mode": "light", "brightness_pct": 100},
}


def phase_moment(brightness_pct: int, kelvin: int):
    plan = daylight.DaylightPlan.from_dict(
        {"phases": [{"name": "Abend", "brightness_pct": brightness_pct, "kelvin": kelvin}]}
    )
    return daylight.DayMoment(plan.phases[0], plan.phases[0], 0.0)


class Outside:
    """The front of the house on one winter day; sunset 17:00, sunrise 08:00."""

    def __init__(
        self, base: dict | None = None, *, hour: int = 16, room: dict | None = None, **settings
    ) -> None:
        self.cfg = models.Configuration.from_dict(None)
        self.room = room_models.Room.from_dict(
            {
                "id": "vorne",
                "name": "Haus vorne",
                "lights": [FRONT, DOOR],
                "motion_sensors": [PERSON, SIDE],
                "motion_targets": {SIDE: [FRONT]},
                "switches": [SWITCH],
                "windows": [CONTACT],
                **(room or {}),
            }
        )
        self.cfg.rooms[self.room.id] = self.room
        self.mode_id = "normal"
        self.mode = self.cfg.profiles["normal"]
        self.mode.room_defaults.motion_off_minutes = 2.0
        self.mode.room_defaults.motion_only_when_dark = False
        self.set_rules(base, **settings)
        self.hass = FakeHass()
        self.clock = Clock()
        self.start = datetime(2026, 12, 23, hour) - timedelta(seconds=self.clock.t)
        for eid in (FRONT, DOOR, PERSON, SIDE, CONTACT, PARTY, STAIRS):
            self.hass.states.set(eid, "off")
        for eid, (lamp, _bri) in SCENES.items():
            self.hass.states.set(eid, "scening", entity_id=[lamp])
        self.hass.states.set(HOME, "on")
        self.hass.states.set(SWITCH, "t0")
        self._call = self.hass.services.async_call
        self.hass.services.async_call = self._async_call
        self.engine = self.new_engine()

    async def _async_call(self, domain, service, data, blocking=False) -> None:
        await self._call(domain, service, data, blocking)
        if domain == "scene":
            lamp, brightness = SCENES[data["entity_id"]]
            old, _new = self.hass.states.set(lamp, "on", brightness=brightness)

    def new_engine(self):
        self.engine = room_engine.RoomEngine(
            self.hass,
            lambda: self.cfg,
            lambda: self.cfg.profiles[self.mode_id],
            now=self.clock.now,
            now_hm=lambda: self.now().strftime("%H:%M"),
            call_later=self.clock.call_later,
            get_day=lambda: base_light.DayClock(self.now(), SUNRISE, SUNSET),
        )
        return self.engine

    def set_rules(self, base: dict | None = None, **settings) -> None:
        self.mode.rooms[self.room.id] = room_models.ModeRoomSettings.from_dict(
            {"base_light": {**DEFAULTS, **(base or {})}, **settings},
            self.mode.room_defaults,
        )

    def now(self) -> datetime:
        return self.start + timedelta(seconds=self.clock.t)

    async def until(self, hour: int, minute: int = 0) -> None:
        """Let the time pass minute by minute, as in Home Assistant."""
        end = self.now().replace(hour=hour, minute=minute, second=0)
        if end <= self.now():
            end += timedelta(days=1)
        while self.now() < end:
            await self.clock.advance(60)
            await self.engine.base.async_tick()

    async def minutes(self, count: int) -> None:
        await self.until(*divmod((self.now().hour * 60 + self.now().minute + count) % 1440, 60))

    async def change(self, eid: str, state: str) -> None:
        old, new = self.hass.states.set(eid, state)
        await self.engine.async_handle_state_change(eid, old, new)
        await self.engine.delivery.async_handle_state_change(eid, old, new)

    async def pulse(self, sensor: str) -> None:
        await self.change(sensor, "on")
        await self.change(sensor, "off")

    def light(self, lamp: str) -> int:
        """0 = off, else the brightness."""
        state = self.hass.states.get(lamp)
        return (state.attributes.get("brightness") or 255) if state.state == "on" else 0

    def lights(self) -> tuple[int, int]:
        return self.light(FRONT), self.light(DOOR)

    def switched(self) -> int:
        return len(self.hass.services.calls)

    def status(self) -> dict:
        return self.engine.room_status(self.room)

    def sources(self) -> list[str]:
        return [g["source"] for g in self.status()["groups"]]


TWO_ZONES = {
    "light": {"mode": "scene", "scenes": [DIM, DIM_DOOR]},
    "motion": {"mode": "scene", "scenes": [COOL, COOL_DOOR]},
}
BASE = (39, 25)
BRIGHT = (255, 255)
OFF = (0, 0)
PCT20 = (51, 51)


class ModelTests(unittest.TestCase):
    def test_settings_survive_saving(self) -> None:
        raw = {
            "enabled": True,
            "start": {"type": "sunset", "time": "17:00", "offset_minutes": -15},
            "end": {"type": "time", "time": "23:30", "offset_minutes": 0},
            "light": {"mode": "light", "brightness_pct": 15, "kelvin": 2200},
            "lights": [FRONT],
            "own": {DOOR: {"brightness_pct": 5, "rgb": [255, 0, 0]}},
            "motion": {"mode": "scene", "scenes": [COOL, COOL_DOOR]},
            "conditions": [{"entity_id": HOME, "state": "on"}],
            "pause_conditions": [{"entity_id": PARTY, "state": "on"}],
            "stay_off": True,
            "wake_sensors": [STAIRS],
        }
        settings = room_models.ModeRoomSettings.from_dict({"base_light": raw})
        again = room_models.ModeRoomSettings.from_dict(settings.to_dict())
        self.assertEqual(again, settings)
        self.assertEqual(settings.base_light.end.minute(SUNRISE, SUNSET), 23 * 60 + 30)
        self.assertEqual(settings.base_light.start.minute(SUNRISE, SUNSET), SUNSET - 15)
        self.assertIsNone(settings.base_light.start.minute(None, None))
        self.assertEqual(settings.motion_light.scenes, [COOL, COOL_DOOR])

    def test_defaults_and_rubbish(self) -> None:
        for raw in (None, "x", {"light": 3, "start": [], "motion": {"mode": "scene"}}):
            base = room_models.BaseLight.from_dict(raw)
            self.assertFalse(base.enabled)
            self.assertEqual((base.start.type, base.end.type), ("sunset", "sunrise"))
            self.assertEqual((base.light.brightness_pct, base.light.kelvin), (1, 2200))
            self.assertEqual(base.motion.mode, "rule")

    def test_a_light_of_the_mode_goes_first(self) -> None:
        settings = room_models.ModeRoomSettings.from_dict(
            {"base_light": DEFAULTS, "on_activate": "light"}
        )
        self.assertFalse(settings.has_base_light)
        self.assertIsNone(settings.motion_light)

    def test_replacing_a_lamp(self) -> None:
        settings = room_models.ModeRoomSettings.from_dict(
            {
                "base_light": {
                    "enabled": True,
                    "lights": [FRONT, DOOR],
                    "own": {FRONT: {"brightness_pct": 5}},
                }
            }
        )
        settings.replace_lights({FRONT}, "light.neu")
        self.assertEqual(settings.base_light.lights, ["light.neu", DOOR])
        self.assertEqual(settings.base_light.look("light.neu").brightness_pct, 5)
        self.assertEqual(settings.base_light.look(DOOR).brightness_pct, 1)

    def test_a_helper_can_be_a_motion_sensor(self) -> None:
        room = room_models.Room.from_dict(
            {"name": "Hof", "motion_sensors": ["input_boolean.cctv_person"]}
        )
        self.assertEqual(room.motion_sensors, ["input_boolean.cctv_person"])


class EveningTests(unittest.IsolatedAsyncioTestCase):
    async def test_on_from_sunset_to_sunrise(self) -> None:
        o = Outside({"end": {"type": "sunrise", "offset_minutes": 30}})
        await o.until(16, 59)
        self.assertEqual(o.lights(), OFF)
        self.assertEqual(o.status()["base"]["state"], "waiting")
        await o.until(17)
        self.assertEqual(o.lights(), PCT20)
        self.assertEqual(o.sources(), ["base", "base"])
        self.assertEqual(
            o.status()["base"], {"state": "on", "from": "17:00", "until": "08:30"}
        )
        sent = o.switched()
        await o.until(8, 29)
        self.assertEqual(o.switched(), sent)  # nothing is repeated all night
        self.assertEqual(o.lights(), PCT20)
        await o.until(8, 30)
        self.assertEqual(o.lights(), OFF)
        await o.until(17)
        self.assertEqual(o.lights(), PCT20)

    async def test_two_zones_with_their_own_scenes(self) -> None:
        o = Outside(TWO_ZONES)
        await o.until(17)
        self.assertEqual(o.lights(), BASE)
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), BRIGHT)
        self.assertEqual(o.sources(), ["motion", "motion"])
        group = o.status()["groups"][0]
        self.assertEqual(group["off_action"], "base")
        self.assertEqual(o.status()["base"]["state"], "back")
        await o.minutes(3)
        self.assertEqual(o.lights(), BASE)
        self.assertEqual(o.sources(), ["base", "base"])

    async def test_a_sensor_for_one_zone_leaves_the_other_alone(self) -> None:
        o = Outside(TWO_ZONES)
        await o.until(17)
        await o.pulse(SIDE)
        self.assertEqual(o.lights(), (255, 25))
        await o.minutes(3)
        self.assertEqual(o.lights(), BASE)
        self.assertNotIn(DIM_DOOR, [c[2]["entity_id"] for c in o.hass.services.calls[-2:]])

    async def test_a_sensor_keeps_its_own_scene(self) -> None:
        o = Outside(TWO_ZONES, sensor_overrides={SIDE: {"scene": DIM}}, use_global_motion=False)
        await o.pulse(SIDE)
        self.assertEqual(o.lights(), (39, 0))
        await o.pulse(PERSON)
        self.assertEqual(o.lights()[1], 255)

    async def test_motion_light_during_the_day(self) -> None:
        o = Outside(hour=12)
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), BRIGHT)
        await o.minutes(3)
        self.assertEqual(o.lights(), OFF)

    async def test_lit_by_motion_at_sunset(self) -> None:
        o = Outside()
        await o.until(16, 59)
        await o.change(PERSON, "on")
        await o.until(17, 5)
        self.assertEqual(o.lights(), BRIGHT)
        await o.change(PERSON, "off")
        await o.until(17, 8)
        self.assertEqual(o.lights(), PCT20)

    async def test_lit_by_motion_at_the_end(self) -> None:
        o = Outside()
        await o.until(7, 59)
        await o.change(PERSON, "on")
        await o.until(8, 5)
        self.assertEqual(o.lights(), BRIGHT)
        await o.change(PERSON, "off")
        await o.until(8, 8)
        self.assertEqual(o.lights(), OFF)

    async def test_no_dimming_warning_before_the_base_light(self) -> None:
        o = Outside(TWO_ZONES)
        o.mode.room_defaults.motion_dim_before_off = True
        await o.until(17)
        await o.pulse(PERSON)
        calls = o.switched()
        await o.minutes(3)
        self.assertEqual([c[0] for c in o.hass.services.calls[calls:]], ["scene", "scene"])

    async def test_timer_shortened_by_hand_goes_back_to_it(self) -> None:
        o = Outside()
        await o.until(17)
        self.assertFalse(any(g["can_shorten"] for g in o.status()["groups"]))
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), BRIGHT)
        for lamp in (FRONT, DOOR):
            o.engine.shorten_off(o.room, lamp)
        await o.clock.advance(5)
        self.assertEqual(o.lights(), PCT20)
        self.assertEqual(o.sources(), ["base", "base"])

    async def test_only_some_lamps(self) -> None:
        o = Outside({"lights": [DOOR]}, room={"motion_targets": {}})
        await o.until(17)
        self.assertEqual(o.lights(), (0, 51))
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), BRIGHT)
        await o.minutes(3)
        self.assertEqual(o.lights(), (0, 51))

    async def test_motion_follows_the_motion_rule_if_wanted(self) -> None:
        o = Outside({"motion": {"mode": "rule"}}, motion_scene=COOL, use_global_motion=False)
        o.mode.rooms["vorne"].behavior.motion_daylight = False
        await o.until(17)
        await o.pulse(SIDE)
        self.assertEqual(o.lights(), (255, 51))

    async def test_a_plain_light_on_is_brighter_than_the_base_light(self) -> None:
        o = Outside({"motion": {"mode": "rule"}})
        o.mode.room_defaults.motion_daylight = False
        await o.until(17)
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), BRIGHT)

    async def test_too_bright_for_motion_keeps_the_base_light(self) -> None:
        o = Outside(room={"lux_sensor": "sensor.lux"})
        o.mode.room_defaults.motion_max_lux = 100
        o.hass.states.set("sensor.lux", "300")
        await o.until(17)
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), PCT20)
        self.assertEqual(o.sources(), ["base", "base"])

    async def test_motion_switched_off_in_this_mode(self) -> None:
        o = Outside()
        o.mode.room_defaults.motion_enabled = False
        await o.until(17)
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), PCT20)
        await o.until(8)
        self.assertEqual(o.lights(), OFF)


class ByHandTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_switch_treats_it_like_off(self) -> None:
        """First press: light. Second press: everything off when no quiet timer is active."""
        for action in ("toggle", "bright", "instant"):
            with self.subTest(action=action):
                o = Outside()
                o.mode.room_defaults.switch_action = action
                o.mode.room_defaults.switch_pause_minutes = 0
                o.mode.room_defaults.switch_quiet_minutes = 0
                await o.until(22)
                await o.change(SWITCH, "t1")
                self.assertEqual(o.lights(), BRIGHT)
                await o.minutes(1)
                await o.change(SWITCH, "t2")
                self.assertEqual(o.lights(), OFF)
                await o.minutes(30)
                self.assertEqual(o.lights(), OFF)
                self.assertEqual(o.status()["base"]["state"], "off")
                # Somebody comes by later: light, and then it is there again.
                await o.pulse(PERSON)
                self.assertEqual(o.lights(), BRIGHT)
                await o.minutes(3)
                self.assertEqual(o.lights(), PCT20)

    async def test_off_button(self) -> None:
        o = Outside()
        o.mode.room_defaults.switch_action = "off"
        await o.until(22)
        await o.change(SWITCH, "t1")
        self.assertEqual(o.lights(), OFF)

    async def test_off_until_the_next_evening_if_wanted(self) -> None:
        o = Outside({"stay_off": True})
        o.mode.room_defaults.switch_action = "off"
        o.mode.room_defaults.switch_pause_minutes = 0
        o.mode.room_defaults.switch_quiet_minutes = 0
        await o.until(22)
        await o.change(SWITCH, "t1")
        self.assertEqual(o.lights(), OFF)
        await o.minutes(30)
        self.assertEqual(o.lights(), OFF)
        self.assertEqual(o.status()["base"]["state"], "off")
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), BRIGHT)
        await o.minutes(3)
        self.assertEqual(o.lights(), OFF)
        await o.until(17)
        self.assertEqual(o.lights(), PCT20)

    async def test_after_switch_return_goes_straight_back_to_base_light(self) -> None:
        o = Outside({"after_switch": "return"})
        o.mode.room_defaults.switch_action = "off"
        o.mode.room_defaults.switch_quiet_minutes = 5
        await o.until(22)
        self.assertEqual(o.lights(), PCT20)
        await o.change(SWITCH, "t1")
        self.assertEqual(o.lights(), PCT20)
        self.assertEqual(o.sources(), ["base", "base"])
        # Quiet lock still holds motion back while Grundlicht is on.
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), PCT20)

    async def test_after_switch_quiet_timer_restores_base_light_when_expired(self) -> None:
        o = Outside({"after_switch": "quiet_timer"})
        o.mode.room_defaults.switch_action = "off"
        o.mode.room_defaults.switch_quiet_minutes = 5
        await o.until(22)
        self.assertEqual(o.lights(), PCT20)
        await o.change(SWITCH, "t1")
        self.assertEqual(o.lights(), OFF)
        # Motion during the quiet timer keeps it off and resets the timer.
        await o.minutes(3)
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), OFF)
        await o.minutes(3)
        self.assertEqual(o.lights(), OFF)
        # Once 5 minutes pass without motion, Grundlicht returns automatically.
        await o.minutes(3)
        self.assertEqual(o.lights(), PCT20)
        self.assertEqual(o.sources(), ["base", "base"])

    async def test_everything_off_outside_iqlight(self) -> None:
        """An "Alles aus" of Home Assistant, the Hue app or a voice assistant."""
        o = Outside({**TWO_ZONES, "stay_off": True})
        await o.until(23)
        for lamp in (FRONT, DOOR):
            o.hass.states.set(lamp, "off")
        await o.until(3)
        self.assertEqual(o.lights(), OFF)
        self.assertEqual(o.status()["base"]["state"], "off")
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), BRIGHT)
        await o.minutes(3)
        self.assertEqual(o.lights(), OFF)

    async def test_switched_on_again_brings_it_back(self) -> None:
        o = Outside({"stay_off": True})
        o.mode.room_defaults.switch_action = "toggle"
        o.mode.room_defaults.switch_pause_minutes = 30
        await o.until(22)
        await o.engine.async_switch_all(False)
        await o.minutes(1)
        await o.change(SWITCH, "t2")
        self.assertEqual(o.lights(), BRIGHT)
        self.assertEqual(o.sources(), ["switch", "switch"])
        await o.minutes(40)
        self.assertEqual(o.lights(), PCT20)

    async def test_plain_on_is_bright(self) -> None:
        o = Outside()
        o.mode.room_defaults.switch_action = "on"
        await o.until(17)
        await o.change(SWITCH, "t1")
        self.assertEqual(o.lights(), BRIGHT)

    async def test_bright_and_back(self) -> None:
        o = Outside(TWO_ZONES)
        o.mode.room_defaults.switch_action = "bright_normal"
        await o.until(17)
        await o.change(SWITCH, "t1")
        self.assertEqual(o.lights(), BRIGHT)
        await o.minutes(1)
        await o.change(SWITCH, "t2")
        self.assertEqual(o.lights(), BASE)
        self.assertEqual(o.sources(), ["base", "base"])

    async def test_back_to_the_mode_light_means_base_light(self) -> None:
        o = Outside(TWO_ZONES)
        o.mode.room_defaults.switch_action = "restore"
        await o.until(17)
        for lamp in (FRONT, DOOR):
            o.hass.states.set(lamp, "off")
        await o.minutes(5)
        await o.change(SWITCH, "t1")
        self.assertEqual(o.lights(), BASE)

    async def test_main_switch(self) -> None:
        o = Outside()
        await o.until(17)
        await o.engine.async_switch_all(False)
        await o.minutes(5)
        self.assertEqual(o.lights(), OFF)
        await o.engine.async_switch_all(True)
        self.assertEqual(o.lights(), BRIGHT)

    async def test_motion_indoors_brings_it_back(self) -> None:
        o = Outside({"wake_sensors": [STAIRS]})
        await o.until(23)
        for lamp in (FRONT, DOOR):
            o.hass.states.set(lamp, "off")
        await o.until(6)
        self.assertEqual(o.lights(), OFF)
        self.assertIn(STAIRS, o.engine.tracked_entities())
        await o.pulse(STAIRS)
        self.assertEqual(o.lights(), PCT20)
        calls = o.switched()
        await o.minutes(1)
        await o.pulse(STAIRS)
        self.assertEqual(o.switched(), calls)
        await o.until(12)
        await o.pulse(STAIRS)
        self.assertEqual(o.lights(), OFF)


class LikeOffTests(unittest.IsolatedAsyncioTestCase):
    """Marco's example: warm white at 1 %, everything else works as if it was off."""

    def _room(self, base: dict | None = None, **settings) -> Outside:
        plain = {"light": None, "motion": None}
        o = Outside({**plain, **(base or {})}, **settings)
        for lamp in (FRONT, DOOR):
            o.hass.states.set(lamp, "off", supported_color_modes=["color_temp", "xy"])
        return o

    @staticmethod
    def _sent(o: Outside, lamp: str = FRONT) -> tuple[int | None, int | None]:
        """(brightness, white) of the last command for this lamp."""
        for _domain, _service, data in reversed(o.hass.services.calls):
            ids = data["entity_id"]
            if lamp in (ids if isinstance(ids, list) else [ids]):
                pct = data.get("brightness_pct")
                bri = data.get("brightness") if pct is None else round(pct * 255 / 100)
                return bri, data.get("color_temp_kelvin")
        return None, None

    async def test_one_percent_warm_white(self) -> None:
        o = self._room()
        await o.until(18)
        self.assertEqual(self._sent(o), (3, 2200))
        self.assertFalse(o.status()["lights_on"])
        self.assertEqual(o.status()["groups"][0]["source"], "base")

    async def test_motion_follows_the_day_curve(self) -> None:
        o = self._room()
        o.engine._get_phase = lambda: phase_moment(60, 2700)
        await o.until(18)
        await o.pulse(PERSON)
        self.assertEqual(self._sent(o), (153, 2700))
        self.assertTrue(o.status()["lights_on"])
        await o.minutes(3)
        self.assertEqual(self._sent(o), (3, 2200))

    async def test_a_plain_on_does_not_keep_the_dimmed_values(self) -> None:
        o = self._room()
        o.mode.room_defaults.motion_daylight = False
        await o.until(18)
        await o.pulse(PERSON)
        self.assertEqual(self._sent(o), (255, 2700))

    async def test_the_switch_does_not_keep_the_warm_white(self) -> None:
        o = self._room()
        o.mode.room_defaults.switch_action = "toggle"
        o.mode.room_defaults.switch_brightness_pct = 80
        o.engine._get_phase = lambda: phase_moment(60, 3500)
        await o.until(18)
        await o.change(SWITCH, "t1")
        self.assertEqual(self._sent(o), (204, 3500))

    async def test_lamps_with_their_own_look(self) -> None:
        o = self._room({"own": {DOOR: {"brightness_pct": 10, "rgb": [255, 0, 0]}}})
        await o.until(18)
        self.assertEqual(self._sent(o, FRONT), (3, 2200))
        self.assertEqual(self._sent(o, DOOR), (26, None))
        sent = [c[2] for c in o.hass.services.calls if c[2]["entity_id"] in (DOOR, [DOOR])]
        self.assertEqual(list(sent[-1]["rgb_color"]), [255, 0, 0])
        self.assertIn("1 % / 10 %", o.status()["last_event"])

    async def test_a_lamp_with_its_own_scene(self) -> None:
        o = self._room({"own": {DOOR: {"mode": "scene", "scenes": [DIM_DOOR]}}})
        await o.until(18)
        self.assertEqual(o.lights(), (3, 25))

    async def test_day_and_night(self) -> None:
        o = Outside({"always": True}, hour=12)
        o.mode.room_defaults.switch_action = "off"
        o.mode.room_defaults.switch_quiet_minutes = 0
        await o.minutes(1)
        self.assertEqual(o.lights(), PCT20)
        self.assertEqual(o.status()["base"], {"state": "on", "from": None, "until": None})
        await o.until(22)
        await o.change(SWITCH, "t1")
        await o.until(9)  # neither midnight nor sunrise bring it back
        self.assertEqual(o.lights(), OFF)

    async def test_status_names_the_lamps_on_the_grundlicht(self) -> None:
        def groups(o: Outside) -> list[tuple[str, list[str], list[str]]]:
            return [(g["source"], g["lights_on"], g["base_lights"]) for g in o.status()["groups"]]

        # Two light groups: motion has one of them, the other one stays on the Grundlicht.
        o = Outside()
        await o.until(18)
        self.assertEqual(
            groups(o), [("base", [FRONT], [FRONT]), ("base", [DOOR], [DOOR])]
        )
        await o.change(SIDE, "on")
        self.assertEqual(groups(o), [("motion", [FRONT], []), ("base", [DOOR], [DOOR])])
        # One light group, and something else switches on a lamp without Grundlicht.
        o = Outside({"lights": [DOOR]}, room={"motion_targets": {}})
        await o.until(18)
        await o.change(FRONT, "on")
        self.assertEqual(groups(o), [("base", [FRONT, DOOR], [DOOR])])

    async def test_a_relay_counts_as_on(self) -> None:
        """It cannot get any brighter, so the first press switches it off."""
        o = self._room()
        for lamp in (FRONT, DOOR):
            o.hass.states.set(lamp, "off", supported_color_modes=["onoff"])
        o.mode.room_defaults.relay_switch_action = "toggle"
        await o.until(18)
        for lamp in (FRONT, DOOR):
            self.assertEqual(o.hass.states.get(lamp).state, "on")
            o.hass.states.set(lamp, "on", supported_color_modes=["onoff"])
        await o.change(SWITCH, "t1")
        self.assertEqual(o.lights(), OFF)


class GlobalTests(unittest.IsolatedAsyncioTestCase):
    """The Grundlicht in the Globale Vorgaben of a mode, for every room on "Global"."""

    KITCHEN = "light.kueche"
    RELAY = "light.keller"
    WLED = "wled_device.strip"
    WLED_LIGHT = "light.garagentor"
    WLED_SELECT = "select.garagentor_voreinstellung"

    def _house(self, base: dict | None = None, *, hour: int = 16) -> Outside:
        o = Outside({"enabled": False}, hour=hour)
        o.mode.rooms.clear()
        for rid, lamps in (("kueche", [self.KITCHEN, "switch.regal"]), ("keller", [self.RELAY])):
            o.cfg.rooms[rid] = room_models.Room.from_dict(
                {"id": rid, "name": rid, "lights": lamps}
            )
        for lamp in (FRONT, DOOR, self.KITCHEN):
            o.hass.states.set(lamp, "off", supported_color_modes=["color_temp"])
        o.hass.states.set(self.RELAY, "off", supported_color_modes=["onoff"])
        o.hass.states.set("switch.regal", "off")
        self._set_global(o, base)
        return o

    @staticmethod
    def _set_global(o: Outside, base: dict | None = None) -> None:
        o.mode.base_light = room_models.BaseLight.global_from_dict(
            {"enabled": True, "light": {"brightness_pct": 20}, **(base or {})}
        )

    @staticmethod
    def _own(o: Outside, rid: str, base: dict) -> None:
        o.mode.rooms[rid] = room_models.ModeRoomSettings.from_dict(
            {"use_global_base_light": False, "base_light": base}, o.mode.room_defaults
        )

    def _on(self, o: Outside) -> set[str]:
        lamps = (FRONT, DOOR, self.KITCHEN, self.RELAY, "switch.regal")
        return {lamp for lamp in lamps if o.hass.states.get(lamp).state == "on"}

    async def test_every_room_except_relays(self) -> None:
        o = self._house()
        await o.until(18)
        self.assertEqual(self._on(o), {FRONT, DOOR, self.KITCHEN})
        self.assertEqual(o.lights(), PCT20)
        self.assertIsNone(o.engine.room_status(o.cfg.rooms["keller"])["base"])
        await o.until(9)
        self.assertEqual(self._on(o), set())

    async def test_nothing_is_sent_again_and_again(self) -> None:
        o = self._house()
        await o.until(18)
        calls = o.switched()
        await o.until(23)
        self.assertEqual(o.switched(), calls)

    async def test_own_settings_win(self) -> None:
        o = self._house()
        self._own(o, "vorne", {"enabled": True, "light": {"brightness_pct": 40}})
        self._own(o, "kueche", {"enabled": False})
        await o.until(18)
        self.assertEqual(o.lights(), (102, 102))
        self.assertEqual(self._on(o), {FRONT, DOOR})

    @staticmethod
    def _except(o: Outside, lamps: dict, **settings) -> None:
        """„Ausnahme für eine Leuchte“, the room in front stays on "Global"."""
        o.mode.rooms["vorne"] = room_models.ModeRoomSettings.from_dict(
            {"base_light_overrides": lamps, **settings}, o.mode.room_defaults
        )

    async def test_one_lamp_without_it(self) -> None:
        o = self._house()
        o.mode.room_defaults.switch_action = "toggle"
        self._except(o, {DOOR: {"mode": "off"}})
        await o.until(18)
        self.assertEqual(self._on(o), {FRONT, self.KITCHEN})
        # The mode still decides about everything else.
        self._set_global(o, {"light": {"brightness_pct": 40}})
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), (102, 0))
        # Motion and the switch have it like every other lamp, afterwards it goes off.
        await o.pulse(PERSON)
        self.assertEqual(self._on(o), {FRONT, DOOR, self.KITCHEN})
        await o.minutes(3)
        self.assertEqual(o.lights(), (102, 0))
        await o.change(SWITCH, "t1")
        self.assertEqual(self._on(o), {FRONT, DOOR, self.KITCHEN})
        await o.until(9)
        self.assertNotIn(FRONT, self._on(o))

    async def test_exceptions_count_as_soon_as_they_are_saved(self) -> None:
        o = self._house()
        await o.until(18)
        self.assertEqual(o.lights(), PCT20)
        self._except(o, {DOOR: {"mode": "off"}})
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), (51, 0))
        self._except(o, {DOOR: {"mode": "light", "brightness_pct": 40}})
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), (51, 102))
        self._except(o, {})
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), PCT20)

    async def test_a_lamp_with_its_own_brightness_takes_the_colour_of_the_others(self) -> None:
        o = self._house({"light": {"brightness_pct": 20, "kelvin": 2200}})
        self._except(o, {DOOR: {"brightness_pct": 40}})
        await o.until(18)
        self.assertEqual(o.lights(), (51, 102))
        sent = [c[2] for c in o.hass.services.calls if DOOR in c[2]["entity_id"]]
        self.assertEqual(sent[-1]["color_temp_kelvin"], 2200)

    async def test_a_lamp_with_its_own_scene(self) -> None:
        o = self._house()
        self._except(o, {DOOR: {"mode": "scene", "scenes": [DIM_DOOR]}})
        await o.until(18)
        self.assertEqual(o.lights(), (51, 25))
        self.assertIn(DIM_DOOR, o.status()["last_event"])
        await o.pulse(PERSON)
        await o.minutes(3)
        self.assertEqual(o.lights(), (51, 25))
        # A scene that would switch other lamps too does not count.
        self._except(o, {DOOR: {"mode": "scene", "scenes": [DIM]}})
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), PCT20)

    def _add_wled(self, o: Outside, target: str, *, selector_state: str = "Winter") -> None:
        o.room.lights.append(target)
        o.hass.states.set(self.WLED_LIGHT, "off", supported_color_modes=["rgb"])
        o.hass.states.set(self.WLED_SELECT, selector_state, options=["Winter", "Abend & Nacht"])
        o.hass._ent_reg = SimpleNamespace(entities={
            eid: SimpleNamespace(
                entity_id=eid, device_id="strip", platform="wled", unique_id=uid
            )
            for eid, uid in [(self.WLED_LIGHT, "mac"), (self.WLED_SELECT, "mac_preset")]
        })
        self._except(o, {target: {"mode": "preset", "preset": "Abend & Nacht"}})

    async def test_wled_preset_follows_global_time_and_condition(self) -> None:
        for target in (self.WLED, self.WLED_LIGHT):
            with self.subTest(target=target):
                o = self._house({"conditions": [{"entity_id": HOME, "state": "on"}]})
                self._add_wled(o, target)
                settings = o.mode.rooms[o.room.id]
                o.mode.rooms[o.room.id] = room_models.ModeRoomSettings.from_dict(
                    settings.to_dict(), o.mode.room_defaults
                )
                self.assertTrue(o.mode.rooms[o.room.id].use_global_base_light)
                await o.change(HOME, "off")
                await o.until(16, 59)
                self.assertFalse(o.hass.services.calls)
                await o.until(17, 1)
                self.assertFalse(o.hass.services.calls)
                await o.change(HOME, "on")
                await o.engine.base.async_tick()
                calls = o.hass.services.calls
                self.assertEqual(
                    [c for c in calls if c[0] == "select"],
                    [("select", "select_option", {
                        "entity_id": self.WLED_SELECT, "option": "Abend & Nacht",
                    })],
                )
                self.assertFalse(any(
                    domain == "light" and self.WLED_LIGHT in data["entity_id"]
                    for domain, _service, data in calls
                ))
                self.assertEqual(o.lights(), PCT20)
                # The WLED controller switches on with its preset.
                o.hass.states.set(self.WLED_LIGHT, "on")
                await o.until(8)
                self.assertEqual(o.light(self.WLED_LIGHT), 0)
                self.assertEqual(o.lights(), (0, 0))

    async def test_offline_wled_preset_is_cancelled_when_global_condition_ends(self) -> None:
        o = self._house({"conditions": [{"entity_id": HOME, "state": "on"}]}, hour=18)
        self._add_wled(o, self.WLED, selector_state="unavailable")
        # A WLED-only room can be entirely dark while its preset command waits.
        o.room.lights[:] = [self.WLED]
        await o.engine.base.async_tick()
        await o.clock.advance(15)
        await o.change(HOME, "off")
        await o.engine.base.async_tick()
        await o.change(self.WLED_SELECT, "Winter")
        self.assertFalse(any(c[0] == "select" for c in o.hass.services.calls))

    async def test_a_hue_room_that_contains_the_lamp(self) -> None:
        """The command for the whole Hue room would switch the lamp on as well."""
        o = self._house()
        rooms, lamp = "light.hue_raum", "light.spot"
        o.room.lights.append(rooms)
        attrs = {"supported_color_modes": ["color_temp"]}
        o.hass.states.set(lamp, "off", **attrs)
        o.hass.states.set(rooms, "off", entity_id=[DOOR, lamp], is_hue_group=True, **attrs)
        self._except(o, {DOOR: {"mode": "off"}})
        await o.until(18)
        sent = [c[2]["entity_id"] for c in o.hass.services.calls]
        sent = {eid for ids in sent for eid in (ids if isinstance(ids, list) else [ids])}
        self.assertEqual(sent, {FRONT, lamp, self.KITCHEN})
        self.assertEqual(o.lights(), (51, 0))

    async def test_no_lamp_left(self) -> None:
        o = self._house()
        self._except(o, {FRONT: {"mode": "off"}, DOOR: {"mode": "off"}})
        await o.until(18)
        self.assertEqual(self._on(o), {self.KITCHEN})
        self.assertIsNone(o.status()["base"])

    async def test_exceptions_only_count_on_global(self) -> None:
        o = self._house()
        lamps = {DOOR: {"mode": "off"}}
        own = {"enabled": True, "light": {"brightness_pct": 40}}
        self._except(o, lamps, use_global_base_light=False, base_light=own)
        await o.until(18)
        self.assertEqual(o.lights(), (102, 102))
        self._except(o, lamps, off=["use_global_base_light"])
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), OFF)

    def test_exceptions_are_saved(self) -> None:
        load = room_models.ModeRoomSettings.from_dict
        settings = load(
            {"base_light_overrides": {DOOR: {"mode": "off"}, FRONT: {"mode": "light"}, "x.y": {}}}
        )
        self.assertTrue(settings.use_global_base_light)
        self.assertEqual(load(settings.to_dict()), settings)
        looks = {k: (v.mode, v.brightness_pct) for k, v in settings.base_light_overrides.items()}
        self.assertEqual(looks, {DOOR: ("off", 1), FRONT: ("light", 1)})
        settings.replace_lights({DOOR}, "light.neu")
        self.assertEqual(set(settings.base_light_overrides), {FRONT, "light.neu"})

    async def test_from_own_to_global_and_back(self) -> None:
        o = self._house()
        own = {"enabled": True, "light": {"brightness_pct": 40}, "lights": [DOOR]}
        self._own(o, "vorne", own)
        await o.until(18)
        self.assertEqual(o.lights(), (0, 102))
        o.mode.rooms["vorne"].use_global_base_light = True  # the own values stay stored
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), PCT20)
        o.mode.rooms["vorne"].use_global_base_light = False
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), (0, 102))

    async def test_changed_and_switched_off_globally(self) -> None:
        o = self._house()
        await o.until(18)
        self._set_global(o, {"light": {"brightness_pct": 40}})
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), (102, 102))
        self._set_global(o, {"enabled": False})
        await o.engine.base.async_tick()
        self.assertEqual(self._on(o), set())

    async def test_motion_and_switch_as_always(self) -> None:
        o = self._house()
        o.mode.room_defaults.switch_action = "toggle"
        await o.until(18)
        await o.pulse(PERSON)
        self.assertTrue(o.status()["lights_on"])
        await o.minutes(3)
        self.assertEqual(o.lights(), PCT20)
        await o.change(SWITCH, "t1")
        self.assertTrue(o.status()["lights_on"])
        await o.minutes(1)
        await o.change(SWITCH, "t2")
        self.assertEqual(self._on(o), {self.KITCHEN})

    async def test_a_mode_with_its_own_start_light_goes_first(self) -> None:
        o = self._house()
        o.mode.room_defaults.activate_action = "light"
        await o.until(18)
        self.assertEqual(self._on(o), set())

    async def test_a_lamp_that_turns_up_late(self) -> None:
        o = self._house()
        del o.hass.states._map[DOOR]
        await o.until(18)
        self.assertEqual(o.light(FRONT), 51)
        o.hass.states.set(DOOR, "off", supported_color_modes=["color_temp"])
        await o.minutes(1)
        self.assertEqual(o.lights(), PCT20)

    def test_saved_with_the_mode(self) -> None:
        raw = {
            "enabled": True,
            "always": True,
            "light": {"mode": "scene", "scenes": [DIM], "brightness_pct": 5},
            "lights": [FRONT],
            "own": {DOOR: {"brightness_pct": 5}},
            "motion": {"mode": "light", "brightness_pct": 50},
            "conditions": [{"entity_id": HOME, "state": "on"}],
            "wake_sensors": [STAIRS],
            "stay_off": True,
        }
        mode = models.LightProfile.from_dict({"name": "Abend", "base_light": raw})
        self.assertEqual(models.LightProfile.from_dict(mode.to_dict()), mode)
        base = mode.room_settings("irgendein_raum").base_light
        self.assertEqual((base.light.mode, base.light.brightness_pct), ("light", 5))
        self.assertTrue(base.enabled and base.always and base.stay_off and base.conditions)
        # Nothing that belongs to a single room.
        self.assertFalse(base.lights or base.own or base.wake_sensors or base.light.scenes)
        self.assertEqual(base.motion.mode, "rule")

    def test_a_room_from_the_version_before_keeps_its_own(self) -> None:
        load = room_models.ModeRoomSettings.from_dict
        self.assertFalse(load({"base_light": {"enabled": True}}).use_global_base_light)
        self.assertTrue(load({"base_light": {"enabled": False}}).use_global_base_light)
        self.assertTrue(load({}).use_global_base_light)
        self.assertFalse(load({"use_global_base_light": False}).use_global_base_light)

    def test_copied_with_the_global_defaults(self) -> None:
        source = models.LightProfile.from_dict({"name": "A", "base_light": {"enabled": True}})
        target = models.LightProfile.from_dict({"name": "B"})
        for rooms in (None, ["x"]):
            copy = models.copy_mode_rules(source, target, rooms, include_defaults=True)
            self.assertTrue(copy.base_light.enabled)
            copy = models.copy_mode_rules(source, target, rooms)
            self.assertFalse(copy.base_light.enabled)


class ConditionTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_while_someone_is_home(self) -> None:
        o = Outside({"conditions": [{"entity_id": HOME, "state": "on"}]})
        self.assertIn(HOME, o.engine.tracked_entities())
        o.hass.states.set(HOME, "off")
        await o.until(18)
        self.assertEqual(o.lights(), OFF)
        self.assertEqual(o.status()["base"]["state"], "conditions")
        await o.pulse(PERSON)
        self.assertEqual(o.lights(), BRIGHT)
        await o.minutes(3)
        self.assertEqual(o.lights(), OFF)
        await o.change(HOME, "on")
        self.assertEqual(o.lights(), PCT20)
        await o.change(HOME, "unavailable")
        self.assertEqual(o.lights(), PCT20)
        await o.change(HOME, "off")
        self.assertEqual(o.lights(), OFF)

    async def test_hands_off_during_a_party(self) -> None:
        o = Outside({"pause_conditions": [{"entity_id": PARTY, "state": "on"}]})
        await o.until(18)
        await o.change(PARTY, "on")
        o.hass.states.set(FRONT, "on", brightness=200)
        calls = o.switched()
        await o.until(19)
        self.assertEqual(o.switched(), calls)
        self.assertEqual(o.status()["base"]["state"], "paused")
        self.assertEqual(o.sources(), ["other", "other"])
        await o.change(PARTY, "off")
        self.assertEqual(o.lights(), PCT20)

    async def test_party_over_after_the_light_was_switched_off(self) -> None:
        o = Outside({"pause_conditions": [{"entity_id": PARTY, "state": "on"}]})
        await o.until(18)
        await o.engine.async_switch_all(False)
        await o.minutes(1)
        await o.change(PARTY, "on")
        await o.change(PARTY, "off")
        self.assertEqual(o.lights(), OFF)

    async def test_sunset_during_a_party(self) -> None:
        o = Outside({"pause_conditions": [{"entity_id": PARTY, "state": "on"}]})
        await o.change(PARTY, "on")
        await o.until(18)
        self.assertEqual(o.lights(), OFF)
        await o.change(PARTY, "off")
        self.assertEqual(o.lights(), PCT20)

    async def test_open_window_leaves_only_the_base_light(self) -> None:
        o = Outside(TWO_ZONES)
        o.mode.room_defaults.window_action = "lights_off_and_block"
        await o.until(18)
        await o.change(PERSON, "on")
        self.assertEqual(o.lights(), BRIGHT)
        await o.change(CONTACT, "on")
        self.assertEqual(o.lights(), BASE)
        self.assertEqual(o.sources(), ["base", "base"])
        await o.change(CONTACT, "off")
        self.assertEqual(o.lights(), BRIGHT)

    async def test_door_makes_it_bright_for_a_moment(self) -> None:
        o = Outside(TWO_ZONES)
        o.mode.room_defaults.window_action = "light_on"
        await o.until(18)
        await o.change(CONTACT, "on")
        self.assertEqual(o.lights(), BRIGHT)
        await o.change(CONTACT, "off")
        await o.minutes(3)
        self.assertEqual(o.lights(), BASE)

    async def test_door_keeps_it_bright_until_it_is_closed(self) -> None:
        o = Outside(TWO_ZONES)
        o.mode.room_defaults.window_action = "light_while_open"
        await o.until(18)
        await o.change(CONTACT, "on")
        self.assertEqual(o.lights(), BRIGHT)
        self.assertEqual(o.sources(), ["contact", "contact"])
        await o.minutes(30)
        self.assertEqual(o.lights(), BRIGHT)
        await o.change(CONTACT, "off")
        self.assertEqual(o.lights(), BASE)

    async def test_state_variant_returns_to_the_base_light(self) -> None:
        variant = {
            "name": "Klingel",
            "conditions": [{"entity_id": "input_boolean.klingel", "state": "on"}],
            "light_mode": "color",
            "brightness_pct": 60,
            "apply_immediately": True,
        }
        o = Outside(variants=[variant])
        o.hass.states.set("input_boolean.klingel", "off")
        await o.until(18)
        await o.change("input_boolean.klingel", "on")
        self.assertEqual(o.lights(), (153, 153))
        await o.change("input_boolean.klingel", "off")
        self.assertEqual(o.lights(), BRIGHT)
        await o.minutes(3)
        self.assertEqual(o.lights(), PCT20)


class ModeTests(unittest.IsolatedAsyncioTestCase):
    async def _activate(self, o: Outside, mode_id: str, **kwargs) -> None:
        o.mode_id = mode_id
        await o.engine.async_mode_activated(o.cfg.profiles[mode_id], 0.0, **kwargs)
        await o.engine.base.async_tick()

    async def test_mode_starting_dark_keeps_the_base_light(self) -> None:
        o = Outside(TWO_ZONES, on_activate="off")
        await o.until(18)
        await self._activate(o, "normal")
        self.assertEqual(o.lights(), BASE)
        self.assertNotIn(("light", "turn_off"), [c[:2] for c in o.hass.services.calls])
        await o.engine.async_apply_mode_lights(o.mode)  # repeat pass
        self.assertEqual(o.lights(), BASE)

    async def test_mode_without_base_light_switches_it_off(self) -> None:
        o = Outside()
        await o.until(18)
        await self._activate(o, "silvester")
        self.assertEqual(o.lights(), OFF)
        await self._activate(o, "normal")
        self.assertEqual(o.lights(), PCT20)

    async def test_free_design_leaves_it_as_it_is(self) -> None:
        o = Outside()
        await o.until(18)
        await self._activate(o, "free_design")
        self.assertEqual(o.lights(), PCT20)

    async def test_lamps_in_the_light_list_of_the_mode(self) -> None:
        o = Outside()
        o.mode.items = [models.ProfileItem(entity_id=FRONT, state="on", brightness=200)]
        o.hass.states.set(FRONT, "on", brightness=200)
        await o.until(18)
        self.assertEqual(o.lights(), (200, 51))
        await self._activate(o, "normal")
        self.assertEqual(o.lights(), (200, 51))

    async def test_undo(self) -> None:
        o = Outside()
        await o.until(18)
        await self._activate(o, "silvester")
        o.hass.states.set(FRONT, "on", brightness=51)  # restored from the backup
        o.hass.states.set(DOOR, "on", brightness=51)
        await self._activate(o, "normal", apply_lights=False)
        await o.minutes(10)
        self.assertEqual(o.lights(), PCT20)
        self.assertEqual(o.sources(), ["base", "base"])

    async def test_undo_after_it_was_switched_off_by_hand(self) -> None:
        o = Outside()
        await o.until(18)
        await o.engine.async_switch_all(False)
        await self._activate(o, "silvester")
        await self._activate(o, "normal", apply_lights=False)
        await o.minutes(10)
        self.assertEqual(o.lights(), OFF)

    async def test_undo_of_a_party_that_began_before_sunset(self) -> None:
        o = Outside()
        await self._activate(o, "silvester")
        await o.until(20)
        await self._activate(o, "normal", apply_lights=False)
        self.assertEqual(o.lights(), PCT20)

    async def test_rules_changed_while_it_is_on(self) -> None:
        o = Outside()
        await o.until(18)
        o.set_rules({"light": {"brightness_pct": 40}})
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), (102, 102))
        o.set_rules({"light": {"brightness_pct": 40}, "lights": [DOOR]})
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), (0, 102))
        o.set_rules({"enabled": False})
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), OFF)
        o.set_rules()
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), PCT20)

    async def test_room_switched_off_and_on(self) -> None:
        o = Outside()
        o.cfg.settings.enabled = False
        await o.until(18)
        self.assertEqual(o.lights(), OFF)
        self.assertIsNone(o.status()["base"])
        o.cfg.settings.enabled_rooms = ["vorne"]
        o.engine.adopt_leftover_light(o.room, o.mode)
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), PCT20)


class RestartTests(unittest.IsolatedAsyncioTestCase):
    def _restart(self, o: Outside) -> None:
        handled = dict(o.engine.base.handled)
        o.engine.stop()
        o.new_engine().base.load(handled)

    async def test_light_stays_on(self) -> None:
        o = Outside(TWO_ZONES)
        await o.until(20)
        o.hass.states.set(FRONT, "on", brightness=255)  # motion was active
        self._restart(o)
        await o.minutes(2)
        self.assertEqual(o.lights(), BASE)
        self.assertEqual(o.sources(), ["base", "base"])

    async def test_light_switched_off_at_night_stays_off(self) -> None:
        o = Outside()
        await o.until(23)
        await o.engine.async_switch_all(False)
        self._restart(o)
        await o.minutes(5)
        self.assertEqual(o.lights(), OFF)

    async def test_lamps_that_report_late(self) -> None:
        o = Outside()
        await o.until(20)
        for lamp in (FRONT, DOOR):
            o.hass.states.set(lamp, "unavailable")
        self._restart(o)
        await o.minutes(2)
        for lamp in (FRONT, DOOR):
            o.hass.states.set(lamp, "on", brightness=255)
        await o.minutes(1)
        self.assertEqual(o.lights(), PCT20)

    async def test_down_at_sunset(self) -> None:
        o = Outside()
        await o.until(16, 50)
        self._restart(o)
        o.clock.t += 30 * 60
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), PCT20)

    async def test_down_at_sunrise(self) -> None:
        o = Outside()
        await o.until(7, 50)
        self._restart(o)
        o.clock.t += 30 * 60
        await o.engine.base.async_tick()
        self.assertEqual(o.lights(), OFF)
        self.assertEqual(o.engine.base.handled, {})

    async def test_down_at_sunrise_and_lamps_report_late(self) -> None:
        o = Outside()
        await o.until(7, 50)
        for lamp in (FRONT, DOOR):
            o.hass.states.set(lamp, "unavailable")
        self._restart(o)
        o.clock.t += 30 * 60
        o.engine.base.started_at = o.clock.t
        await o.engine.base.async_tick()
        for lamp in (FRONT, DOOR):
            o.hass.states.set(lamp, "on", brightness=51)
        await o.minutes(1)
        self.assertEqual(o.lights(), OFF)

    async def test_condition_not_known_yet(self) -> None:
        o = Outside({"conditions": [{"entity_id": HOME, "state": "on"}]})
        await o.until(20)
        o.hass.states._map.pop(HOME)
        self._restart(o)
        await o.minutes(1)
        self.assertEqual(o.lights(), PCT20)
        o.hass.states.set(HOME, "on")
        await o.minutes(1)
        self.assertEqual(o.sources(), ["base", "base"])

    async def test_unknown_sun_times(self) -> None:
        o = Outside()
        o.engine.base.get_day = lambda: base_light.DayClock(o.now())
        await o.until(18)
        self.assertEqual(o.lights(), OFF)
        self.assertEqual(o.status()["base"]["state"], "unknown")


class RaceTests(unittest.IsolatedAsyncioTestCase):
    async def test_motion_while_the_base_light_is_being_sent(self) -> None:
        """Two zones need two commands: motion in between must not be dimmed again."""
        o = Outside(TWO_ZONES)
        send, fired = o.hass.services.async_call, False

        async def interrupted(domain, service, data, blocking=False) -> None:
            nonlocal fired
            await send(domain, service, data, blocking)
            if not fired:
                fired = True
                await o.change(PERSON, "on")

        o.hass.services.async_call = interrupted
        await o.until(17)
        self.assertEqual(o.lights(), BRIGHT)
        await o.change(PERSON, "off")
        await o.minutes(3)
        self.assertEqual(o.lights(), BASE)
