"""Lamps behind a Vorschalt-Schalter that is off: dark, although HA still shows them as on."""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from tests._ha_stub import FakeContext, load_submodule
from tests.test_rooms import Clock, FakeStates

activity_log = load_submodule("activity_log")
daylight = load_submodule("daylight")
models = load_submodule("models")
room_engine = load_submodule("room_engine")
room_models = load_submodule("room_models")
target_check = load_submodule("target_check")

CEILING = "light.decke"
STRIP = "light.streifen"
CABINET = "light.vitrine"
GROUP = "light.gruppe"
PLUG = "switch.vorschaltung"
NAMES = {CEILING: "Decke", STRIP: "Streifen", CABINET: "Vitrine", GROUP: "Gruppe"}


class LivingRoom:
    """A ceiling lamp, and two lamps behind a plug.

    `answers`: what a lamp without power does with a command. "late" = it never answers and
    IQLight gives up after 10 s, "error" = an error at once, "nothing" = HA does not notice.
    """

    def __init__(self, *, answers: str = "late", lights: list[str] | None = None) -> None:
        self.answers = answers
        self.states = FakeStates()
        self.services = self
        self.clock = Clock()
        self.calls: list[tuple[str, list[str]]] = []
        self.deaf: set[str] = set()  # lamps that have power but miss commands
        self.powered = True
        cfg = models.Configuration.from_dict(None)
        self.room = room_models.Room.from_dict(
            {
                "id": "wohnzimmer",
                "name": "Wohnzimmer",
                "lights": lights or [CEILING, STRIP, CABINET],
                "power_switches": [PLUG],
            }
        )
        cfg.rooms = {"wohnzimmer": self.room}
        self.mode = cfg.profiles["normal"]
        phase = daylight.DaylightPlan().phases[0]
        self.moment = daylight.DayMoment(phase, phase, 0.0)
        self.engine = room_engine.RoomEngine(
            self,
            lambda: cfg,
            lambda: self.mode,
            now=self.clock.now,
            call_later=self.clock.call_later,
            get_phase=lambda: self.moment,
        )
        self.check = target_check.TargetCheck(
            self,
            new_context=FakeContext,
            now=self.clock.now,
            call_later=self.clock.call_later,
            on_note=self.engine.record_delivery_note,
            power=self.engine.power,
        )
        self.data = {"iqlight": {"target_check": self.check}}
        for eid in (CEILING, STRIP, CABINET):
            self.report(eid, "on", brightness=3)
        self.states.set(GROUP, "on", friendly_name="Gruppe", entity_id=[STRIP, CABINET])
        self.report(PLUG, "on")

    def report(self, eid: str, state: str, **attrs: Any) -> None:
        old, new = self.states.set(eid, state, friendly_name=NAMES.get(eid, eid), **attrs)
        if self.check.wants_state(eid, old, new):
            self.check.state_changed(eid, old, new)
        if eid in (PLUG, CEILING, STRIP, CABINET) and old is not None:
            self.engine.power_state_changed(eid, old, new)

    def cut(self) -> None:
        self.powered = False
        self.report(PLUG, "off")

    async def async_cut(self) -> None:
        self.cut()

    async def async_hear(self) -> None:
        self.deaf.clear()

    async def async_call(
        self, domain: str, service: str, data: dict[str, Any], blocking=False, context=None
    ) -> None:
        ids = data["entity_id"] if isinstance(data["entity_id"], list) else [data["entity_id"]]
        self.check.service_called(domain, service, data, context)
        self.calls.append((service, ids))
        silent = False
        for eid in ids:
            for lamp in self.states.get(eid).attributes.get("entity_id", [eid]):
                if lamp == PLUG:
                    self.powered = service == "turn_on"
                if lamp in (STRIP, CABINET) and not self.powered:
                    silent = True
                elif lamp not in self.deaf:
                    self.report(lamp, service.removeprefix("turn_"))
        if silent and self.answers == "late":
            answer = asyncio.get_running_loop().create_future()

            async def _give_up() -> None:
                answer.set_result(None)

            self.clock.call_later(10, _give_up)
            await answer
        if silent and self.answers != "nothing":
            raise RuntimeError("keine Antwort")

    async def wait(self, seconds: int) -> None:
        for _ in range(seconds):
            tick = asyncio.ensure_future(self.clock.advance(1))
            for _ in range(20):
                await asyncio.sleep(0)
            self.ticks.append(tick)

    async def off(self, *lamps: str) -> None:
        """The Grundlicht ends, and nobody touches anything for five minutes."""
        self.ticks: list[Any] = []
        lights = list(lamps) or self.room.lights
        work = asyncio.ensure_future(
            self.engine.base.async_switch_off(self.room, lights, "Grundlicht aus")
        )
        await asyncio.sleep(0)
        await self.wait(300)
        await asyncio.gather(work, *self.ticks)

    @property
    def log(self) -> list[dict[str, Any]]:
        return self.engine.log.query()["entries"][::-1]

    def items(self, entry: int = 0) -> dict[str, str]:
        """What the Protokoll says about every lamp."""
        return {
            NAMES[i["entity_id"]]: i.get("error") or i.get("note") or i["action"]
            for i in self.log[entry]["items"]
        }


