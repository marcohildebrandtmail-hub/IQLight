"""Unit tests for IQLight's event-driven SmartDelivery engine."""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from tests._ha_stub import load_submodule

load_submodule("const")
load_submodule("room_models")
combined_mod = load_submodule("combined_lights")
models = load_submodule("models")
load_submodule("engine")
delivery_mod = load_submodule("delivery")
activity_log = load_submodule("activity_log")

from homeassistant.core import State as FakeState  # noqa: E402


class FakeStates:
    def __init__(self) -> None:
        self._map: dict[str, FakeState] = {}

    def get(self, eid: str) -> FakeState | None:
        return self._map.get(eid)

    def set(self, eid: str, state: str, **attrs: Any) -> tuple[FakeState | None, FakeState]:
        old = self._map.get(eid)
        new = FakeState(eid, state, attrs)
        self._map[eid] = new
        return old, new


class FakeServices:
    def __init__(self, states: FakeStates, *, auto_apply: bool = True) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self._states = states
        self._auto_apply = auto_apply

    async def async_call(
        self, domain: str, service: str, data: dict[str, Any], blocking: bool = False
    ) -> None:
        self.calls.append((domain, service, dict(data)))
        if not self._auto_apply:
            return
        if domain == "switch" and service in ("turn_on", "turn_off"):
            ids = data["entity_id"]
            for eid in ids if isinstance(ids, list) else [ids]:
                self._states.set(eid, "on" if service == "turn_on" else "off")
        elif domain == "light" and service == "turn_on":
            ids = data["entity_id"]
            for eid in ids if isinstance(ids, list) else [ids]:
                attrs = dict(data)
                attrs.pop("entity_id", None)
                self._states.set(eid, "on", **attrs)
        elif domain == "light" and service == "turn_off":
            ids = data["entity_id"]
            for eid in ids if isinstance(ids, list) else [ids]:
                self._states.set(eid, "off")
        elif domain in ("select", "input_select") and service == "select_option":
            self._states.set(data["entity_id"], str(data["option"]))


class FakeHass:
    def __init__(self, *, auto_apply: bool = True) -> None:
        self.states = FakeStates()
        self.services = FakeServices(self.states, auto_apply=auto_apply)


class Clock:
    def __init__(self) -> None:
        self.t = 100.0
        self.timers: list[list[Any]] = []

    def now(self) -> float:
        return self.t

    def call_later(self, delay, factory):
        timer = [self.t + delay, factory, False]
        self.timers.append(timer)

        def _cancel() -> None:
            timer[2] = True

        return _cancel

    async def advance(self, seconds: float) -> None:
        target = self.t + seconds
        while True:
            due = [tm for tm in self.timers if not tm[2] and tm[0] <= target]
            if not due:
                break
            due.sort(key=lambda tm: tm[0])
            tm = due[0]
            tm[2] = True
            self.t = tm[0]
            await tm[1]()
        self.t = target


class DeliveryHarness:
    def __init__(
        self,
        *,
        auto_apply: bool = True,
        calibrations: dict[str, Any] | None = None,
    ) -> None:
        self.hass = FakeHass(auto_apply=auto_apply)
        self.clock = Clock()
        self.notes: list[tuple[str, str]] = []
        self.watched: list[str] = []
        self._watchers: list[tuple[set[str], Any]] = []
        self.calibrations: dict[str, Any] = calibrations or {}
        self.delivery = delivery_mod.SmartDelivery(
            self.hass,
            now=self.clock.now,
            call_later=self.clock.call_later,
            track_state=self._track_state,
            on_note=lambda scope, text: self.notes.append((scope, text)),
            get_calibrations=lambda: self.calibrations,
        )

    def _track_state(self, entity_ids, cb):
        entry = (set(entity_ids), cb)
        self._watchers.append(entry)
        self.watched = sorted(entity_ids)

        def _unsub() -> None:
            if entry in self._watchers:
                self._watchers.remove(entry)

        return _unsub

    async def change(self, eid: str, state: str, **attrs: Any) -> None:
        old, new = self.hass.states.set(eid, state, **attrs)
        for watch_set, cb in list(self._watchers):
            if eid in watch_set:
                await cb(eid, old, new)


