"""„Automatisch“: light stays on after motion for as long as the room has learned."""

from __future__ import annotations

import json
import random
import unittest
from typing import Any
from unittest.mock import patch

from tests._ha_stub import load_submodule
from tests.test_quiet_lock import BED, LIGHT, M1, M2, RELAY, Room
from tests.test_runtime import MOTION, RuntimeCase, runtime_mod

auto_off = load_submodule("auto_off")
models = load_submodule("models")

START = [1, 2, 4, 6]


def _events(times: list[tuple[float, float]], sensor: str = M1) -> list[tuple[float, str, str]]:
    return [(t, sensor, s) for on, off in times for t, s in ((on, "on"), (off, "off"))]


class LearningTests(unittest.TestCase):
    def test_every_room_starts_with_the_same_short_times(self) -> None:
        self.assertEqual([w / 60 for w in auto_off.Learned().waits()], START)

    def test_never_shorter_than_one_nor_longer_than_fifteen_minutes(self) -> None:
        dice = random.Random(1)
        for _ in range(200):
            learned = auto_off.Learned()
            for _ in range(dice.choice((3, 50, 1500))):
                learned.add(dice.randrange(4), dice.choice((70, 400, 850, 5000)) * dice.random())
            waits = learned.waits()
            self.assertEqual(waits, sorted(waits))
            self.assertGreaterEqual(waits[0], 60)
            self.assertLessEqual(waits[-1], 15 * 60)
            self.assertLessEqual(max(map(len, learned.gaps)), auto_off.KEEP)

    def test_someone_who_often_sits_still_gets_more_time(self) -> None:
        learned = auto_off.Learned()
        for _ in range(100):
            learned.add(3, 8 * 60)
        for _ in range(20):
            learned.add(3, 60 * 60)
        self.assertEqual([w / 60 for w in learned.waits()], [1, 2, 4, 8])

    def test_the_price_is_the_light_nobody_needs_plus_going_off_too_early(self) -> None:
        gaps = [95, 100, 400, 900, 900]

        def price(wait: int, cost: float) -> float:
            early = sum(wait < gap < 900 for gap in gaps)
            return sum(min(gap, wait) for gap in gaps) + cost * 60 * early

        for cost in (0.5, 4, 10, 60):
            self.assertEqual(
                auto_off.best_wait(gaps, cost),
                min(auto_off.WAITS, key=lambda wait: price(wait, cost)),
            )

    def _track(self, *phases: tuple[float, float]) -> Any:
        track = auto_off.Track(auto_off.Learned())
        for on, off in phases:
            track.update(True, on)
            track.update(False, off)
        return track

    def test_steps_are_minutes_with_motion_not_triggers(self) -> None:
        for phases, level in (
            ([(0, 10)], 0),
            ([(0, 5), (8, 12), (20, 25), (50, 55)], 0),  # one pass, four triggers
            ([(0, 10), (70, 80)], 1),
            ([(0, 10), (70, 80), (140, 150)], 2),  # three times short
            ([(0, 170)], 2),
            ([(0, 400)], 3),
            ([(i * 70, i * 70 + 5) for i in range(6)], 3),
        ):
            with self.subTest(phases=phases):
                track = self._track(*phases)
                self.assertEqual(track.quiet_level, level)
        # Ten minutes later nobody remembers the first visit.
        self.assertEqual(self._track((0, 400), (1100, 1105)).quiet_level, 0)

    def test_a_sensor_or_clock_that_is_stuck_does_no_harm(self) -> None:
        track = self._track((0, 40 * 365 * 86400))
        self.assertLessEqual(len(track.steps), 11)
        self.assertEqual(track.quiet_level, 3)
        track.update(True, 100)  # the clock was set back
        track.update(False, 105)
        self.assertEqual(track.level(105), 0)
        self.assertEqual(track.learned.seen, 0)

    def test_two_sensors_learn_the_same_as_one(self) -> None:
        dice = random.Random(2)
        one, now = [], 0.0
        for _ in range(400):
            now += dice.choice((20, 90, 200, 3000)) * (0.5 + dice.random())
            one.append((now, now := now + 10 + 40 * dice.random()))
        # The second one sees everybody a moment later and lets go earlier.
        two = [(on + 2, off - 3) for on, off in one]
        alone = auto_off.replay(_events(one))
        self.assertGreater(alone.seen, 100)
        self.assertEqual(auto_off.replay(_events(one) + _events(two, M2)), alone)

    def test_time_without_connection_teaches_nothing(self) -> None:
        on_off = [(0, M1, "on"), (10, M1, "off")]
        self.assertEqual(auto_off.replay([*on_off, (300, M1, "on")]).seen, 1)
        for gap in (
            [(100, M1, "unavailable"), (300, M1, "on")],
            [(100, M1, "unavailable"), (200, M1, "off"), (300, M1, "on")],
            [(100, M2, "unknown"), (300, M1, "on")],
        ):
            self.assertEqual(auto_off.replay([*on_off, *gap]).seen, 0)

    def test_damaged_file_starts_anew(self) -> None:
        good = auto_off.Learned()
        good.add(1, 200)
        stored = json.loads(json.dumps({M1: good.to_dict()}))
        auto = auto_off.AutoOff(lambda: 0.0, lambda _eid: False)
        for raw in (None, [], {M1: None}, {M1: {"gaps": [[1]], "imported": True}},
                    {M1: {"gaps": [["x"], [], [], []], "imported": True}}):
            auto.load(raw)
            self.assertEqual(auto.dump({M1}), {})
        auto.load({**stored, M2: 5})
        self.assertEqual(auto.dump({M1, M2}), stored)
        self.assertEqual(auto.dump({M2}), {})  # the sensor belongs to no room any more
        auto.rename(M1, M2)
        self.assertEqual(auto.dump({M2}), {M2: stored[M1]})


