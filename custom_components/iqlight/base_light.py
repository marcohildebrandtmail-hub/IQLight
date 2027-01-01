"""Grundlicht: a dimmed light that is on when nobody needs light, e.g. 1 % at night.

For motion, wall switches and windows it counts as "off": they switch the light on as
always, and wherever the engine would switch it off, the lamps return to the base light.
It is switched on once when its time begins (or when its conditions start to hold) and
off at the end. If someone switches the lamps off completely, they stay off until the
light has been on again (or until the next evening, `BaseLight.stay_off`).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from .daylight import format_hm
from .room_models import (
    CONTROL_DOMAINS,
    BaseLight,
    LightChoice,
    Room,
    VariantCondition,
)
from .wled_devices import target_preset

if TYPE_CHECKING:
    from .models import LightProfile
    from .room_engine import RoomEngine

# What a lamp of the base light does right now. A lamp missing in `BaseRun.lamps` was
# switched off completely.
ON = "on"  # shows the base light
BACK = "back"  # motion or a switch has it, the base light returns afterwards
CHECK = "check"  # after a restart or undo: not known yet whether it is on

# What the rules say right now (None = not known, e.g. a condition is unavailable).
DUE = "due"
ENDED = "ended"
PAUSED = "paused"

# Lamps report their new state this long after a command at the latest.
SETTLE_SECONDS = 10.0
# Entities may still be missing while Home Assistant starts.
BOOT_SECONDS = 120.0
# Key of a base light that is on day and night, others have the day they began.
ALWAYS = "always"


@dataclass
class DayClock:
    """The local time and today's sunrise/sunset in minutes after midnight."""

    now: datetime
    sunrise: int | None = None
    sunset: int | None = None


@dataclass
class BaseRun:
    """The base light of one room for one night."""

    key: str  # the day it began
    config: BaseLight
    targets: list[str]
    lamps: dict[str, str]
    sent_at: float
    paused: bool = False


@dataclass
class _Due:
    state: str | None
    key: str = ""
    why: str = ""


