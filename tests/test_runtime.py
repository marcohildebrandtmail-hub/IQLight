"""Runtime tests: mode switches, undo, deletion and live updates (Home Assistant stubbed)."""

from __future__ import annotations

import asyncio
import unittest
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from tests._ha_stub import FakeBus, FakeEntry, load_submodule
from tests.test_rooms import Clock, FakeServices, FakeStates

load_submodule("const")
models = load_submodule("models")
room_models = load_submodule("room_models")
combined = load_submodule("combined_lights")
runtime_mod = load_submodule("runtime")
base_light = load_submodule("base_light")

LIGHT = "light.kueche"
MOTION = "binary_sensor.kueche_bewegung"


class FakeEntityRegistry:
    def __init__(self) -> None:
        self.entities: dict[str, Any] = {}

    def async_get(self, entity_id: str) -> Any:
        return self.entities.get(entity_id)

    def async_get_entity_id(self, domain: str, _platform: str, unique_id: str) -> str | None:
        return next(
            (
                eid
                for eid, entry in self.entities.items()
                if eid.startswith(f"{domain}.") and entry.unique_id == unique_id
            ),
            None,
        )

    def async_get_or_create(
        self, domain: str, platform: str, unique_id: str, *, suggested_object_id: str, **_kw: Any
    ) -> Any:
        if (eid := self.async_get_entity_id(domain, platform, unique_id)) is None:
            eid = f"{domain}.{suggested_object_id}"
            self.entities[eid] = SimpleNamespace(entity_id=eid, unique_id=unique_id, area_id=None)
        return self.entities[eid]

    def async_remove(self, entity_id: str) -> None:
        self.entities.pop(entity_id)


class FakeHass:
    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.states = FakeStates()
        self.services = FakeServices(self.states)
        self.data: dict[str, Any] = {}
        self.bus = FakeBus()
        self.config = SimpleNamespace(latitude=None, longitude=None)
        self._ent_reg = FakeEntityRegistry()
        self._dev_reg = self._area_reg = SimpleNamespace(async_get=lambda _key: None)
        self._trackers: list[tuple[set[str], Any]] = []

    def async_create_task(self, coro: Any) -> asyncio.Task[Any]:
        return self.loop.create_task(coro)

    def track(self, entity_ids: list[str], cb: Any) -> Any:
        entry = (set(entity_ids), cb)
        self._trackers.append(entry)
        return lambda: self._trackers.remove(entry)

    async def change(self, eid: str, state: str, **attrs: Any) -> None:
        old, new = self.states.set(eid, state, **attrs)
        await self.fire(eid, old, new)

    async def fire(self, eid: str, old: Any, new: Any) -> None:
        event = SimpleNamespace(data={"entity_id": eid, "old_state": old, "new_state": new})
        self.bus.fire("state_changed", event.data)
        for ids, cb in list(self._trackers):
            if eid in ids:
                cb(event)
        for _ in range(20):
            await asyncio.sleep(0)


def _mode(mode_id: str, **raw: Any) -> Any:
    return models.LightProfile.from_dict({"id": mode_id, "name": mode_id.title(), **raw})


class RuntimeCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.hass = FakeHass()
        for eid in (LIGHT, MOTION):
            self.hass.states.set(eid, "off")
        self.rt = runtime_mod.IQLightRuntime(self.hass, FakeEntry())
        await self.rt.start()
        self.cfg = self.rt.config
        self.room = await self.rt.save_room(
            {"name": "Küche", "lights": [LIGHT], "motion_sensors": [MOTION]}
        )

    async def asyncTearDown(self) -> None:
        await self.rt.stop()

    def _add_mode(self, mode_id: str, room: dict[str, Any] | None = None, **raw: Any) -> Any:
        mode = _mode(mode_id, **raw)
        if room is not None:
            mode.rooms[self.room.id] = room_models.ModeRoomSettings.from_dict(
                room, mode.room_defaults
            )
        self.cfg.profiles[mode_id] = mode
        return mode


