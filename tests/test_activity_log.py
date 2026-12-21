"""Tests for the 7 day activity log (Protokoll)."""

from __future__ import annotations

import asyncio
import re
import unittest
from typing import Any

from tests import test_rooms as rooms
from tests._ha_stub import PKG_ROOT, load_submodule

activity_log = load_submodule("activity_log")
engine = load_submodule("engine")
models = load_submodule("models")

DAY = 86400
MOTION = "binary_sensor.kueche_bewegung"


class FakeStore:
    """HA Store: remembers the delayed save until the test lets it run."""

    def __init__(self, data: Any = None, error: Exception | None = None) -> None:
        self.data = data
        self.error = error
        self.data_func = None
        self.delay_calls = 0

    async def async_load(self) -> Any:
        if self.error:
            raise self.error
        return self.data

    def async_delay_save(self, data_func, delay) -> None:
        self.data_func = data_func
        self.delay_calls += 1

    async def async_save(self, data) -> None:
        self.data = data

    def write(self) -> None:
        if self.data_func:
            self.data, self.data_func = self.data_func(), None


class Time:
    def __init__(self, t: float = 1000 * DAY) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _log(clock: Time, stores: dict[int, FakeStore] | None = None):
    make_store = None if stores is None else lambda i: stores.setdefault(i, FakeStore())
    return activity_log.ActivityLog(make_store=make_store, now=clock)


def _add(log, text: str, **kwargs: Any) -> None:
    with log.action("system", text=text, keep=True, **kwargs):
        pass


def _texts(log, **filters: Any) -> list[str]:
    return [e["text"] for e in log.query(**filters)["entries"]]


class RetentionTests(unittest.TestCase):
    def test_entries_are_kept_for_exactly_seven_days(self) -> None:
        clock = Time()
        log = _log(clock)
        _add(log, "alt")
        clock.t += 1
        _add(log, "neu")
        clock.t = 1000 * DAY + 7 * DAY
        self.assertEqual(_texts(log), ["neu", "alt"])
        clock.t += 1
        self.assertEqual(_texts(log), ["neu"])

    def test_survives_restart_and_overwrites_old_days(self) -> None:
        async def scenario() -> None:
            clock = Time()
            stores: dict[int, FakeStore] = {}
            log = _log(clock, stores)
            for day in range(12):
                clock.t = (1000 + day) * DAY + 3600
                _add(log, f"Tag {day}")
                for store in stores.values():
                    store.write()
            again = _log(clock, stores)
            await again.async_load()
            self.assertEqual(_texts(again), [f"Tag {d}" for d in range(11, 3, -1)])
            self.assertEqual(len(stores), 8)
            # Ids continue, so entries stay unique after a restart.
            _add(again, "danach")
            ids = [e["id"] for e in again.query()["entries"]]
            self.assertEqual(len(ids), len(set(ids)))

        asyncio.run(scenario())

    def test_burst_is_saved_once_and_flush_writes_the_rest(self) -> None:
        async def scenario() -> None:
            clock = Time()
            stores: dict[int, FakeStore] = {}
            log = _log(clock, stores)
            for i in range(20):
                _add(log, str(i))
            slot = stores[1000 % 8]
            self.assertEqual(slot.delay_calls, 1)
            slot.write()
            self.assertEqual(len(slot.data["entries"]), 20)
            _add(log, "zuletzt")
            await log.async_flush()
            self.assertEqual(slot.data["entries"][-1]["text"], "zuletzt")

        asyncio.run(scenario())

    def test_unreadable_file_does_not_stop_iqlight(self) -> None:
        async def scenario() -> None:
            clock = Time()
            good = {"entries": [{"id": 4, "ts": clock.t, "source": "system", "text": "ok",
                                 "room_id": None, "room": None, "mode": "", "trigger": None,
                                 "items": []}]}
            stores = {0: FakeStore(good), 1: FakeStore(error=OSError("kaputt"))}
            log = _log(clock, stores)
            with self.assertLogs(activity_log._LOGGER, "WARNING"):
                await log.async_load()
            self.assertEqual(_texts(log), ["ok"])

        asyncio.run(scenario())


