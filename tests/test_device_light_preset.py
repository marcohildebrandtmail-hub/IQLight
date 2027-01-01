"""Gerätelicht with a WLED preset: loaded once, then the strip belongs to others."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

from tests._ha_stub import load_submodule
from tests.test_base_light import phase_moment
from tests.test_device_light import BRIGHT, GROUP, OVEN, SINK, SPOTS, STOVE, Context, Kitchen

target_check = load_submodule("target_check")
models = load_submodule("models")

device_switch = load_submodule("activity_log").async_switch

TV = "media_player.fernseher"
CONSOLE = "switch.konsole"
DEVICE = "wled_device.strip"
STRIP = "light.streifen"  # segment 0, the whole strip as long as there is only one
SECOND = "light.streifen_segment_1"
MASTER = "light.streifen_main"
PRESET = "select.streifen_preset"
PRESETS = {  # brightness, colour, segments
    "TV_AN": (200, (255, 120, 0), 1),
    "TV_Fortschritt": (90, (0, 0, 255), 2),
    "Abend": (40, (255, 60, 0), 1),
    "Spielen": (255, (0, 255, 0), 1),
}
TV_RULE: dict[str, Any] = {
    "id": "tv",
    "name": "TV",
    "triggers": [{"kind": "state", "entity_id": TV, "state": "on, playing, paused, idle"}],
    "lights": [STRIP],
    "preset": "TV_AN",
    "after": "off",
}
BASE = {
    "enabled": True,
    "start": {"type": "time", "time": "17:02"},
    "light": {"brightness_pct": 1, "kelvin": 2200},
}


class TvRoom(Kitchen):
    """The kitchen with a strip behind the TV. Unlike there, every command is checked."""

    def __init__(self, *rules: dict[str, Any], lights: list[str] | None = None, **more: Any):
        self.lit = self.gone = self.deaf = False
        self.preset: str | None = None
        self.look = (128, (255, 255, 255), 1)
        super().__init__(*(rules or (TV_RULE,)), lights=lights or [GROUP, STRIP], **more)
        self.hass._ent_reg = SimpleNamespace(
            entities={
                eid: SimpleNamespace(
                    entity_id=eid, device_id="strip", platform="wled", unique_id=unique
                )
                for eid, unique in (
                    (STRIP, "mac_0"), (SECOND, "mac_1"), (MASTER, "mac"), (PRESET, "mac_preset"),
                )
            }
        )
        for eid in (TV, CONSOLE):
            self.hass.states.set(eid, "off")
        for eid, state, attrs in self._strip_states():
            self.hass.states.set(eid, state, **attrs)
        self.sent = self.calls

    def new_engine(self) -> None:
        check = target_check.TargetCheck(
            self.hass, new_context=lambda: Context(f"iq{len(self.calls)}{self.clock.t}"),
            now=self.clock.now, call_later=self.clock.call_later,
        )
        self.check = check
        self.hass.data = {"iqlight": {"target_check": check}}
        super().new_engine()

    # ------------------------------------------------------------- the strip
    def _strip_states(self) -> list[tuple[str, str, dict[str, Any]]]:
        brightness, rgb, segments = self.look
        colours = {"supported_color_modes": ["rgb"]}
        on = {"brightness": brightness, "rgb_color": rgb, "color_mode": "rgb", **colours}
        light = ("on", on) if self.lit else ("off", colours)
        away = ("unavailable", colours)
        return [
            (STRIP, *(away if self.gone else light)),
            (SECOND, *(light if segments > 1 and not self.gone else away)),
            (MASTER, *(light if segments > 1 and not self.gone else away)),
            (
                PRESET,
                "unavailable" if self.gone else self.preset or "unknown",
                {"options": list(PRESETS)},
            ),
        ]

    async def _changed(self, lamp: str, by: Any = None) -> None:
        await self._dispatch(lamp, *self._report(lamp, by))
        self._report_group()

    async def _dispatch(self, eid: str, old: Any, new: Any) -> None:
        if old and (str(old.state), old.attributes) == (str(new.state), new.attributes):
            return
        if self.check.wants_state(eid, old, new):
            self.check.state_changed(eid, old, new)
        await self.devices.delivery.async_handle_state_change(eid, old, new)
        await self.engine.delivery.async_handle_state_change(eid, old, new)
        if self.devices.follows_lamp(eid):
            await self.devices.async_lamp_changed(eid, old, new)

    async def strip(self, lit: bool | None = None, preset: str | None = None, **more: Any) -> None:
        """Something happens to the strip, whoever did it. WLED forgets its preset with a new
        colour, but not if it is only switched off or dimmed."""
        if preset is not None:
            self.preset, self.look, self.lit = preset, PRESETS[preset], True
        if lit is not None:
            self.lit = lit
        if "brightness" in more:
            self.look = (more["brightness"], *self.look[1:])
        if "rgb" in more:
            self.look, self.preset = (self.look[0], more["rgb"], self.look[2]), None
        self.gone = more.get("gone", self.gone)
        reports = [
            (eid, *self.hass.states.set(eid, state, **attrs))
            for eid, state, attrs in self._strip_states()
        ]
        for report in reports:
            await self._dispatch(*report)

    async def _async_call(self, domain, service, data, blocking=False, context=None) -> None:
        ids = data["entity_id"]
        ids = [ids] if isinstance(ids, str) else list(ids)
        mine = [eid for eid in ids if eid in (STRIP, SECOND, MASTER, PRESET)]
        if not mine:
            await super()._async_call(domain, service, data, blocking, context)
            return
        self.calls.append((domain, service, dict(data)))
        if not self.gone and not self.deaf:
            if domain == "select":
                await self.strip(preset=data["option"])
            else:
                values = {k: data[k] for k in ("brightness",) if k in data}
                if "rgb_color" in data or "color_temp_kelvin" in data:
                    values["rgb"] = data.get("rgb_color") or (255, 200, 120)
                await self.strip(lit=service == "turn_on", **values)
        if rest := [eid for eid in ids if eid not in mine]:
            await super()._async_call(domain, service, {**data, "entity_id": rest})
            self.calls.pop()

    async def someone(self, domain: str, service: str, **data: Any) -> None:
        """An automation or the dashboard."""
        by = Context("run", parent_id="x")
        if not self.check.is_own(by):
            self.check.service_called(domain, service, data, by)
            self.devices.service_called(domain, service, data, by)
        if domain == "select":
            await self.strip(preset=data["option"])
        else:
            await self.strip(lit=service == "turn_on")

    async def bar(self) -> None:
        """Marco's automation, a few seconds after the TV."""
        await self.seconds(3)
        await self.someone("select", "select_option", entity_id=PRESET, option="TV_Fortschritt")

    async def report(self, eid: str, state: str) -> None:
        if self.devices._running_before is None:
            await self.tick()  # IQLight has started long ago
        await super().report(eid, state)

    async def minutes(self, count: int) -> None:
        for _ in range(count):
            for _ in range(12):
                await self.seconds(5)
            await self.tick()

    def strip_calls(self) -> list[Any]:
        """What IQLight has sent to the strip."""
        return [
            call[2].get("option") or call[1]
            for call in self.calls
            if call[0] != "homeassistant" and {STRIP, SECOND, MASTER, PRESET, DEVICE}.intersection(
                [ids] if isinstance(ids := call[2]["entity_id"], str) else ids
            )
        ]

    def shows(self) -> str | int | None:
        """The preset, else the brightness of the strip."""
        return (self.preset or self.look[0]) if self.lit else None