class NoPowerTests(unittest.IsolatedAsyncioTestCase):
    async def test_switching_off_lamps_without_power_is_no_error(self) -> None:
        for answers in ("late", "error"):
            with self.subTest(answers):
                home = LivingRoom(answers=answers)
                home.cut()
                await home.off()
                self.assertEqual(
                    home.items(),
                    {"Decke": "off", "Streifen": "ohne Strom", "Vitrine": "ohne Strom"},
                )
                self.assertEqual([entry["text"] for entry in home.log], ["Grundlicht aus"])
                # Once more in silence: perhaps they do not hang on this plug.
                self.assertEqual(
                    [ids for _service, ids in home.calls],
                    [[CEILING, STRIP, CABINET], [STRIP, CABINET]],
                )
                self.assertEqual(home.states.get(STRIP).state, "on")  # HA knows nothing
                self.assertFalse(home.engine.lights_on(home.room))

    async def test_lamp_that_accepts_everything(self) -> None:
        """E.g. MQTT: the command goes out without an error and nobody gets it."""
        home = LivingRoom(answers="nothing")
        home.cut()
        await home.off()
        self.assertEqual(len(home.calls), 2)
        self.assertEqual(home.items(1), {"Streifen": "ohne Strom", "Vitrine": "ohne Strom"})
        self.assertIn("Streifen antwortet nicht, Vorschalt-Schalter ist aus", home.log[1]["text"])
        self.assertEqual(len(home.log), 2)
        self.assertFalse(home.engine.lights_on(home.room))

    async def test_unavailable_lamp(self) -> None:
        home = LivingRoom()
        home.cut()
        home.report(STRIP, "unavailable")
        home.report(CABINET, "off")
        await home.off()
        self.assertEqual(home.items()["Streifen"], "ohne Strom")
        self.assertEqual(home.items()["Vitrine"], "ohne Strom")
        self.assertEqual(len(home.log), 1)

    async def test_light_group_behind_the_plug(self) -> None:
        home = LivingRoom(lights=[CEILING, GROUP])
        home.cut()
        await home.off()
        self.assertEqual(home.items(), {"Decke": "off", "Gruppe": "ohne Strom"})
        self.assertEqual(len(home.log), 1)
        self.assertFalse(home.engine.lights_on(home.room))

    async def test_lamp_of_a_light_group_with_an_exception(self) -> None:
        """It is switched on its own, but the room only knows its group."""
        for gone in (False, True):
            with self.subTest(unavailable=gone):
                home = LivingRoom(lights=[CEILING, GROUP])
                home.room = home.engine.with_lamps(home.room, [CABINET])
                self.assertEqual(home.room.lights, [CEILING, GROUP, CABINET])
                home.cut()
                if gone:
                    for eid in (STRIP, CABINET, GROUP):  # the group forgets its lamps
                        home.report(eid, "unavailable")
                await home.off(CEILING, CABINET)
                self.assertEqual(home.items(), {"Decke": "off", "Vitrine": "ohne Strom"})
                self.assertEqual(len(home.log), 1)
                self.assertFalse(home.engine._is_on(CABINET))

    async def test_with_power_it_stays_an_error(self) -> None:
        home = LivingRoom()
        home.powered = False  # broken, but its plug is on
        await home.off()
        self.assertEqual(
            home.items(),
            {"Decke": "off", "Streifen": "keine Antwort", "Vitrine": "keine Antwort"},
        )
        self.assertIn("Streifen zeigt an statt aus → erneut gesendet", home.log[1]["text"])
        self.assertIn("Streifen zeigt an statt aus → reagiert nicht", home.log[-1]["text"])
        self.assertTrue(home.engine.lights_on(home.room))

    async def test_only_the_silent_lamp_of_a_command_has_failed(self) -> None:
        home = LivingRoom(answers="error", lights=[CEILING, STRIP])
        home.room.power_switches = []
        home.powered = False
        await home.off()
        self.assertEqual(home.items(), {"Decke": "off", "Streifen": "keine Antwort"})

    async def test_power_goes_off_a_little_later(self) -> None:
        home = LivingRoom(answers="nothing")
        home.powered = False
        home.clock.call_later(8, home.async_cut)
        await home.off()
        texts = [entry["text"] for entry in home.log]
        self.assertEqual(len(texts), 3)
        self.assertIn("Streifen zeigt an statt aus → erneut gesendet", texts[1])
        self.assertIn("Streifen antwortet nicht, Vorschalt-Schalter ist aus", texts[2])
        self.assertEqual(len(home.calls), 2)
        self.assertFalse(home.engine.lights_on(home.room))

    async def test_lamp_beside_the_plug_gets_a_second_chance(self) -> None:
        """A room does not say which lamps hang on the plug: this one has power."""
        home = LivingRoom(lights=[CEILING])
        home.deaf = {CEILING}
        home.cut()
        home.clock.call_later(8, home.async_hear)
        await home.off()
        self.assertEqual(home.calls, [("turn_off", [CEILING])] * 2)
        self.assertEqual(home.states.get(CEILING).state, "off")
        self.assertEqual(
            [entry["text"] for entry in home.log],
            ["Grundlicht aus", "Abgleich: Decke ist erst nach erneutem Senden aus"],
        )
        self.assertEqual(home.items(1), {"Decke": "off"})

    async def test_sign_of_life_ends_it(self) -> None:
        home = LivingRoom()
        home.cut()
        await home.off()
        self.assertFalse(home.engine._is_on(STRIP))
        home.report(STRIP, "on", brightness=200)
        self.assertTrue(home.engine._is_on(STRIP))
        self.assertFalse(home.engine._is_on(CABINET))

    async def test_sign_of_life_of_a_combined_light(self) -> None:
        """Its own state changes without the lamp. Only the two channels tell."""
        home = LivingRoom()
        home.cut()
        channels = {"warm_entity_id": "light.warm", "cold_entity_id": "light.kalt"}
        for eid in channels.values():
            home.states.set(eid, "on", brightness=100)
        home.states.set(STRIP, "on", color_temp_kelvin=3000, **channels)
        home.engine.power.unanswered([STRIP])
        home.states.set(STRIP, "on", color_temp_kelvin=3020, **channels)
        self.assertFalse(home.engine._is_on(STRIP))
        home.states.set("light.kalt", "on", brightness=90)
        self.assertTrue(home.engine._is_on(STRIP))

    async def test_power_back_by_hand_is_light_someone_wants(self) -> None:
        home = LivingRoom(answers="error")
        home.cut()
        home.ticks = []
        await home.engine.base.async_switch_off(home.room, [STRIP], "Grundlicht aus")
        await home.wait(60)
        self.assertFalse(home.engine._is_on(STRIP))
        calls = len(home.calls)
        await home.async_call("switch", "turn_on", {"entity_id": PLUG}, context=FakeContext())
        self.assertTrue(home.engine._is_on(STRIP))  # nobody knows better now
        home.report(STRIP, "on", brightness=255)
        await home.wait(300)
        await asyncio.gather(*home.ticks)
        self.assertEqual(len(home.calls), calls + 1)  # only the plug
        self.assertEqual(home.states.get(STRIP).state, "on")

    async def test_day_curve_does_not_switch_the_power_on_again(self) -> None:
        home = LivingRoom()
        home.cut()
        home.report(STRIP, "unavailable")
        home.report(CABINET, "unavailable")
        settings = home.mode.room_settings("wohnzimmer")
        for values_only, plug in ((True, "off"), (False, "on")):
            await home.engine._apply_daylight(
                home.room, [home.room], home.moment, settings,
                unrestricted=True, source="Test", values_only=values_only,
            )
            self.assertEqual(home.states.get(PLUG).state, plug)
            waiting = home.engine.delivery.pending_for_scope("wohnzimmer")
            self.assertEqual(waiting, [] if values_only else [STRIP, CABINET])
        self.assertIn(("turn_on", [CEILING]), home.calls)


if __name__ == "__main__":
    unittest.main()