class AutoRoom(Room):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.rules.motion_off_auto = True
        self.rules.motion_off_minutes = 3

    async def walk_through(self) -> None:
        for sensor in (M1, M2):
            await self.change(sensor, "on")
            await self.clock.advance(5)
        for sensor in (M1, M2):
            await self.change(sensor, "off")

    async def dark_after(self) -> float:
        """Minutes until the light is off, without any motion."""
        for half in range(1, 60):
            await self.minutes(0.5)
            if not self.lit:
                return half / 2
        raise AssertionError("the light stays on")

    @property
    def group(self) -> dict[str, Any]:
        return self.status["groups"][0]


class EngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_short_for_a_visit_longer_for_someone_who_stays(self) -> None:
        r = AutoRoom()
        await r.walk_through()
        self.assertEqual((r.group["off_minutes"], r.group["off_auto"]), (1, True))
        self.assertEqual(r.group["off_at"], r.clock.t + 60)
        self.assertEqual(await r.dark_after(), 1)
        self.assertIn("(automatisch, 1 min) → Licht aus", r.status["last_event"])
        # Twice, three times, and somebody who cooks. The two sensors count as one.
        await r.minutes(15)
        for minutes in (1, 2, 4, 4, 4, 6):
            await r.walk_through()
            self.assertEqual(r.group["off_minutes"], minutes)
            await r.clock.advance(55)
        self.assertTrue(r.lit)
        self.assertEqual(await r.dark_after(), 5.5)
        # Later on it is a short visit again.
        await r.minutes(10)
        await r.walk_through()
        self.assertEqual(await r.dark_after(), 1)

    async def test_one_long_motion_is_a_stay_too(self) -> None:
        r = AutoRoom()
        await r.change(M1, "on")
        self.assertEqual(r.group["off_minutes"], 1)
        await r.minutes(7)
        self.assertEqual(r.group["off_minutes"], 6)
        await r.change(M1, "off")
        self.assertEqual(await r.dark_after(), 6)

    async def test_learns_from_what_happens(self) -> None:
        r = AutoRoom()
        self.assertEqual(r.status["learned"], [{"sensors": [M1, M2], "minutes": START, "seen": 0}])
        for _ in range(40):  # always comes back after three minutes
            await r.walk_through()
            await r.minutes(3)
            await r.walk_through()
            await r.minutes(20)
        learned = r.status["learned"][0]
        self.assertEqual(learned["seen"], 79)
        self.assertEqual(learned["minutes"], [3, 3, 4, 6])
        json.dumps(r.status, allow_nan=False)

    async def test_one_switch_for_all_rooms_on_global(self) -> None:
        for room in ({}, {"lights": [RELAY]}):
            r = AutoRoom(room=room)
            r.settings(use_global_motion=True, behavior={"motion_off_auto": False})
            await r.walk_through()
            self.assertTrue(r.group["off_auto"])
            self.assertEqual(await r.dark_after(), 1)

    async def test_a_fixed_time_of_the_room_stays(self) -> None:
        r = AutoRoom()
        r.settings(use_global_motion=False,
                   behavior={"motion_off_minutes": 10, "motion_off_auto": False})
        await r.walk_through()
        self.assertEqual((r.group["off_minutes"], r.group["off_auto"]), (10, False))
        self.assertEqual(r.status["learned"], [])

    async def test_a_sensor_with_its_own_time_is_a_minimum(self) -> None:
        for own, minutes in ((8, 8), (0.5, 1)):
            r = AutoRoom()
            r.settings(use_global_motion=False, behavior={"motion_off_auto": True},
                       sensor_overrides={M1: {"off_minutes": own}})
            await r.change(M1, "on")
            self.assertEqual((r.group["off_minutes"], r.group["off_auto"]), (own, False))
            await r.change(M1, "off")
            await r.change(M2, "on")
            await r.change(M2, "off")
            self.assertEqual((r.group["off_minutes"], r.group["off_auto"]), (minutes, True))
            self.assertEqual(await r.dark_after(), minutes)

    async def test_a_sensor_that_keeps_the_light_on(self) -> None:
        r = AutoRoom()
        r.settings(use_global_motion=False, behavior={"motion_off_auto": True},
                   sensor_overrides={M1: {"off_minutes": 0}})
        await r.change(M1, "on")
        await r.change(M1, "off")
        self.assertIsNone(r.group["off_at"])
        await r.minutes(30)
        self.assertTrue(r.lit)

    async def test_ignored_sensors_do_not_count(self) -> None:
        r = AutoRoom()
        r.settings(use_global_motion=True, sensor_overrides={M2: {"enabled": False}})
        self.assertEqual(r.status["learned"][0]["sensors"], [M1])
        for _ in range(8):
            await r.change(M2, "on")
            await r.minutes(1)
            await r.change(M2, "off")
        await r.change(M1, "on")
        await r.change(M1, "off")
        self.assertEqual(r.group["off_minutes"], 1)

    async def test_lights_without_a_sensor_keep_the_fixed_minutes(self) -> None:
        r = AutoRoom(room={"motion_sensors": [], "windows": ["binary_sensor.kueche_fenster"]})
        r.settings(use_global_motion=True, use_global_window=False,
                   behavior={"window_action": "light_on"})
        await r.change("binary_sensor.kueche_fenster", "on")
        self.assertTrue(r.lit)
        self.assertEqual((r.group["off_minutes"], r.group["off_auto"]), (3, False))
        self.assertEqual(await r.dark_after(), 3)

    async def test_a_state_with_its_own_time_wins(self) -> None:
        r = AutoRoom()
        r.settings(variants=[{"id": "v", "name": "Im Bett", "off_seconds": 0,
                              "conditions": [{"entity_id": BED, "state": "on"}]}])
        await r.change(BED, "on")
        await r.walk_through()
        await r.clock.advance(2)
        self.assertFalse(r.lit)
        await r.change(BED, "off")
        await r.walk_through()
        self.assertEqual(r.group["off_auto"], True)

    async def test_dims_before_it_goes_off(self) -> None:
        r = AutoRoom()
        r.rules.motion_dim_before_off = True
        await r.walk_through()
        r.hass.states.set(LIGHT, "on", brightness=200)
        await r.minutes(1)
        self.assertTrue(r.on(LIGHT))
        self.assertIn("(automatisch, 1 min) → abgedunkelt", r.status["last_event"])
        await r.minutes(0.5)
        self.assertFalse(r.on(LIGHT))

    async def test_switched_on_while_the_light_is_burning(self) -> None:
        r = AutoRoom()
        r.rules.motion_off_auto = False
        await r.walk_through()
        self.assertEqual(r.group["off_minutes"], 3)
        r.rules.motion_off_auto = True
        r.engine.rules_changed()
        self.assertEqual((r.group["off_minutes"], r.group["off_auto"]), (1, True))
        self.assertEqual(await r.dark_after(), 1)

    async def test_takes_over_light_that_was_on_before(self) -> None:
        r = AutoRoom()
        r.rules.motion_off_minutes = 0  # would stay on without „Automatisch“
        r.hass.states.set(LIGHT, "on")
        r.engine.adopt_leftover_light(r.room, r.mode)
        self.assertEqual(r.group["off_minutes"], 1)
        self.assertEqual(await r.dark_after(), 1)

    async def test_somebody_is_there_when_it_begins_to_follow(self) -> None:
        r = AutoRoom()
        r.hass.states.set(M1, "on")
        self.assertEqual(list(r.engine.follow_auto_off()), [f"{M1},{M2}"])
        await r.minutes(3)
        await r.change(M1, "off")
        self.assertEqual(r.engine.auto.minutes([M1, M2]), 4)