class PresetTests(unittest.IsolatedAsyncioTestCase):
    async def test_loaded_once_and_then_left_alone(self) -> None:
        """Neither motion nor Grundlicht nor the check touch the progress bar."""
        for lights in ([GROUP, STRIP], [GROUP, DEVICE], [GROUP, MASTER, STRIP]):
            for target in (STRIP, DEVICE, MASTER):
                with self.subTest(lights=lights, target=target):
                    home = TvRoom({**TV_RULE, "lights": [target]}, lights=lights, base=BASE)
                    await home.tick()
                    await home.report(TV, "on")
                    self.assertEqual(home.shows(), "TV_AN")
                    await home.bar()
                    for _ in range(3):
                        await home.minutes(2)
                        await home.motion()
                        self.assertEqual(home.light(SINK), (255, 2700))
                        await home.report(TV, "playing")
                        await home.minutes(2)
                        await home.motion(False)
                        await home.minutes(5)
                        self.assertEqual(home.light(SINK), (3, 2200))  # Grundlicht
                        await home.someone(
                            "select", "select_option", entity_id=PRESET, option="TV_Fortschritt"
                        )
                    self.assertEqual(home.strip_calls(), ["TV_AN"])
                    self.assertEqual(home.shows(), "TV_Fortschritt")
                    self.assertEqual(home.log()[0][1:], ("TV → Gerätelicht an",))

    async def test_off_at_the_end_also_with_base_light(self) -> None:
        """It stays off until motion or the wall switch wants light."""
        for bar in (False, True):
            for lights in ([GROUP, STRIP], [GROUP, DEVICE]):
                with self.subTest(bar=bar, lights=lights):
                    home = TvRoom(lights=lights, base=BASE)
                    await home.minutes(3)
                    self.assertEqual(home.shows(), 3)  # Grundlicht
                    await home.report(TV, "on")
                    if bar:
                        await home.bar()
                    await home.minutes(3)
                    home.calls.clear()
                    await home.report(TV, "off")
                    await home.seconds(2)
                    self.assertIsNone(home.shows())
                    self.assertEqual(home.log()[-1][1], "TV: fertig → Licht aus")
                    await home.minutes(10)
                    self.assertIsNone(home.shows())
                    self.assertEqual(home.strip_calls(), ["turn_off"])
                    self.assertEqual(home.light(SINK), (3, 2200))  # only the strip is dark
                    await home.motion()
                    self.assertTrue(home.lit)
                    await home.motion(False)
                    await home.minutes(3)
                    self.assertEqual(home.shows(), 3)  # and Grundlicht is back

    async def test_motion_light_is_on_when_the_tv_goes_off(self) -> None:
        """„Ausschalten“ counts also then, until the room is dark and gets light again."""
        for by_motion in (True, False):
            with self.subTest(by_motion=by_motion):
                home = TvRoom()
                await home.motion()
                await home.report(TV, "on")
                await home.minutes(1)
                await home.report(TV, "off")
                await home.seconds(2)
                await home.motion(False)
                await home.motion()  # the light is on already
                self.assertIsNone(home.shows())
                self.assertEqual(home.light(SINK), (128, 2700))
                if by_motion:
                    await home.motion(False)
                    await home.minutes(3)
                    self.assertEqual(home.all(), [None] * 3)
                    await home.motion()
                else:
                    await home.press()  # off
                    await home.press()  # on
                self.assertTrue(home.lit)

    async def test_daylight_does_not_bring_it_back(self) -> None:
        """The Tagesverlauf adjusts the light of a room, it does not switch on the strip."""
        for lights in ([GROUP, STRIP], [GROUP, DEVICE]):
            for lamp in (STRIP, OVEN):
                with self.subTest(lights=lights, lamp=lamp):
                    rule = {**TV_RULE, "lights": [lamp], "preset": "TV_AN" if lamp == STRIP else ""}
                    home = TvRoom(rule, lights=lights)
                    home.cfg.profiles["normal"].room_defaults.motion_daylight = True
                    home.set_rules(rule)
                    home.engine._get_phase = lambda: phase_moment(60, 2700)
                    await home.motion()
                    await home.report(TV, "on")
                    await home.minutes(1)
                    await home.report(TV, "off")
                    await home.seconds(2)
                    for kelvin in (3000, 3300):
                        home.engine._get_phase = lambda kelvin=kelvin: phase_moment(60, kelvin)
                        await home.engine.async_phase_changed()
                        self.assertEqual(home.light(SINK), (153, kelvin))
                        self.assertIsNone(home.light(OVEN) if lamp == OVEN else home.shows())
                    await home.motion(False)
                    await home.minutes(3)
                    await home.motion()
                    self.assertTrue(home.lit)
                    self.assertEqual(home.light(OVEN), (153, 3300))
                    home.engine._get_phase = lambda: phase_moment(30, 2200)
                    await home.engine.async_phase_changed()
                    self.assertEqual(home.look[0], 76)
                    self.assertEqual(home.light(OVEN), (76, 2200))

    async def test_back_to_the_room_light(self) -> None:
        home = TvRoom({**TV_RULE, "after": "room"}, base=BASE)
        await home.tick()
        await home.report(TV, "on")
        await home.bar()
        await home.minutes(5)  # meanwhile Grundlicht has begun
        await home.report(TV, "off")
        await home.seconds(2)
        self.assertEqual(home.shows(), 3)
        self.assertEqual(home.log()[-1][1], "TV: fertig → zurück zum Raumlicht")

    async def test_back_to_the_preset_before(self) -> None:
        home = TvRoom({**TV_RULE, "after": "before"})
        await home.strip(preset="Abend")
        await home.report(TV, "on")
        await home.bar()
        await home.minutes(5)
        await home.report(TV, "off")
        await home.seconds(2)
        self.assertEqual(home.shows(), "Abend")

    async def test_off_although_it_showed_a_preset_before(self) -> None:
        home = TvRoom()
        await home.strip(preset="Abend")
        await home.report(TV, "on")
        await home.minutes(1)
        await home.report(TV, "off")
        await home.seconds(2)
        self.assertIsNone(home.shows())

    async def test_wall_switch_leaves_the_strip_alone(self) -> None:
        home = TvRoom()
        await home.press()
        await home.report(TV, "on")
        await home.bar()
        await home.press()
        self.assertEqual(home.all(), [None] * 3)
        self.assertEqual(home.shows(), "TV_Fortschritt")
        await home.press()
        self.assertEqual(home.light(SINK), (128, 2700))
        self.assertEqual(home.strip_calls()[1:], ["TV_AN"])

    async def test_all_lights_off(self) -> None:
        home = TvRoom(base=BASE)
        await home.minutes(3)
        await home.report(TV, "on")
        await home.bar()
        await home.engine.async_switch_all(False)
        self.assertIsNone(home.shows())
        await home.minutes(5)
        self.assertIsNone(home.shows())
        self.assertEqual(home.device(), "blocked")

    async def test_switched_off_by_others(self) -> None:
        """It stays off and still belongs to the TV: no Grundlicht, no motion."""
        home = TvRoom(base=BASE)
        await home.tick()
        await home.report(TV, "on")
        await home.minutes(1)
        await home.someone("light", "turn_off", entity_id=STRIP)
        await home.motion()
        await home.minutes(5)
        self.assertIsNone(home.shows())
        await home.someone("select", "select_option", entity_id=PRESET, option="TV_Fortschritt")
        await home.minutes(5)
        self.assertEqual(home.shows(), "TV_Fortschritt")
        self.assertEqual(home.strip_calls(), ["TV_AN"])
        await home.report(TV, "off")
        await home.seconds(2)
        self.assertIsNone(home.shows())
        await home.report(TV, "on")
        self.assertEqual(home.shows(), "TV_AN")

    async def test_other_lamps_of_the_same_device(self) -> None:
        """They have no preset, so they get brightness and colour."""
        home = TvRoom({**TV_RULE, "lights": [STRIP, OVEN], "brightness_pct": 100})
        await home.report(TV, "on")
        self.assertEqual(home.shows(), "TV_AN")
        self.assertEqual(home.light(OVEN), BRIGHT)
        await home.report(TV, "off")
        await home.seconds(2)
        self.assertIsNone(home.shows())
        self.assertIsNone(home.light(OVEN))

    async def test_strip_without_a_preset(self) -> None:
        """Without a preset it is a lamp like any other."""
        home = TvRoom({**TV_RULE, "preset": None, "after": "room"})
        await home.report(TV, "on")
        self.assertEqual(home.shows(), 255)
        self.assertIsNone(home.devices.holds[STRIP].strip)

    async def test_two_devices(self) -> None:
        """The one that began last decides, and the other one gets its preset again."""
        console = {
            **TV_RULE, "id": "konsole", "name": "Konsole", "preset": "Spielen",
            "triggers": [{"kind": "state", "entity_id": CONSOLE, "state": "on"}],
        }
        home = TvRoom(TV_RULE, console)
        await home.report(TV, "on")
        await home.seconds(30)
        await home.report(CONSOLE, "on")
        self.assertEqual(home.shows(), "Spielen")
        await home.seconds(30)
        await home.report(CONSOLE, "off")
        await home.seconds(3)
        self.assertEqual(home.shows(), "TV_AN")
        await home.seconds(30)
        await home.report(CONSOLE, "on")
        await home.report(TV, "off")
        await home.seconds(30)
        self.assertEqual(home.shows(), "Spielen")
        await home.report(CONSOLE, "off")
        await home.seconds(2)
        self.assertIsNone(home.shows())

    async def test_edited_while_it_is_running(self) -> None:
        home = TvRoom()
        await home.report(TV, "on")
        await home.bar()
        home.set_rules({**TV_RULE, "name": "Fernseher", "after": "room"})
        await home.devices.async_update()
        self.assertEqual(home.shows(), "TV_Fortschritt")  # nothing about the light is new
        home.set_rules({**TV_RULE, "preset": "Abend"})
        await home.devices.async_update()
        self.assertEqual(home.shows(), "Abend")
        home.set_rules({**TV_RULE, "preset": None})
        await home.devices.async_update()
        self.assertEqual(home.shows(), 255)
        home.set_rules({**TV_RULE, "preset": None, "after": "off"})
        await home.devices.async_update()
        await home.report(TV, "off")
        await home.seconds(2)
        self.assertIsNone(home.shows())

    async def test_scene_of_the_room_with_the_strip(self) -> None:
        """A scene cannot leave it out: it gets back what it showed, not the first preset."""
        home = TvRoom()
        home.hass.states.set("scene.kino", "scening", entity_id=[STRIP, SINK])
        await home.report(TV, "on")
        await home.bar()
        await home.seconds(30)
        home.calls.clear()
        call = home.hass.services.async_call

        async def scene(domain, service, data, **kwargs) -> None:
            if domain != "scene":
                await call(domain, service, data, **kwargs)
                return
            await home.strip(lit=True, rgb=(9, 9, 9))

        home.hass.services.async_call = scene
        with home.engine.log.action("motion", room_id="kueche", room_name="Küche"):
            await device_switch(home.devices.view, "scene", "turn_on", {"entity_id": "scene.kino"})
        self.assertEqual(home.shows(), "TV_Fortschritt")
        await home.report(TV, "off")
        await home.seconds(2)
        self.assertIsNone(home.shows())

    async def test_test_button(self) -> None:
        """Ten seconds, then the light of the room, also with „Ausschalten“."""
        home = TvRoom()
        await home.strip(lit=True, rgb=(10, 20, 30), brightness=77)
        rule = home.cfg.profiles["normal"].rooms["kueche"].device_lights[0]
        self.assertEqual(await home.devices.async_test(home.room, rule), 1)
        self.assertEqual(home.shows(), "TV_AN")
        await home.seconds(11)
        await home.seconds(2)
        self.assertEqual((home.shows(), list(home.look[1])), (77, [10, 20, 30]))

    async def test_test_button_while_the_bar_is_shown(self) -> None:
        home = TvRoom()
        await home.report(TV, "on")
        await home.bar()
        rule = home.cfg.profiles["normal"].rooms["kueche"].device_lights[0]
        await home.devices.async_test(home.room, rule)
        await home.seconds(11)
        await home.minutes(1)
        self.assertEqual(home.shows(), "TV_Fortschritt")
        await home.report(TV, "off")
        await home.seconds(2)
        self.assertIsNone(home.shows())


