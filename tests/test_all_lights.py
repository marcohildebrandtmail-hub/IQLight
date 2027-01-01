"""Licht-Hauptschalter: one switch for the lights of all rooms."""

from __future__ import annotations

import unittest

from tests._ha_stub import FakeEntry, load_submodule
from tests.test_rooms import Clock, Harness, _config_with_room, room_models, run
from tests.test_runtime import LIGHT, FakeHass, _mode, runtime_mod

daylight = load_submodule("daylight")

MOTION = "binary_sensor.kueche_bewegung"
LED = "switch.kueche_led"
BATH = "light.bad"


def _two_rooms(**room_extra):
    cfg, room = _config_with_room(**room_extra)
    bath = room_models.Room.from_dict({"name": "Bad", "lights": [BATH]})
    cfg.rooms[bath.id] = bath
    h = Harness(cfg)
    h.hass.states.set(BATH, "off")
    return h, room, bath


def _states(h):
    return [h.hass.states.get(eid).state for eid in (LIGHT, LED, BATH)]


class SwitchAllTests(unittest.TestCase):
    def test_on_and_off_switch_every_room(self) -> None:
        h, _room, _bath = _two_rooms()

        async def go():
            await h.engine.async_switch_all(True)
            self.assertEqual(_states(h), ["on", "on", "on"])
            await h.engine.async_switch_all(False)
            self.assertEqual(_states(h), ["off", "off", "off"])

        run(go())

    def test_works_while_iqlight_is_paused(self) -> None:
        h, room, _bath = _two_rooms()
        h.cfg.settings.enabled = False

        async def go():
            await h.engine.async_switch_all(True)
            self.assertEqual(_states(h), ["on", "on", "on"])
            # A room IQLight does not control keeps no "switched by IQLight" mark.
            self.assertFalse(h.engine.states[room.id].switch_on)
            await h.engine.async_switch_all(False)
            self.assertEqual(_states(h), ["off", "off", "off"])

        run(go())

    def test_off_only_reaches_lights_that_are_not_off_already(self) -> None:
        h, _room, _bath = _two_rooms()
        h.hass.states.set(BATH, "on")
        h.hass.states.set(LED, "unavailable")

        async def go():
            await h.engine.async_switch_all(False)
            self.assertEqual(
                h.hass.services.calls, [("light", "turn_off", {"entity_id": [BATH]})]
            )

        run(go())

    def test_light_switched_on_stays_on_after_motion(self) -> None:
        h, room, _bath = _two_rooms()
        h.cfg.profiles["normal"].room_defaults.motion_off_minutes = 5.0

        async def go():
            await h.change(MOTION, "on")
            await h.change(MOTION, "off")
            self.assertIsNotNone(h.engine.states[room.id].off_at)
            await h.engine.async_switch_all(True)
            self.assertIsNone(h.engine.states[room.id].off_at)
            await h.change(MOTION, "on")
            await h.change(MOTION, "off")
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(h.hass.states.get(LIGHT).state, "on")

        run(go())

    def test_motion_works_normally_after_all_off(self) -> None:
        h, _room, _bath = _two_rooms()
        h.cfg.profiles["normal"].room_defaults.motion_off_minutes = 5.0

        async def go():
            await h.engine.async_switch_all(True)
            await h.engine.async_switch_all(False)
            await h.change(MOTION, "on")
            self.assertEqual(_states(h), ["on", "on", "off"])
            await h.change(MOTION, "off")
            await h.clock.advance(5 * 60 + 1)
            self.assertEqual(_states(h), ["off", "off", "off"])

        run(go())

    def test_split_room_is_switched_completely(self) -> None:
        h, room, _bath = _two_rooms(motion_targets={MOTION: [LIGHT]})

        async def go():
            await h.change(MOTION, "on")
            await h.engine.async_switch_all(False)
            self.assertEqual(_states(h), ["off", "off", "off"])
            await h.engine.async_switch_all(True)
            self.assertEqual(_states(h), ["on", "on", "on"])
            groups = h.engine.room_status(room)["groups"]
            self.assertEqual({g["source"] for g in groups}, {"switch"})

        run(go())

    def _evening(self, h) -> None:
        h.cfg.profiles["normal"].room_defaults.motion_daylight = True
        phase = daylight.DayPhase("abend", "Abend", brightness_pct=40, kelvin=2700)
        h.engine._get_phase = lambda: daylight.DayMoment(phase, phase)

    def test_on_uses_the_daylight_values_of_now(self) -> None:
        h, _room, _bath = _two_rooms()
        self._evening(h)
        # A colour lamp (WLED) must not come back in the colour of the last party.
        h.hass.states.set(BATH, "off", supported_color_modes=["rgb"])

        async def go():
            await h.engine.async_switch_all(True)
            self.assertEqual(_states(h), ["on", "on", "on"])
            sent = {d["entity_id"]: d for dom, _s, d in h.hass.services.calls if dom == "light"}
            for eid in (LIGHT, BATH):
                self.assertEqual(sent[eid]["brightness"], 102)
                self.assertEqual(sent[eid]["color_temp_kelvin"], 2700)

        run(go())

    def test_on_includes_a_lamp_the_day_phase_keeps_off(self) -> None:
        h, room, _bath = _two_rooms()
        self._evening(h)
        prof = h.cfg.profiles["normal"]
        prof.rooms[room.id] = room_models.ModeRoomSettings.from_dict(
            {
                "use_global_motion": False,
                "motion_daylight": True,
                "daylight_phases": {"abend": {"items": [{"entity_id": LIGHT, "state": "off"}]}},
            },
            prof.room_defaults,
        )

        async def go():
            await h.engine.async_switch_all(True)
            self.assertEqual(_states(h), ["on", "on", "on"])

        run(go())

    def test_one_log_entry_for_the_whole_house(self) -> None:
        h, _room, _bath = _two_rooms()

        async def go():
            await h.engine.async_switch_all(True)
            entries = h.engine.log.query()["entries"]
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["source"], "manual")
            self.assertIn("alle Leuchten an", entries[0]["text"])
            self.assertEqual({i["entity_id"] for i in entries[0]["items"]}, {LIGHT, LED, BATH})

        run(go())


class RuntimeSwitchAllTests(unittest.IsolatedAsyncioTestCase):
    async def test_pending_mode_correction_does_not_switch_the_light_on_again(self) -> None:
        hass = FakeHass()
        hass.states.set(LIGHT, "off")
        rt = runtime_mod.IQLightRuntime(hass, FakeEntry())
        await rt.start()
        self.addAsyncCleanup(rt.stop)
        await rt.save_room({"name": "Küche", "lights": [LIGHT]})
        rt.config.profiles["party"] = _mode(
            "party", items=[{"entity_id": LIGHT, "state": "on"}], repeat_count=2
        )
        clock = Clock()
        rt.target_check._now = clock.now
        rt.target_check._call_later = clock.call_later
        await rt.activate_profile("party")
        self.assertEqual(hass.states.get(LIGHT).state, "on")
        pushed = []
        rt.subscribe(lambda: pushed.append(1))
        await rt.switch_all_lights(False)
        self.assertEqual(hass.states.get(LIGHT).state, "off")
        await clock.advance(30)
        self.assertEqual(hass.states.get(LIGHT).state, "off")
        self.assertTrue(pushed)


if __name__ == "__main__":
    unittest.main()