def run(coro):
    return asyncio.run(coro)


class SmartDeliveryTests(unittest.TestCase):
    def test_immediate_online_plus_event_driven_offline_delivery(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("switch.plug_wled", "off", friendly_name="WLED Plug")
        h.hass.states.set("light.hue_online", "off", friendly_name="Hue Decke")
        h.hass.states.set("light.wled_boot", "unavailable", friendly_name="WLED Fitnessraum")
        h.hass.states.set(
            "select.wled_preset", "unavailable", friendly_name="WLED Preset"
        )
        items = [
            models.ProfileItem(entity_id="light.hue_online", state="on", brightness=200),
            models.ProfileItem(entity_id="light.wled_boot", state="on", brightness=150),
            models.ProfileItem(
                entity_id="select.wled_preset", state="option", option="Party"
            ),
        ]

        async def go():
            res = await h.delivery.deliver_items(
                "fitnessraum",
                items,
                power_switches=["switch.plug_wled"],
                transition=0.0,
            )
            # Online devices and power switch fire immediately (0 ms), offline queued cleanly.
            self.assertEqual(res.applied, 2)
            self.assertEqual(res.errors, [])
            self.assertEqual(
                h.hass.services.calls,
                [
                    ("switch", "turn_on", {"entity_id": ["switch.plug_wled"]}),
                    ("light", "turn_on", {"entity_id": "light.hue_online", "brightness": 200}),
                ],
            )
            self.assertEqual(
                h.delivery.pending_for_scope("fitnessraum"),
                ["light.wled_boot", "select.wled_preset"],
            )
            self.assertTrue(any("Warte auf Gerät" in n for _, n in h.notes))
            h.hass.services.calls.clear()

            # WLED comes online after 3.4s -> delivered immediately without polling delay.
            h.clock.t += 3.4
            await h.change("light.wled_boot", "off", friendly_name="WLED Fitnessraum")
            self.assertEqual(
                h.hass.services.calls,
                [("light", "turn_on", {"entity_id": "light.wled_boot", "brightness": 150})],
            )
            self.assertEqual(
                h.delivery.pending_for_scope("fitnessraum"), ["select.wled_preset"]
            )
            self.assertTrue(
                any("Nachgeliefert (3.4 s): WLED Fitnessraum" in n for _, n in h.notes)
            )
            h.hass.services.calls.clear()

            # Select preset comes online at 4.1s -> delivered immediately.
            h.clock.t += 0.7
            await h.change("select.wled_preset", "Default", friendly_name="WLED Preset")
            self.assertEqual(
                h.hass.services.calls,
                [
                    (
                        "select",
                        "select_option",
                        {"entity_id": "select.wled_preset", "option": "Party"},
                    )
                ],
            )
            self.assertEqual(h.delivery.pending_for_scope("fitnessraum"), [])
            self.assertTrue(
                any("Nachgeliefert (4.1 s): WLED Preset" in n for _, n in h.notes)
            )

        run(go())

    def test_last_write_wins_cancels_pending_prevents_ghost_light(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("light.wled_boot", "unavailable", friendly_name="WLED")
        items = [models.ProfileItem(entity_id="light.wled_boot", state="on", brightness=120)]

        async def go():
            await h.delivery.deliver_items("flur", items, transition=0.0)
            self.assertEqual(h.delivery.pending_for_scope("flur"), ["light.wled_boot"])

            # Cancel (e.g. room switched off / new mode) before device boots.
            h.delivery.cancel_scope("flur")
            self.assertEqual(h.delivery.pending_for_scope("flur"), [])

            # Device comes online later -> ZERO ghost-light calls.
            await h.change("light.wled_boot", "off", friendly_name="WLED")
            await h.clock.advance(120.0)
            self.assertEqual(h.hass.services.calls, [])

        run(go())

    def test_self_verify_corrects_boot_default_and_stops_when_matched(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("light.wled_boot", "unavailable", friendly_name="WLED Strip")
        h.hass.states.set("select.wled_preset", "unavailable", friendly_name="WLED Preset")
        items = [
            models.ProfileItem(entity_id="light.wled_boot", state="on", brightness=180),
            models.ProfileItem(
                entity_id="select.wled_preset", state="option", option="Party"
            ),
        ]

        async def go():
            await h.delivery.deliver_items("kuche", items, transition=0.0)
            await h.change("light.wled_boot", "off", friendly_name="WLED Strip")
            await h.change("select.wled_preset", "Default", friendly_name="WLED Preset")
            h.hass.services.calls.clear()

            # Simulate cold-boot reset to wrong brightness & preset before verify runs.
            h.hass.states.set(
                "light.wled_boot", "on", brightness=40, friendly_name="WLED Strip"
            )
            h.hass.states.set(
                "select.wled_preset", "Default", friendly_name="WLED Preset"
            )

            await h.clock.advance(2.0)
            self.assertIn(
                ("light", "turn_on", {"entity_id": "light.wled_boot", "brightness": 180}),
                h.hass.services.calls,
            )
            self.assertIn(
                (
                    "select",
                    "select_option",
                    {"entity_id": "select.wled_preset", "option": "Party"},
                ),
                h.hass.services.calls,
            )
            self.assertTrue(any("Soll-Zustand nachgezogen" in n for _, n in h.notes))
            h.hass.services.calls.clear()

            # Now state matches target -> further verify/expiry produces zero extra calls.
            await h.clock.advance(70.0)
            self.assertEqual(h.hass.services.calls, [])

        run(go())

    def test_starting_a_mode_does_not_replay_a_scene_when_one_lamp_comes_online(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("light.online", "on")
        h.hass.states.set("light.offline", "unavailable")
        h.hass.states.set("scene.party", "unknown", entity_id=["light.online", "light.offline"])
        log = activity_log.ActivityLog(now=h.clock.now)

        async def go():
            with log.action("mode", mode="Party"):
                await h.delivery.deliver_scene("wohnzimmer", "scene.party")
            await h.change("light.offline", "off")
            await h.clock.advance(60)
            self.assertEqual(h.hass.services.calls, [
                ("scene", "turn_on", {"entity_id": "scene.party"}),
            ])

        run(go())

    def test_scene_delivery_reapplies_on_offline_device_and_expires_dead_device(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("light.online", "off", friendly_name="Online Spot")
        h.hass.states.set("light.booting", "unavailable", friendly_name="Boot Lampe")
        h.hass.states.set("light.spielturm", "unavailable", friendly_name="Spielturm")
        h.hass.states.set(
            "scene.draussen",
            "2026-12-20",
            entity_id=["light.online", "light.booting", "light.spielturm"],
        )

        async def go():
            res = await h.delivery.deliver_scene("terrasse", "scene.draussen")
            self.assertEqual(res.applied, 1)
            self.assertEqual(
                h.hass.services.calls, [("scene", "turn_on", {"entity_id": "scene.draussen"})]
            )
            self.assertEqual(
                h.delivery.pending_for_scope("terrasse"),
                ["light.booting", "light.spielturm"],
            )
            h.hass.services.calls.clear()

            # Booting lamp appears after 2.5s -> scene re-triggers immediately.
            h.clock.t += 2.5
            await h.change("light.booting", "off", friendly_name="Boot Lampe")
            self.assertEqual(
                h.hass.services.calls, [("scene", "turn_on", {"entity_id": "scene.draussen"})]
            )
            self.assertEqual(h.delivery.pending_for_scope("terrasse"), ["light.spielturm"])
            h.hass.services.calls.clear()

            # Dead device expires cleanly at 60s and unsubscribes watcher.
            await h.clock.advance(60.0)
            self.assertEqual(h.delivery.pending_for_scope("terrasse"), [])
            self.assertEqual(h._watchers, [])
            self.assertTrue(
                any("Nicht erreichbar (übersprungen): Spielturm" in n for _, n in h.notes)
            )
            # Coming online after expiry does not fire a late command.
            await h.change("light.spielturm", "off", friendly_name="Spielturm")
            self.assertFalse(
                any(c[0] == "scene" for c in h.hass.services.calls)
            )

        run(go())

    def test_scene_that_cannot_be_sent_is_reported_and_forgotten(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("light.boot", "unavailable")
        h.hass.states.set("switch.relais", "unavailable")
        h.hass.states.set("scene.abend", "x", entity_id=["light.boot"])
        send = h.hass.services.async_call

        async def broken(domain: str, *args: Any, **kwargs: Any) -> None:
            if domain == "scene":
                raise RuntimeError("Funkstille")
            await send(domain, *args, **kwargs)

        h.hass.services.async_call = broken
        res = run(
            h.delivery.deliver_scene(
                "flur", "scene.abend", accompanying_relays=["switch.relais", "switch.fehlt"]
            )
        )
        self.assertEqual(
            res.errors, ["Entität nicht gefunden: switch.fehlt", "scene.turn_on: Funkstille"]
        )
        self.assertEqual(h.delivery.pending_for_scope("flur"), [])

    def test_relay_that_does_not_switch_is_reported(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("switch.strom", "off")
        h.hass.states.set("light.a", "off")

        async def broken(*_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("Funkstille")

        h.hass.services.async_call = broken
        items = [
            models.ProfileItem(entity_id="light.a", brightness=100),
            models.ProfileItem(entity_id="light.fehlt"),
        ]
        res = run(h.delivery.deliver_items("flur", items, power_switches=["switch.strom"]))
        self.assertEqual(
            res.errors,
            [
                "switch.turn_on: Funkstille",
                "Entität nicht gefunden: light.fehlt",
                "light.a: Funkstille",
            ],
        )

    def test_gentle_wakeup_calls_update_entity_only_for_still_offline(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("switch.badspiegel", "off")
        h.hass.states.set("light.badspiegel", "unavailable", friendly_name="Badspiegel")
        items = [models.ProfileItem(entity_id="light.badspiegel", state="on")]

        async def go():
            await h.delivery.deliver_items(
                "elternbad", items, power_switches=["switch.badspiegel"], transition=0.0
            )
            h.hass.services.calls.clear()

            # At 4s device is still unavailable -> update_entity nudge fired.
            await h.clock.advance(4.1)
            self.assertEqual(
                h.hass.services.calls,
                [("homeassistant", "update_entity", {"entity_id": ["light.badspiegel"]})],
            )
            h.hass.services.calls.clear()

            # Device wakes up at 5s -> delivered and second wake-up (10s) does nothing.
            await h.change("light.badspiegel", "off", friendly_name="Badspiegel")
            h.hass.services.calls.clear()
            await h.clock.advance(10.0)
            self.assertFalse(
                any(c[:2] == ("homeassistant", "update_entity") for c in h.hass.services.calls)
            )

        run(go())

    def test_stale_off_behind_power_switch_scene_verify(self) -> None:
        h = DeliveryHarness(auto_apply=True)
        h.hass.states.set("switch.pergola", "off")
        h.hass.states.set("light.pergola_licht", "off", friendly_name="Pergola Licht")

        async def go():
            await h.delivery.deliver_scene(
                "terrasse",
                "scene.terrasse_hell",
                watch_candidates=["light.pergola_licht"],
                power_switches=["switch.pergola"],
            )
            self.assertEqual(
                h.hass.services.calls,
                [
                    ("switch", "turn_on", {"entity_id": ["switch.pergola"]}),
                    ("scene", "turn_on", {"entity_id": "scene.terrasse_hell"}),
                ],
            )
            h.hass.services.calls.clear()

            # Lamp stayed stale 'off' at 2.5s -> scene re-fires once.
            await h.clock.advance(3.0)
            self.assertEqual(
                h.hass.services.calls,
                [("scene", "turn_on", {"entity_id": "scene.terrasse_hell"})],
            )
            self.assertTrue(
                any("Szene nachgezogen (nach Vorschalt-Schalter)" in n for _, n in h.notes)
            )

        run(go())

    def test_calibration_applies_on_send_and_verify_skips_combined_lights(self) -> None:
        cals = {
            "light.hue_decke": combined_mod.LightCalibration(
                kelvin_offset=-400, brightness_scale=75
            ),
            "light.iqlight_ap": combined_mod.LightCalibration(
                kelvin_offset=600, brightness_scale=50
            ),
        }
        h = DeliveryHarness(auto_apply=False, calibrations=cals)
        h.hass.states.set("switch.power", "off")
        h.hass.states.set("light.hue_decke", "off", friendly_name="Hue Decke")
        h.hass.states.set(
            "light.iqlight_ap",
            "off",
            friendly_name="Arbeitsplatte",
            iqlight_combined_id="arbeitsplatte",
        )
        items = [
            models.ProfileItem(
                entity_id="light.hue_decke",
                state="on",
                brightness=200,
                color_temp_kelvin=5000,
            ),
            models.ProfileItem(
                entity_id="light.iqlight_ap",
                state="on",
                brightness=200,
                color_temp_kelvin=5000,
            ),
        ]

        async def go():
            await h.delivery.deliver_items(
                "kuche", items, power_switches=["switch.power"], transition=0.0
            )
            # Regular light gets calibrated: 200 * 0.75 = 150, 5000 - 400 = 4600 K
            self.assertIn(
                (
                    "light",
                    "turn_on",
                    {
                        "entity_id": "light.hue_decke",
                        "brightness": 150,
                        "color_temp_kelvin": 4600,
                    },
                ),
                h.hass.services.calls,
            )
            # Combined light MUST NOT be double-calibrated
            self.assertIn(
                (
                    "light",
                    "turn_on",
                    {
                        "entity_id": "light.iqlight_ap",
                        "brightness": 200,
                        "color_temp_kelvin": 5000,
                    },
                ),
                h.hass.services.calls,
            )
            h.hass.services.calls.clear()

            # Simulate live states matching the calibrated targets -> verify skips both
            h.hass.states.set("light.hue_decke", "on", brightness=150, color_temp_kelvin=4600)
            h.hass.states.set(
                "light.iqlight_ap",
                "on",
                brightness=200,
                color_temp_kelvin=5000,
                iqlight_combined_id="arbeitsplatte",
            )
            await h.clock.advance(5.0)
            self.assertEqual(h.hass.services.calls, [])

            # Simulate drift from calibrated target -> verify re-sends calibrated values
            h.hass.states.set("light.hue_decke", "on", brightness=200, color_temp_kelvin=5000)
            h.delivery.queue_room_items(
                "kuche",
                [],
                verify_items=[items[0]],
                power_switched_on=True,
                transition=0.0,
            )
            await h.clock.advance(2.0)
            self.assertIn(
                (
                    "light",
                    "turn_on",
                    {
                        "entity_id": "light.hue_decke",
                        "brightness": 150,
                        "color_temp_kelvin": 4600,
                    },
                ),
                h.hass.services.calls,
            )

        run(go())


class UnknownStateTests(unittest.TestCase):
    """`unknown` means reachable without a known value, e.g. a WLED without a preset."""

    def test_wled_preset_is_sent_while_no_preset_is_active(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("select.wled_preset", "unknown", friendly_name="WLED Preset")
        items = [models.ProfileItem(entity_id="select.wled_preset", state="option", option="Rot")]

        async def go() -> None:
            res = await h.delivery.deliver_items("mode", items, transition=0.0)
            self.assertEqual(res.applied, 1)
            self.assertEqual(h.hass.states.get("select.wled_preset").state, "Rot")
            self.assertEqual(h.delivery.pending_for_scope("mode"), [])
            await h.clock.advance(120)
            self.assertEqual(len(h.hass.services.calls), 1)
            self.assertEqual(h.notes, [])

        run(go())

    def test_wled_behind_relay_gets_its_preset_when_it_boots_without_one(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("select.wled_preset", "unavailable", friendly_name="WLED Preset")
        items = [models.ProfileItem(entity_id="select.wled_preset", state="option", option="Rot")]

        async def go() -> None:
            await h.delivery.deliver_items("mode", items, transition=0.0)
            self.assertEqual(h.delivery.pending_for_scope("mode"), ["select.wled_preset"])
            await h.change("select.wled_preset", "unknown", friendly_name="WLED Preset")
            self.assertEqual(h.hass.states.get("select.wled_preset").state, "Rot")

        run(go())

    def test_command_sent_blindly_is_checked_and_repeated(self) -> None:
        h = DeliveryHarness(auto_apply=False)
        h.hass.states.set("light.neu", "unknown")
        items = [models.ProfileItem(entity_id="light.neu", state="on", brightness=100)]

        async def go() -> None:
            await h.delivery.deliver_items("mode", items, transition=0.0)
            self.assertEqual(len(h.hass.services.calls), 1)
            await h.clock.advance(2.0)
            self.assertEqual(len(h.hass.services.calls), 2)
            h.hass.states.set("light.neu", "on", brightness=100)
            await h.clock.advance(120)
            self.assertEqual(len(h.hass.services.calls), 2)

        run(go())

    def test_newer_command_for_one_light_leaves_the_others(self) -> None:
        h = DeliveryHarness()
        for eid in ("switch.netzteil", "light.a", "light.b"):
            h.hass.states.set(eid, "off")
        items = [
            models.ProfileItem(entity_id="switch.netzteil", state="on"),
            models.ProfileItem(entity_id="light.a", state="on"),
            models.ProfileItem(entity_id="light.b", state="on"),
        ]
        original = h.hass.services.async_call

        async def call(domain: str, service: str, data: dict[str, Any], blocking: bool = False):
            await original(domain, service, data, blocking)
            if domain == "switch":
                h.delivery.cancel_items("profile", ["light.a"])

        h.hass.services.async_call = call

        async def go() -> None:
            await h.delivery.deliver_items("profile", items, transition=0.0)
            await h.clock.advance(60)
            self.assertEqual(h.hass.states.get("light.a").state, "off")
            self.assertEqual(h.hass.states.get("light.b").state, "on")

        run(go())

    def test_newer_command_stops_the_running_one(self) -> None:
        h = DeliveryHarness()
        h.hass.states.set("switch.netzteil", "off")
        h.hass.states.set("light.a", "off")
        h.hass.states.set("light.b", "unavailable")
        items = [
            models.ProfileItem(entity_id="switch.netzteil", state="on"),
            models.ProfileItem(entity_id="light.a", state="on"),
            models.ProfileItem(entity_id="light.b", state="on"),
        ]
        original = h.hass.services.async_call

        async def call(domain: str, service: str, data: dict[str, Any], blocking: bool = False):
            await original(domain, service, data, blocking)
            if domain == "switch":
                h.delivery.cancel_scope("mode")  # "off" pressed while the relay switches

        h.hass.services.async_call = call

        async def go() -> None:
            await h.delivery.deliver_items("mode", items, transition=0.0)
            self.assertEqual(h.hass.states.get("light.a").state, "off")
            self.assertEqual(h._watchers, [])
            self.assertEqual(h.delivery.pending_for_scope("mode"), [])

        run(go())


if __name__ == "__main__":
    unittest.main()