class EndTests(unittest.IsolatedAsyncioTestCase):
    """„Ausschalten“ is meant for the end of the device."""

    async def test_mode_without_the_rule(self) -> None:
        for lit in (False, True):
            with self.subTest(lit=lit):
                home = TvRoom()
                if lit:
                    await home.press()
                await home.report(TV, "on")
                await home.minutes(1)
                home.set_rules()
                await home.devices.async_update()
                await home.seconds(2)
                self.assertEqual(home.lit, lit)
                self.assertNotEqual(home.shows(), "TV_AN")
                self.assertEqual(
                    home.log()[-1][1], "TV: Regel gilt nicht mehr → zurück zum Raumlicht"
                )

    async def test_sun_comes_up(self) -> None:
        """The light is no longer needed, that is like the end of the device."""
        base_light = load_submodule("base_light")
        home = TvRoom({**TV_RULE, "sun": "down"}, base=BASE)
        await home.minutes(3)
        await home.report(TV, "on")
        home.engine.base.get_day = lambda: base_light.DayClock(home.now(), 60, 23 * 60)
        await home.devices.async_update()
        await home.seconds(2)
        self.assertIsNone(home.shows())

    async def test_normal_lamps_can_go_off_as_well(self) -> None:
        rule = {**TV_RULE, "lights": [OVEN], "preset": None}
        for lights in ([GROUP, STRIP], [*SPOTS, STRIP]):
            with self.subTest(lights=lights):
                home = TvRoom(rule, lights=lights, base=BASE)
                await home.minutes(3)
                await home.report(TV, "on")
                self.assertEqual(home.light(OVEN), BRIGHT)
                await home.report(TV, "off")
                await home.seconds(2)
                await home.minutes(5)
                self.assertIsNone(home.light(OVEN))
                self.assertEqual(home.light(STOVE), (3, 2200))
                await home.motion()
                self.assertEqual(home.light(OVEN), (255, 2700))


class RestartTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_bar_stays(self) -> None:
        """With what IQLight has saved and also without, e.g. right after the update."""
        for saved in (True, False):
            for after in ("off", "room", "before"):
                with self.subTest(saved=saved, after=after):
                    home = TvRoom({**TV_RULE, "after": after}, base=BASE)
                    await home.report(TV, "on")
                    await home.bar()
                    await home.minutes(1)
                    if not saved:
                        home.stored = None
                    home.calls.clear()
                    await home.restart()
                    if saved:
                        home.hass.states.set(TV, "unavailable")
                    await home.minutes(1)
                    await home.report(TV, "playing")
                    await home.minutes(5)
                    self.assertEqual(home.shows(), "TV_Fortschritt")
                    self.assertEqual(home.strip_calls(), [])
                    await home.report(TV, "off")
                    await home.seconds(2)
                    await home.minutes(3)
                    dark = after == "off" or (after == "before" and saved)
                    self.assertEqual(home.shows(), None if dark else 3)

    async def test_strip_appears_after_iqlight(self) -> None:
        """WLED may start later than IQLight: then it also counts whether the strip is lit."""
        for lit in (True, False):
            for first in (PRESET, STRIP):
                with self.subTest(lit=lit, first=first):
                    home = TvRoom()
                    await home.strip(preset="TV_Fortschritt")
                    await home.strip(lit=lit)
                    for eid in (STRIP, SECOND, MASTER, PRESET):
                        del home.hass.states._map[eid]
                    home.hass.states.set(TV, "on")
                    await home.minutes(1)
                    for eid, state, attrs in sorted(
                        home._strip_states(), key=lambda item, first=first: item[0] != first
                    ):
                        _old, new = home.hass.states.set(eid, state, **attrs)
                        await home._dispatch(eid, None, new)
                    await home.minutes(5)
                    self.assertEqual(home.shows(), "TV_Fortschritt" if lit else "TV_AN")
                    self.assertEqual(home.strip_calls(), [] if lit else ["TV_AN"])

    async def test_strip_is_dark(self) -> None:
        home = TvRoom()
        home.hass.states.set(TV, "on")
        await home.tick()
        self.assertEqual(home.shows(), "TV_AN")

    async def test_next_start_of_the_device(self) -> None:
        """Only a device that was running before IQLight leaves the strip alone."""
        home = TvRoom()
        await home.strip(lit=True)
        await home.tick()
        await home.report(TV, "on")
        self.assertEqual(home.shows(), "TV_AN")

    async def test_wled_is_reloaded(self) -> None:
        home = TvRoom(base=BASE)
        await home.report(TV, "on")
        await home.bar()
        await home.minutes(1)
        for gone in (True, False):
            await home.strip(gone=gone)
            await home.minutes(1)
        registry, states = home.hass._ent_reg, dict(home.hass.states._map)
        home.hass._ent_reg = SimpleNamespace(entities={})
        for eid in (STRIP, SECOND, MASTER, PRESET):
            del home.hass.states._map[eid]
        await home.minutes(1)
        home.hass._ent_reg = registry
        home.hass.states._map.update({**states, TV: home.hass.states.get(TV)})
        await home.minutes(15)
        self.assertEqual(home.shows(), "TV_Fortschritt")
        self.assertEqual(home.strip_calls(), ["TV_AN"])
        await home.report(TV, "off")
        await home.seconds(2)
        self.assertIsNone(home.shows())