class HistoryTests(RuntimeCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.asked: list[tuple[list[str], float]] = []
        self.answer: Any = _events([(i * 1000, i * 1000 + 10) for i in range(5)], MOTION)
        self.hass.async_add_executor_job = self._job

        async def _read(_hass: Any, sensors: list[str], until: float) -> Any:
            self.asked.append((sensors, until))
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

        patcher = patch.object(runtime_mod, "async_read_motion", _read)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    async def _job(func: Any, *args: Any) -> Any:
        return func(*args)

    async def _switch(self, on: bool) -> None:
        normal = self.cfg.profiles["normal"]
        raw = normal.to_dict()
        raw["room_defaults"]["motion_off_auto"] = on
        await self.rt.save_profile(raw)
        await self.hass.change("sensor.other", "1")  # let the tasks run

    @property
    def seen(self) -> int:
        return self.rt.rooms.auto.status([MOTION])["seen"]

    async def test_learns_once_from_the_last_days(self) -> None:
        await self._switch(False)
        self.assertEqual(self.asked, [])
        await self._switch(True)
        self.assertEqual([sensors for sensors, _ in self.asked], [[MOTION]])
        self.assertEqual(self.seen, 4)
        await self._switch(False)
        await self._switch(True)
        self.assertEqual(len(self.asked), 1)
        await self.rt.stop()
        stored = self.rt._learned_store.data
        self.assertEqual(stored[MOTION]["gaps"][0], [900] * 4)
        self.assertTrue(stored[MOTION]["imported"])

    async def test_tries_again_after_an_error(self) -> None:
        answer, self.answer = self.answer, OSError("database is locked")
        with self.assertLogs("custom_components.iqlight.runtime", "ERROR"):
            await self._switch(True)
        self.assertEqual(self.seen, 0)
        self.answer = answer
        await self._switch(True)
        self.assertEqual(self.seen, 4)

    async def test_waits_until_home_assistant_has_started(self) -> None:
        self.rt._ha_started = False
        await self._switch(True)
        self.assertEqual(self.asked, [])
        self.rt._on_ha_started(self.hass)
        await self.hass.change("sensor.other", "2")
        self.assertEqual(self.seen, 4)

    async def test_renamed_sensor_keeps_what_it_learned(self) -> None:
        await self._switch(True)
        await self.rt._rename_entity(MOTION, "binary_sensor.neu")
        await self.hass.change("sensor.other", "2")
        self.assertEqual(self.rt.rooms.auto.status(["binary_sensor.neu"])["seen"], 4)
        self.assertEqual(len(self.asked), 1)