class RuntimeTests(RuntimeCase):
    async def test_one_room_save_merges_targets_without_overwriting_other_rules(self) -> None:
        mode = self._add_mode("abend", {
            "motion_targets": {MOTION: [LIGHT]},
            "motion_scene": "scene.nacht",
            "switch_targets": {"event.kueche": "all"},
        })
        sensor = {"kind": "contact", "entity_id": "binary_sensor.tuer"}
        device = {"id": "kuehl", "name": "Kühlschrank", "triggers": [sensor]}
        new_room = {
            **self.room.to_dict(),
            "light_devices": [device], "device_targets": {"kuehl": ["light.spot"]},
            "switches": ["event.kueche"],
        }
        edits = {
            "abend": {
                "base": {"motion_targets": {MOTION: [LIGHT]}},
                "targets": {"motion_targets": {MOTION: []}, "device_targets": {"kuehl": []}},
            }
        }
        saved = await self.rt.save_room(new_room, mode_targets=edits)
        settings = mode.rooms[saved.id]
        self.assertEqual(settings.motion_scene, "scene.nacht")
        self.assertEqual(settings.switch_targets, {"event.kueche": "all"})
        self.assertEqual(settings.motion_targets, {MOTION: []})
        self.assertEqual(settings.device_targets, {"kuehl": []})
        self.assertFalse(settings.device_lights)
        self.assertEqual(saved.device_targets, {"kuehl": ["light.spot"]})
        self.assertEqual(saved.light_devices[0].to_dict(), device)

        # An older room editor has no appliance fields.
        old_client = {**saved.to_dict(), "name": "Wohnküche"}
        del old_client["light_devices"], old_client["device_targets"]
        updated = await self.rt.save_room(old_client)
        self.assertEqual(updated.light_devices, saved.light_devices)
        self.assertEqual(updated.device_targets, saved.device_targets)

    async def test_mode_editor_saves_assignments_and_behavior_without_editing_room(self) -> None:
        power, sensor = "switch.strom", "binary_sensor.vorwaermen"
        automation = "automation.licht"
        self.hass.states.set(power, "on")
        self.hass.states.set(sensor, "off")
        self.hass.states.set(automation, "on")
        room = await self.rt.save_room({
            **self.room.to_dict(),
            "motion_targets": {MOTION: [LIGHT]},
            "power_switches": [power],
            "power_rules": {power: {"off_minutes": 5}},
            "automations": {automation: ["normal"]},
        })
        await self.rt.set_enabled(True)
        previous_room = room.to_dict()
        previous_timer = self.rt.rooms.room_status(room)["power"][0]["off_at"]
        self.assertIsNotNone(previous_timer)
        evening = self._add_mode("abend")
        normal = self.cfg.profiles["normal"].to_dict()
        normal["rooms"][room.id] = {
            "motion_targets": {MOTION: []},
            "power_rules": {power: {"off_minutes": 10, "warm_sensors": [sensor]}},
            "automation_actions": {automation: "off"},
        }

        mode = await self.rt.save_profile(normal)
        settings = mode.room_settings(room.id)
        self.assertEqual(self.rt.get_room(room.id).to_dict(), previous_room)
        self.assertEqual(room.with_mode_targets(settings).motion_targets, {MOTION: []})
        self.assertEqual(room.with_mode_targets(evening.rooms.get(room.id)).motion_targets,
                         {MOTION: [LIGHT]})
        self.assertEqual(room.power_rules_for(settings)[power].off_minutes, 10)
        self.assertEqual(room.power_rules_for(evening.rooms.get(room.id))[power].off_minutes, 5)
        self.assertIn(sensor, self.rt.rooms.tracked_entities())
        new_timer = self.rt.rooms.room_status(room)["power"][0]["off_at"]
        self.assertGreater(new_timer, previous_timer + 299)
        self.assertIn(("automation", "turn_off", {"entity_id": automation}),
                      self.hass.services.calls)

    async def test_conflict_does_not_save_half_the_room(self) -> None:
        mode = self._add_mode("abend", {"motion_targets": {MOTION: [LIGHT]}})
        change = {"base": {}, "targets": {"motion_targets": {MOTION: []}}}
        before = self.cfg.to_dict()
        with self.assertRaises(runtime_mod.ConflictError):
            await self.rt.save_room(
                {**self.room.to_dict(), "name": "Anderer Name"},
                mode_targets={"normal": change, "abend": change},
            )
        self.assertEqual(self.cfg.to_dict(), before)
        await self.rt.save_room(
            self.room.to_dict(), mode_targets={"abend": change}, overwrite=True
        )
        self.assertEqual(mode.rooms[self.room.id].motion_targets, {MOTION: []})

    async def test_no_targets_cannot_turn_into_all_after_removing_the_last_lamp(self) -> None:
        device = {"id": "herd", "triggers": [{"kind": "power", "entity_id": "sensor.w"}]}
        room = await self.rt.save_room({
            **self.room.to_dict(),
            "lights": [LIGHT, "switch.licht", "light.tisch"],
            "light_devices": [device],
            "device_targets": {"herd": [LIGHT, "switch.licht"]},
        })
        mode = self._add_mode("besuch", {
            "device_targets": {"herd": [LIGHT]},
            "motion_targets": {MOTION: [LIGHT]},
            "device_lights": [{"id": "herd", "room_device": True}],
        })
        updated = await self.rt.save_room({
            **room.to_dict(), "lights": ["light.tisch"], "power_switches": ["switch.licht"]
        })
        rs = mode.rooms[room.id]
        self.assertEqual(updated.device_targets, {"herd": []})
        self.assertEqual(rs.device_targets, {"herd": []})
        self.assertEqual(rs.motion_targets, {MOTION: []})
        self.assertFalse(updated.device_rule(rs.device_lights[0], rs).usable)

    async def test_display_room_is_persistent_and_does_not_move_control(self) -> None:
        yard = await self.rt.save_room({"name": "Hof", "automation_room": True})
        self.hass.states.set(LIGHT, "on")
        before = self.rt.snapshot()["room_status"][self.room.id]["groups"]
        await self.rt.set_display_room(LIGHT, yard.id, "")
        state = self.rt.snapshot()
        self.assertEqual(state["display_rooms"], {LIGHT: yard.id})
        garage = state["room_status"][self.room.id]
        self.assertEqual(garage["groups"], before)
        self.assertEqual(garage["display_groups"], [])
        self.assertEqual(state["room_status"][yard.id]["display_lights_on"], [LIGHT])
        restored = models.Configuration.from_dict(self.cfg.to_dict())
        self.assertEqual(restored.display_rooms, {LIGHT: yard.id})
        with self.assertRaises(ValueError):
            await self.rt.set_display_room(LIGHT, "", "")
        with self.assertRaises(ValueError):
            await self.rt.set_display_room(LIGHT, "unknown", yard.id)
        await self.rt.set_display_room(LIGHT, "", yard.id)
        self.assertEqual(self.rt.snapshot()["display_rooms"], {})
        self.assertIn(LIGHT, self.room.lights)

    def test_split_wled_group_has_separate_display_but_one_control_group(self) -> None:
        led, inside = "wled_device.strip", "wled_device.inside"
        for enabled in ([], [led], [inside], [led, inside]):
            group = {"lights": [led, inside], "lights_on": enabled, "can_shorten": True,
                     "base_lights": []}
            status = {"garage": {"groups": [group]}, "yard": {"groups": []}}
            runtime_mod._display_groups(status, {led: "yard"})
            self.assertEqual(
                status["garage"]["display_lights_on"], [inside] if inside in enabled else []
            )
            self.assertEqual(status["yard"]["display_lights_on"], [led] if led in enabled else [])
            self.assertFalse(status["yard"]["display_groups"][0]["can_shorten"])
            self.assertEqual(group["lights"], [led, inside])
            self.assertEqual(group["lights_on"], enabled)

    def test_a_lamp_of_a_light_group_is_displayed_where_the_group_is(self) -> None:
        group = {"lights": ["light.spot", "light.led"], "lights_on": ["light.spot", "light.led"],
                 "base_lights": [], "can_shorten": True, "inside": {"light.spot": "light.hue"}}
        status = {"garage": {"groups": [group]}, "yard": {"groups": []}}
        runtime_mod._display_groups(status, {"light.hue": "yard"})
        self.assertEqual(status["yard"]["display_lights_on"], ["light.spot"])
        self.assertEqual(status["garage"]["display_lights_on"], ["light.led"])

    async def test_a_new_mode_ends_the_test_light(self) -> None:
        base = {"enabled": True, "always": True, "light": {"brightness_pct": 1}}
        for activate, brightness in (("keep", 200), ("light", 128)):
            self._add_mode("abend", {
                "use_global_activate": False,
                "on_activate": activate,
                "behavior": {"activate_brightness_pct": 50},
            })
            self.hass.states.set(LIGHT, "on", brightness=200)
            await self.rt.preview_room_mode(self.room.id, {"base_light": base}, base_part="light")
            self.assertEqual(self.hass.states.get(LIGHT).attributes["brightness"], 3)
            await self.rt.activate_profile("abend")
            self.assertEqual(self.hass.states.get(LIGHT).attributes["brightness"], brightness)
            self.assertFalse(self.rt.rooms.tests.running(self.room.id))

    async def test_deleting_the_active_mode_hands_its_light_to_motion(self) -> None:
        self._add_mode(
            "party",
            {"on_activate": "items", "items": [{"entity_id": LIGHT, "state": "on"}]},
        )
        await self.rt.activate_profile("party")
        self.assertTrue(self.rt.rooms.states[self.room.id].mode_on)
        await self.rt.delete_profile("party")
        self.assertEqual(self.rt.active_profile_id, "normal")
        self.assertNotIn("party", self.cfg.profiles)
        rs = self.rt.rooms.states[self.room.id]
        self.assertFalse(rs.mode_on)
        self.assertTrue(rs.auto_on)
        self.assertIsNotNone(rs.off_at)

    async def test_free_design_can_be_deleted_but_the_default_mode_cannot(self) -> None:
        self.assertIn("free_design", self.cfg.profiles)
        await self.rt.activate_profile("free_design")
        await self.rt.delete_profile("free_design")
        self.assertEqual(self.rt.active_profile_id, "normal")
        await self.rt.store.async_load()
        self.assertNotIn("free_design", self.rt.config.profiles)
        with self.assertRaises(ValueError):
            await self.rt.activate_profile("free_design")
        with self.assertRaises(ValueError):
            await self.rt.delete_profile("normal")

    async def test_a_new_mode_never_gets_the_id_of_the_deleted_free_design(self) -> None:
        await self.rt.delete_profile("free_design")
        item = {"entity_id": LIGHT, "state": "on"}
        saved = await self.rt.save_profile({"name": "Free Design", "items": [item]})
        self.assertEqual((saved.id, len(saved.items)), ("free_design_2", 1))

    async def test_modes_keep_their_sorted_order(self) -> None:
        def order() -> list[str]:
            return [p["id"] for p in self.rt.snapshot()["profiles"]]

        before = order()
        stale = self.cfg.profiles["silvester"].to_dict()
        wanted = ["silvester", *[pid for pid in before if pid != "silvester"]]
        await self.rt.reorder_profiles(wanted, before)
        self.assertEqual(order(), wanted)
        # Saving an editor that was opened before sorting must not undo it.
        await self.rt.save_profile({**stale, "description": "Neu"})
        self.assertEqual(self.cfg.profiles["silvester"].description, "Neu")
        self.assertEqual(order(), wanted)
        # New modes line up at the end, however many there are.
        added = [(await self.rt.save_profile({"name": f"Eigener {n}"})).id for n in range(5)]
        added.append((await self.rt.duplicate_profile("silvester")).id)
        self.assertEqual(order(), [*wanted, *added])
        with self.assertRaises(ValueError):  # sorted from an outdated list
            await self.rt.reorder_profiles(before, before)
        with self.assertRaises(ValueError):  # a mode is missing
            await self.rt.reorder_profiles(wanted, order())
        await self.rt.store.async_load()
        self.assertEqual(order(), [*wanted, *added])

    async def test_saving_a_room_keeps_its_sorted_position(self) -> None:
        stale = self.room.to_dict()
        flur = await self.rt.save_room({"name": "Flur"})
        await self.rt.reorder_rooms([flur.id, self.room.id], [self.room.id, flur.id])
        await self.rt.save_room({**stale, "name": "Essküche"})
        self.assertEqual([r.id for r in self.cfg.ordered_rooms()], [flur.id, self.room.id])

    async def test_auto_reset_needs_a_real_change(self) -> None:
        self._add_mode("besuch", auto_reset_entity="sun.sun", auto_reset_state="above_horizon")
        self.hass.states.set("sun.sun", "above_horizon")
        await self.rt.activate_profile("besuch")
        await self.hass.change("sun.sun", "above_horizon", elevation=12)
        self.assertEqual(self.rt.active_profile_id, "besuch")
        await self.hass.change("sun.sun", "unavailable")
        await self.hass.change("sun.sun", "above_horizon")
        self.assertEqual(self.rt.active_profile_id, "besuch")
        await self.hass.change("sun.sun", "below_horizon")
        await self.hass.change("sun.sun", "above_horizon")
        self.assertEqual(self.rt.active_profile_id, "normal")

    async def test_undo_returns_a_corrected_light_to_its_old_brightness(self) -> None:
        self.cfg.light_calibrations[LIGHT] = combined.LightCalibration(
            kelvin_offset=-300, brightness_scale=50
        )
        self.hass.states.set(
            LIGHT, "on", brightness=100, color_mode="color_temp", color_temp_kelvin=3000
        )
        self._add_mode("aus", {"on_activate": "off"})
        await self.rt.activate_profile("aus")
        self.hass.services.calls.clear()
        await self.rt.restore_previous()
        data = next(d for dom, s, d in self.hass.services.calls if (dom, s) == ("light", "turn_on"))
        self.assertEqual((data["brightness"], data["color_temp_kelvin"]), (100, 3000))

    async def test_undo_covers_the_global_start_light(self) -> None:
        for action, state in (("off", "on"), ("light", "off")):
            with self.subTest(action=action):
                self.hass.states.set(LIGHT, state)
                self._add_mode("alarm", room_defaults={"activate_action": action})
                await self.rt.activate_profile("alarm")
                self.assertNotEqual(self.hass.states.get(LIGHT).state, state)
                await self.rt.restore_previous()
                self.assertEqual(self.hass.states.get(LIGHT).state, state)

    async def test_undo_without_backup_goes_to_normal(self) -> None:
        self._add_mode("leer")
        await self.rt.activate_profile("leer")
        self.rt.store.last_undo = models.UndoSnapshot(
            captured_at=0.0, previous_profile_id="normal", target_profile_id="leer", items=[]
        )
        await self.rt.reset_normal(restore_previous=True)
        self.assertEqual(self.rt.active_profile_id, "normal")

    async def test_mode_corrects_only_the_light_that_missed_its_calibrated_target(self) -> None:
        clock = Clock()
        self.rt.target_check._now = clock.now
        self.rt.target_check._call_later = clock.call_later
        other = "light.flur"
        self.hass.states.set(other, "off")
        self.cfg.light_calibrations[LIGHT] = combined.LightCalibration(brightness_scale=50)
        self._add_mode("party", items=[
            {"entity_id": LIGHT, "state": "on", "brightness": 200},
            {"entity_id": other, "state": "on", "brightness": 200},
        ], repeat_count=3, repeat_delay_seconds=1)

        await self.rt.activate_profile("party")
        self.hass.states.set(LIGHT, "on", brightness=200)
        for _ in range(25):
            await clock.advance(1)
        sent = [(d["entity_id"], d["brightness"])
                for dom, _s, d in self.hass.services.calls if dom == "light"]
        self.assertCountEqual(sent, [(LIGHT, 100), (other, 200), ([LIGHT], 100)])

    async def test_capture_keeps_look_and_lock_of_an_existing_mode(self) -> None:
        self._add_mode("kino", icon="mdi:movie", color="#112233", lock_automations=False)
        self.hass.states.set(LIGHT, "on")
        saved = await self.rt.capture_profile(name="Kino", profile_id="kino", entities=[LIGHT])
        self.assertEqual((saved.icon, saved.color), ("mdi:movie", "#112233"))
        self.assertFalse(saved.lock_automations)
        new = await self.rt.capture_profile(name="Neu", entities=[LIGHT])
        self.assertTrue(new.lock_automations)

    async def test_mode_names_are_unique(self) -> None:
        party = await self.rt.save_profile({"name": "Party"})
        for name in ("party", " Party "):
            with self.assertRaisesRegex(ValueError, "schon einen Modus „Party“"):
                await self.rt.save_profile({"name": name})
        with self.assertRaises(ValueError):
            await self.rt.capture_profile(name="PARTY", entities=[LIGHT])
        await self.rt.save_profile({**party.to_dict(), "name": "PARTY"})
        copies = [(await self.rt.duplicate_profile(party.id)).name for _ in range(3)]
        self.assertEqual(copies, ["PARTY (Kopie)", "PARTY (Kopie 2)", "PARTY (Kopie 3)"])
        # Two modes that already have the same name can still be edited.
        self._add_mode("alt", name="PARTY")
        await self.rt.save_profile({**self.cfg.profiles["alt"].to_dict(), "description": "x"})
        self.assertEqual(self.cfg.profiles["alt"].description, "x")

    async def test_undo_covers_every_lamp_of_a_very_large_mode(self) -> None:
        lamps = [f"light.l{n}" for n in range(300)]
        for lamp in lamps:
            self.hass.states.set(lamp, "off")
        self._add_mode("gross", items=[{"entity_id": lamp, "state": "on"} for lamp in lamps])
        await self.rt.activate_profile("gross")
        self.assertEqual(len(self.rt.store.last_undo.items), 300)

    async def test_editing_room_lights_keeps_the_running_light_timed(self) -> None:
        await self.hass.change(MOTION, "on")
        await self.hass.change(MOTION, "off")
        self.assertTrue(self.rt.rooms.states[self.room.id].auto_on)
        self.hass.states.set("light.neu", "off")
        await self.rt.save_room({**self.room.to_dict(), "lights": [LIGHT, "light.neu"]})
        rs = self.rt.rooms.states[self.room.id]
        self.assertTrue(rs.auto_on)
        self.assertIsNotNone(rs.off_at)

    async def test_adding_an_appliance_does_not_restart_the_motion_timer(self) -> None:
        await self.hass.change(MOTION, "on")
        await self.hass.change(MOTION, "off")
        before = self.rt.rooms.states[self.room.id]
        timer, deadline = before.off_cancel, before.off_at
        self.assertIsNotNone(timer)
        door = "binary_sensor.kuhlschrank"
        device = {"id": "kuehl", "triggers": [{"kind": "contact", "entity_id": door}]}
        await self.rt.save_room(
            {
                **self.room.to_dict(),
                "light_devices": [device],
                "device_targets": {"kuehl": [LIGHT]},
            },
            mode_targets={"normal": {"base": {}, "targets": {"device_targets": {"kuehl": []}}}},
        )
        after = self.rt.rooms.states[self.room.id]
        self.assertTrue(after.auto_on)
        self.assertIs(after.off_cancel, timer)
        self.assertEqual(after.off_at, deadline)
        self.assertNotIn(door, self.rt.rooms.tracked_entities())

    async def test_shortened_off_timer_is_shown_and_logged_once(self) -> None:
        await self.hass.change(MOTION, "on")
        await self.hass.change(MOTION, "off")
        pushes = []
        self.rt.subscribe(lambda: pushes.append(1))
        self.rt.shorten_off_timer(self.room.id, LIGHT)
        self.assertTrue(pushes)
        self.rt.shorten_off_timer(self.room.id, LIGHT)
        entries = self.rt.query_log(room_id=self.room.id)["entries"]
        texts = [e["text"] for e in entries if e["source"] == "manual"]
        self.assertEqual(texts, ["Timer auf 5 s verkürzt"])
        with self.assertRaises(ValueError):
            self.rt.shorten_off_timer("gibtsnicht", LIGHT)

    async def test_light_switched_from_outside_updates_the_live_view(self) -> None:
        pushes = []
        self.rt.subscribe(lambda: pushes.append(1))
        await self.hass.change(LIGHT, "on", brightness=10)
        await self.hass.change(LIGHT, "on", brightness=20)
        self.assertEqual(pushes, [])
        await asyncio.sleep(runtime_mod.LIGHT_PUBLISH_DELAY + 0.05)
        self.assertEqual(pushes, [1])

    async def test_publish_dispatches_companion_signal_and_group_inputs(self) -> None:
        self.hass._signals = []
        self.hass.data = {"frontend_panels": {"iqhome": object(), "iqalarm": object()}}
        self.rt.publish()
        self.assertEqual(self.hass._signals, ["iqlight_update"])
        snap = self.rt.snapshot()
        self.assertEqual(snap["companion_paths"], {"iqhome": "/iqhome", "iqalarm": "/iqalarm"})
        groups = snap["room_status"][self.room.id]["groups"]
        self.assertEqual(groups[0]["motion_sensors"], [MOTION])
        self.assertEqual(groups[0]["switches"], list(self.room.switches))

    async def test_natural_light_scene_follows_with_every_switch_off(self) -> None:
        self.cfg.settings.enabled = False
        self.cfg.daylight = runtime_mod.DaylightPlan.from_dict(
            {"phases": [{"name": "Immer", "brightness_pct": 40, "kelvin": 3000}]}
        )
        await self.rt.natural_light(self.room.id)
        sent = [d for dom, _s, d in self.hass.services.calls if dom == "light"]
        self.assertEqual((sent[0]["brightness"], sent[0]["transition"]), (102, 1.0))
        self.rt.rooms.states[self.room.id].scene_settled_at = 0
        self.hass.services.calls.clear()
        await self.rt.save_daylight(
            {"phases": [{"name": "Immer", "brightness_pct": 60, "kelvin": 3000}]}
        )
        for _ in range(20):
            await asyncio.sleep(0)
        sent = [d["brightness"] for dom, _s, d in self.hass.services.calls if dom == "light"]
        self.assertEqual(sent, [153])
        with self.assertRaises(ValueError):
            await self.rt.natural_light("gibt_es_nicht")

    async def test_apply_immediately_variant_tracks_and_switches_live_on_profile_save(self) -> None:
        self.hass.states.set("switch.spiegel", "off")
        self.hass.states.set("scene.kuhl", "scening", entity_id=[LIGHT])
        normal = self.cfg.profiles["normal"].to_dict()
        normal["rooms"] = {
            self.room.id: {
                "use_global_motion": False,
                "variants": [
                    {
                        "name": "Spiegel",
                        "conditions": [{"entity_id": "switch.spiegel", "state": "on"}],
                        "light_mode": "scene",
                        "scene": "scene.kuhl",
                        "apply_immediately": True,
                    }
                ],
            }
        }
        await self.rt.save_profile(normal)
        self.assertIn("switch.spiegel", self.rt.rooms.tracked_entities())
        self.hass.services.calls.clear()
        await self.hass.change("switch.spiegel", "on")
        self.assertEqual(
            [c for c in self.hass.services.calls if c[0] == "scene"],
            [("scene", "turn_on", {"entity_id": "scene.kuhl"})],
        )