@dataclass
class BaseLightControl:
    """Decides when the base light of each room is on; the engine does the switching."""

    engine: RoomEngine
    get_day: Callable[[], DayClock | None]
    # Room -> day its base light was switched on. Kept over a restart, so that a light
    # someone has switched off at night does not come back with it.
    handled: dict[str, str] = field(default_factory=dict)
    on_handled: Callable[[], None] = lambda: None
    runs: dict[str, BaseRun] = field(default_factory=dict)
    started_at: float = 0.0

    def load(self, handled: Any) -> None:
        if isinstance(handled, dict):
            self.handled = {str(room): str(day) for room, day in handled.items()}

    # ------------------------------------------------------------------- rules
    def config(self, room_id: str, mode: LightProfile | None = None) -> BaseLight | None:
        """The room's base light in this mode, None if it has none."""
        settings = (mode or self.engine._get_mode()).room_settings(room_id)
        return settings.base_light if settings.has_base_light else None

    def _usable(self, room: Room, mode: LightProfile | None = None) -> BaseLight | None:
        """Like `config`, but the global default needs a lamp in the room it can dim."""
        cfg = self.config(room.id, mode)
        if cfg is None:
            return None
        cfg = self.for_lamps(room, cfg)
        return None if cfg.dim_only and not self.targets(room, cfg) else cfg

    def for_lamps(self, room: Room, cfg: BaseLight) -> BaseLight:
        """`cfg` with the look of a light group also for its lamps that `room` has apart."""
        groups = self.engine.inside(room, room.lights)
        looks = {
            lamp: cfg.own[group]
            for lamp, group in groups.items()
            if lamp not in cfg.own and group in cfg.own
        }
        return replace(cfg, own={**cfg.own, **looks}) if looks else cfg

    def _dimmable(self, target: str) -> bool:
        entity = self.engine._light_entity(target)
        known = entity is not None and self.engine.hass.states.get(entity) is not None
        return known and not self.engine._is_relay(target)

    def _window(self, cfg: BaseLight) -> tuple[bool | None, str]:
        """(inside the time window, day it began); None while the sun times are unknown."""
        if cfg.always:
            return True, ALWAYS
        day = self.get_day()
        if day is None:
            return None, ""
        start = cfg.start.minute(day.sunrise, day.sunset)
        end = cfg.end.minute(day.sunrise, day.sunset)
        if start is None or end is None:
            return None, ""
        now = day.now.hour * 60 + day.now.minute
        began = day.now.date()
        if start < end:
            return start <= now < end, began.isoformat()
        if now < start:
            began -= timedelta(days=1)
        return now >= start or now < end, began.isoformat()

    def _holds(self, conditions: list[VariantCondition], *, match_all: bool) -> bool | None:
        results: list[bool | None] = []
        for cond in conditions:
            state = self.engine.hass.states.get(cond.entity_id)
            if self.engine._condition_holds(cond):
                results.append(True)
            elif state is None:
                booting = self.engine._now() - self.started_at < BOOT_SECONDS
                results.append(None if booting else False)
            else:
                results.append(None if state.state in ("unavailable", "unknown") else False)
        decided = not match_all  # one of these settles it
        if any(r is decided for r in results):
            return decided
        return None if None in results else match_all

    def _rule(self, cfg: BaseLight) -> _Due:
        inside, key = self._window(cfg)
        if inside is None:
            return _Due(None)
        if not inside:
            return _Due(ENDED, why="Zeit vorbei")
        wanted = self._holds(cfg.conditions, match_all=True)
        if wanted is False:
            return _Due(ENDED, why="Bedingung nicht mehr erfüllt")
        paused = self._holds(cfg.pause_conditions, match_all=False)
        if wanted is None or paused is None:
            return _Due(None)
        return _Due(PAUSED if paused else DUE, key)

    def due(self, room_id: str, mode: LightProfile) -> bool:
        """Would the base light come on now if `mode` was activated?"""
        cfg = self.config(room_id, mode)
        return cfg is not None and self._rule(cfg).state == DUE

    def targets(self, room: Room, cfg: BaseLight) -> list[str]:
        taken = self.engine.set_by_mode(room, self.engine._get_mode())
        lamps = [
            t for t in room.lights if t.split(".", 1)[0] in CONTROL_DOMAINS and t not in taken
        ]
        if cfg.light.mode != "scene":
            lamps = [
                t for t in lamps
                if (look := cfg.look(t)).mode != "off"
                and (look.mode != "preset" or look.preset)
            ]
        else:
            covered: set[str] = set()
            for scene in cfg.light.scenes:
                covered |= self.engine._scene_members(scene)
            return [t for t in lamps if self.engine._light_entity(t) in covered] or lamps
        if cfg.dim_only:
            return [t for t in lamps if cfg.look(t).mode == "preset" or self._dimmable(t)]
        groups = self.engine.inside(room, lamps)
        return [t for t in lamps if not cfg.lights or groups.get(t, t) in cfg.lights]

    def exceptions(self, lamps: list[str], cfg: BaseLight) -> dict[str, LightChoice]:
        """What `own` says for these lamps, and which lamps of the room have no Grundlicht."""
        off = {t: look for t, look in cfg.own.items() if look.mode == "off"}
        return self.engine.own_looks(lamps, cfg.own) | off

    # ------------------------------------------------------------------- lamps
    def _state(self, target: str) -> str | None:
        entity = self.engine._light_entity(target)
        state = self.engine.hass.states.get(entity) if entity else None
        if state is None:
            return None
        if state.state == "on" and not self.engine._is_on(target):
            return "off"  # without power, see no_power.py
        return str(state.state)

    def _dark(self, run: BaseRun, lamps: Iterable[str]) -> bool:
        """Did someone switch these lamps off? One lamp still on or unreachable: no."""
        if self.engine._now() - run.sent_at < SETTLE_SECONDS:
            return False
        states = [self._state(t) for t in lamps]
        return bool(states) and all(s == "off" for s in states)

    @staticmethod
    def _in(run: BaseRun | None, lamps: Iterable[str], *states: str) -> list[str]:
        return [t for t in lamps if run is not None and run.lamps.get(t) in states]

    def _owned(self, room: Room) -> set[str]:
        """Lamps motion or a wall switch has switched on."""
        owned: set[str] = set()
        for group in self.engine.all_groups(room):
            rs = self.engine.states.get(self.engine._scope(group))
            if rs is not None and (rs.auto_on or rs.switch_on) and self.engine.lights_on(group):
                owned.update(group.lights)
        return owned

    # --------------------------------------------- questions of the room engine
    def showing(self, room_id: str, lamps: Iterable[str]) -> bool:
        """Is what these lamps show (at least partly) the base light?"""
        return bool(self.shown(room_id, lamps))

    def shown(self, room_id: str, lamps: Iterable[str]) -> list[str]:
        """Those of `lamps` that are on, but only as base light."""
        run = self.runs.get(room_id)
        if run is None or run.paused:
            return []
        mine = self._in(run, run.lamps, ON, CHECK)
        return [t for t in lamps if self._state(t) == "on" and self._covered(t, mine)]

    def _covered(self, target: str, mine: list[str]) -> bool:
        """Is this one of `mine`, or a light group of which only such lamps are on?"""
        if target in mine:
            return True
        entity = self.engine._light_entity(target)
        lit = [lamp for lamp in self.engine.lamps_in(entity or "") if self._state(lamp) == "on"]
        return bool(lit) and {self.engine._light_entity(t) for t in mine}.issuperset(lit)

    def leaves_traces(self, room: Room) -> dict[str, bool]:
        """Light entities whose last brightness was the base light's.

        Lamps remember it: a plain "on" would then only be the base light again. The
        value says whether this is true for the colour as well.
        """
        cfg = self.config(room.id)
        if cfg is None or not self.engine.is_enabled(room.id):
            return {}
        cfg = self.for_lamps(room, cfg)
        traces = {
            entity: "scene" in (cfg.light.mode, look.mode) or bool(look.kelvin or look.rgb)
            for target in self.targets(room, cfg)
            if (look := cfg.look(target)) and (entity := self.engine._light_entity(target))
        }
        # The lamps of a light group may be switched on singly, see `split_groups`.
        apart = {self.engine._light_entity(target) for target in cfg.own}
        for entity, colour in list(traces.items()):
            for lamp in self.engine.lamps_in(entity):
                if lamp not in apart:
                    traces.setdefault(lamp, colour)
        return traces

    def keeps(self, room: Room, lamps: list[str], mode: LightProfile) -> bool:
        """Are all of these (lit) lamps base light, or will be with the next tick?"""
        run = self.runs.get(room.id)
        if run is not None:
            mine = self._in(run, run.lamps, ON, CHECK)
            return not run.paused and all(self._covered(t, mine) for t in lamps)
        cfg = self.config(room.id, mode)
        if cfg is None or self._rule(cfg).state != DUE:
            return False
        mine = self.targets(room, self.for_lamps(room, cfg))
        return all(self._covered(t, mine) for t in lamps)

    def marked(self, room_id: str) -> set[str]:
        """Lamps that belong to the base light right now, even before it is sent."""
        run = self.runs.get(room_id)
        return set(self._in(run, run.lamps, ON)) if run is not None else set()

    def lit(self, room_id: str) -> list[str]:
        """Lamps that show the base light and would stay on if it just ended."""
        run = self.runs.get(room_id)
        lamps = self._in(run, run.lamps if run else (), ON, CHECK)
        return [] if run is None or run.paused or self._dark(run, lamps) else lamps

    def returning(self, room_id: str, lamps: Iterable[str]) -> list[str]:
        """Those of `lamps` that go back to the base light when nobody needs them."""
        run = self.runs.get(room_id)
        mine = self._in(run, lamps, ON, BACK, CHECK)
        if run is None or run.paused or self._dark(run, mine):
            return []
        return mine

    def yield_to(self, room_id: str, lamps: Iterable[str], *, by_hand: bool = False) -> None:
        """Motion or a switch (`by_hand`) switches these lamps on now.

        The base light returns afterwards, also if it had been switched off before.
        With `stay_off` only a switch brings it back like this.
        """
        run = self.runs.get(room_id)
        if run is None:
            return
        mine = [t for t in lamps if t in run.targets]
        if run.config.stay_off and not by_hand:
            mine = self._in(run, mine, ON, BACK, CHECK)
            if not run.paused and self._dark(run, mine):
                self.drop(room_id, mine)
                return
        if mine:
            run.lamps.update(dict.fromkeys(mine, BACK))
            run.sent_at = self.engine._now()  # they get a command right after this

    def drop(self, room_id: str, lamps: Iterable[str]) -> None:
        """Someone switched these lamps off completely."""
        if (run := self.runs.get(room_id)) is not None:
            for target in lamps:
                run.lamps.pop(target, None)

    def return_on_switch_off(self, room_id: str, lamps: Iterable[str]) -> list[str]:
        """Lamps that return straight to Grundlicht when switched off at a wall switch."""
        run = self.runs.get(room_id)
        if (
            run is None
            or run.paused
            or run.config.after_switch != "return"
            or self._rule(run.config).state != DUE
        ):
            return []
        return [t for t in lamps if t in run.targets]

    async def async_after_quiet(self, room: Room, lamps: Iterable[str]) -> None:
        """Bring Grundlicht back after the post-switch quiet timer expired."""
        if not self.engine.is_enabled(room.id):
            return
        run = self.runs.get(room.id)
        if (
            run is None
            or run.paused
            or run.config.after_switch != "quiet_timer"
            or self._rule(run.config).state != DUE
        ):
            return
        ready = [
            t
            for t in lamps
            if t in run.targets and t not in run.lamps and not self.engine._is_on(t)
        ]
        if ready and (claimed := self._claim(room, run, ready)):
            await self.async_send(
                room, "Bewegungssperre vorbei → Grundlicht wieder an", claimed
            )

    # ---------------------------------------------------------------- lifecycle
    def _set_handled(self, room_id: str, key: str | None) -> None:
        if self.handled.get(room_id) == key:
            return
        if key is None:
            self.handled.pop(room_id, None)
        else:
            self.handled[room_id] = key
        self.on_handled()

    def forget(self, room_id: str) -> None:
        """The room's timers were reset. Its lamps are looked at again with the next tick."""
        self.runs.pop(room_id, None)

    def clear(self, room_id: str) -> None:
        """Start over: if it is due, the base light comes on again."""
        self.forget(room_id)
        self._set_handled(room_id, None)

    def begin(self, room: Room, mode: LightProfile) -> None:
        """A mode was activated: mark the lamps, `async_send` switches them afterwards."""
        self.forget(room.id)
        if (cfg := self._usable(room, mode)) is None:
            return
        due = self._rule(cfg)
        if due.state == DUE:
            self._begin(room, cfg, due.key)
        elif due.state == ENDED:
            self._set_handled(room.id, None)

    def adopt(self, room: Room, mode: LightProfile) -> None:
        """The lamps were restored (undo): leave them as they are, if they had it tonight."""
        cfg = self._usable(room, mode)
        if cfg is not None and (due := self._rule(cfg)).state == DUE:
            self._start(room, cfg, due.key)

    def _new_run(self, room: Room, cfg: BaseLight, key: str) -> BaseRun:
        run = BaseRun(
            key=key,
            config=deepcopy(cfg),
            targets=self.targets(room, cfg),
            lamps={},
            sent_at=self.engine._now(),
        )
        self.runs[room.id] = run
        self._set_handled(room.id, key)
        return run

    def _start(self, room: Room, cfg: BaseLight, key: str) -> None:
        """Begin the night, or only look at the lamps if it had begun before (restart)."""
        if self.handled.get(room.id) != key:
            self._begin(room, cfg, key)
            return
        run = self._new_run(room, cfg, key)
        run.lamps = dict.fromkeys(run.targets, CHECK)

    def _begin(self, room: Room, cfg: BaseLight, key: str) -> BaseRun:
        run = self._new_run(room, cfg, key)
        self._claim(room, run, run.targets)
        return run

    def _claim(self, room: Room, run: BaseRun, lamps: list[str]) -> list[str]:
        """Mark `lamps` as base light, except those someone needs. Returns those to send."""
        owned = self._owned(room)
        for target in lamps:
            run.lamps[target] = BACK if target in owned else ON
        ready = self._in(run, lamps, ON)
        for group in room.control_groups():
            if any(t in ready for t in group.lights):
                # Whoever switched this light on before has no say any more.
                self.engine._take_over(group, switch_on=False)
        return ready

    async def async_send(self, room: Room, text: str, lamps: list[str] | None = None) -> None:
        """Put the marked lamps (or just `lamps`) on the base light."""
        run = self.runs.get(room.id)
        if run is None:
            return
        lamps = self._in(run, run.lamps if lamps is None else lamps, ON)
        if not lamps:
            return
        run.sent_at = self.engine._now()
        with self.engine._action("base", room):
            await self._apply(room, run, lamps, text)

    async def _apply(self, room: Room, run: BaseRun, lamps: list[str], text: str) -> None:
        own = self.exceptions(lamps, run.config)
        await self.engine.apply_choice(room, lamps, run.config.light, text, own=own)

    async def async_return(self, room_id: str, lamps: list[str], text: str) -> None:
        """Nobody needs these lamps any more: back to the base light."""
        run, room = self.runs.get(room_id), self.engine.effective_room(room_id)
        if run is None or room is None:
            return
        run.lamps.update(dict.fromkeys(lamps, ON))
        run.sent_at = self.engine._now()
        await self._apply(room, run, lamps, text)

    async def async_resume(self, room: Room, lamps: list[str], text: str) -> bool:
        """A switch asks for the base light again: its lamps on, the others off."""
        run = self.runs.get(room.id)
        mine = [t for t in lamps if run is not None and t in run.targets]
        if run is None or run.paused or not mine:
            return False
        await self.engine.lamps_off(room, [t for t in lamps if t not in mine])
        await self.async_return(room.id, mine, text)
        return True

    async def _end(self, room: Room, cfg: BaseLight | None, why: str) -> None:
        lamps = self.lit(room.id)
        run = self.runs.get(room.id)
        if run is not None:
            self._cancel_presets(room, run, run.targets)
        elif room.id in self.handled and cfg is not None:
            # It should have gone off while Home Assistant was not running.
            states = {t: self._state(t) for t in self.targets(room, cfg)}
            booting = self.engine._now() - self.started_at < BOOT_SECONDS
            if booting and any(s in (None, "unavailable") for s in states.values()):
                return
            owned = self._owned(room)
            lamps = [t for t, state in states.items() if state == "on" and t not in owned]
        self.runs.pop(room.id, None)
        self._set_handled(room.id, None)
        if lamps:
            await self.async_switch_off(room, lamps, f"Grundlicht aus ({why})")

    async def async_switch_off(self, room: Room, lamps: list[str], text: str) -> None:
        # A lamp of a light group: perhaps the rules do not treat it on its own any more.
        room = self.engine.with_lamps(room, lamps)
        with self.engine._action("base", room):
            await self.engine.lamps_off(room, lamps)
            self.engine._note(room, text)

    # ------------------------------------------------------------------- events
    async def async_tick(self, room_id: str | None = None) -> None:
        """Every minute, and at once when a condition or the settings change."""
        for room in self.engine.enabled_rooms():
            if room_id in (None, room.id):
                await self._tick(room)

    async def _tick(self, room: Room) -> None:
        cfg = self._usable(room)
        run = self.runs.get(room.id)
        if cfg is None:
            if run is not None:
                await self._end(room, None, "in den Raumregeln ausgeschaltet")
            return
        due = self._rule(cfg)
        if due.state is None:
            return
        if due.state == ENDED:
            await self._end(room, cfg, due.why)
        elif due.state == PAUSED:
            if run is not None and not run.paused:
                self._cancel_presets(room, run, run.targets)
                self._drop_dark(room, run)
                run.paused = True
                self.engine._note(room, "Grundlicht pausiert")
        elif run is None or run.key != due.key:
            self._start(room, cfg, due.key)
            await self.async_send(room, "Grundlicht an")
        elif run.config != cfg or (
            (cfg.dim_only or self.engine.inside(room, room.lights))
            and run.targets != self.targets(room, cfg)
        ):
            # Also when a lamp turned up late and only now shows what it can do.
            await self._update(room, run, cfg)
        elif run.paused:
            run.paused = False
            if self._claim(room, run, self._in(run, run.targets, ON, BACK, CHECK)):
                await self.async_send(room, "Pause vorbei → Grundlicht an")
        else:
            await self._check(room, run)

    def _drop_dark(self, room: Room, run: BaseRun) -> None:
        for group in room.control_groups():
            mine = self._in(run, group.lights, ON, BACK)
            if self._dark(run, mine):
                self.drop(room.id, mine)

    async def _check(self, room: Room, run: BaseRun) -> None:
        """After a restart or undo: lamps that are on get the base light, others stay off."""
        if self.engine._now() - run.sent_at < SETTLE_SECONDS:
            return
        ready: list[str] = []
        for group in room.control_groups():
            mine = self._in(run, group.lights, CHECK)
            states = {self._state(t) for t in mine}
            if "on" in states:
                ready += self._claim(room, run, mine)
            elif mine and states == {"off"}:
                self.drop(room.id, mine)
        if ready:
            await self.async_send(room, "Grundlicht wieder übernommen", ready)

    async def _update(self, room: Room, run: BaseRun, cfg: BaseLight) -> None:
        """The rules were edited while the base light is on."""
        old, before = run.config, run.targets
        targets = self.targets(room, cfg)
        self._cancel_presets(
            room, run, [t for t in before if t not in targets or old.look(t) != cfg.look(t)]
        )
        self._drop_dark(room, run)
        run.config = deepcopy(cfg)
        run.targets = targets
        gone = [t for t in before if t not in run.targets]
        # Lamps of a light group do what the group does, as long as they have no own rule.
        groups = self.engine.inside(room, [*room.lights, *gone])
        dark = [
            t for t in self._in(run, gone, ON)
            if t in room.lights or groups.get(t) not in targets
        ]
        dark += [
            t for t in room.lights
            if t not in targets
            and t not in before
            and run.lamps.get(groups.get(t)) == ON
            and old.look(t).mode != "off"
        ]
        new = [t for t in run.targets if t not in before]
        for target in [t for t in new if groups.get(t) in before]:
            new.remove(target)
            if (state := run.lamps.get(groups[target])) is not None:
                run.lamps[target] = state
        self.drop(room.id, gone)
        if dark:
            await self.async_switch_off(room, dark, "Grundlicht aus (Leuchte abgewählt)")
        new = self._claim(room, run, new)
        if (old.light, old.own) != (run.config.light, run.config.own):
            await self.async_send(room, "Grundlicht angepasst")
        elif new:
            await self.async_send(room, "Grundlicht an", new)

    def _cancel_presets(self, room: Room, run: BaseRun, lamps: Iterable[str]) -> None:
        """A waiting preset must still be due when the WLED device comes online."""
        for group in room.control_groups():
            selectors = [
                selector for t in self._in(run, lamps, ON)
                if t in group.lights and run.config.look(t).mode == "preset"
                and (selector := target_preset(self.engine.hass, t))
            ]
            if selectors:
                self.engine.delivery.cancel_items(self.engine._scope(group), selectors)

    async def async_wake(self, room: Room, sensor: str) -> None:
        """Motion at a "wieder einschalten" sensor: also after someone switched it off."""
        run = self.runs.get(room.id)
        if run is None or run.paused:
            return
        lamps: list[str] = []
        for group in room.control_groups():
            mine = [t for t in group.lights if t in run.targets]
            if (
                mine
                and not self.engine.lights_on(group)
                and not self.engine.group_paused(group)
            ):
                lamps += mine
        if lamps:
            self._claim(room, run, lamps)
            with self.engine._action("base", room, trigger=sensor):
                await self.async_send(room, "Bewegung → Grundlicht wieder an", lamps)

    # ------------------------------------------------------------------- status
    def status(self, room: Room) -> dict[str, Any] | None:
        """For the panel: what the base light of this room does right now and until when."""
        cfg = self._usable(room)
        if cfg is None:
            return None
        run = self.runs.get(room.id)
        state = self._rule(cfg).state
        if state == DUE:
            mine = self._in(run, run.lamps if run else (), ON, BACK, CHECK)
            if run is None:
                state = "waiting"
            elif not mine or self._dark(run, mine):
                state = "off"
            elif self._in(run, mine, ON):
                state = "on"
            else:
                state = "back" if self._in(run, mine, BACK) else "unknown"
        elif state == ENDED:
            state = "conditions" if self._window(cfg)[0] else "waiting"
        day = None if cfg.always else self.get_day()
        start = cfg.start.minute(day.sunrise, day.sunset) if day else None
        end = cfg.end.minute(day.sunrise, day.sunset) if day else None
        return {
            "state": state or "unknown",
            "from": None if start is None else format_hm(start),
            "until": None if end is None else format_hm(end),
        }