class RoomTests(unittest.TestCase):
    def _harness(self):
        cfg, room = rooms._config_with_room()
        cfg.profiles["normal"].room_defaults.motion_daylight = False
        return rooms.Harness(cfg), room

    def test_motion_on_and_off_are_logged_with_cause(self) -> None:
        async def scenario() -> None:
            h, room = self._harness()
            await h.change(MOTION, "on")
            await h.change(MOTION, "off")
            await h.clock.advance(3600)
            off, on = h.engine.log.query()["entries"]
            self.assertEqual((on["source"], on["trigger"]), ("motion", MOTION))
            self.assertEqual((on["room_id"], on["room"]), (room.id, "Küche"))
            self.assertEqual(on["mode"], "Natürliches Licht")
            self.assertEqual(on["text"], "Bewegung → Licht an")
            self.assertEqual(
                [(i["entity_id"], i["action"]) for i in on["items"]],
                [("light.kueche", "on"), ("switch.kueche_led", "on")],
            )
            self.assertIn("Keine Bewegung mehr → Licht aus", off["text"])
            self.assertTrue(all(i["action"] == "off" for i in off["items"]))
            self.assertGreater(off["ts"], on["ts"])

        rooms.run(scenario())

    def test_ignored_motion_switches_nothing_and_is_not_logged(self) -> None:
        async def scenario() -> None:
            h, _room = self._harness()
            h.cfg.profiles["normal"].room_defaults.motion_enabled = False
            await h.change(MOTION, "on")
            self.assertEqual(h.engine.log.query()["entries"], [])

        rooms.run(scenario())

    def test_switch_press_is_logged_with_brightness(self) -> None:
        async def scenario() -> None:
            h, _room = self._harness()
            await h.change("event.kueche_taster", "2026-12-19T10:05:00")
            (entry,) = h.engine.log.query()["entries"]
            self.assertEqual((entry["source"], entry["trigger"]), ("switch", "event.kueche_taster"))
            self.assertEqual(entry["items"][0]["brightness_pct"], 100)

        rooms.run(scenario())

    def test_late_delivery_keeps_the_original_trigger(self) -> None:
        async def scenario() -> None:
            h, _room = self._harness()
            h.hass.states.set("light.kueche", "unavailable")
            await h.change(MOTION, "on")
            await h.change("light.kueche", "off")
            late, first = h.engine.log.query()["entries"]
            self.assertIn("Warte auf Gerät", first["text"])
            self.assertIn("Nachgeliefert", late["text"])
            self.assertEqual((late["source"], late["trigger"]), ("motion", MOTION))
            self.assertEqual(late["items"][0]["entity_id"], "light.kueche")

        rooms.run(scenario())

    def test_failed_call_is_logged_as_error(self) -> None:
        async def scenario() -> None:
            h, _room = self._harness()

            async def _fail(*_args, **_kwargs) -> None:
                raise RuntimeError("Zeitüberschreitung")

            h.hass.services.async_call = _fail
            with self.assertLogs(rooms.room_engine._LOGGER, "WARNING"):
                await h.change(MOTION, "on")
            (entry,) = h.engine.log.query()["entries"]
            self.assertEqual({i["error"] for i in entry["items"]}, {"Zeitüberschreitung"})

        rooms.run(scenario())


