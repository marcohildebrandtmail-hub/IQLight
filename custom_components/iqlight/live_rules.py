"""New light values reach the light that motion has switched on as soon as they are saved.

Without this a saved brightness would only show the next time the light goes on. The rules
are compared lamp by lamp, before and after saving, and only lamps whose own values are
different now get a command. So the light stays as it is when something else was edited, and
so does everything a wall switch or the mode itself has switched on.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .daylight import moment_light_values
from .models import ProfileItem
from .room_models import LightChoice, ModeRoomSettings, Room

if TYPE_CHECKING:
    from .models import LightProfile
    from .room_engine import RoomEngine

# What a lamp gets on motion: its values, or the scene(s) that decide about it. None: the
# rules only say "Licht an", so a lamp that is on stays as it is.
Look = ProfileItem | LightChoice | str | None
UNTOUCHED = ""  # motion switches a scene that this lamp is not part of
# Room -> entity -> look.
Looks = dict[str, dict[str, Look]]


class OwnScene(str):
    """The scene a lamp has as its „Ausnahme“, it contains nothing but such lamps."""


def _is_lamp(entity_id: str) -> bool:
    """False for a WLED preset, which the Tagesverlauf can set as well."""
    return entity_id.startswith(("light.", "switch."))


@dataclass
class _Lit:
    """Light groups of a room that are on because of the same motion sensor or door."""

    room: Room
    source: str  # the sensor or contact, "" if motion only took the light over
    groups: list[Room] = field(default_factory=list)

    @property
    def lights(self) -> list[str]:
        return [target for group in self.groups for target in group.lights]

    @property
    def whole_room(self) -> bool:
        return (
            self.source not in self.room.motion_targets
            and self.groups == self.room.control_groups()
        )


class LiveRules:
    """Brings edited rules to light that is on; the engine does the switching."""

    def __init__(self, engine: RoomEngine) -> None:
        self.engine = engine

    # -------------------------------------------------------------- what is on
    def _lit(self, mode: LightProfile) -> Iterator[_Lit]:
        """The light motion is responsible for right now, as far as it may be changed."""
        engine = self.engine
        for room in engine.enabled_rooms():
            variant = engine.active_variant(room, mode)
            if engine.shows_test_light(room.id) or (
                variant is not None and variant.light_mode == "disabled"
            ):
                continue
            found: dict[str, _Lit] = {}
            for group in map(engine._lit_by_motion, room.control_groups()):
                rs = engine.states.get(engine._scope(group))
                if (
                    rs is None
                    or not rs.auto_on
                    or rs.dim_restore  # about to go off
                    or rs.scene_items is not None  # shows the scene „Natürliches Licht“
                    or engine.group_paused(group)
                    or not engine.lights_on(group)
                ):
                    continue
                found.setdefault(rs.lit_by, _Lit(room, rs.lit_by)).groups.append(group)
            yield from found.values()

    def _entities(self, targets: list[str]) -> list[str]:
        return [eid for target in targets if (eid := self.engine._light_entity(target))]

    def _singly(self, looks: dict[str, Look]) -> dict[str, Look]:
        """`looks` plus what each lamp of a light group gets with its group: after an edit it
        may have a look of its own, or no longer."""
        out = dict(looks)
        for eid, look in looks.items():
            for lamp in self.engine.lamps_in(eid):
                if lamp not in looks:
                    single = isinstance(look, ProfileItem)
                    out[lamp] = self.engine.single_item(look, lamp) if single else look
        return out

    # ------------------------------------------------------- what motion gives
    def _look(
        self, lit: _Lit, mode: LightProfile
    ) -> tuple[dict[str, Look], tuple[int, int, str] | None]:
        """(look per entity, values of the Tagesverlauf if the light follows it).

        Has to decide like `RoomEngine._motion_light`; tests/test_live_rules.py compares
        the two.
        """
        engine, room = self.engine, lit.room
        settings = mode.room_settings(room.id)
        variant = engine.active_variant(room, mode)
        nothing: dict[str, Look] = dict.fromkeys(self._entities(lit.lights))

        def fits(scene: str | None) -> bool:
            return bool(scene) and (lit.whole_room or engine._scene_fits(lit.lights, scene))

        def by_scene(scene: str) -> dict[str, Look]:
            members = engine._scene_members(scene) or nothing
            return {eid: scene if eid in members else UNTOUCHED for eid in nothing}

        def values(items: list[ProfileItem]) -> dict[str, Look]:
            return {**nothing, **{item.entity_id: item for item in items}}

        def each(choice: Callable[[str], LightChoice], lamps: list[str]) -> dict[str, Look]:
            items: list[ProfileItem] = []
            for lamp in lamps:
                if engine._stands_out(own, lamp):
                    continue
                look = choice(lamp)
                items += engine._uniform_items(
                    [lamp], look.brightness_pct, kelvin=look.kelvin, rgb=look.rgb
                )
            return with_own(values(items))

        def with_own(looks: dict[str, Look]) -> dict[str, Look]:
            """Lamps with their own scene or preset, and those motion leaves off."""
            for lamp, look in own.items():
                if look.mode == "preset":
                    for item in engine._choice_items(lamp, look):
                        looks[item.entity_id] = item
                    continue
                if engine._stands_out(own, lamp) and (eid := engine._light_entity(lamp)):
                    off = ProfileItem(entity_id=eid, state="off")
                    looks[eid] = off if look.mode == "off" else OwnScene(look.scenes[0])
            return looks

        scene = self._door_scene(settings, lit.source)
        if variant is not None and variant.light_mode == "scene":
            scene = scene or variant.scene
        if variant is not None and variant.light_mode == "color" and not scene:
            items = engine._uniform_items(
                lit.lights, variant.brightness_pct, rgb=variant.rgb_color
            )
            return values(items), None
        if fits(scene):
            return by_scene(scene), None

        sensor = settings.sensor_overrides.get(lit.source)
        priority = engine.sensor_looks(lit.lights, sensor)
        def custom_scene(scene: str | None) -> bool:
            return bool(scene) and (
                engine._scene_fits_except(lit.lights, scene, priority) if priority else fits(scene)
            )

        def with_scene(scene: str) -> dict[str, Look]:
            if not priority:
                return by_scene(scene)
            return {**by_scene(scene), **{
                k: v for k, v in each(priority.get, list(priority)).items()
                if v is not None
            }}

        exceptions = settings.motion_light_overrides | priority
        own = engine.own_looks(lit.lights, exceptions)
        if sensor is not None:
            if sensor.rgb_color is not None:
                if priority:
                    standard = LightChoice(
                        brightness_pct=sensor.brightness_pct, rgb=sensor.rgb_color
                    )
                    own = priority
                    return each(
                        lambda t: own.get(t, standard).coloured_like(standard), lit.lights
                    ), None
                return values(engine._uniform_items(
                    lit.lights, sensor.brightness_pct, rgb=sensor.rgb_color
                )), None
            if custom_scene(sensor.scene):
                own = priority
                return with_scene(sensor.scene), None

        if (light := settings.motion_light) is not None:
            if light.mode == "scene":
                if priority:
                    own = priority
                    for scene in light.scenes:
                        if custom_scene(scene):
                            return with_scene(scene), None
                    return each(lambda t: own.get(t, light), lit.lights), None
                return dict.fromkeys(nothing, light), None
            return each(lambda t: own.get(t, light).coloured_like(light), lit.lights), None
        if (moment := engine.daylight_phase(room, mode)) is not None:
            tweak = settings.daylight_phases.get(moment.phase.id)
            scene = tweak.scene if tweak is not None and custom_scene(tweak.scene) else None
            covered = engine._scene_members(scene) if scene else set()
            own = engine.own_looks(
                lit.lights, settings.motion_light_overrides, covered | engine._fixed_lamps(tweak)
            ) | priority
            items = engine.daylight_items(
                lit.lights,
                moment,
                settings,
                exclude=covered,
                allow_selects=lit.whole_room,
                own=own,
                priority=set(priority),
            )
            looks = with_own(values(items))
            looks.update({eid: scene for eid in nothing if eid in covered})
            now = moment_light_values(moment, settings.daylight_phases, settings.daylight_scale)
            return looks, (*now, moment.phase.id)
        if custom_scene(scene := settings.motion_scene):
            own = priority
            return with_scene(scene), None

        # "Licht an": as the last time, see `RoomEngine._lights` for the two exceptions.
        dimmed = engine.base.leaves_traces(room)

        def plain(target: str) -> LightChoice:
            white = engine._white_now() if dimmed.get(engine._light_entity(target)) else None
            return own.get(target, LightChoice()).coloured_like(LightChoice(kelvin=white))

        lamps = [
            t
            for t in lit.lights
            if (t in own or engine._light_entity(t) in dimmed) and not engine._is_relay(t)
        ]
        return each(plain, lamps), None

    @staticmethod
    def _door_scene(settings: ModeRoomSettings, source: str) -> str | None:
        override = settings.window_overrides.get(source)
        return override.scene if override is not None else None

    # ------------------------------------------------------------ the comparison
    def looks(self) -> Looks:
        """What motion gives the lamps it has switched on. Ask right before an edit."""
        mode = self.engine._get_mode()
        out: Looks = {}
        for lit in self._lit(mode):
            out.setdefault(lit.room.id, {}).update(self._singly(self._look(lit, mode)[0]))
        return out

    def changed(self, before: Looks) -> dict[str, set[str]]:
        """Room -> entities that have to change now. Ask right after an edit, so that
        nothing but the edit makes a difference (the Tagesverlauf moves on all the time)."""
        out: dict[str, set[str]] = {}
        for room_id, looks in self.looks().items():
            old = before.get(room_id, {})
            for eid, look in looks.items():
                # A lamp that is new in the group was not switched on by motion.
                known = eid in old or (old and not _is_lamp(eid))
                if known and self._differs(room_id, eid, old.get(eid), look):
                    out.setdefault(room_id, set()).add(eid)
        return out

    def _differs(self, room_id: str, entity_id: str, old: Look, new: Look) -> bool:
        if new == old or new == UNTOUCHED:
            return False
        is_on = self.engine._is_on(entity_id)
        if old == UNTOUCHED or (isinstance(old, ProfileItem) and old.state == "off"):
            return not is_on or new is not None  # dark because of the old rules
        if new is None:
            return False
        # A lamp someone has switched off in the meantime stays off.
        return (
            is_on
            or not _is_lamp(entity_id)
            or any(
                entity_id in self.engine.delivery.pending_for_scope(scope)
                for scope in self.engine._room_scopes(room_id)
            )
        )

    # ----------------------------------------------------------------- switching
    async def async_show(self, changed: dict[str, set[str]]) -> None:
        """Bring the lamps found by `changed` to the rules that hold now."""
        mode = self.engine._get_mode()
        jobs = []
        for lit in self._lit(mode):
            wanted = changed.get(lit.room.id, set())
            given, now = self._look(lit, mode)
            by_group = {
                lamp for eid in wanted.intersection(given) for lamp in self.engine.lamps_in(eid)
            }.difference(given)
            looks = {
                eid: ProfileItem(entity_id=eid, state="on") if look is None else look
                for eid, look in self._singly(given).items()
                if eid in wanted and eid not in by_group and look != UNTOUCHED
            }
            if looks:
                self._remember_daylight(lit, looks, now)
                jobs.append(self._show(lit, mode, looks))
        await asyncio.gather(*jobs)

    def _remember_daylight(
        self, lit: _Lit, looks: dict[str, Look], now: tuple[int, int, str] | None
    ) -> None:
        """The Tagesverlauf goes on from the new values and does not send them again."""
        for group in lit.groups:
            rs = self.engine._control(group)
            everything = looks.keys() >= set(self._entities(group.lights))
            same_phase = now is not None and rs.daylight_sent and rs.daylight_sent[2] == now[2]
            if now is None or everything or same_phase:
                rs.daylight_sent = now

    async def _show(self, lit: _Lit, mode: LightProfile, looks: dict[str, Look]) -> None:
        engine, room = self.engine, lit.room
        source = "Neue Einstellungen"
        with engine._action("manual", room):
            if any(not isinstance(look, (ProfileItem, OwnScene)) for look in looks.values()):
                # Scenes are for all of their lamps: switch what motion would switch now.
                await engine._motion_light(
                    room,
                    lit.groups,
                    lit.source,
                    source=source,
                    unrestricted=lit.whole_room,
                    door_scene=self._door_scene(mode.room_settings(room.id), lit.source),
                )
                # Motion leaves a lamp with the exception „Aus lassen“ as it is.
                looks = {
                    eid: look
                    for eid, look in looks.items()
                    if isinstance(look, ProfileItem) and look.state == "off"
                }
                if not looks:
                    return
            scenes: dict[str, list[str]] = {}
            for target in lit.lights:
                eid = engine._light_entity(target)
                if isinstance(looks.get(eid), OwnScene):
                    scenes.setdefault(looks.pop(eid), []).append(target)
            tokens = [(group, engine._command_token(group)) for group in lit.groups]
            # Lamps that are still waiting to come online must not get the old values.
            for scope in engine._room_scopes(room.id):
                engine.delivery.cancel_items(scope, list(looks))
            levels = sorted(
                {round(i.brightness * 100 / 255) for i in looks.values() if i.brightness}
            )
            engine._note(
                room, f"{source} → {' / '.join(f'{pct} %' for pct in levels) or 'angepasst'}"
            )
            settings = mode.room_settings(room.id)
            exceptions = settings.motion_light_overrides | engine.sensor_looks(
                lit.lights, settings.sensor_overrides.get(lit.source)
            )
            own = engine.own_looks(lit.lights, exceptions)
            for group in lit.groups:
                entities = self._entities(group.lights)
                entities.extend(
                    item.entity_id for target in group.lights
                    if (look := own.get(target)) is not None and look.mode == "preset"
                    for item in engine._choice_items(target, look)
                )
                mine = [looks.pop(e) for e in entities if e in looks]
                if group is lit.groups[-1]:
                    mine += looks.values()  # WLED presets belong to no group
                if mine:
                    await engine.delivery.deliver_items(
                        engine._scope(group),
                        engine.split_groups(mine, own),
                        cancel_existing=False,
                    )
            scope = engine._scope(lit.groups[0]) if len(lit.groups) == 1 else room.id
            await engine._own_scenes(room, scope, scenes, tokens)