class BaseLightRuntimeTests(RuntimeCase):
    """Grundlicht with the real triggers: saving rules, minutes, conditions, undo, restart."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.clock = datetime(2026, 12, 23, 20)
        self._use_clock(self.rt)
        self.hass.states.set("input_boolean.zuhause", "on")

    def _use_clock(self, rt: Any) -> None:
        rt.rooms.base.get_day = lambda: base_light.DayClock(self.clock, 8 * 60, 17 * 60)

    async def _save_rules(self, **base: Any) -> None:
        normal = self.cfg.profiles["normal"].to_dict()
        rules = {"enabled": True, "light": {"brightness_pct": 20}, **base}
        normal["rooms"] = {self.room.id: {"base_light": rules}}
        await self.rt.save_profile(normal)
        await self._settle()

    async def _settle(self) -> None:
        for _ in range(20):
            await asyncio.sleep(0)

    def _light(self) -> tuple[str, int | None]:
        state = self.hass.states.get(LIGHT)
        return state.state, state.attributes.get("brightness")

    async def test_saving_the_rules_switches_it_on_at_once(self) -> None:
        await self._save_rules()
        self.assertEqual(self._light(), ("on", 51))
        entries = self.rt.query_log(source="base")["entries"]
        self.assertEqual(len(entries), 1)
        self.assertIn("Grundlicht an → 20 %", str(entries[0]))
        self.assertEqual(self.rt.snapshot()["room_status"][self.room.id]["base"]["state"], "on")

    async def test_goes_off_with_the_minute_and_with_a_condition(self) -> None:
        await self._save_rules(
            conditions=[{"entity_id": "input_boolean.zuhause", "state": "on"}]
        )
        await self.hass.change("input_boolean.zuhause", "off")
        self.assertEqual(self._light()[0], "off")
        await self.hass.change("input_boolean.zuhause", "on")
        self.assertEqual(self._light()[0], "on")
        self.clock = datetime(2026, 12, 24, 8)
        self.rt._on_minute(self.clock)
        await self._settle()
        self.assertEqual(self._light()[0], "off")

    async def test_undo_brings_it_back(self) -> None:
        await self._save_rules()
        self._add_mode("ruhe", {"on_activate": "keep"})
        await self.rt.activate_profile("ruhe")
        self.assertEqual(self._light()[0], "off")
        await self.rt.restore_previous()
        self.assertEqual(self._light(), ("on", 51))
        await self._settle()
        status = self.rt.snapshot()["room_status"][self.room.id]
        self.assertEqual(status["groups"][0]["source"], "base")

    async def test_a_restart_does_not_switch_it_on_again(self) -> None:
        await self._save_rules()
        await self.rt.switch_all_lights(False)
        await self.rt.stop()
        again = runtime_mod.IQLightRuntime(self.hass, FakeEntry())
        again.store._store.data = self.rt.store._store.data
        again._base_store.data = self.rt._base_store.data
        self.assertEqual(again._base_store.data, {self.room.id: "2026-12-23"})
        self._use_clock(again)
        await again.start()
        await self._settle()
        self.assertEqual(self._light()[0], "off")
        await again.stop()

    async def test_room_switch(self) -> None:
        await self._save_rules()
        await self.rt.set_enabled(False)
        self.hass.states.set(LIGHT, "off")
        await self.rt.set_room_enabled(self.room.id, True)
        await self._settle()
        self.assertEqual(self._light(), ("on", 51))


if __name__ == "__main__":
    unittest.main()