class ActionTests(unittest.TestCase):
    def test_parallel_rooms_do_not_mix_and_inherit_the_trigger(self) -> None:
        async def scenario() -> None:
            log = _log(Time())
            hass = rooms.FakeHass()

            async def _room(name: str) -> None:
                with log.action("mode", room_id=name, room_name=name):
                    for eid in (f"light.{name}_1", f"light.{name}_2"):
                        hass.states.set(eid, "off")
                        await asyncio.sleep(0)
                        await engine.apply_item(
                            hass, models.ProfileItem(entity_id=eid, state="on"), 0.0
                        )

            with log.action("mode", trigger="input_boolean.im_bett", text="Modus", keep=True):
                await asyncio.gather(_room("a"), _room("b"))
            entries = {e["room_id"]: e for e in log.query()["entries"]}
            self.assertEqual(entries[None]["items"], [])
            for name in ("a", "b"):
                self.assertEqual(
                    [i["entity_id"] for i in entries[name]["items"]],
                    [f"light.{name}_1", f"light.{name}_2"],
                )
                self.assertEqual(entries[name]["trigger"], "input_boolean.im_bett")

        asyncio.run(scenario())

    def test_task_started_by_a_finished_action_is_not_part_of_it(self) -> None:
        async def scenario() -> None:
            log = _log(Time())
            go = asyncio.Event()

            async def _later():
                await go.wait()
                return activity_log.current_action()

            with log.action("motion"):
                task = asyncio.create_task(_later())
                await asyncio.sleep(0)
            go.set()
            self.assertIsNone(await task)

        asyncio.run(scenario())

    def test_describe_call_values(self) -> None:
        items = activity_log.describe_call(
            "turn_on",
            {"entity_id": ["light.a", "light.b"], "brightness": 128, "color_temp_kelvin": 2700},
        )
        self.assertEqual(
            items[1],
            {"entity_id": "light.b", "action": "on", "brightness_pct": 50, "kelvin": 2700},
        )
        (item,) = activity_log.describe_call("turn_on", {"entity_id": "scene.x"})
        self.assertEqual(item, {"entity_id": "scene.x", "action": "scene"})

    def test_every_switching_call_goes_through_the_log(self) -> None:
        """New code must use async_switch, otherwise its actions are missing in the log."""
        direct = re.compile(r"services\.async_call\(\s*([^,]+),")
        found = {
            (path.name, arg)
            for path in PKG_ROOT.glob("*.py")
            for arg in direct.findall(path.read_text(encoding="utf-8"))
        }
        self.assertEqual(
            found,
            {
                ("activity_log.py", "domain"),  # async_switch itself
                ("delivery.py", '"homeassistant"'),  # update_entity switches nothing
                ("light.py", '"homeassistant"'),
                ("light.py", '"light"'),  # channels of a Kombi-Leuchte, logged as one light
            },
        )


class QueryTests(unittest.TestCase):
    def test_filters_and_paging(self) -> None:
        clock = Time()
        log = _log(clock)
        with log.action("motion", room_id="flur", room_name="Flur", trigger=MOTION) as action:
            action.note("Bewegung → Licht an")
            action.add(activity_log.describe_call("turn_on", {"entity_id": "light.flur"}))
        clock.t += 60
        with log.action("mode", text="Modus an") as action:
            action.add(activity_log.describe_call("turn_off", {"entity_id": "light.bad"}))

        self.assertEqual(_texts(log, room_id="flur"), ["Bewegung → Licht an"])
        self.assertEqual(_texts(log, room_id="bad", room_lights=["light.bad"]), ["Modus an"])
        self.assertEqual(_texts(log, source="mode"), ["Modus an"])
        self.assertEqual(_texts(log, until=clock.t), ["Bewegung → Licht an"])
        self.assertEqual(_texts(log, since=clock.t), ["Modus an"])
        names = {"light.bad": "Spiegel Bad"}
        found = _texts(log, text="spiegel", name_of=lambda e: names.get(e, ""))
        self.assertEqual(found, ["Modus an"])
        page = log.query(limit=1)
        self.assertEqual((len(page["entries"]), page["matches"], page["stored"]), (1, 2, 2))


if __name__ == "__main__":
    unittest.main()
