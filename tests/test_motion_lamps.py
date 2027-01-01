"""„Ausnahme für eine Leuchte“: single lamps do something else on motion than the others."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from tests.test_daylight import _phase, models
from tests.test_rooms import Harness, _config_with_room, room_models

CEILING = "light.decke"
SHELF = "light.regal"
FLOOR = "light.stehlampe"
RELAY = "switch.steckdose"
LAMPS = [CEILING, SHELF, FLOOR, RELAY]
MOTION = "binary_sensor.kueche_bewegung"
MOTION_2 = "binary_sensor.kueche_bewegung_2"
WINDOW = "binary_sensor.kueche_fenster"
SWITCH = "event.kueche_taster"
RED = (255, 0, 0)


class Kitchen(Harness):
    """A room whose motion rules are on „Eigene“, three lamps and a relay. Off after 5 minutes."""

    def __init__(self, own: dict | None = None, *, room: dict | None = None, **settings) -> None:
        cfg, self.room = _config_with_room(**{"lights": LAMPS, **(room or {})})
        self.mode = cfg.profiles["normal"]
        self.mode.room_defaults.motion_daylight = False
        super().__init__(cfg)
        self.rules(own, **settings)
        self.phase = None
        self.engine._get_phase = lambda: self.phase
        for lamp in LAMPS[:3]:
            self.hass.states.set(lamp, "off", supported_color_modes=["color_temp", "rgb"])
        self.hass.states.set(RELAY, "off")

    def rules(self, own: dict | None = None, **settings) -> None:
        settings = {"use_global_motion": False, "motion_light_overrides": own or {}, **settings}
        self.mode.rooms[self.room.id] = models.ModeRoomSettings.from_dict(
            settings, self.mode.room_defaults
        )

    def sent(self, lamp: str) -> tuple:
        """(brightness %, Kelvin, colour) of the last "on" for this lamp, None if none."""
        for domain, service, data in reversed(self.hass.services.calls):
            ids = data.get("entity_id")
            if service != "turn_on" or lamp not in (ids if isinstance(ids, list) else [ids]):
                continue
            if domain == "scene":
                return ("scene",)
            pct = data.get("brightness_pct")
            if pct is None and data.get("brightness") is not None:
                pct = round(data["brightness"] * 100 / 255)
            rgb = data.get("rgb_color")
            return pct, data.get("color_temp_kelvin"), tuple(rgb) if rgb else None
        return ()

    def is_on(self, lamp: str) -> bool:
        return self.hass.states.get(lamp).state == "on"

    def add_scene(self, scene: str, *lamps: str) -> None:
        self.hass.states.set(scene, "scening", entity_id=list(lamps))

    def scenes(self) -> list[str]:
        calls = self.hass.services.calls
        return [data["entity_id"] for domain, _service, data in calls if domain == "scene"]


OWN = {
    SHELF: {"brightness_pct": 40, "kelvin": 2700},
    FLOOR: {"brightness_pct": 15},
}


class ModelTests(unittest.TestCase):
    def _read(self, raw: dict) -> room_models.ModeRoomSettings:
        return room_models.ModeRoomSettings.from_dict(raw)

    def test_settings_survive_saving(self) -> None:
        raw = {"use_global_motion": False, "motion_light_overrides": {**OWN, "sensor.x": {}}}
        settings = self._read(raw)
        self.assertEqual(list(settings.motion_light_overrides), [SHELF, FLOOR])
        look = settings.motion_light_overrides[SHELF]
        self.assertEqual((look.mode, look.brightness_pct, look.kelvin), ("light", 40, 2700))
        self.assertIsNone(settings.motion_light_overrides[FLOOR].kelvin)
        self.assertEqual(self._read(settings.to_dict()), settings)

    def test_older_settings_and_rubbish(self) -> None:
        self.assertEqual(self._read({}).motion_light_overrides, {})
        self.assertEqual(self._read({"motion_light_overrides": [1]}).motion_light_overrides, {})
        odd = {"motion_light_overrides": {SHELF: {"brightness_pct": 900, "mode": "scene"}}}
        look = self._read(odd).motion_light_overrides[SHELF]
        self.assertEqual((look.mode, look.brightness_pct), ("scene", 100))  # not chosen yet
        for mode, scenes in (("rule", []), (None, []), ("off", [])):
            odd = {SHELF: {"mode": mode, "scenes": ["scene.a"]}}
            look = self._read({"motion_light_overrides": odd}).motion_light_overrides[SHELF]
            self.assertEqual((look.mode, look.scenes), (mode if mode == "off" else "light", scenes))

    def test_one_scene_for_a_lamp(self) -> None:
        look = {"mode": "scene", "scenes": ["scene.a", "scene.b"]}
        settings = self._read({"motion_light_overrides": {SHELF: look}})
        self.assertEqual(settings.motion_light_overrides[SHELF].scenes, ["scene.a"])
        self.assertEqual(self._read(settings.to_dict()), settings)

    def test_the_lamps_of_the_grundlicht_have_the_same_choice(self) -> None:
        own = {SHELF: {"mode": "off"}, FLOOR: {"mode": "scene"}}
        own = self._read({"base_light": {"enabled": True, "own": own}}).base_light.own
        self.assertEqual([own[lamp].mode for lamp in (SHELF, FLOOR)], ["off", "scene"])

    def test_a_room_on_global_stays_there(self) -> None:
        settings = self._read({"use_global_motion": True, "motion_light_overrides": OWN})
        self.assertTrue(settings.use_global_motion)
        self.assertEqual(list(settings.motion_light_overrides), [SHELF, FLOOR])

    def test_replacing_a_lamp(self) -> None:
        settings = self._read({"use_global_motion": False, "motion_light_overrides": OWN})
        settings.replace_lights({SHELF}, "light.neu")
        settings.replace_lights({FLOOR})
        self.assertEqual(list(settings.motion_light_overrides), ["light.neu"])

    def test_replacing_a_lamp_while_the_room_is_on_global(self) -> None:
        parked = {"use_global_motion": {"motion_light_overrides": dict(OWN)}}
        settings = self._read({"use_global_motion": True, "parked": parked})
        settings.replace_lights({SHELF}, "light.neu")
        kept = settings.to_dict()["parked"]["use_global_motion"]["motion_light_overrides"]
        self.assertEqual(kept, {FLOOR: OWN[FLOOR], "light.neu": OWN[SHELF]})


class MotionTests(unittest.IsolatedAsyncioTestCase):
    async def test_sensor_lamp_uses_preset_and_other_lamps_follow_global(self) -> None:
        strip, master, selector = "wled_device.strip", "light.wled", "select.wled_preset"
        h = Kitchen(room={"lights": [*LAMPS, strip]}, use_global_motion=True, sensor_overrides={
            MOTION: {"light_overrides": {
                strip: {"mode": "preset", "preset": "Rot"},
                SHELF: {"mode": "light", "brightness_pct": 35, "rgb": RED},
            }},
        })
        h.mode.room_defaults.motion_brightness_pct = 65
        h.hass._ent_reg = SimpleNamespace(entities={
            eid: SimpleNamespace(
                entity_id=eid, device_id="strip", platform="wled", unique_id=unique
            )
            for eid, unique in [(master, "wled"), (selector, "wled_preset")]
        })
        h.hass.states.set(master, "off", supported_color_modes=["rgb"])
        h.hass.states.set(selector, "Weiß", options=["Rot", "Weiß"])
        settings = h.mode.rooms[h.room.id]
        self.assertEqual(room_models.ModeRoomSettings.from_dict(settings.to_dict()), settings)
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(SHELF), (35, None, RED))
        self.assertEqual(h.sent(FLOOR), (65, None, None))
        self.assertEqual(h.sent(master), ())
        self.assertIn(
            ("select", "select_option", {"entity_id": selector, "option": "Rot"}),
            h.hass.services.calls,
        )
        h.hass.services.calls.clear()
        await h.change(MOTION, "off")
        await h.clock.advance(15 * 60)
        await h.change(MOTION_2, "on")
        self.assertEqual(h.sent(SHELF), (65, None, None))
        self.assertNotIn(("select", "select_option"), h.services())

    async def test_sensor_scene_is_atomic_across_eligible_lamps(self) -> None:
        scene = "scene.rot"
        looks = {lamp: {"mode": "scene", "scenes": [scene]} for lamp in (CEILING, SHELF)}
        h = Kitchen(sensor_overrides={MOTION: {"light_overrides": looks}})
        h.add_scene(scene, CEILING, SHELF)
        await h.change(MOTION, "on")
        self.assertEqual(h.scenes(), [scene])
        self.assertEqual(h.sent(CEILING), ())
        self.assertEqual(h.sent(SHELF), ())
        self.assertEqual(h.sent(FLOOR), (None, None, None))

    async def test_daylight_updates_other_lamps_and_keeps_fixed_sensor_light(self) -> None:
        h = Kitchen(behavior={"motion_daylight": True}, sensor_overrides={
            MOTION: {"light_overrides": {SHELF: {"brightness_pct": 35, "rgb": RED}}},
        })
        h.phase = _phase("tag")
        h.cfg.daylight.follow = True
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(SHELF), (35, None, RED))
        self.assertEqual(h.sent(FLOOR), (100, 4600, None))
        h.hass.services.calls.clear()
        h.phase = _phase("nacht")
        await h.engine.async_phase_changed()
        self.assertEqual(h.sent(SHELF), ())
        self.assertTrue(h.sent(FLOOR))
        self.assertNotEqual(h.sent(FLOOR), (100, 4600, None))

    async def test_plain_light_on(self) -> None:
        h = Kitchen(OWN)
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(CEILING), (None, None, None))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))
        self.assertEqual(h.sent(FLOOR), (15, None, None))
        self.assertTrue(all(h.is_on(lamp) for lamp in LAMPS))
        await h.change(MOTION, "off")
        await h.clock.advance(5 * 60)
        self.assertFalse(any(h.is_on(lamp) for lamp in LAMPS))

    async def test_nothing_changes_without_own_values(self) -> None:
        h = Kitchen()
        await h.change(MOTION, "on")
        calls = [data for _domain, service, data in h.hass.services.calls]
        self.assertEqual(
            calls, [{"entity_id": [CEILING, SHELF, FLOOR]}, {"entity_id": [RELAY]}]
        )

    async def test_a_colour(self) -> None:
        h = Kitchen({SHELF: {"brightness_pct": 30, "rgb": RED}, RELAY: {"brightness_pct": 5}})
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(SHELF), (30, None, RED))
        self.assertEqual(h.sent(RELAY), (None, None, None))

    async def test_with_the_correction_of_the_lamp(self) -> None:
        h = Kitchen(OWN)
        cal = models.LightCalibration(brightness_scale=50, kelvin_offset=100)
        h.cfg.light_calibrations[SHELF] = cal
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(SHELF), (20, 2800, None))

    async def test_a_lamp_that_is_offline_gets_them_later(self) -> None:
        h = Kitchen(OWN)
        h.hass.states.set(SHELF, "unavailable")
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(SHELF), ())
        await h.change(SHELF, "off")
        self.assertEqual(h.sent(SHELF), (40, 2700, None))

    async def test_day_curve(self) -> None:
        h = Kitchen(OWN, behavior={"motion_daylight": True})
        h.phase = _phase("tag")  # 100 %, 4600 K
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(CEILING), (100, 4600, None))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))
        self.assertEqual(h.sent(FLOOR), (15, 4600, None))  # white like the others

        h.hass.services.calls.clear()
        h.phase = _phase("tag", sun=0.5)  # between two phases
        await h.engine.async_phase_changed()
        self.assertEqual(h.sent(CEILING)[0], 90)
        self.assertEqual(h.sent(SHELF), ())
        self.assertEqual(h.sent(FLOOR), (15, h.sent(CEILING)[1], None))

        h.phase = _phase("abend")  # 35 %, 2900 K
        await h.engine.async_phase_changed()
        self.assertEqual(h.sent(CEILING), (35, 2900, None))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))
        self.assertEqual(h.sent(FLOOR), (15, 2900, None))

    async def test_fixed_value_of_a_phase_goes_first(self) -> None:
        fixed = {"entity_id": SHELF, "state": "on", "brightness": 255}
        h = Kitchen(
            OWN,
            behavior={"motion_daylight": True},
            daylight_phases={"nacht": {"items": [fixed]}},
        )
        h.phase = _phase("nacht")
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(SHELF), (100, None, None))
        self.assertEqual(h.sent(FLOOR)[0], 15)

    async def test_scene_natural_light_is_the_same_for_all_lamps(self) -> None:
        h = Kitchen(OWN, behavior={"motion_daylight": True})
        h.phase = _phase("tag")
        await h.engine.async_natural_light(h.room)
        self.assertEqual({h.sent(lamp) for lamp in LAMPS[:3]}, {(100, 4600, None)})
        h.clock.t += 60
        h.phase = _phase("abend")
        await h.engine.async_phase_changed()
        self.assertEqual({h.sent(lamp) for lamp in LAMPS[:3]}, {(35, 2900, None)})

    async def test_a_scene_decides_about_all_lamps(self) -> None:
        h = Kitchen(OWN, motion_scene="scene.essen")
        h.hass.states.set("scene.essen", "scening", entity_id=LAMPS[:3])
        await h.change(MOTION, "on")
        self.assertEqual([s for _d, s, _data in h.hass.services.calls], ["turn_on"])
        self.assertEqual(h.hass.services.calls[0][0], "scene")

    async def test_only_the_lamps_of_this_sensor(self) -> None:
        h = Kitchen(OWN, room={"motion_targets": {MOTION: [SHELF], MOTION_2: [CEILING, FLOOR]}})
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(SHELF), (40, 2700, None))
        self.assertEqual((h.sent(CEILING), h.sent(FLOOR)), ((), ()))
        await h.change(MOTION_2, "on")
        self.assertEqual(h.sent(CEILING), (None, None, None))
        self.assertEqual(h.sent(FLOOR), (15, None, None))

    async def test_older_values_from_eigene_do_not_come_back_by_themselves(self) -> None:
        h = Kitchen(
            use_global_motion=True,
            parked={"use_global_motion": {"motion_light_overrides": OWN}},
        )
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(SHELF), (None, None, None))

    async def test_door_that_gives_light(self) -> None:
        h = Kitchen(OWN, use_global_window=False, behavior={"window_action": "light_while_open"})
        await h.change(WINDOW, "on")
        self.assertEqual(h.sent(SHELF), (40, 2700, None))

    async def test_the_switch_stays_bright_for_all(self) -> None:
        h = Kitchen(OWN)
        h.mode.room_defaults.switch_action = "bright_normal"
        h.mode.room_defaults.switch_brightness_pct = 90
        await h.change(MOTION, "on")
        await h.change(SWITCH, "t1")
        self.assertEqual({h.sent(lamp)[0] for lamp in LAMPS[:3]}, {90})

    async def test_state_variant(self) -> None:
        bed = "input_boolean.im_bett"
        h = Kitchen(
            OWN,
            variants=[
                {
                    "name": "Im Bett",
                    "conditions": [{"entity_id": bed}],
                    "light_mode": "color",
                    "rgb_color": RED,
                    "brightness_pct": 10,
                    "apply_immediately": True,
                }
            ],
        )
        h.hass.states.set(bed, "off")
        await h.change(MOTION, "on")
        await h.change(bed, "on")
        self.assertEqual({h.sent(lamp) for lamp in LAMPS[:3]}, {(10, None, RED)})
        await h.change(bed, "off")
        self.assertEqual(h.sent(SHELF), (40, 2700, None))
        self.assertEqual(h.sent(FLOOR), (15, None, None))

    async def test_motion_light_of_the_grundlicht(self) -> None:
        base = {"enabled": True, "motion": {"mode": "light", "brightness_pct": 80, "kelvin": 3000}}
        h = Kitchen(OWN, base_light=base)
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(CEILING), (80, 3000, None))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))
        self.assertEqual(h.sent(FLOOR), (15, 3000, None))  # colour like the others

    async def test_not_the_warm_white_of_the_grundlicht(self) -> None:
        base = {"enabled": True, "always": True, "light": {"brightness_pct": 1, "kelvin": 2200}}
        h = Kitchen(OWN, base_light=base)
        await h.engine.base.async_tick()
        self.assertEqual(h.sent(FLOOR), (1, 2200, None))
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(CEILING), (100, 2700, None))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))
        self.assertEqual(h.sent(FLOOR), (15, 2700, None))

    async def test_all_lights_on_gives_what_motion_would_give(self) -> None:
        h = Kitchen(OWN, behavior={"motion_daylight": True})
        h.phase = _phase("tag")
        await h.engine.async_switch_all(True)
        self.assertEqual(h.sent(CEILING), (100, 4600, None))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))


class ExceptionTests(unittest.IsolatedAsyncioTestCase):
    """The room follows „Global“, single lamps have their own scene or stay off."""

    def _kitchen(self, own: dict, **settings) -> Kitchen:
        h = Kitchen(own, use_global_motion=True, **settings)
        h.add_scene("scene.regal", SHELF)
        h.add_scene("scene.beide", SHELF, FLOOR)
        return h

    async def test_everything_else_comes_from_global(self) -> None:
        h = self._kitchen(OWN, behavior={"motion_off_minutes": 60, "motion_enabled": False})
        h.mode.room_defaults.motion_daylight = True
        h.mode.room_defaults.motion_off_minutes = 2.0
        h.phase = _phase("abend")  # 35 %, 2900 K
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(CEILING), (35, 2900, None))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))
        self.assertEqual(h.sent(FLOOR), (15, 2900, None))
        await h.change(MOTION, "off")
        await h.clock.advance(119)
        self.assertTrue(h.is_on(SHELF))
        await h.clock.advance(2)
        self.assertFalse(any(h.is_on(lamp) for lamp in LAMPS))

    async def test_a_lamp_stays_off(self) -> None:
        for day in (False, True):
            with self.subTest(day=day):
                h = self._kitchen({SHELF: {"mode": "off"}, RELAY: {"mode": "off"}})
                h.mode.room_defaults.motion_daylight = day
                h.phase = _phase("tag")
                await h.change(MOTION, "on")
                self.assertEqual([h.is_on(lamp) for lamp in LAMPS], [True, False, True, False])
                h.hass.services.calls.clear()
                h.phase = _phase("abend")
                await h.engine.async_phase_changed()
                self.assertEqual((h.sent(SHELF), h.sent(RELAY)), ((), ()))

    async def test_a_lamp_that_was_switched_on_by_hand_is_not_touched(self) -> None:
        h = self._kitchen({SHELF: {"mode": "off"}})
        h.hass.states.set(SHELF, "on", supported_color_modes=["color_temp"])
        await h.change(MOTION, "on")
        sent = [data["entity_id"] for _d, _s, data in h.hass.services.calls]
        self.assertFalse(any(SHELF in ids for ids in sent))
        self.assertTrue(h.is_on(SHELF))

    async def test_all_lamps_stay_off(self) -> None:
        h = self._kitchen({lamp: {"mode": "off"} for lamp in LAMPS})
        await h.change(MOTION, "on")
        self.assertEqual(h.hass.services.calls, [])

    async def test_a_scene_for_one_lamp(self) -> None:
        for day in (False, True):
            with self.subTest(day=day):
                h = self._kitchen({SHELF: {"mode": "scene", "scenes": ["scene.regal"]}})
                h.mode.room_defaults.motion_daylight = day
                h.phase = _phase("tag")
                await h.change(MOTION, "on")
                self.assertEqual(h.scenes(), ["scene.regal"])
                self.assertEqual(h.sent(SHELF), ())
                self.assertEqual(h.sent(CEILING), (100, 4600, None) if day else (None, None, None))
                # The day goes on, the scene is not sent again.
                h.phase = _phase("tag", sun=0.5)
                await h.engine.async_phase_changed()
                self.assertEqual(h.scenes(), ["scene.regal"])
                self.assertEqual(h.sent(SHELF), ())

    async def test_a_scene_never_reaches_other_lamps(self) -> None:
        scene = {"mode": "scene", "scenes": ["scene.beide"]}
        h = self._kitchen({SHELF: scene})
        await h.change(MOTION, "on")
        self.assertEqual(h.scenes(), [])
        self.assertEqual(h.sent(SHELF), h.sent(CEILING))  # like the others
        # Chosen for both of its lamps it fits, and is sent once.
        h = self._kitchen({SHELF: scene, FLOOR: scene})
        await h.change(MOTION, "on")
        self.assertEqual(h.scenes(), ["scene.beide"])
        self.assertEqual((h.sent(SHELF), h.sent(FLOOR)), ((), ()))

    async def test_no_scene_chosen_or_it_is_gone(self) -> None:
        for scenes in ([], ["scene.weg"]):
            h = self._kitchen({SHELF: {"mode": "scene", "scenes": scenes}})
            await h.change(MOTION, "on")
            self.assertEqual(h.scenes(), [])
            self.assertTrue(h.is_on(SHELF))

    async def test_a_switch_pressed_in_the_meantime_wins_against_the_scene(self) -> None:
        h = self._kitchen({SHELF: {"mode": "scene", "scenes": ["scene.regal"]}})
        h.mode.room_defaults.switch_action = "off"
        lights = h.engine._lights

        async def press_after_the_others(*args, **kwargs):
            res = await lights(*args, **kwargs)
            h.engine._lights = lights
            await h.change(SWITCH, "t1")
            return res

        h.engine._lights = press_after_the_others
        await h.change(MOTION, "on")
        self.assertEqual(h.scenes(), [])

    async def test_a_phase_that_says_what_a_lamp_does_goes_first(self) -> None:
        fixed = {"entity_id": SHELF, "state": "on", "brightness": 255}
        h = Kitchen(
            {SHELF: {"mode": "off"}, FLOOR: {"mode": "off"}},
            behavior={"motion_daylight": True},
            daylight_phases={"nacht": {"items": [fixed]}},
        )
        h.phase = _phase("nacht")
        await h.change(MOTION, "on")
        self.assertEqual((h.is_on(SHELF), h.is_on(FLOOR)), (True, False))

    async def test_all_lights_on_means_all(self) -> None:
        h = self._kitchen({SHELF: {"mode": "off"}, FLOOR: {"brightness_pct": 15}})
        h.mode.room_defaults.motion_daylight = True
        h.phase = _phase("tag")
        await h.engine.async_switch_all(True)
        self.assertEqual((h.sent(SHELF), h.sent(FLOOR)), ((100, 4600, None), (15, 4600, None)))

    async def test_motion_light_of_the_grundlicht(self) -> None:
        base = {"enabled": True, "motion": {"mode": "light", "brightness_pct": 80}}
        own = {SHELF: {"mode": "scene", "scenes": ["scene.regal"]}, FLOOR: {"mode": "off"}}
        h = self._kitchen(own, base_light=base)
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(CEILING), (80, None, None))
        self.assertEqual((h.sent(SHELF), h.sent(FLOOR)), ((), ()))
        self.assertEqual(h.scenes(), ["scene.regal"])

    async def test_after_a_variant_the_exceptions_are_back(self) -> None:
        bed = "input_boolean.im_bett"
        variant = {
            "name": "Im Bett",
            "conditions": [{"entity_id": bed}],
            "light_mode": "color",
            "rgb_color": RED,
            "brightness_pct": 10,
            "apply_immediately": True,
        }
        own = {SHELF: {"mode": "scene", "scenes": ["scene.regal"]}, FLOOR: {"mode": "off"}}
        h = self._kitchen(own, variants=[variant])
        h.hass.states.set(bed, "off")
        await h.change(MOTION, "on")
        h.hass.services.calls.clear()
        await h.change(bed, "on")
        self.assertEqual({h.sent(lamp) for lamp in LAMPS[:3]}, {(10, None, RED)})
        self.assertEqual(h.scenes(), [])
        await h.change(bed, "off")
        self.assertEqual(h.scenes(), ["scene.regal"])

    async def test_two_groups_of_a_room(self) -> None:
        targets = {MOTION: [CEILING, SHELF], MOTION_2: [FLOOR]}
        h = self._kitchen(
            {SHELF: {"mode": "scene", "scenes": ["scene.beide"]}},
            room={"motion_targets": targets},
        )
        await h.change(MOTION, "on")
        self.assertEqual((h.scenes(), h.is_on(SHELF), h.is_on(FLOOR)), ([], True, False))

    async def test_a_room_with_relays_only(self) -> None:
        relays = [RELAY, "switch.zweite"]
        h = self._kitchen({RELAY: {"mode": "off"}}, room={"lights": relays})
        h.hass.states.set("switch.zweite", "off")
        h.mode.room_defaults.relay_motion_enabled = True
        await h.change(MOTION, "on")
        self.assertEqual([h.is_on(lamp) for lamp in relays], [False, True])


class LightGroupTests(unittest.IsolatedAsyncioTestCase):
    """A Hue room among the lamps: it also switches the lamp that has an exception."""

    SPOTS = "light.kueche"
    SPOT = "light.spot_1"
    MEMBERS: type = list

    def _kitchen(self, own: dict, **settings) -> Kitchen:
        h = Kitchen(own, room={"lights": [self.SPOTS, SHELF]}, **settings)
        attrs = {"supported_color_modes": ["color_temp"]}
        h.hass.states.set(self.SPOT, "off", **attrs)
        h.hass.states.set(
            self.SPOTS, "off", entity_id=self.MEMBERS([self.SPOT, SHELF]), is_hue_group=True,
            friendly_name="Küche", **attrs,
        )
        return h

    async def test_no_group_command_for_the_lamp_that_stays_off(self) -> None:
        for daylight in (False, True):
            h = self._kitchen({SHELF: {"mode": "off"}}, behavior={"motion_daylight": daylight})
            h.phase = _phase("tag")
            await h.change(MOTION, "on")
            self.assertEqual((h.sent(self.SPOTS), h.sent(SHELF)), ((), ()))
            pct = (100, 4600, None) if daylight else (None, None, None)
            self.assertEqual(h.sent(self.SPOT), pct)

    async def test_the_lamp_with_its_own_light(self) -> None:
        h = self._kitchen({SHELF: OWN[SHELF]}, behavior={"motion_daylight": True})
        h.phase = _phase("tag")
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(self.SPOTS), ())
        self.assertEqual(h.sent(self.SPOT), (100, 4600, None))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))

    async def test_new_values_for_the_other_lamps(self) -> None:
        light = {"mode": "light", "brightness_pct": 60}
        base = {"enabled": True, "always": True, "motion": light}
        h = self._kitchen({SHELF: {"mode": "off"}}, base_light=base)
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(self.SPOT)[0], 60)
        h.hass.states.set(self.SPOTS, "on", **h.hass.states.get(self.SPOTS).attributes)
        looks = h.engine.live.looks()
        light["brightness_pct"] = 80
        h.rules({SHELF: {"mode": "off"}}, base_light=base)
        await h.engine.live.async_show(h.engine.live.changed(looks))
        self.assertEqual(h.sent(self.SPOT)[0], 80)
        self.assertEqual((h.sent(self.SPOTS), h.sent(SHELF)), ((), ()))

    async def test_without_exception_the_group_gets_one_command(self) -> None:
        h = self._kitchen({})
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(self.SPOTS), (None, None, None))
        self.assertEqual(h.sent(self.SPOT), ())

    async def test_exception_of_one_sensor_inside_the_group(self) -> None:
        h = self._kitchen({}, sensor_overrides={
            MOTION: {"light_overrides": {SHELF: {"brightness_pct": 35, "rgb": RED}}},
        })
        await h.change(MOTION, "on")
        self.assertEqual(h.sent(self.SPOTS), ())
        self.assertEqual(h.sent(self.SPOT), (None, None, None))
        self.assertEqual(h.sent(SHELF), (35, None, RED))

    async def test_hue_scene_of_one_sensor_for_the_single_lamps_of_the_group(self) -> None:
        scene = "scene.kueche_rot"
        look = {"mode": "scene", "scenes": [scene]}
        h = self._kitchen({}, sensor_overrides={
            MOTION: {"light_overrides": {self.SPOT: look, SHELF: look}},
        })
        h.room.lights = [self.SPOT, SHELF, FLOOR]
        h.hass.states.set(scene, "scening", group_name="Küche")
        h.hass.states.async_all = lambda: list(h.hass.states._map.values())
        await h.change(MOTION, "on")
        self.assertEqual(h.scenes(), [scene])
        self.assertEqual((h.sent(self.SPOT), h.sent(SHELF)), ((), ()))
        self.assertEqual(h.sent(FLOOR), (None, None, None))

    async def test_scene_of_the_group_comes_before_the_scene_of_a_lamp_inside(self) -> None:
        looks = {
            lamp: {"mode": "scene", "scenes": [scene]}
            for lamp, scene in ((SHELF, "scene.theke"), (self.SPOTS, "scene.kueche"))
        }
        h = self._kitchen({}, sensor_overrides={MOTION: {"light_overrides": looks}})
        h.room.lights = [SHELF, self.SPOTS]
        h.add_scene("scene.theke", SHELF)
        h.add_scene("scene.kueche", self.SPOT, SHELF)
        await h.change(MOTION, "on")
        self.assertEqual(h.scenes(), ["scene.kueche", "scene.theke"])


class HueGroupTests(LightGroupTests):
    """The Hue integration lists the members as a set (up to Home Assistant 2026.12)."""

    MEMBERS = set


class PreviewTests(unittest.IsolatedAsyncioTestCase):
    """„Licht bei Bewegung testen“ with rules that are not saved yet."""

    def _settings(self, **raw) -> room_models.ModeRoomSettings:
        raw = {"use_global_motion": False, "motion_light_overrides": OWN, **raw}
        return room_models.ModeRoomSettings.from_dict(raw)

    async def test_plain(self) -> None:
        h = Kitchen()
        res = await h.engine.async_preview_base(h.room, self._settings(), "motion")
        self.assertEqual((res.applied, res.errors), (4, []))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))
        self.assertFalse(h.engine.motion_owned(h.room.id))
        self.assertEqual(h.mode.rooms[h.room.id].motion_light_overrides, {})

    async def test_day_curve(self) -> None:
        h = Kitchen()
        h.phase = _phase("abend")
        settings = self._settings(behavior={"motion_daylight": True})
        res = await h.engine.async_preview_base(h.room, settings, "motion")
        self.assertEqual(res.applied, 4)
        self.assertEqual(h.sent(CEILING), (35, 2900, None))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))
        await h.engine.async_preview_daylight(h.room, settings, _phase("tag"))
        self.assertEqual(h.sent(FLOOR), (15, 4600, None))

    async def test_scene(self) -> None:
        h = Kitchen()
        h.hass.states.set("scene.essen", "scening", entity_id=LAMPS[:3])
        settings = self._settings(motion_scene="scene.essen")
        res = await h.engine.async_preview_base(h.room, settings, "motion")
        self.assertEqual((res.applied, h.hass.services.calls[0][0]), (1, "scene"))

    async def test_grundlicht_also_in_a_mode_with_its_own_start_light(self) -> None:
        h = Kitchen()
        h.mode.room_defaults.activate_action = "light"
        base = {"enabled": True, "motion": {"mode": "light", "brightness_pct": 80}}
        await h.engine.async_preview_base(h.room, self._settings(base_light=base), "motion")
        self.assertEqual(h.sent(CEILING), (80, None, None))
        self.assertEqual(h.sent(SHELF), (40, 2700, None))

    async def test_exceptions(self) -> None:
        h = Kitchen()
        h.add_scene("scene.regal", SHELF)
        own = {SHELF: {"mode": "scene", "scenes": ["scene.regal"]}, FLOOR: {"mode": "off"}}
        await h.engine.async_preview_base(
            h.room, self._settings(motion_light_overrides=own), "motion"
        )
        self.assertEqual(h.scenes(), ["scene.regal"])
        self.assertEqual((h.is_on(CEILING), h.is_on(FLOOR)), (True, False))


if __name__ == "__main__":
    unittest.main()