class CheckTests(unittest.IsolatedAsyncioTestCase):
    """Once, and again only if the strip has not followed."""

    async def test_command_that_got_lost(self) -> None:
        home = TvRoom()
        home.deaf = True
        await home.report(TV, "on")
        for _ in range(5):
            await home.seconds(1)
        home.deaf = False
        for _ in range(10):
            await home.seconds(1)
        self.assertEqual(home.shows(), "TV_AN")
        await home.bar()
        home.calls.clear()
        await home.minutes(5)
        self.assertEqual(home.strip_calls(), [])
        self.assertEqual(home.shows(), "TV_Fortschritt")

    async def test_strip_without_power(self) -> None:
        for seconds in (10, 200):
            with self.subTest(seconds=seconds):
                home = TvRoom()
                await home.strip(gone=True)
                await home.report(TV, "on")
                for _ in range(seconds // 10):
                    await home.seconds(10)
                self.assertEqual(home.strip_calls(), [])
                await home.strip(gone=False)
                self.assertEqual(home.shows(), "TV_AN")
                await home.bar()
                await home.minutes(5)
                self.assertEqual(home.strip_calls(), ["TV_AN"])
                self.assertEqual(home.shows(), "TV_Fortschritt")

    async def test_strip_without_power_at_the_end(self) -> None:
        home = TvRoom()
        await home.report(TV, "on")
        await home.minutes(1)
        await home.strip(gone=True)
        await home.report(TV, "off")
        await home.minutes(1)
        await home.strip(gone=False)
        await home.seconds(2)
        self.assertIsNone(home.shows())


if __name__ == "__main__":
    unittest.main()
