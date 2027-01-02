"""Room engine: reacts to motion sensors, wall switches and windows per active mode.

This replaces the usual pile of one-automation-per-motion-sensor plus blocker helpers:
IQLight is the single place that decides what a room does, based on the active mode.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable, Coroutine, Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant
from homeassistant.util.color import color_temperature_to_rgb

from .activity_log import ActivityLog, async_switch, current_action
from .auto_off import AutoOff
from .base_light import BaseLightControl, DayClock
from .combined_lights import (
    LightCalibration,
    calibrate_profile_item,
    uncalibrate_profile_item,
)
from .const import FREE_DESIGN_PROFILE_ID, NORMAL_PROFILE_ID
from .daylight import DaylightRoomPhase, DayMoment, moment_light_values
from .delivery import PROFILE_SCOPE, SmartDelivery, is_available, needs_verify
from .device_light import DeviceLightControl
from .device_triggers import DEVICE_TRIGGER_DOMAIN
from .group_members import group_members
from .light_test import LightTests
from .live_rules import LiveRules
from .models import Configuration, ExecutionResult, LightProfile, ProfileItem
from .quiet_lock import QuietLocks
from .room_models import (
    CONTROL_DOMAINS,
    MODE_LIGHT_ACTIONS,
    LightChoice,
    ModeRoomSettings,
    PowerRule,
    Room,
    RoomBehavior,
    RoomVariant,
    SensorOverride,
    SwitchOverride,
    VariantCondition,
)
from .snapshot import _state_to_item
from .wled_devices import (
    WLED_DEVICE_PREFIX,
    device_light,
    device_preset,
    expand_targets,
    target_preset,
)

_LOGGER = logging.getLogger(__name__)

_INVALID = ("unavailable", "unknown", None)
SWITCH_DEBOUNCE_SECONDS = 1.5
OFF_SOON_SECONDS = 5.0  # what the button in the overview shortens the off timer to
NORMAL_WHITE_KELVIN = 2700
# While lamps are compared with a test light, the Tagesverlauf leaves the room alone.
TEST_LIGHT_SECONDS = 120.0
# A light called by the scene „Natürliches Licht“ counts as set differently by someone
# else beyond these limits (0..255). Wide enough for rounding in lamps and bridges.
SCENE_BRIGHTNESS_LIMIT = 26
SCENE_COLOR_LIMIT = 40
# Lamps report their new values (or finish booting) this long after a fade at the latest.
SCENE_SETTLE_SECONDS = 10.0
_IGNORED_EVENT_TYPES = frozenset(
    {
        "short_release",
        "long_release",
        "long_press_release",
        "double_release",
        "release",
        "hold_release",
        "repeat",
        "btn_up",
        "press_long_stop",
        "press_cont",
    }
)

_TIMESTAMP_DOMAINS = frozenset({"event", "button", "input_button"})

CallLater = Callable[[float, Callable[[], Coroutine[Any, Any, None]]], Callable[[], None]]


def _state(obj: Any) -> str | None:
    return None if obj is None else str(obj.state)


def _is_release(action: str) -> bool:
    return action in _IGNORED_EVENT_TYPES or action.endswith(("_release", "_stop"))


def is_switch_press(entity_id: str, old: Any, new: Any) -> bool:
    """True if a state change of a wall switch / button entity is a real press."""
    old_s, new_s = _state(old), _state(new)
    domain = entity_id.split(".", 1)[0]
    # Event / button entities stay "unknown" until their very first press;
    # that first press is a real one (only "unavailable" means offline).
    first_press = old_s == "unknown" and domain in _TIMESTAMP_DOMAINS
    if (old_s in _INVALID and not first_press) or new_s in _INVALID or old_s == new_s:
        return False
    if domain == "sensor":
        # Zigbee2MQTT style action sensors fall back to "" after each press. Letting go
        # after a long press is reported as its own action and is not a second press.
        action = new_s.strip().lower().replace("-", "_")
        return action not in ("", "none") and not _is_release(action)
    if domain == "event":
        attrs = getattr(new, "attributes", None) or {}
        ev_type = str(attrs.get("event_type") or "").strip().lower()
        if ev_type:
            if _is_release(ev_type):
                return False
            ev_types = [str(x).strip().lower() for x in (attrs.get("event_types") or [])]
            if ev_type == "btn_down" and "single_push" in ev_types:
                return False
        return True
    # button / input_button carry a timestamp; binary_sensor / switch /
    # input_boolean flip between on and off. Every change counts as one press.
    return True


# Switch actions that alternate between on and off.
_TOGGLES = ("toggle", "instant", "max_toggle")


@dataclass(frozen=True)
class _Press:
    """What one press of a wall switch does."""

    rule: SwitchOverride  # with every value filled in
    groups: list[Room]
    targets: list[str]  # everything in these groups
    main: list[str]  # what the action itself is for
    relays: list[str]
    wled: set[str]
    whole_room: bool
    split: bool  # relays follow their own action
    relay_on: bool
    turn_off: bool
    after: dict[str, bool]  # on or off after this press, per target


class OffRule(NamedTuple):
    """When and how light goes off after motion."""

    minutes: float  # 0 = it stays on
    action: str
    scene: str | None = None
    auto: bool = False  # the learned time counts, but never less than `minutes`

    @property
    def stays_on(self) -> bool:
        return self.action == "keep" or (self.minutes <= 0 and not self.auto)


@dataclass
class RoomRuntimeState:
    paused_until: float | None = None
    auto_on: bool = False  # lights were switched on by motion → motion may switch them off
    variant_applied: bool = False  # active apply_immediately variant switched/updated this group
    switch_on: bool = False  # lights were switched on by the wall switch
    mode_on: bool = False  # lights were set by the mode itself (scene / fixed light)
    off_rule: OffRule | None = None
    # Unix time the running "no motion → off" timer fires (for the live overview).
    off_at: float | None = None
    # Shortened by hand to OFF_SOON_SECONDS, until motion or a switch decides anew.
    off_soon: bool = False
    last_switch_press: dict[str, float] = field(default_factory=dict)
    # Tagesverlauf values last sent to this group (brightness %, kelvin, phase id).
    daylight_sent: tuple[int, int, str] | None = None
    # Scene „Natürliches Licht“: the last command per light while the group follows the
    # day curve because of it (None = not switched by the scene).
    scene_items: dict[str, ProfileItem] | None = None
    scene_left: set[str] = field(default_factory=set)  # set differently since → left alone
    scene_settled_at: float = 0.0
    # Hue-like warning before "no motion → off": brightness of each light before dimming.
    dim_restore: dict[str, int] | None = None
    # „Hell / zurück auf normal“ made the light bright: whose light it was before
    # ("mode" or "other") and what the lamps showed, for the second press.
    bright_over: str | None = None
    bright_before: list[ProfileItem] = field(default_factory=list)
    # The light group motion switched on. A Zustandsvariante can split the room
    # differently while the light is on; the old group still has to go off again.
    motion_group: Room | None = field(default=None, repr=False)
    # Motion sensor or contact that gave this light last; it can have a scene of its own.
    lit_by: str = ""
    # Motion sensor whose lux limit allowed the lights to switch on.
    bright_off_motion_sensor: str | None = None
    bright_off_rule: tuple[str, float, int] | None = None
    bright_off_cancel: Callable[[], None] | None = field(default=None, repr=False)
    # Lamps that are not on by motion because it is bright enough, while those with an
    # „Ausnahme“ from that are. Only counts as long as `auto_on` is set.
    held_back: frozenset[str] = frozenset()
    last_event: str = ""
    last_event_at: float | None = None
    off_cancel: Callable[[], None] | None = field(default=None, repr=False)
    pause_cancel: Callable[[], None] | None = field(default=None, repr=False)


class RoomEngine:
    """Applies the active mode's room rules to live HA events."""

    def __init__(
        self,
        hass: HomeAssistant,
        get_config: Callable[[], Configuration],
        get_mode: Callable[[], LightProfile],
        *,
        now: Callable[[], float] = time.time,
        now_hm: Callable[[], str] | None = None,
        call_later: CallLater,
        delivery: SmartDelivery | None = None,
        on_change: Callable[[], None] | None = None,
        get_phase: Callable[[], DayMoment | None] | None = None,
        get_day: Callable[[], DayClock | None] | None = None,
        log: ActivityLog | None = None,
    ) -> None:
        self.hass = hass
        self.log = log or ActivityLog(now=now, get_mode_name=lambda: self._get_mode().name)
        self._get_phase = get_phase or (lambda: None)
        self._get_config = get_config
        self._get_mode = get_mode
        self._now = now
        self._now_hm = now_hm or (lambda: time.strftime("%H:%M", time.localtime(self._now())))
        self._call_later = call_later
        self._on_change = on_change or (lambda: None)
        self.delivery = delivery or SmartDelivery(
            hass,
            now=self._now,
            call_later=self._call_later,
            on_change=self._on_change,
        )
        self.delivery.add_note_listener(self.record_delivery_note)
        self.states: dict[str, RoomRuntimeState] = {}
        # Contacts opened but still within their delay: (room id, entity) -> cancel.
        self._window_pending: dict[tuple[str, str], Callable[[], None]] = {}
        # Contacts set to "light_while_open" that switched the light on: closing them ends
        # it, also after the mode or the rule has changed in the meantime.
        self._contact_lit: set[tuple[str, str]] = set()
        # Running "Strom aus" timers: Vorschalt-Schalter -> (cancel, unix time).
        self._power_off: dict[str, tuple[Callable[[], None], float]] = {}
        # Counts the commands per room and light group, see `_command_token`.
        self._commands: dict[str, int] = {}
        # Light group -> its lamps, see `lamps_in`.
        self._lamps_in: dict[str, list[str]] = {}
        # Room -> last step of a comparison with the test light, see `hold_test_light`.
        self._tested_at: dict[str, float] = {}
        self.base = BaseLightControl(self, get_day or (lambda: None), started_at=now())
        self.quiet = QuietLocks(self)
        self.auto = AutoOff(now, self._is_on)
        self.live = LiveRules(self)
        self.tests = LightTests(self)
        self.devices = DeviceLightControl(self, hass, self.delivery)
        # From here on the rooms see lamps with a Gerätelicht as if there was no device.
        self.hass = self.delivery.hass = self.devices.view

    # ------------------------------------------------------------------ helpers
    def _eff(self, room: Room, mode: LightProfile | None = None) -> Room:
        """The room with the light assignment of `mode` (default: the active mode).

        An active Zustandsvariante with own lights makes every motion sensor of
        the room switch only those lights.
        """
        mode = mode or self._get_mode()
        settings = mode.rooms.get(room.id)
        room = room.with_mode_targets(settings)
        variant = self.active_variant(room, mode)
        if variant is not None and variant.lights and room.motion_sensors:
            lights = [e for e in variant.lights if e in room.lights]
            room = replace(
                room,
                motion_targets={
                    **room.motion_targets,
                    **{s: list(lights) for s in room.motion_sensors},
                },
            )
        return room if settings is None else self.with_lamps(room, settings.lamps_apart())

    def lamps_in(self, light: str) -> list[str]:
        """Single lamps of a light group; while it is unreachable those it had before."""
        if members := self.delivery.members(light):
            self._lamps_in[light] = members
        elif is_available(self.hass.states.get(light)):
            self._lamps_in.pop(light, None)
        return list(self._lamps_in.get(light, ()))

    def inside(self, room: Room, names: Iterable[str]) -> dict[str, str]:
        """Lamp -> light group, for those of `names` the room only has as part of a group."""
        raw = self._get_config().rooms.get(room.id) or room
        known = {*raw.lights, *room.power_switches}
        if not (names := [name for name in names if name not in known]):
            return {}
        found: dict[str, str] = {}
        for light in raw.lights:
            for lamp in self.lamps_in(light):
                if lamp in names:
                    found.setdefault(lamp, light)
        return found

    def with_lamps(self, room: Room, names: Iterable[str]) -> Room:
        """`room` with those of `names` that it only has as part of a light group.

        They are controlled by the same sensors and switches as their group, right after it
        in every list, so the first light of a control group stays the same (`_scope`).
        """
        if not (inside := self.inside(room, names)):
            return room

        def _spread(lights: list[str]) -> list[str]:
            out: list[str] = []
            for light in lights:
                out.append(light)
                out += [lamp for lamp, group in inside.items()
                        if group == light and lamp not in lights]
            return out

        return replace(
            room,
            lights=_spread(room.lights),
            motion_targets={k: _spread(v) for k, v in room.motion_targets.items()},
            switch_targets={k: _spread(v) for k, v in room.switch_targets.items()},
        )

    def _condition_holds(
        self,
        cond: VariantCondition,
        state_overrides: dict[str, str | None] | None = None,
    ) -> bool:
        if state_overrides is not None and cond.entity_id in state_overrides:
            current = state_overrides[cond.entity_id]
        else:
            current = _state(self.hass.states.get(cond.entity_id))
        if current is None:
            return False
        wanted = {w.strip().lower() for w in cond.state.split(",") if w.strip()}
        return str(current).lower() in wanted

    def _conditions_hold(
        self,
        conditions: list[VariantCondition],
        match: str,
        state_overrides: dict[str, str | None] | None = None,
    ) -> bool:
        results = [self._condition_holds(c, state_overrides) for c in conditions]
        return all(results) if match == "all" else any(results)

    def _in_time_window(self, t_from: str, t_to: str) -> bool:
        cur = self._now_hm()
        return (t_from <= cur <= t_to) if t_from <= t_to else (cur >= t_from or cur <= t_to)

    def _motion_window_reason(
        self, behavior: RoomBehavior, variant: RoomVariant | None
    ) -> str | None:
        t_from, t_to = behavior.motion_time_from, behavior.motion_time_to
        if variant is not None and variant.motion_time_from and variant.motion_time_to:
            t_from, t_to = variant.motion_time_from, variant.motion_time_to
        if t_from and t_to and not self._in_time_window(t_from, t_to):
            return f"außerhalb Zeitfenster {t_from}–{t_to}"
        return None

    def active_variant(
        self,
        room: Room,
        mode: LightProfile | None = None,
        *,
        state_overrides: dict[str, str | None] | None = None,
    ) -> RoomVariant | None:
        """First enabled Zustandsvariante of the room whose conditions hold."""
        settings = (mode or self._get_mode()).rooms.get(room.id)
        if settings is None:
            return None
        for variant in settings.variants:
            if (
                variant.enabled
                and variant.conditions
                and self._conditions_hold(variant.conditions, variant.match, state_overrides)
            ):
                return variant
        return None

    def _rs(self, room_id: str) -> RoomRuntimeState:
        return self.states.setdefault(room_id, RoomRuntimeState())

    @staticmethod
    def _scope(group: Room) -> str:
        """Groups are disjoint, so the first light identifies the group's timers."""
        if group.part_of:
            return group.part_of
        return f"{group.id}:{group.lights[0]}" if group.has_targets else group.id

    def _room_scopes(self, room_id: str) -> list[str]:
        return [room_id, *(k for k in self.states if k.startswith(f"{room_id}:"))]

    def _control(self, group: Room) -> RoomRuntimeState:
        return self._rs(self._scope(group))

    def _part(self, group: Room, lamps: list[str]) -> Room:
        """Only these lamps of a light group. What they get leaves the others alone."""
        return replace(group, lights=lamps, part_of=self._scope(group))

    def _orphan_groups(self, room: Room) -> list[Room]:
        """Groups motion switched on before the room was split differently.

        Which lights form a group depends on the active Zustandsvariante. When it
        starts or ends while the light is on, that group no longer exists, but its
        lights must still go off once the room is empty.
        """
        current = {self._scope(g) for g in room.control_groups()}
        return [
            rs.motion_group
            for scope in self._room_scopes(room.id)
            if scope not in current
            and (rs := self.states.get(scope)) is not None
            and rs.auto_on
            and rs.motion_group is not None
        ]

    def _timed_group(self, room: Room, group: Room) -> Room:
        """Whose timer switches these lights off: `group` itself, or the one motion
        switched on before the room was split."""
        rs = self.states.get(self._scope(group))
        if rs is None or not (rs.auto_on or rs.switch_on or rs.mode_on):
            for former in self._orphan_groups(room):
                if set(group.lights) <= set(former.lights):
                    return former
        return group

    def all_groups(self, room: Room) -> list[Room]:
        return [*room.control_groups(), *self._orphan_groups(room)]

    def effective_room(self, room_id: str) -> Room | None:
        room = self._get_config().rooms.get(room_id)
        return None if room is None else self._eff(room)

    def enabled_rooms(self) -> list[Room]:
        """Rooms IQLight controls right now, with the light assignment of the active mode."""
        return [
            self._eff(r) for r in self._get_config().ordered_rooms() if self.is_enabled(r.id)
        ]

    def _release_orphans(self, room: Room, lights: list[str]) -> None:
        """Forget former groups whose lights were all taken over by a switch or window."""
        for group in self._orphan_groups(room):
            if set(group.lights) <= set(lights):
                rs = self._control(group)
                self._cancel_off(rs)
                self._cancel_bright_off(rs, release=True)
                rs.auto_on = False
                rs.variant_applied = False
                rs.dim_restore = None

    def _own_lights(self, group: Room) -> list[str]:
        """Lights of `group` no other current group of the room is responsible for."""
        room = self._get_config().rooms.get(group.id)
        if room is None:
            return list(group.lights)
        taken: set[str] = set()
        for other in self._eff(room).control_groups():
            rs = self.states.get(self._scope(other))
            if (
                self._scope(other) != self._scope(group)
                and rs is not None
                and (rs.auto_on or rs.switch_on or rs.mode_on)
            ):
                taken.update(other.lights)
        return [e for e in group.lights if e not in taken]

    def _command_token(self, group: Room) -> tuple[int, int]:
        """Changes as soon as a newer command for this group (or the whole room) starts."""
        return self._commands.get(group.id, 0), self._commands.get(self._scope(group), 0)

    def _cancel_room_delivery(self, room_id: str) -> None:
        self.tests.taken(room_id)
        self._commands[room_id] = self._commands.get(room_id, 0) + 1
        for scope in self._room_scopes(room_id):
            self.delivery.cancel_scope(scope, notify=False)

    def _supersede_mode_items(self, lights: list[str]) -> None:
        """Motion, a switch or a window decides now: a mode item that still waits for one
        of these lights to come online must not switch it later on."""
        self.delivery.cancel_items(PROFILE_SCOPE, expand_targets(self.hass, lights))

    def _prepare_delivery(self, room: Room, *, grouped: bool) -> str:
        if grouped and room.part_of:
            self.tests.taken(room.id, room.lights)
            lamps = expand_targets(self.hass, room.lights)
            for scope in self._room_scopes(room.id):
                self.delivery.cancel_items(scope, lamps)
            self._commands[room.part_of] = self._commands.get(room.part_of, 0) + 1
            return room.part_of
        if grouped and room.has_targets:
            self.tests.taken(room.id, room.lights)
            # Supersede only these lights in any pending room-wide mode command.
            self.delivery.cancel_items(room.id, expand_targets(self.hass, room.lights))
            scope = self._scope(room)
            self._commands[scope] = self._commands.get(scope, 0) + 1
            self.delivery.cancel_scope(scope, notify=False)
            return scope
        self._cancel_room_delivery(room.id)
        return room.id

    def _note(self, room: Room, text: str) -> None:
        rs = self._rs(room.id)
        rs.last_event = text
        rs.last_event_at = self._now()
        _LOGGER.debug("IQLight %s: %s", room.name, text)
        if (action := current_action()) is not None and action.room_id == room.id:
            action.note(text)
        self._on_change()

    def _action(self, source: str, room: Room, **kwargs: Any):
        """Log everything switched inside this block as one entry of `room`."""
        return self.log.action(source, room_id=room.id, room_name=room.name, **kwargs)

    def record_delivery_note(self, scope: str, text: str) -> None:
        """Store Smart Delivery status notes on the matching room card."""
        room = self._get_config().rooms.get(scope.partition(":")[0])
        if room is not None:
            self._note(room, text)

    def master_enabled(self) -> bool:
        return bool(self._get_config().settings.enabled)

    def room_switch_on(self, room_id: str) -> bool:
        """Room switch state; only matters while the master switch is off."""
        return room_id in self._get_config().settings.enabled_rooms

    def is_enabled(self, room_id: str | None = None) -> bool:
        """True if IQLight controls this room (master on, or master off and room switch on)."""
        if self.master_enabled():
            return True
        return room_id is not None and self.room_switch_on(room_id)

    def any_enabled(self) -> bool:
        if self.master_enabled():
            return True
        return any(self.room_switch_on(rid) for rid in self._get_config().rooms)

    def _light_entity(self, target: str) -> str | None:
        if target.startswith(WLED_DEVICE_PREFIX):
            return device_light(self.hass, target)
        return target

    def relay_only(self, room: Room) -> bool:
        """True when every light of the room only switches on/off (relay, onoff light)."""
        targets = [t for t in room.lights if t not in room.power_switches]
        if not targets:
            return False
        for target in targets:
            if target.startswith("switch."):
                continue
            eid = self._light_entity(target)
            st = self.hass.states.get(eid) if eid else None
            modes = (getattr(st, "attributes", None) or {}).get("supported_color_modes")
            if not modes or list(modes) != ["onoff"]:
                return False
        return True

    def _behavior(self, mode: LightProfile, room: Room):
        return mode.room_behavior(room.id, relay=self.relay_only(room))

    def _is_on(self, entity_id: str) -> bool:
        entity_id = self._light_entity(entity_id)
        return bool(entity_id and _state(self.hass.states.get(entity_id)) == "on")

    def lights_on(self, room: Room) -> bool:
        return any(self._is_on(eid) for eid in room.lights)

    def motion_active(self, room: Room, mode: LightProfile | None = None) -> bool:
        return self._active_motion_sensor(room, mode or self._get_mode()) is not None

    @staticmethod
    def _used_sensors(room: Room, mode: LightProfile) -> list[str]:
        """The motion sensors of `room` that count in this mode."""
        overrides = mode.room_settings(room.id).sensor_overrides
        return [
            eid
            for eid in room.motion_sensors
            if (override := overrides.get(eid)) is None or override.enabled
        ]

    def windows_open(self, room: Room) -> list[str]:
        return [eid for eid in room.windows if self._is_on(eid)]

    def window_action_for(
        self, room: Room, window_eid: str, mode: LightProfile | None = None
    ) -> str:
        active_mode = mode or self._get_mode()
        settings = active_mode.room_settings(room.id)
        override = settings.window_overrides.get(window_eid)
        if override is not None and override.action:
            return override.action
        return self._behavior(active_mode, room).window_action

    def window_delay_for(
        self, room: Room, window_eid: str, mode: LightProfile | None = None
    ) -> float:
        active_mode = mode or self._get_mode()
        override = active_mode.room_settings(room.id).window_overrides.get(window_eid)
        if override is not None and override.delay_seconds is not None:
            return override.delay_seconds
        return self._behavior(active_mode, room).window_delay_seconds

    def blocking_windows_open(self, room: Room, mode: LightProfile | None = None) -> list[str]:
        active_mode = mode or self._get_mode()
        return [
            eid
            for eid in self.windows_open(room)
            if (room.id, eid) not in self._window_pending
            and self.window_action_for(room, eid, active_mode)
            in ("block_motion", "lights_off_and_block")
        ]

    def holding_contacts(self, room: Room, mode: LightProfile | None = None) -> list[str]:
        """Open doors/windows that keep the light on until they are closed."""
        return [
            eid
            for eid in self.windows_open(room)
            if (room.id, eid) not in self._window_pending
            and self.window_action_for(room, eid, mode) == "light_while_open"
        ]

    def _paused_until(self, group: Room) -> float | None:
        """When motion may switch this light group again, None if it may now.

        Infinite after a wall switch press, as long as a sensor still sees somebody.
        """
        if (lock := self.quiet.lock_for(group)) is not None:
            return lock.until
        rs = self.states.get(self._scope(group))
        until = rs.paused_until if rs is not None else None
        return until if until and until > self._now() else None

    def _pause_status(self, room: Room) -> tuple[Room | None, bool]:
        """(group, partially paused): a full pause ends with the group that is free first."""
        groups = [
            g for g in self._eff(room).control_groups() if g.motion_sensors or not g.has_targets
        ]
        paused = [(until, g) for g in groups if (until := self._paused_until(g)) is not None]
        if paused and len(paused) == len(groups):
            return min(paused, key=lambda entry: entry[0])[1], False
        return None, bool(paused)

    def is_paused(self, room_id: str) -> bool:
        """True if motion is paused for every light of the room it could switch."""
        room = self._get_config().rooms.get(room_id)
        return room is not None and self._pause_status(room)[0] is not None

    def group_paused(self, group: Room) -> bool:
        return self._paused_until(group) is not None

    def _pause_view(self, group: Room | None) -> dict[str, float | None]:
        """For the panel: the end time, or the required quiet time while motion is seen."""
        until = None if group is None else self._paused_until(group)
        lock = None if group is None else self.quiet.lock_for(group)
        return {
            "paused_until": None if until == math.inf else until,
            "quiet_minutes": lock.minutes if lock is not None and not lock.after_on else None,
            "switch_pause_minutes": lock.minutes if lock is not None and lock.after_on else None,
        }

    def _cancel_off(self, rs: RoomRuntimeState) -> None:
        rs.off_at = None
        rs.off_soon = False
        if rs.off_cancel is not None:
            rs.off_cancel()
            rs.off_cancel = None

    def _cancel_pause(self, rs: RoomRuntimeState) -> None:
        if rs.pause_cancel is not None:
            rs.pause_cancel()
            rs.pause_cancel = None

    @staticmethod
    def _cancel_bright_off(rs: RoomRuntimeState, *, release: bool = False) -> None:
        if rs.bright_off_cancel is not None:
            rs.bright_off_cancel()
        rs.bright_off_cancel = None
        rs.bright_off_rule = None
        if release:
            rs.bright_off_motion_sensor = None

    def _bright_off_lux_sensor(self, room: Room, mode: LightProfile) -> str | None:
        behavior = mode.room_behavior(room.id)
        if behavior.motion_bright_off_seconds is not None:
            return behavior.motion_lux_sensor or room.lux_sensor
        return None

    def rooms_for(self, entity_id: str) -> list[tuple[Room, str]]:
        """Rooms an entity belongs to, with its role there."""
        found: list[tuple[Room, str]] = []
        mode = self._get_mode()
        for raw_room in self._get_config().rooms.values():
            room = self._eff(raw_room)
            if entity_id in room.motion_sensors:
                found.append((room, "motion"))
            if entity_id in room.switches:
                found.append((room, "switch"))
            if entity_id in room.windows:
                found.append((room, "window"))
            if entity_id == self._bright_off_lux_sensor(room, mode):
                found.append((room, "lux"))
            settings = mode.rooms.get(raw_room.id)
            if settings is not None and any(
                variant.enabled
                and variant.apply_immediately
                and any(c.entity_id == entity_id for c in variant.conditions)
                for variant in settings.variants
            ):
                found.append((room, "variant"))
            if (base := self.base.config(raw_room.id, mode)) is not None:
                if any(
                    c.entity_id == entity_id for c in (*base.conditions, *base.pause_conditions)
                ):
                    found.append((room, "base"))
                if entity_id in base.wake_sensors:
                    found.append((room, "wake"))
        return found

    def tracked_entities(self) -> list[str]:
        out: set[str] = set()
        prefix = f"{DEVICE_TRIGGER_DOMAIN}."
        mode = self._get_mode()
        out.update(self.devices.tracked())
        for room in self._get_config().rooms.values():
            out.update(room.motion_sensors)
            out.update(e for e in room.switches if not e.startswith(prefix))
            out.update(room.windows)
            if lux_sensor := self._bright_off_lux_sensor(room, mode):
                out.add(lux_sensor)
            settings = mode.rooms.get(room.id)
            if settings is not None:
                for variant in settings.variants:
                    if variant.enabled and variant.apply_immediately:
                        out.update(c.entity_id for c in variant.conditions)
            for rule in room.power_rules_for(settings).values():
                out.update(self._warm_sensors(rule))
            if (base := self.base.config(room.id, mode)) is not None:
                out.update(c.entity_id for c in (*base.conditions, *base.pause_conditions))
                out.update(base.wake_sensors)
        return sorted(out)

    def tracked_power_switches(self) -> list[str]:
        rooms = self._get_config().rooms.values()
        return sorted({eid for room in rooms for eid in room.power_switches})

    def tracked_lights(self) -> list[str]:
        """Every light a room card shows, incl. the light behind a WLED device."""
        return sorted(
            {
                eid
                for room in self._get_config().rooms.values()
                for target in self._eff(room).lights
                if (eid := self._light_entity(target))
            }
        )

    def tracked_device_triggers(self) -> list[str]:
        prefix = f"{DEVICE_TRIGGER_DOMAIN}."
        out: set[str] = set()
        for room in self._get_config().rooms.values():
            out.update(e for e in room.switches if e.startswith(prefix))
        return sorted(out)

    async def async_device_trigger_fired(self, trigger_id: str) -> None:
        """Dispatch a fired Home Assistant device trigger to matching rooms."""
        for room, role in self.rooms_for(trigger_id):
            if role == "switch" and self.is_enabled(room.id):
                await self.async_switch_pressed(room, trigger_id)

    async def _call(self, domain: str, service: str, data: dict[str, Any]) -> str | None:
        try:
            await async_switch(self.hass, domain, service, data)
            return None
        except Exception as err:  # noqa: BLE001
            return f"{domain}.{service}: {err}"

    async def _lights(
        self,
        room: Room,
        on: bool,
        brightness_pct: int | None = None,
        transition: float | None = None,
        kelvin: int | None = None,
        rgb: list[int] | None = None,
        *,
        grouped: bool = True,
        targets: list[str] | None = None,
        append: bool = False,
        prepared: bool = False,
        own: dict[str, LightChoice] | None = None,
    ) -> tuple[int, list[str]]:
        """Switch the lamps of `room` (or just `targets`) all alike; `own`: except these.

        `prepared`: the caller has already ended what was on its way to these lamps.
        """
        scope = (
            self._scope(room)
            if append or prepared
            else self._prepare_delivery(room, grouped=grouped)
        )
        targets = room.lights if targets is None else targets
        lights = list(dict.fromkeys(
            entity for target in targets
            if (entity := self._light_entity(target)) and entity.startswith("light.")
        ))
        from_group: dict[str, LightCalibration] = {}
        if on and own:
            items = [ProfileItem(entity_id=eid, state="on") for eid in lights]
            groups, lights = lights, [i.entity_id for i in self.split_groups(items, own)]
            from_group = self._group_calibrations(groups, lights)
        elif not on:
            lights = self._spare_lamps(room, lights)
        switches = [e for e in targets if e.startswith("switch.")]
        service = "turn_on" if on else "turn_off"
        applied = 0
        errors: list[str] = []
        power_switched_on = False

        fade: dict[str, Any] = {} if transition is None else {"transition": transition}

        if not on:
            if lights:
                err = await self._call("light", service, {"entity_id": lights, **fade})
                if err:
                    errors.append(err)
                else:
                    applied += len(lights)
            if switches:
                err = await self._call("switch", service, {"entity_id": switches})
                if err:
                    errors.append(err)
                else:
                    applied += len(switches)
            return applied, errors

        sw_applied, sw_errors, power_switched_on = await self.delivery.turn_on_power_switches(
            [] if append and not any(e.startswith(WLED_DEVICE_PREFIX) for e in targets)
            else room.power_switches
        )
        applied += sw_applied
        errors.extend(sw_errors)

        own = own or {}
        looks = self._looks_of_groups(own) | {self._light_entity(t): own[t] for t in own}
        # Lamps that get the same: brightness, white, rgb_color, rgbw_color.
        online_lights: dict[tuple[Any, ...], list[str]] = {}
        onoff_lights: list[str] = []
        online_switches: list[str] = []
        offline_items: list[ProfileItem] = []
        verify_items: list[ProfileItem] = []
        cfg = self._get_config()
        calibrations = cfg.light_calibrations
        # "On" normally means the last brightness and colour. After the Grundlicht that
        # would be the dimmed light, so these lamps get full brightness and a normal white.
        dimmed = (
            self.base.leaves_traces(room)
            if brightness_pct is None or not (kelvin or rgb)
            else {}
        )

        for eid in lights:
            st = self.hass.states.get(eid)
            modes = (getattr(st, "attributes", None) or {}).get("supported_color_modes")
            onoff = bool(modes) and set(modes) == {"onoff"}
            pct = 100 if brightness_pct is None and eid in dimmed else brightness_pct
            target_rgb = None if onoff else (list(rgb) if rgb else None)
            target_kelvin = (
                None
                if target_rgb
                else (kelvin if not modes or "color_temp" in modes else None)
            )
            if (look := looks.get(eid)) is not None and not onoff:
                pct, target_rgb = look.brightness_pct, look.rgb
                if look.kelvin and self.supports_kelvin(eid):
                    target_kelvin = look.kelvin
                    target_rgb = None
                elif target_rgb:
                    target_kelvin = None
            target_pct = None if onoff else pct
            if (
                not (kelvin or target_kelvin or target_rgb)
                and dimmed.get(eid)
                and self.supports_kelvin(eid)
            ):
                target_kelvin = self._white_now()
            item = ProfileItem(
                entity_id=eid,
                state="on",
                brightness=None if onoff or pct is None else max(1, round(pct * 255 / 100)),
                color_temp_kelvin=target_kelvin,
                rgb_color=list(target_rgb) if target_rgb else None,
                # Keep "ohne Fade" for lights delivered later.
                transition=0.0 if transition == 0 else None,
            )
            if (cal := from_group.get(eid)) is not None:
                item = calibrate_profile_item(item, cal, modes or ())
                if target_pct is not None:
                    target_pct = cal.lamp_brightness(target_pct, full=100)
            if st is not None and not is_available(st):
                offline_items.append(item)
                continue
            attrs = getattr(st, "attributes", None) or {}
            cal = calibrations.get(eid)
            is_combined = "iqlight_combined_id" in attrs or eid.startswith("light.iqlight_")
            sent = item
            if cal is not None and not is_combined:
                if target_pct is not None:
                    target_pct = cal.lamp_brightness(target_pct, full=100)
                sent = calibrate_profile_item(item, cal, modes or ())
            if onoff:
                onoff_lights.append(eid)
            else:
                colors = (tuple(c) if c else None for c in (sent.rgb_color, sent.rgbw_color))
                values = (target_pct, sent.color_temp_kelvin, *colors)
                online_lights.setdefault(values, []).append(eid)
            if power_switched_on:
                waiting, check = self.delivery.after_power_on(item, set(lights))
                offline_items.extend(waiting)
                verify_items.extend(check)
            elif needs_verify(st):
                verify_items.append(item)

        for eid in switches:
            st = self.hass.states.get(eid)
            item = ProfileItem(entity_id=eid, state="on")
            if st is not None and not is_available(st):
                offline_items.append(item)
            else:
                online_switches.append(eid)
                if power_switched_on or needs_verify(st):
                    verify_items.append(item)

        if onoff_lights:
            err = await self._call("light", service, {"entity_id": onoff_lights})
            if err:
                errors.append(err)
            else:
                applied += len(onoff_lights)

        async def _turn_on(values: tuple[Any, ...], entities: list[str]) -> str | None:
            names = ("brightness_pct", "color_temp_kelvin", "rgb_color", "rgbw_color")
            data = {k: v for k, v in zip(names, values, strict=True) if v is not None}
            return await self._call("light", service, {"entity_id": entities, **fade, **data})

        # Together, so that lamps with different values come on at the same moment.
        outcomes = await asyncio.gather(
            *(_turn_on(values, entities) for values, entities in online_lights.items())
        )
        for err, entities in zip(outcomes, online_lights.values(), strict=True):
            if err:
                errors.append(err)
            else:
                applied += len(entities)
        if online_switches:
            err = await self._call("switch", service, {"entity_id": online_switches})
            if err:
                errors.append(err)
            else:
                applied += len(online_switches)

        self.delivery.queue_room_items(
            scope,
            offline_items,
            verify_items=verify_items,
            power_switched_on=power_switched_on,
            transition=0.0,
        )
        return applied, errors

    def _effective_motion_off(
        self,
        room: Room,
        mode: LightProfile,
        override: SensorOverride | None = None,
    ) -> tuple[str, str | None]:
        """Resolve (action, off_scene) for when motion ends in this room/mode."""
        behavior = self._behavior(mode, room)
        settings = mode.room_settings(room.id)
        action = (
            (override.off_action if override and override.off_action else None)
            or behavior.motion_off_action
            or "off"
        )
        off_scene = (
            (override.off_scene if override and override.off_scene else None)
            or settings.motion_off_scene
        )
        if action == "scene" and not off_scene:
            action = "off"
        if action == "restore" and not self._has_mode_light(settings):
            # Nothing to go back to: without this the light would stay on forever.
            action = "off"
        return action, off_scene

    @staticmethod
    def _has_mode_light(settings: ModeRoomSettings) -> bool:
        """True if the mode defines what this room's light looks like without motion."""
        return (
            settings.on_activate in ("off", "light")
            or (settings.on_activate == "scene" and bool(settings.activate_scene))
            or (settings.on_activate == "items" and bool(settings.items))
        )

    def _expanded_light_set(self, lights: list[str]) -> set[str]:
        """Include both selected light entities and members of any selected light groups."""
        allowed = set(lights)
        for eid in lights:
            allowed.update(group_members(self.hass.states.get(eid)))
        return allowed

    def _scene_fits(self, lights: list[str], scene: str) -> bool:
        """HA scenes are atomic. Never fire an unknown or wider scene for a subset."""
        state = self.hass.states.get(scene)
        attrs = getattr(state, "attributes", None) or {}
        allowed = self._expanded_light_set(lights)
        if members := group_members(state):
            return all(e in allowed for e in members)
        # Philips Hue scenes omit `entity_id` and expose `group_name` matching their
        # Hue room/zone light entity (`is_hue_group: True`).
        group_name = attrs.get("group_name")
        if isinstance(group_name, str) and group_name.strip():
            target_name = group_name.strip().lower()
            for eid in lights:
                st = self.hass.states.get(eid)
                la = getattr(st, "attributes", None) or {}
                fname = la.get("friendly_name")
                if (
                    la.get("is_hue_group")
                    and isinstance(fname, str)
                    and fname.strip().lower() == target_name
                ):
                    return True
            async_all = getattr(self.hass.states, "async_all", None)
            if callable(async_all):
                for st in async_all():
                    if not str(getattr(st, "entity_id", "")).startswith("light."):
                        continue
                    la = getattr(st, "attributes", None) or {}
                    fname = la.get("friendly_name")
                    grp_members = group_members(st)
                    if (
                        la.get("is_hue_group")
                        and isinstance(fname, str)
                        and fname.strip().lower() == target_name
                        and grp_members
                        and all(m in allowed for m in grp_members)
                    ):
                        return True
        return False

    def _is_relay(self, entity_id: str) -> bool:
        attrs = getattr(self.hass.states.get(entity_id), "attributes", None) or {}
        return entity_id.startswith("switch.") or set(attrs.get("supported_color_modes") or []) == {
            "onoff"
        }

    def _scene_fits_except(
        self, lights: list[str], scene: str, exceptions: Iterable[str]
    ) -> bool:
        separate = set(exceptions)
        included = [self._light_entity(t) or t for t in lights if t not in separate]
        excluded = self._expanded_light_set([self._light_entity(t) or t for t in separate])
        return excluded.isdisjoint(self._scene_members(scene)) and self._scene_fits(included, scene)

    async def _input_scene(
        self,
        room: Room,
        groups: list[Room],
        scene: str,
        source: str,
        *,
        unrestricted: bool,
        with_relays: bool = False,
        targets: list[str] | None = None,
    ) -> ExecutionResult | None:
        """Apply one scene across eligible groups, None if it would escape the selection."""
        lights = targets if targets is not None else [eid for g in groups for eid in g.lights]
        scope = room.id
        if unrestricted:
            self._cancel_room_delivery(room.id)
        else:
            if not self._scene_fits(lights, scene):
                return None
            for group in groups:
                self._prepare_delivery(group, grouped=True)
            if len(groups) == 1:
                scope = self._scope(groups[0])
        relays = []
        if with_relays:
            for eid in lights:
                if self._is_relay(eid):
                    relays.append(eid)
        self._note(room, f"{source} → Szene {scene}")
        return await self.delivery.deliver_scene(
            scope,
            scene,
            watch_candidates=room.lights if unrestricted else lights,
            power_switches=room.power_switches,
            cancel_existing=False,
            accompanying_relays=relays,
        )

    async def _apply_mode_light(
        self,
        room: Room,
        settings: ModeRoomSettings,
        transition: float,
        *,
        grouped: bool = False,
        keep: set[str] | frozenset[str] = frozenset(),
    ) -> tuple[str | None, ExecutionResult]:
        """Apply what the mode defines for this room. Returns (description, result).

        `keep`: lamps "Licht aus" leaves alone, because the Grundlicht has them.
        """
        res = ExecutionResult(profile_id=f"room:{room.id}")
        restricted = grouped and room.has_targets
        if settings.on_activate in ("off", "light") and not room.lights:
            return None, res  # e.g. a room that only collects automations
        if settings.on_activate == "off":
            targets = [t for t in room.lights if t not in keep]
            if not targets:
                return None, res
            applied, errors = await self._lights(
                room, on=False, grouped=grouped, targets=targets
            )
            res.applied += applied
            res.errors.extend(errors)
            return "Licht aus", res
        if settings.on_activate == "light":
            values = settings.behavior
            res = await self.delivery.deliver_items(
                self._prepare_delivery(room, grouped=grouped),
                self._uniform_items(
                    room.lights,
                    values.activate_brightness_pct,
                    kelvin=values.activate_kelvin,
                    rgb=values.activate_rgb,
                ),
                power_switches=room.power_switches,
                transition=transition,
            )
            return f"Licht an ({values.activate_brightness_pct} %)", res
        if settings.on_activate == "scene" and settings.activate_scene:
            if restricted and not self._scene_fits(room.lights, settings.activate_scene):
                return "Szene außerhalb der Leuchtenauswahl", res
            res = await self.delivery.deliver_scene(
                self._prepare_delivery(room, grouped=grouped),
                settings.activate_scene,
                watch_candidates=room.lights,
                power_switches=room.power_switches,
            )
            return f"Szene {settings.activate_scene}", res
        if settings.on_activate == "items" and settings.items:
            items = [ProfileItem.from_dict(i) for i in settings.items]
            if restricted:
                targets = set(room.lights)
                targets.update(
                    device_preset(self.hass, eid)
                    for eid in room.lights if eid.startswith(WLED_DEVICE_PREFIX)
                )
                items = [i for i in items if i.entity_id in targets]
                if not items:
                    return None, res
            need_power = any(
                i.domain in ("scene", "select", "input_select")
                or (i.domain == "light" and i.state == "on")
                for i in items
            )
            res = await self.delivery.deliver_items(
                self._prepare_delivery(room, grouped=grouped),
                items,
                power_switches=room.power_switches if need_power else None,
                transition=transition,
            )
            return "Lichtstimmung gesetzt", res
        return None, res

    # --------------------------------------------------------------- mode switch
    async def async_apply_mode_lights(
        self, mode: LightProfile, transition: float = 1.0
    ) -> ExecutionResult:
        """Apply every room's 'on activate' light setting for `mode`."""
        total = ExecutionResult(profile_id=mode.id)
        rooms = [r for r in self._get_config().ordered_rooms() if self.is_enabled(r.id)]
        if not rooms:
            return total

        async def _apply(room: Room) -> ExecutionResult:
            with self._action("mode", room, mode=mode.name) as action:
                desc, res = await self._apply_mode_light(
                    self._eff(room, mode),
                    mode.room_settings(room.id),
                    transition,
                    keep=self.base.marked(room.id),
                )
                if desc:
                    action.note(f"Modus „{mode.name}“ → {desc}")
                return res

        for res in await asyncio.gather(*(_apply(room) for room in rooms)):
            total.applied += res.applied
            total.skipped += res.skipped
            total.errors.extend(res.errors)
        return total

    async def async_preview_room(
        self, room: Room, settings: ModeRoomSettings, transition: float = 1.0
    ) -> ExecutionResult:
        """Live-test one room's 'on activate' light setting without changing the active mode."""
        room = room.with_mode_targets(settings)
        with self._action("manual", room):
            desc, res = await self._apply_mode_light(room, settings, transition)
            if desc:
                self._note(room, f"Vorschau: {desc}")
        return res

    def hold_test_light(self, room: Room, lights: list[str]) -> None:
        """These lamps show a test light now: nothing that is still on its way changes it.

        The Tagesverlauf waits TEST_LIGHT_SECONDS after the last step of the comparison.
        Then it takes lamps that motion switched on back to the normal light.
        """
        self._tested_at[room.id] = self._now()
        self._supersede_mode_items(lights)
        for scope in self._room_scopes(room.id):
            self.delivery.cancel_items(scope, lights)
        for group in self._eff(room).control_groups():
            self._control(group).daylight_sent = None

    def shows_test_light(self, room_id: str) -> bool:
        tested_at = self._tested_at.get(room_id)
        return self.tests.running(room_id) or (
            tested_at is not None and self._now() - tested_at < TEST_LIGHT_SECONDS
        )

    async def async_test_light(
        self, room: Room, brightness_pct: int, kelvin: int
    ) -> ExecutionResult:
        """All lamps of the room at the same brightness and white, to compare them.

        Lamps behind a Vorschalt-Schalter follow as soon as they have power.
        """
        lights = [
            t for t in room.lights if (self._light_entity(t) or "").startswith("light.")
        ]
        items = self._uniform_items(lights, brightness_pct, kelvin=kelvin)
        for item in items:
            if item.color_temp_kelvin is not None:
                attrs = getattr(self.hass.states.get(item.entity_id), "attributes", None) or {}
                lo = attrs.get("min_color_temp_kelvin") or 0
                hi = attrs.get("max_color_temp_kelvin") or kelvin
                item.color_temp_kelvin = max(lo, min(hi, kelvin))
        self.base.yield_to(room.id, lights)
        self._cancel_room_delivery(room.id)
        self.hold_test_light(room, lights)
        return await self.delivery.deliver_items(
            room.id,
            items,
            power_switches=room.power_switches,
            transition=0.0,
            cancel_existing=False,
        )

    async def async_preview_base(
        self, room: Room, settings: ModeRoomSettings, part: str
    ) -> ExecutionResult:
        """Live-test the Grundlicht ("light") or what motion gives ("motion").

        Only for a few seconds, see light_test.py.
        """
        room = self.with_lamps(room.with_mode_targets(settings), settings.lamps_apart())
        base = self.base.for_lamps(room, settings.base_light)
        with self._action("manual", room) as action:
            if part == "motion":
                lamps = [t for group in self._motion_groups(room) for t in group.lights]
                self.tests.start(room.id, lamps, action)
                res = await self._preview_motion(room, settings)
            else:
                lamps = self.base.targets(room, base)
                self.tests.start(room.id, lamps, action)
                res = await self.apply_choice(
                    room,
                    lamps,
                    base.light,
                    "Vorschau Grundlicht",
                    own=self.base.exceptions(lamps, base),
                )
            self.tests.light_is_on(room.id)
        return res

    async def _preview_motion(self, room: Room, settings: ModeRoomSettings) -> ExecutionResult:
        # A light the mode itself sets would keep the motion light of the Grundlicht away.
        settings = replace(settings, use_global_activate=False, on_activate="keep")
        mode = replace(self._get_mode(), rooms={room.id: settings})
        groups = self._motion_groups(room)
        source = "Vorschau Licht bei Bewegung"
        res = await self._normal_motion_light(
            room, groups, mode, source, unrestricted=not room.has_targets
        )
        if res is None:
            res = ExecutionResult(profile_id=f"room:{room.id}")
            self._note(room, f"{source} → Licht an")
            for group in groups:
                applied, errors = await self._plain_motion_light(group, mode)
                res.applied += applied
                res.errors.extend(errors)
        return res

    async def async_mode_activated(
        self, mode: LightProfile, transition: float = 1.0, *, apply_lights: bool = True
    ) -> ExecutionResult:
        """Reset room timers and apply each room's 'on activate' action of the new mode."""
        rooms = [r for r in self._get_config().ordered_rooms() if self.is_enabled(r.id)]
        before = {r.id: self.base.lit(r.id) for r in rooms}
        for room in rooms:
            if any(settings.power_rules for profile in self._get_config().profiles.values()
                   if (settings := profile.rooms.get(room.id)) is not None):
                self.restart_power(room)
            self.reset_room(room.id)
            if apply_lights:
                self.base.begin(self._eff(room, mode), mode)
            else:
                self.base.adopt(self._eff(room, mode), mode)
        total = (
            await self.async_apply_mode_lights(mode, transition)
            if apply_lights
            else ExecutionResult(profile_id=mode.id)
        )
        for room in rooms:
            settings = mode.room_settings(room.id)
            if settings.on_activate in MODE_LIGHT_ACTIONS:
                for group in self._eff(room, mode).control_groups():
                    self._control(group).mode_on = True
            elif settings.on_activate == "keep":
                if apply_lights and mode.id != FREE_DESIGN_PROFILE_ID:
                    await self._leave_base_light(room, mode, before[room.id])
                # Lights left on by the previous mode (e.g. party → Natürliches Licht)
                # are handed to motion control so they do not stay on forever.
                self.adopt_leftover_light(room, mode)
        await asyncio.gather(
            *(self.base.async_send(self._eff(r, mode), "Grundlicht an") for r in rooms)
        )
        total.errors.extend(await self.async_sync_automations(mode, rooms))
        # Devices that are running keep their light, but by the rules of the new mode.
        self.devices.mode_changed()
        await self.devices.async_update()
        self.update_power()
        self._on_change()
        return total

    async def _leave_base_light(
        self, room: Room, mode: LightProfile, lamps: list[str]
    ) -> None:
        """The new mode has no Grundlicht here: without this its lamps would stay on."""
        lamps = [t for t in lamps if t not in self.base.marked(room.id)]
        room = self.with_lamps(self._eff(room, mode), lamps)
        if lamps := [t for t in lamps if t not in self.set_by_mode(room, mode)]:
            await self.base.async_switch_off(
                room, lamps, f"Modus „{mode.name}“ → Grundlicht aus"
            )

    def set_by_mode(self, room: Room, mode: LightProfile) -> set[str]:
        """Lamps of the room the mode's own light list switches."""
        entities: set[str] = set()
        for item in mode.items:
            if item.domain == "scene":
                entities |= self._scene_members(item.entity_id)
            else:
                entities.add(item.entity_id)
        if not entities:
            return set()
        entities = self._expanded_light_set(sorted(entities))
        return {
            target
            for target in room.lights
            if entities.intersection(expand_targets(self.hass, [target]))
            or entities.intersection(self._expanded_light_set([self._light_entity(target) or ""]))
        }

    async def async_sync_automations(
        self, mode: LightProfile, rooms: list[Room] | None = None
    ) -> list[str]:
        """Switch each room's special-case automations on/off for `mode`.

        Only rooms IQLight controls right now are touched. An automation linked in
        several rooms stays on if any of them wants it on.
        """
        enabled = [r for r in self._get_config().ordered_rooms() if self.is_enabled(r.id)]
        wanted: dict[str, bool] = {}
        for room in enabled:
            for eid, on in room.automation_states(mode.id, mode.rooms.get(room.id)).items():
                wanted[eid] = wanted.get(eid, False) or on
        if rooms is not None:
            touched = {
                eid for room in rooms
                for eid in room.automation_states(mode.id, mode.rooms.get(room.id))
            }
            wanted = {eid: on for eid, on in wanted.items() if eid in touched}
        errors: list[str] = []
        text = f"Automatisierungen für Modus „{mode.name}“ umgeschaltet"
        with self.log.action("mode", mode=mode.name, text=text):
            for eid, on in wanted.items():
                st = self.hass.states.get(eid)
                if st is None:
                    errors.append(f"Automatisierung nicht gefunden: {eid}")
                    continue
                if (_state(st) == "on") == on:
                    continue
                service = "turn_on" if on else "turn_off"
                err = await self._call("automation", service, {"entity_id": eid})
                if err:
                    errors.append(err)
        return errors

    def adopt_leftover_light(self, room: Room, mode: LightProfile) -> None:
        for group in self._eff(room, mode).control_groups():
            self._adopt_group(group, mode)

    def _adopt_group(self, room: Room, mode: LightProfile) -> None:
        behavior = self._behavior(mode, room)
        if self.holding_contacts(room, mode) and self.lights_on(room):
            # On until the door/window is closed, with or without a motion sensor.
            lit = [t for t in room.lights if self._is_on(t)]
            if not self._control(room).mode_on and not self.base.keeps(room, lit, mode):
                self._own_by_motion(room, self._motion_off_rule(room, mode, None))
            return
        if (
            not self._used_sensors(room, mode)
            or not behavior.motion_enabled
            or (rule := self._normal_off_rule(room, mode)).stays_on
            or not self.lights_on(room)
            or self._motion_window_reason(behavior, self.active_variant(room, mode)) is not None
        ):
            return
        rs = self._control(room)
        if rs.mode_on:
            return  # light the mode set on purpose stays (e.g. after a pause)
        if self.base.keeps(room, [t for t in room.lights if self._is_on(t)], mode):
            return  # so does the Grundlicht
        rs.off_soon = False
        bright = self._motion_brightness_reason(room, behavior, None)
        rs.held_back = self._kept_dark(room, mode, bright, lit=True)
        rs.auto_on = True
        rs.motion_group = room
        rs.off_rule = rule
        if not self.motion_active(room, mode):
            self._schedule_off(room, self._off_time(room, mode))

    # -------------------------------------------------------------------- events
    async def async_handle_state_change(self, entity_id: str, old: Any, new: Any) -> None:
        # At the same time: neither the power nor the light at the sensor waits.
        work = [self._room_event(entity_id, old, new)]
        if _state(new) == "on" and _state(old) != "on" and self._warmed_by(entity_id):
            work.insert(0, self._prewarm(entity_id))
        if entity_id in self.devices.tracked():
            work.insert(0, self.devices.async_update(entity_id, new))
        if len(work) == 1:
            await work[0]
        else:
            await asyncio.gather(*work)

    async def _room_event(self, entity_id: str, old: Any, new: Any) -> None:
        if _state(old) != _state(new):
            self.auto.sensor_changed(entity_id, sure={_state(old), _state(new)} == {"on", "off"})
        for room, role in self.rooms_for(entity_id):
            if not self.is_enabled(room.id):
                continue
            if role == "motion":
                old_s, new_s = _state(old), _state(new)
                self.quiet.follow(room.id)
                if new_s == "on" and old_s != "on":
                    await self.async_motion_detected(room, entity_id)
                elif old_s == "on" and new_s != "on":
                    await self.async_motion_cleared(room, entity_id)
            elif role == "switch":
                if is_switch_press(entity_id, old, new):
                    await self.async_switch_pressed(room, entity_id)
            elif role == "lux" and _state(old) != _state(new):
                for group in (*room.control_groups(), *self._orphan_groups(room)):
                    rs = self.states.get(self._scope(group))
                    if rs is not None and rs.bright_off_motion_sensor is not None:
                        if rs.bright_off_rule and not self._above_lux(new, rs.bright_off_rule[1]):
                            self._cancel_bright_off(rs)
                        self._refresh_bright_off(group, rs)
            elif role == "window":
                old_s, new_s = _state(old), _state(new)
                key = (room.id, entity_id)
                lit = key in self._contact_lit or (
                    old_s == "on"
                    and key not in self._window_pending
                    and self.window_action_for(room, entity_id) == "light_while_open"
                )
                if new_s == "on" and old_s not in ("on", *_INVALID):
                    await self.async_window_opened(room, entity_id)
                elif lit and new_s in _INVALID:
                    # Lost its connection while open: nobody is left in the dark. If it
                    # comes back closed, the light goes off then.
                    self._contact_lit.add(key)
                elif (old_s == "on" or lit) and new_s != "on":
                    await self.async_window_closed(room, entity_id)
            elif role == "variant":
                await self.async_variant_changed(room, entity_id, old, new)
            elif role == "base":
                await self.base.async_tick(room.id)
            elif role == "wake" and _state(new) == "on" and _state(old) != "on":
                await self.base.async_wake(room, entity_id)

    async def async_variant_changed(
        self, room: Room, entity_id: str, old: Any, new: Any
    ) -> None:
        """React immediately when an `apply_immediately` Zustandsvariante starts or ends."""
        raw_room = self._get_config().rooms.get(room.id) or room
        if not self.is_enabled(raw_room.id):
            return
        old_s, new_s = _state(old), _state(new)
        if old_s in _INVALID or new_s in _INVALID or old_s == new_s:
            return
        mode = self._get_mode()
        before = self.active_variant(raw_room, mode, state_overrides={entity_id: old_s})
        after = self.active_variant(raw_room, mode)
        if before == after:
            return
        if after is not None and after.apply_immediately and after.light_mode != "disabled":
            await self._variant_started(raw_room, mode, after, entity_id)
        elif before is not None and before.apply_immediately and before.light_mode != "disabled":
            await self._variant_ended(raw_room, mode, before, entity_id)

    async def _variant_started(
        self, raw_room: Room, mode: LightProfile, variant: RoomVariant, entity_id: str
    ) -> None:
        if not self._behavior(mode, raw_room).motion_enabled or self.blocking_windows_open(
            raw_room, mode
        ):
            return
        if variant.motion_time_from and variant.motion_time_to:
            t_from, t_to = variant.motion_time_from, variant.motion_time_to
            if not self._in_time_window(t_from, t_to):
                self._note(
                    raw_room,
                    f"Zustand „{variant.name}“ ignoriert (außerhalb Zeitfenster {t_from}–{t_to})",
                )
                return
        room = self._eff(raw_room, mode)
        groups = self._motion_groups(room)
        if not groups:
            return
        with self._action("motion", room, trigger=entity_id):
            self._supersede_mode_items([eid for g in groups for eid in g.lights])
            for group in groups:
                self.base.yield_to(group.id, group.lights)
                rs = self._control(group)
                self._end_pause(group)
                rs.scene_items = None
                rs.switch_on = False
                rs.mode_on = False
                rs.held_back = frozenset()
                self._follow_motion_rule(group, mode, variant_applied=True)

            source = f"Zustand ({variant.name})"
            unrestricted = not room.has_targets
            shown: ExecutionResult | bool | None
            if variant.light_mode == "scene" and variant.scene:
                shown = await self._input_scene(
                    room, groups, variant.scene, source, unrestricted=unrestricted
                )
            elif variant.light_mode == "color":
                await self._motion_color(
                    room, groups, variant.brightness_pct, variant.rgb_color, source
                )
                shown = True
            else:
                shown = await self._normal_motion_light(
                    room, groups, mode, source, unrestricted=unrestricted
                )
            if not shown:
                self._note(room, f"{source} → Licht an")
                for group in groups:
                    await self._plain_motion_light(group, mode)
            for group in groups:
                self._schedule_motion_off(group, mode)
        self._on_change()

    async def _variant_ended(
        self, raw_room: Room, mode: LightProfile, variant: RoomVariant, entity_id: str
    ) -> None:
        """Back to the normal light, but only where the light is still on."""
        room = self._eff(raw_room, mode)
        orphans = self._orphan_groups(room)
        groups: list[Room] = []
        for group in self._motion_groups(room):
            rs = self._control(group)
            took_over = self._take_from_orphans(group, orphans)
            if not (rs.variant_applied or rs.auto_on or took_over):
                continue
            if self.group_paused(group):
                rs.variant_applied = False
            elif not self.lights_on(group):
                self._cancel_off(rs)
                rs.auto_on = False
                rs.variant_applied = False
                rs.dim_restore = None
            else:
                groups.append(group)

        if groups:
            with self._action("motion", room, trigger=entity_id):
                source = f"Zustand beendet ({variant.name})"
                lit = [self._lit_by_motion(group) for group in groups]
                unrestricted = not room.has_targets and lit == room.control_groups()
                if not await self._normal_motion_light(
                    room, lit, mode, source, unrestricted=unrestricted
                ):
                    self._note(room, f"{source} → Normalbetrieb")
                    for group in lit:
                        own = self.own_looks(
                            group.lights, mode.room_settings(room.id).motion_light_overrides
                        )
                        if targets := [t for t in group.lights if t in own]:
                            await self._plain_motion_light(group, mode, targets)
                for group in groups:
                    self._follow_motion_rule(group, mode, variant_applied=False)
                    if self._behavior(mode, raw_room).motion_enabled:
                        self._schedule_motion_off(group, mode)
        self._on_change()

    @staticmethod
    def _motion_groups(room: Room) -> list[Room]:
        """The groups a Zustandsvariante is for: those with a sensor, if some have one."""
        groups = room.control_groups()
        if room.has_targets and room.motion_sensors:
            return [g for g in groups if g.motion_sensors]
        return groups

    def _take_from_orphans(self, group: Room, orphans: list[Room]) -> bool:
        """End former groups that share lights with `group`. True if motion had one on."""
        active = False
        for orphan in orphans:
            if set(orphan.lights) & set(group.lights):
                rs = self._control(orphan)
                active = active or rs.variant_applied or rs.auto_on
                self._cancel_off(rs)
                rs.auto_on = False
                rs.variant_applied = False
                rs.dim_restore = None
        return active

    def _follow_motion_rule(
        self, group: Room, mode: LightProfile, *, variant_applied: bool
    ) -> None:
        """From now on the light of `group` goes off like after motion."""
        rs = self._control(group)
        self._cancel_off(rs)
        if not rs.auto_on:
            rs.held_back = frozenset()
        rs.auto_on = True
        rs.variant_applied = variant_applied
        rs.motion_group = group
        rs.dim_restore = None
        rs.bright_over = None
        rs.off_rule = self._motion_off_rule(group, mode, None)

    def _schedule_motion_off(self, group: Room, mode: LightProfile) -> None:
        """Start the timer of `_follow_motion_rule` unless somebody is moving right now."""
        rs = self._control(group)
        if (
            group.motion_sensors
            and rs.off_rule is not None
            and not rs.off_rule.stays_on
            and not self.motion_active(group, mode)
        ):
            self._schedule_off(group, self._off_time(group, mode))

    async def _normal_motion_light(
        self,
        room: Room,
        groups: list[Room],
        mode: LightProfile,
        source: str,
        *,
        unrestricted: bool,
        sensor_looks: dict[str, LightChoice] | None = None,
    ) -> ExecutionResult | None:
        """The light the room gives for motion. None if it only says "Licht an"."""
        settings = mode.room_settings(room.id)
        sensor_looks = sensor_looks or {}
        own = settings.motion_light_overrides | sensor_looks
        if (light := settings.motion_light) is not None:
            lamps = [t for g in groups for t in g.lights]
            own = self.own_looks(lamps, sensor_looks if light.mode == "scene" else own)
            return await self.apply_choice(
                room,
                lamps,
                light,
                source,
                own={lamp: look.coloured_like(light) for lamp, look in own.items()},
                overlay_scene=bool(sensor_looks) and light.mode == "scene",
            )
        phase = self.daylight_phase(room, mode)
        if phase is not None:
            return await self._apply_daylight(
                room, groups, phase, settings, unrestricted=unrestricted, source=source,
                own=own, priority=set(sensor_looks),
            )
        if scene := settings.motion_scene:
            if sensor_looks:
                lamps = [t for group in groups for t in group.lights]
                if not self._scene_fits_except(lamps, scene, sensor_looks):
                    return None
                return await self.apply_choice(
                    room, lamps, LightChoice(mode="scene", scenes=[scene]), source,
                    own=sensor_looks, overlay_scene=True,
                )
            return await self._input_scene(
                room, groups, scene, source, unrestricted=unrestricted
            )
        return None

    async def _plain_motion_light(
        self, group: Room, mode: LightProfile, targets: list[str] | None = None, *,
        sensor_looks: dict[str, LightChoice] | None = None,
        prepared: bool = False,
    ) -> tuple[int, list[str]]:
        """"Licht an": as the lamps were the last time, except those with their own look."""
        targets = list(group.lights) if targets is None else targets
        behavior = self._behavior(mode, group)
        override = sensor_looks or {}
        inherited = mode.room_settings(group.id).motion_light_overrides
        own = self.own_looks(
            targets, {t: look for t, look in inherited.items() if t not in override}
        )
        own.update({t: override[t] for t in targets if t in override})
        scope = self._scope(group) if prepared else self._prepare_delivery(group, grouped=True)
        tokens = [(group, self._command_token(group))]
        applied, errors = 0, []
        if alike := [t for t in targets if not self._stands_out(own, t)]:
            applied, errors = await self._lights(
                group,
                on=True,
                brightness_pct=behavior.motion_brightness_pct,
                kelvin=behavior.motion_kelvin,
                rgb=behavior.motion_rgb,
                targets=alike,
                own=own,
                prepared=True,
            )
        preset_items = [
            item for target, look in own.items() if look.mode == "preset"
            for item in self._choice_items(target, look)
        ]
        if preset_items and self._command_token(group) == tokens[0][1]:
            res = await self.delivery.deliver_items(
                scope, preset_items, power_switches=group.power_switches, cancel_existing=False
            )
            applied += res.applied
            errors.extend(res.errors)
        scenes = self._lamps_by_scene({t: look for t, look in own.items() if t not in override})
        res = await self._own_scenes(group, scope, scenes, tokens)
        return applied + res.applied, [*errors, *res.errors]

    def sensor_looks(
        self, lamps: list[str], override: SensorOverride | None
    ) -> dict[str, LightChoice]:
        if override is None or not override.enabled:
            return {}
        return {
            t: look for t, look in self.own_looks(lamps, override.light_overrides).items()
            if look.mode != "preset" or look.preset
        }

    def own_looks(
        self,
        lamps: list[str],
        own: dict[str, LightChoice],
        taken: set[str] | frozenset[str] = frozenset(),
    ) -> dict[str, LightChoice]:
        """The „Ausnahmen“ in `own` that count for `lamps` when motion switches them.

        Home Assistant only switches whole scenes. So the scene of a lamp counts if all of
        its lamps have it as their exception, otherwise the lamp does what the others do.
        `taken`: entities a phase of the Tagesverlauf decides about.
        """
        own = {**self._looks_of_groups(own), **own}
        looks = {t: own[t] for t in lamps if t in own and self._light_entity(t) not in taken}
        for scene, members in self._lamps_by_scene(looks).items():
            entities = [eid for t in members if (eid := self._light_entity(t))]
            if not scene or not self._scene_fits(entities, scene):
                for target in members:
                    del looks[target]
        return looks

    def _looks_of_groups(self, own: dict[str, LightChoice]) -> dict[str, LightChoice]:
        """The exception of a light group also holds for its lamps without one of their own."""
        return {lamp: look for target, look in own.items() for lamp in self.lamps_in(target)}

    @staticmethod
    def _stands_out(own: dict[str, LightChoice], target: str) -> bool:
        """Does this lamp get no command together with the others (own scene or „Aus“)?"""
        return target in own and own[target].mode != "light"

    @staticmethod
    def _lamps_by_scene(own: dict[str, LightChoice]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for target, look in own.items():
            if look.mode == "scene":
                out.setdefault(next(iter(look.scenes), ""), []).append(target)
        return out

    def split_groups(
        self, items: list[ProfileItem], own: dict[str, LightChoice]
    ) -> list[ProfileItem]:
        """A light group may contain a lamp of `own`: then its other lamps are switched singly."""
        apart = {self._light_entity(target) for target in own}
        known = {item.entity_id for item in items} | apart
        out: list[ProfileItem] = []
        for item in items:
            members = self.lamps_in(item.entity_id)
            if apart.isdisjoint(members):
                out.append(item)
                continue
            for eid in members:
                if eid not in known:
                    known.add(eid)
                    out.append(self.single_item(item, eid))
        return out

    def single_item(self, item: ProfileItem, lamp: str) -> ProfileItem:
        """What `lamp` gets on its own if its light group is to show `item`."""
        if item.domain != "light":
            return item
        white = item.color_temp_kelvin if self.supports_kelvin(lamp) else None
        cal = self._group_calibrations([item.entity_id], [lamp]).get(lamp)
        attrs = getattr(self.hass.states.get(lamp), "attributes", None) or {}
        return calibrate_profile_item(
            replace(item, entity_id=lamp, color_temp_kelvin=white),
            cal,
            attrs.get("supported_color_modes") or (),
        )

    def _group_calibrations(
        self, groups: list[str], lamps: list[str]
    ) -> dict[str, LightCalibration]:
        """The correction of a light group, for its `lamps` that are switched singly now.

        Not for lamps that have their own one or are switched on their own anyway.
        """
        calibrations = self._get_config().light_calibrations
        return {
            lamp: cal
            for group in groups
            if (cal := calibrations.get(group)) is not None
            for lamp in self.lamps_in(group)
            if lamp in lamps and lamp not in calibrations and lamp not in groups
        }

    def _spare_lamps(self, room: Room, lights: list[str]) -> list[str]:
        """Before "off": a light group may contain a lamp of the room that stays on."""
        stays = {
            eid for target in room.lights
            if (eid := self._light_entity(target)) and eid not in lights and self._is_on(eid)
        }
        out: list[str] = []
        for eid in lights:
            members = self.lamps_in(eid) if stays else []
            if stays.isdisjoint(members):
                out.append(eid)
            else:
                out += [lamp for lamp in members if lamp not in stays]
        return list(dict.fromkeys(out))

    def _single_lights(self, room: Room) -> list[str]:
        """The light entities of `room`. A light group with a lamp that the room also has on
        its own is replaced by its lamps, they may show different light."""
        lights = [eid for target in room.lights if (eid := self._light_entity(target))]
        known = set(lights)
        out: list[str] = []
        for eid in lights:
            members = self.lamps_in(eid)
            out += [eid] if known.isdisjoint(members) else members
        return list(dict.fromkeys(out))

    async def _own_scenes(
        self,
        room: Room,
        scope: str,
        scenes: dict[str, list[str]],
        tokens: list[tuple[Room, tuple[int, int]]],
    ) -> ExecutionResult:
        """The scenes of single lamps, after the other lamps got their light.

        `scenes`: `_lamps_by_scene` of `own_looks`. `tokens`: from before the other lamps
        were switched.
        """
        total = ExecutionResult(profile_id=f"room:{room.id}")
        # The scene of a whole group first, or it would replace the one of a lamp inside.
        size = {scene: len(self._scene_members(scene)) for scene in scenes}
        for scene, lamps in sorted(scenes.items(), key=lambda entry: -size[entry[0]]):
            if any(
                self._command_token(group) != token
                for group, token in tokens
                if set(lamps).intersection(group.lights)
            ):
                continue  # a switch or a window has decided about them in the meantime
            res = await self.delivery.deliver_scene(
                scope,
                scene,
                watch_candidates=lamps,
                power_switches=room.power_switches,
                cancel_existing=False,
            )
            total.applied += res.applied
            total.errors.extend(res.errors)
        return total

    async def async_motion_detected(
        self, room: Room, sensor: str, *, door_scene: str | None = None, door: bool = False
    ) -> None:
        """Motion (or, with `door`, an opened door/window set to "Licht an")."""
        with self._action("window" if door else "motion", room, trigger=sensor):
            await self._motion_detected(room, sensor, door_scene=door_scene, door=door)

    async def _motion_detected(
        self, room: Room, sensor: str, *, door_scene: str | None, door: bool
    ) -> None:
        room = self._eff(room)
        groups = room.control_groups()
        ready: list[Room] = []  # what is switched on now
        taken: list[Room] = []  # the light groups it belongs to
        for group in groups:
            if not door and sensor not in group.motion_sensors:
                continue
            if (lamps := self._prepare_motion(group, sensor)) is not None:
                ready.append(lamps)
                taken.append(group)
            else:
                rs = self._control(group)
                if rs.dim_restore and rs.auto_on and rs.off_cancel is None:
                    # Motion accepted during the dim warning (timer was cancelled).
                    await self._undim(group)
        if not ready:
            return
        self._supersede_mode_items([eid for group in ready for eid in group.lights])
        await self._motion_light(
            room,
            ready,
            sensor,
            source="Tür/Fenster auf" if door else "Bewegung",
            unrestricted=sensor not in room.motion_targets and ready == groups,
            door_scene=door_scene,
        )
        if not door:
            for group in taken:
                self._refresh_bright_off(group, self._control(group))

    async def _motion_light(
        self,
        room: Room,
        ready: list[Room],
        sensor: str,
        *,
        source: str,
        unrestricted: bool,
        door_scene: str | None = None,
        plain: list[ProfileItem] | None = None,
    ) -> None:
        """Switch on what motion at `sensor` gives in these groups right now.

        `plain`: use these values where the rules only say "Licht an".
        """
        mode = self._get_mode()
        for group in ready:
            self._control(group).lit_by = sensor
        variant = self.active_variant(room, mode)
        if variant is not None:
            source = f"{source} ({variant.name})"
            if variant.apply_immediately:
                for group in ready:
                    self._control(group).variant_applied = True
        if variant is not None and variant.light_mode == "scene" and variant.scene:
            door_scene = door_scene or variant.scene
        if variant is not None and variant.light_mode == "color" and not door_scene:
            await self._motion_color(room, ready, variant.brightness_pct, variant.rgb_color, source)
            return
        if door_scene and await self._input_scene(
            room, ready, door_scene, source, unrestricted=unrestricted
        ):
            return
        override = mode.room_settings(room.id).sensor_overrides.get(sensor)
        lamps = [t for group in ready for t in group.lights]
        sensor_looks = self.sensor_looks(lamps, override)
        if override is not None:
            if override.rgb_color is not None:
                if sensor_looks:
                    await self.apply_choice(
                        room, lamps, LightChoice(
                            brightness_pct=override.brightness_pct, rgb=override.rgb_color
                        ), source, own=sensor_looks,
                    )
                else:
                    await self._motion_color(
                        room, ready, override.brightness_pct, override.rgb_color, source
                    )
                return
            if override.scene and sensor_looks:
                if self._scene_fits_except(lamps, override.scene, sensor_looks):
                    await self.apply_choice(
                        room, lamps, LightChoice(mode="scene", scenes=[override.scene]), source,
                        own=sensor_looks, overlay_scene=True,
                    )
                    return
            elif override.scene and await self._input_scene(
                room, ready, override.scene, source, unrestricted=unrestricted
            ):
                for group in ready:
                    self._control(group).daylight_sent = None
                return
        if await self._normal_motion_light(
            room, ready, mode, source, unrestricted=unrestricted, sensor_looks=sensor_looks
        ):
            return
        self._note(room, f"{source} → Licht an")
        if sensor_looks:
            for group in ready:
                self._prepare_delivery(group, grouped=True)
                self._control(group).daylight_sent = None
            tokens = [(group, self._command_token(group)) for group in ready]
            for group, token in tokens:
                if token == self._command_token(group):
                    await self._plain_motion_light(
                        group, mode, sensor_looks=sensor_looks, prepared=True
                    )
            scope = self._scope(ready[0]) if len(ready) == 1 else room.id
            await self._own_scenes(room, scope, self._lamps_by_scene(sensor_looks), tokens)
            return
        for group in ready:
            mine = self._single_lights(group)
            items = [i for i in plain or [] if i.entity_id in mine]
            if items:
                await self._restore_items(group, items)
            else:
                await self._plain_motion_light(group, mode)

    def _uniform_items(
        self,
        lights: list[str],
        brightness_pct: int | None,
        *,
        kelvin: int | None = None,
        rgb: list[int] | None = None,
    ) -> list[ProfileItem]:
        """The same brightness and colour for every light; relays just switch on."""
        brightness = (
            max(1, min(255, int(round(brightness_pct * 255 / 100))))
            if brightness_pct is not None
            else None
        )
        items: list[ProfileItem] = []
        for target in lights:
            eid = self._light_entity(target)
            if not eid:
                continue
            if eid.startswith("switch."):
                items.append(ProfileItem(entity_id=eid, state="on"))
            elif eid.startswith("light."):
                items.append(
                    ProfileItem(
                        entity_id=eid,
                        state="on",
                        brightness=brightness,
                        color_temp_kelvin=(
                            kelvin if kelvin and self.supports_kelvin(eid) else None
                        ),
                        rgb_color=list(rgb) if rgb else None,
                    )
                )
        return items

    async def _motion_color(
        self,
        room: Room,
        groups: list[Room],
        brightness: int | None,
        rgb: list[int] | None,
        source: str,
    ) -> None:
        label = f"{brightness} %" if brightness is not None else "an"
        self._note(room, f"{source} → {'Farbe, ' if rgb else ''}{label}")
        for group in groups:
            self._control(group).daylight_sent = None
            await self.delivery.deliver_items(
                self._prepare_delivery(group, grouped=True),
                self._uniform_items(group.lights, brightness, rgb=rgb),
                power_switches=room.power_switches,
                transition=0.0,  # no own fade, like a plain "Licht an"
                cancel_existing=False,
            )

    def _motion_ignored(self, room: Room, mode: LightProfile, sensor: str) -> str | None:
        """Why motion at `sensor` does not count here right now, None if it does."""
        behavior = self._behavior(mode, room)
        if not behavior.motion_enabled:
            return f"{mode.name}: Bewegungsmelder aus"
        override = mode.room_settings(room.id).sensor_overrides.get(sensor)
        if override is not None and not override.enabled:
            return f"{sensor} in {mode.name} deaktiviert"
        variant = self.active_variant(room, mode)
        if variant is not None and variant.light_mode == "disabled":
            return f"Zustandsvariante „{variant.name}“"
        if (lock := self.quiet.lock_for(room)) is not None:
            return "nach „Licht an“ pausiert" if lock.after_on else "nach „Licht aus“ gesperrt"
        if self.group_paused(room):
            return "nach Lichtschalter pausiert"
        if self.blocking_windows_open(room, mode):
            return "Fenster offen"
        return self._motion_window_reason(behavior, variant)

    def _prepare_motion(self, room: Room, sensor: str) -> Room | None:
        """Update ownership/timers of this group and return it if it has to go on now.

        While it is bright enough, only its lamps with an „Ausnahme“ from that are returned.
        """
        if not self.is_enabled(room.id):
            return None
        mode = self._get_mode()
        behavior = self._behavior(mode, room)
        override = mode.room_settings(room.id).sensor_overrides.get(sensor)
        rs = self._control(room)

        if (reason := self._motion_ignored(room, mode, sensor)) is not None:
            self._note(room, f"Bewegung ignoriert ({reason})")
            return None

        rule = self._motion_off_rule(room, mode, override)

        # Motion keeps motion-switched lights alive.
        if rs.off_soon:
            self._note(room, "Bewegung → Timer wieder normal")
        self._cancel_off(rs)
        if self.tests.holds_motion(room, sensor):
            self._note(room, "Bewegung während des Tests → zählt danach")
            return None
        bright = self._motion_brightness_reason(room, behavior, override)
        wanted = room if bright is None else self._despite_brightness(room, mode)
        shown = self._lit_by_motion(room)
        lit = (
            self.lights_on(shown)
            and not self.base.showing(room.id, shown.lights)
            and not self.tests.only_light(room)
        )
        held = self._kept_dark(room, mode, bright, lit=lit)
        if lit:
            changes_look = (
                override is not None
                and (override.rgb_color is not None or override.scene or override.light_overrides)
                and rs.lit_by != sensor
            )
            # It was too bright for some lamps before, now they come on too.
            more = wanted is not None and not set(wanted.lights) <= set(shown.lights)
            if rs.auto_on and not changes_look and not more:
                rs.off_rule = self._longer_rule(rs.off_rule, rule)
                return None
            if rs.switch_on:
                return None
            if rs.auto_on or rule.action in ("scene", "restore"):
                # A sensor with its own look can take over motion lighting. A
                # scene or boost-and-restore can also start on an already lit group.
                pass
            elif not rs.mode_on:
                # Light was on without IQLight (app, voice, HA restart): from now on
                # motion controls it, so it switches off once the room is empty.
                rs.held_back = held
                rs.auto_on = True
                rs.motion_group = room
                rs.lit_by = sensor
                rs.off_rule = rule
                self._note(room, "Bewegung erkannt, Licht war schon an → Bewegung übernimmt")
                return None
            else:
                return None
        if wanted is None:
            self._note(room, f"Bewegung ignoriert ({bright})")
            return None

        self.base.yield_to(room.id, wanted.lights)
        self._own_by_motion(room, rule)
        rs.held_back = held
        rs.bright_off_motion_sensor = sensor if sensor in room.motion_sensors else None
        return wanted

    @staticmethod
    def _longer_rule(before: OffRule | None, rule: OffRule) -> OffRule:
        """Motion at a second sensor while the light is on: the longer time counts."""
        if before is None:
            return rule
        if rule.auto or (rule.minutes > 0 and (before.auto or before.minutes > 0)):
            return before._replace(
                minutes=max(before.minutes, rule.minutes), auto=before.auto or rule.auto
            )
        return before._replace(minutes=rule.minutes, auto=False)

    def _own_by_motion(self, group: Room, off_rule: OffRule) -> None:
        """Motion switches this group on now and off again by `off_rule`."""
        rs = self._control(group)
        self._cancel_bright_off(rs, release=True)
        rs.off_soon = False
        rs.auto_on = True
        rs.held_back = frozenset()
        rs.motion_group = group
        rs.scene_items = None
        rs.dim_restore = None
        rs.bright_over = None
        rs.switch_on = False
        rs.mode_on = False
        rs.off_rule = off_rule

    def _motion_off_rule(
        self, room: Room, mode: LightProfile, override: SensorOverride | None
    ) -> OffRule:
        """What happens when motion ends, incl. an active Zustandsvariante."""
        variant = self.active_variant(room, mode)
        if variant is not None and variant.off_seconds is not None:
            # 0 = right away (1 s, so a flickering sensor does not toggle the light).
            return OffRule(max(variant.off_seconds, 1.0) / 60.0, "off")
        return self._normal_off_rule(room, mode, override)

    def _normal_off_rule(
        self, room: Room, mode: LightProfile, override: SensorOverride | None = None
    ) -> OffRule:
        action, scene = self._effective_motion_off(room, mode, override)
        if override is not None and override.off_minutes is not None:
            return OffRule(override.off_minutes, action, scene)
        if self._auto_sensors(room, mode):
            return OffRule(0.0, action, scene, auto=True)
        return OffRule(self._behavior(mode, room).motion_off_minutes, action, scene)

    def _auto_sensors(self, group: Room, mode: LightProfile) -> list[str]:
        """The sensors whose motion decides how long this light stays on, [] = fixed time."""
        if not self._behavior(mode, group).motion_off_auto:
            return []
        return self._used_sensors(group, mode)

    def follow_auto_off(self) -> dict[str, float]:
        """Learn in all light groups with „Automatisch“. See `AutoOff.follow`."""
        mode = self._get_mode()
        return self.auto.follow(
            sensors
            for room in self.enabled_rooms()
            for group in room.control_groups()
            if (sensors := self._auto_sensors(group, mode))
        )

    def _off_time(self, group: Room, mode: LightProfile) -> float:
        """Minutes this light stays on if motion ends now (only if it goes off at all)."""
        rule = self._control(group).off_rule or self._motion_off_rule(group, mode, None)
        if not rule.auto:
            return rule.minutes
        sensors = self._auto_sensors(group, mode)
        fixed = self._behavior(mode, group).motion_off_minutes
        return max(rule.minutes, self.auto.minutes(sensors) if sensors else fixed)

    def _motion_brightness_reason(
        self,
        room: Room,
        behavior: RoomBehavior,
        override: SensorOverride | None,
    ) -> str | None:
        only_dark = (
            override.only_when_dark
            if (override is not None and override.only_when_dark is not None)
            else behavior.motion_only_when_dark
        )
        if only_dark:
            if _state(self.hass.states.get("sun.sun")) == "above_horizon":
                return "noch hell / Tag"
            if override is None or override.max_lux is None:
                return None

        lux_sensor, max_lux = self._motion_lux_limit(room, behavior, override)
        if max_lux is not None and lux_sensor and self._above_lux(
            self.hass.states.get(lux_sensor), max_lux
        ):
            return "hell genug"
        return None

    @staticmethod
    def _motion_lux_limit(
        room: Room, behavior: RoomBehavior, override: SensorOverride | None
    ) -> tuple[str | None, float | None]:
        max_lux = (
            override.max_lux
            if (override is not None and override.max_lux is not None)
            else behavior.motion_max_lux
        )
        return behavior.motion_lux_sensor or room.lux_sensor, max_lux

    @staticmethod
    def _above_lux(state: Any, limit: float) -> bool:
        try:
            lux = float(_state(state) or "")
        except ValueError:
            return False
        return math.isfinite(lux) and lux > limit

    def _despite_brightness(self, group: Room, mode: LightProfile) -> Room | None:
        """The lamps of this group that are on by motion however bright it is, None without."""
        always = self._always(group, mode)
        lamps = [t for t in group.lights if t in always]
        if not lamps:
            return None
        return self._part(group, lamps) if self._by_brightness(group, mode) else group

    def _by_brightness(
        self, group: Room, mode: LightProfile, lamps: list[str] | None = None
    ) -> list[str]:
        """Those of `lamps` (default: of the whole group) that stay dark while it is bright.

        A light group with an „Ausnahme“ inside is replaced by its other lamps.
        """
        always = self._always(group, mode)
        out: list[str] = []
        for target in group.lights if lamps is None else lamps:
            members = [] if target in always else self.lamps_in(target)
            out += [target] if always.isdisjoint(members) else members
        return [t for t in dict.fromkeys(out) if t not in always]

    def _kept_dark(
        self, group: Room, mode: LightProfile, bright: str | None, *, lit: bool
    ) -> frozenset[str]:
        """For `held_back`: what motion does not switch on now although it does others.

        `bright`: why it is bright enough. `lit`: the group is on already, then its lamps
        that are on belong to motion too.
        """
        if bright is None or self._despite_brightness(group, mode) is None:
            return frozenset()
        rs = self._control(group)
        before = rs.held_back if rs.auto_on else frozenset()
        return self._with_members(
            t for t in self._by_brightness(group, mode)
            if not lit or t in before or not self._is_on(t)
        )

    def _always(self, group: Room, mode: LightProfile) -> frozenset[str]:
        """Lamps with an „Ausnahme“ from the brightness rules."""
        return self._with_members(mode.room_settings(group.id).brightness_overrides)

    def _with_members(self, lamps: Iterable[str]) -> frozenset[str]:
        """`lamps` and, for a light group, the lamps in it."""
        return frozenset(e for lamp in lamps for e in (lamp, *self.lamps_in(lamp)))

    def _lit_by_motion(self, group: Room) -> Room:
        """This group without the lamps motion did not switch on, because it is bright."""
        rs = self.states.get(self._scope(group))
        if rs is None or not rs.auto_on or not rs.held_back:
            return group
        return self._part(group, [
            t for t in group.lights if rs.held_back.isdisjoint((t, *self.lamps_in(t)))
        ])

    def _bright_off_rule(self, room: Room, rs: RoomRuntimeState) -> tuple[str, float, int] | None:
        if (
            not self.is_enabled(room.id)
            or not rs.auto_on
            or rs.bright_off_motion_sensor not in room.motion_sensors
            or self.holding_contacts(room)
            or self.group_paused(room)
        ):
            return None
        mode = self._get_mode()
        if rs.held_back.issuperset(self._by_brightness(room, mode)):
            return None  # only lamps with an „Ausnahme“ are on
        behavior = self._behavior(mode, room)
        override = mode.room_settings(room.id).sensor_overrides.get(rs.bright_off_motion_sensor)
        lux_sensor, max_lux = self._motion_lux_limit(room, behavior, override)
        seconds = behavior.motion_bright_off_seconds
        if (
            behavior.motion_enabled
            and (override is None or override.enabled)
            and not (
                behavior.motion_only_when_dark
                and (override is None or override.max_lux is None)
            )
            and lux_sensor
            and max_lux is not None
            and seconds is not None
        ):
            return lux_sensor, max_lux, seconds
        return None

    def _refresh_bright_off(self, room: Room, rs: RoomRuntimeState) -> None:
        rule = self._bright_off_rule(room, rs)
        if rule is None or not self._above_lux(self.hass.states.get(rule[0]), rule[1]):
            self._cancel_bright_off(rs)
            return
        if rs.bright_off_rule == rule:
            return
        self._cancel_bright_off(rs)
        lux_sensor, max_lux, seconds = rule

        async def _due() -> None:
            if rs.bright_off_cancel is not cancel:
                return
            rs.bright_off_cancel = None
            rs.bright_off_rule = None
            if (
                self._bright_off_rule(room, rs) != rule
                or not self._above_lux(self.hass.states.get(lux_sensor), max_lux)
            ):
                return
            with self._action("motion", room, trigger=lux_sensor):
                await self._off_when_bright(room, f"Helligkeit {seconds} s über {max_lux:g} lx")

        cancel = self._call_later(seconds, _due)
        rs.bright_off_cancel = cancel
        rs.bright_off_rule = rule

    async def _off_when_bright(self, group: Room, source: str) -> None:
        """It is bright enough: light off, except for the lamps with an „Ausnahme“."""
        mode = self._get_mode()
        targets = self._by_brightness(group, mode, self._own_lights(group))
        back = self.base.returning(group.id, targets)
        off = [t for t in targets if t not in back]
        always = self._despite_brightness(group, mode)
        if stays := always is not None and self.lights_on(always):
            # Motion goes on for them, with the same timer.
            self._control(group).held_back = self._with_members(targets)
            self._prepare_delivery(self._part(group, off), grouped=True)
        else:
            self._take_over(group, switch_on=False)
        self._supersede_mode_items(off)
        if off:
            await self._lights(group, on=False, targets=off, prepared=stays)
            self._note(group, f"{source} → Licht aus{', Ausnahmen bleiben an' if stays else ''}")
        if back:
            await self.base.async_return(group.id, back, f"{source} → Grundlicht")

    async def async_motion_cleared(self, room: Room, sensor: str | None = None) -> None:
        room = self._eff(room)
        for group in (*room.control_groups(), *self._orphan_groups(room)):
            if sensor is None or sensor in group.motion_sensors:
                self._motion_cleared(group)

    def _motion_cleared(self, room: Room) -> None:
        if not self.is_enabled(room.id):
            return
        off_min = self._off_delay(room)
        if off_min is not None and not self.motion_active(room):
            self._schedule_off(room, off_min)
        self._on_change()

    def _off_delay(self, room: Room) -> float | None:
        """Minutes without motion after which this light goes off, None if it stays on."""
        mode = self._get_mode()
        behavior = self._behavior(mode, room)
        rs = self._control(room)
        rule = rs.off_rule or self._motion_off_rule(room, mode, None)
        if not rs.auto_on or not behavior.motion_enabled or rule.stays_on:
            return None
        return self._off_time(room, mode)

    def _can_shorten(self, group: Room) -> bool:
        """True while motion's light still has its normal time (or the sensor) ahead."""
        rs = self.states.get(self._scope(group))
        return (
            rs is not None
            and rs.auto_on
            and not rs.off_soon
            and (rs.off_at is not None or self.motion_active(group))
            and self.is_enabled(group.id)
            and not self.group_paused(group)
            and not self.holding_contacts(group)
            and self._off_delay(group) is not None
        )

    def shorten_off(self, room: Room, light: str) -> bool:
        """The light group of `light` goes off in a few seconds, not after the full time.

        Only this one time: new motion starts the normal time again. While a sensor
        still sees somebody, the few seconds start once it does not any more.
        Returns False if that is already so.
        """
        room = self._eff(room)
        group = next((g for g in room.control_groups() if light in g.lights), None)
        if group is None:
            raise ValueError(f"Licht nicht in diesem Raum: {light}")
        group = self._timed_group(room, group)
        rs = self._control(group)
        if rs.off_soon:
            return False
        if not self._can_shorten(group):
            raise ValueError("Für dieses Licht läuft gerade kein Timer")
        rs.off_soon = True
        if rs.off_at is not None:
            self._schedule_off(group, max(0.0, rs.off_at - self._now()) / 60.0)
        self._note(room, f"Timer auf {OFF_SOON_SECONDS:g} s verkürzt")
        return True

    def _schedule_off(self, room: Room, minutes: float) -> None:
        rs = self._control(room)
        soon = rs.off_soon
        self._cancel_off(rs)
        if self.holding_contacts(room):
            return  # on until the door/window is closed, see `_contact_light_off`
        if soon:
            rs.off_soon = True
            minutes = min(minutes, OFF_SOON_SECONDS / 60.0)

        async def _off() -> None:
            with self._action("motion", room):
                await _run_off()

        async def _run_off() -> None:
            rs.off_cancel = None
            rs.off_at = None
            if (left := self.tests.seconds_left(room)) is not None:
                # After the test the normal light is back, and then it goes off.
                rs.off_cancel = self._call_later(left + OFF_SOON_SECONDS, _off)
                rs.off_at = self._now() + left + OFF_SOON_SECONDS
                return
            if (
                not self.is_enabled(room.id)
                or not rs.auto_on
                or self.group_paused(room)
                or self.motion_active(room)
            ):
                if rs.auto_on and self.is_enabled(room.id):
                    await self._undim(room)
                else:
                    rs.dim_restore = None
                return
            mode = self._get_mode()
            rule = rs.off_rule or self._motion_off_rule(room, mode, None)
            off_action, off_scene = rule.action, rule.scene
            quiet = "Keine Bewegung mehr"
            if rule.auto and not rs.off_soon:
                quiet += f" (automatisch, {minutes:g} min)".replace(".", ",")
            behavior = self._behavior(mode, room)
            own = self._own_lights(room)
            split = len(own) < len(room.lights)
            if split and off_action != "keep":
                off_action = "off"  # a scene or dimming would reach the other lights too
            back = [] if off_action == "keep" else self.base.returning(room.id, own)
            if (
                off_action == "off"
                and not split
                and not back
                and behavior.motion_dim_before_off
                and not rs.off_soon
                and rs.dim_restore is None
                and await self._dim_warning(room, behavior.motion_dim_percent)
            ):
                seconds = behavior.motion_dim_seconds
                rs.off_cancel = self._call_later(seconds, _off)
                rs.off_at = self._now() + seconds
                self._note(
                    room,
                    f"{quiet} → abgedunkelt, aus in {int(round(seconds))} s",
                )
                return
            self._supersede_mode_items(own)
            self._cancel_bright_off(rs, release=True)
            rs.dim_restore = None
            rs.bright_over = None
            rs.scene_items = None
            rs.off_soon = False
            rs.auto_on = False
            rs.variant_applied = False
            rs.off_rule = None
            if off_action == "keep":
                self._on_change()
                return
            if back:
                if rest := [t for t in own if t not in back]:
                    await self._lights(room, on=False, targets=rest)
                await self.base.async_return(room.id, back, f"{quiet} → Grundlicht")
                return
            if off_action == "scene" and off_scene and (
                not room.has_targets or self._scene_fits(room.lights, off_scene)
            ):
                self._note(room, f"{quiet} → Szene {off_scene}")
                await self.delivery.deliver_scene(
                    self._prepare_delivery(room, grouped=True),
                    off_scene,
                    watch_candidates=room.lights,
                    power_switches=room.power_switches,
                )
            elif off_action == "restore":
                settings = mode.room_settings(room.id)
                done, _res = await self._apply_mode_light(room, settings, 1.0, grouped=True)
                rs.mode_on = settings.on_activate in MODE_LIGHT_ACTIONS
                if not self.delivery.pending_for_scope(self._scope(room)):
                    self._note(room, f"{quiet} → Modus-Licht ({done or 'nichts hinterlegt'})")
            elif own:
                await self._lights(room, on=False, targets=own)
                self._note(room, f"{quiet} → Licht aus")

        rs.off_cancel = self._call_later(minutes * 60.0, _off)
        rs.off_at = self._now() + minutes * 60.0

    async def _dim_warning(self, room: Room, percent: int) -> bool:
        """Dim the room's lights by `percent` (like Hue) and remember their brightness."""
        restore: dict[str, int] = {}
        targets: list[tuple[str, int]] = []
        for eid in self._single_lights(room):
            if not eid.startswith("light."):
                continue
            st = self.hass.states.get(eid)
            if _state(st) != "on":
                continue
            try:
                bri = int((getattr(st, "attributes", None) or {}).get("brightness") or 0)
            except (TypeError, ValueError):
                continue
            if bri <= 0:
                continue
            restore[eid] = bri
            targets.append((eid, max(1, int(round(bri * (100 - percent) / 100.0)))))
        if not targets:
            return False
        rs = self._control(room)
        rs.dim_restore = restore
        for eid, bri in targets:
            await self._call(
                "light", "turn_on", {"entity_id": eid, "brightness": bri, "transition": 1.0}
            )
        return True

    async def _undim(self, room: Room, source: str = "Bewegung") -> None:
        """Motion during the dim warning: back to the brightness from before."""
        rs = self._control(room)
        restore, rs.dim_restore = rs.dim_restore, None
        if not restore:
            return
        for eid, bri in restore.items():
            if _state(self.hass.states.get(eid)) == "on":
                await self._call(
                    "light", "turn_on", {"entity_id": eid, "brightness": bri, "transition": 0.5}
                )
        self._note(room, f"{source} → wieder hell")

    def _take_over(self, group: Room, *, switch_on: bool, mode_on: bool = False) -> None:
        """A switch decides about these lights now: motion's timer and rules end."""
        rs = self._control(group)
        self._cancel_off(rs)
        self._cancel_bright_off(rs, release=True)
        rs.scene_items = None
        rs.dim_restore = None
        rs.bright_over = None
        rs.auto_on = False
        rs.held_back = frozenset()
        rs.variant_applied = False
        rs.switch_on = switch_on
        rs.mode_on = mode_on
        rs.off_rule = None

    async def async_switch_all(self, on: bool) -> ExecutionResult:
        """Licht-Hauptschalter: every light of every room on or off.

        It is a direct command, so it also works in rooms IQLight does not control
        right now. Like after a wall switch, lights switched on here stay on.
        """
        rooms = [self._eff(r) for r in self._get_config().ordered_rooms() if r.lights]
        total = ExecutionResult(profile_id="all_lights")
        text = f"Licht-Hauptschalter → alle Leuchten {'an' if on else 'aus'}"
        with self.log.action("manual", text=text, keep=True):
            held = [] if on else self.devices.end_all()
            for applied, errors in await asyncio.gather(
                *(self._switch_whole_room(room, on) for room in rooms)
            ):
                total.applied += applied
                total.errors.extend(errors)
            # A device can also have lamps that belong to no room.
            if rest := [eid for eid in held if self._is_on(eid) and not self._in_a_room(eid)]:
                total.errors.extend(await self._switch_off(rest))
        self._on_change()
        return total

    def _in_a_room(self, lamp: str) -> bool:
        return any(
            lamp in self._expanded_light_set(expand_targets(self.hass, room.lights))
            for room in self._get_config().rooms.values()
        )

    async def _switch_off(self, lamps: list[str]) -> list[str]:
        errors = []
        for domain in ("light", "switch"):
            if mine := [eid for eid in lamps if eid.startswith(f"{domain}.")]:
                errors.append(await self._call(domain, "turn_off", {"entity_id": mine}))
        return [err for err in errors if err]

    async def _switch_whole_room(self, room: Room, on: bool) -> tuple[int, list[str]]:
        controlled = self.is_enabled(room.id)
        for group in room.control_groups():
            self._take_over(group, switch_on=on and controlled)
        self._release_orphans(room, room.lights)
        self._supersede_mode_items(room.lights)
        if on:
            self.quiet.release(room.id, room.lights)
            self.base.yield_to(room.id, room.lights, by_hand=True)
        else:
            self.base.drop(room.id, room.lights)
        self._note(room, f"Licht-Hauptschalter → {'an' if on else 'aus'}")
        if not on:
            # Dozens of needless "off" commands would only slow down Zigbee and Hue.
            targets = [e for e in room.lights if self._can_switch_off(e)]
            return await self._lights(room, on=False, grouped=False, targets=targets)
        mode = self._get_mode()
        moment = self.daylight_phase(room, mode) if controlled else None
        if moment is None:
            return await self._lights(room, on=True, grouped=False)
        # Same values motion would give now, but no scene and nothing stays off.
        settings = mode.room_settings(room.id)
        own = settings.motion_light_overrides
        items = self.daylight_items(
            room.lights,
            moment,
            settings,
            own=self.own_looks(
                room.lights, {t: look for t, look in own.items() if look.mode == "light"}
            ),
        )
        res = await self.delivery.deliver_items(
            self._prepare_delivery(room, grouped=False),
            [replace(i, state="on") if i.state == "off" else i for i in items],
            power_switches=room.power_switches,
        )
        return res.applied, res.errors

    def _can_switch_off(self, target: str) -> bool:
        eid = self._light_entity(target)
        return bool(eid) and _state(self.hass.states.get(eid)) not in ("off", "unavailable")

    async def async_switch_pressed(self, room: Room, switch: str) -> None:
        with self._action("switch", room, trigger=switch):
            await self._switch_pressed(room, switch)

    async def _switch_pressed(self, room: Room, switch: str) -> None:
        room = self._eff(room)
        if not self.is_enabled(room.id):
            return
        mode = self._get_mode()
        rs = self._rs(room.id)
        now = self._now()
        if now - rs.last_switch_press.get(switch, 0.0) < SWITCH_DEBOUNCE_SECONDS:
            return
        rs.last_switch_press[switch] = now

        rule = self._switch_rule(room, mode, switch)
        if not rule.enabled:
            self._note(room, f"Lichtschalter gesperrt ({switch} in {mode.name})")
            return
        if rule.action == "ignore":
            self._note(room, f"Lichtschalter gesperrt ({mode.name})")
            return
        groups = [g for g in room.control_groups() if switch in g.switches]
        if not groups:
            self._note(room, "Lichtschalter ohne zugewiesene Leuchten")
            return
        if rule.action == "bright_normal" and any(
            self._control(g).bright_over and self.lights_on(g) for g in groups
        ):
            await self._back_to_normal(room, groups, switch)
            return
        press = self._plan_press(room, groups, switch, rule)
        if (
            rule.action == "scene_on"
            and press.main
            and not (
                rule.scene and (press.whole_room or self._scene_fits(press.main, rule.scene))
            )
        ):
            self._note(room, "Lichtschalter → keine passende Szene für die zugewiesenen Leuchten")
            return

        self._own_by_switch(room, mode, press)
        if rule.action == "restore":
            await self._press_restore(room, mode, press)
        else:
            await self._press_main(room, press)
        if press.split:
            for group in groups:
                if targets := [eid for eid in group.lights if eid in press.relays]:
                    await self._lights(group, on=press.relay_on, targets=targets, append=True)
        if rule.action != "restore":
            await self._press_wled(room, press)
        if self._behavior(mode, room).motion_enabled:
            self._hold_motion_back(press)

    def _switch_rule(self, room: Room, mode: LightProfile, switch: str) -> SwitchOverride:
        """What applies to this switch: its own values, else those of the room or mode."""
        behavior = self._behavior(mode, room)
        settings = mode.room_settings(room.id)
        own = settings.switch_overrides.get(switch) or SwitchOverride()

        def pick(value: Any, default: Any) -> Any:
            return default if value is None else value

        rule = replace(
            own,
            action=own.action or behavior.switch_action,
            scene=own.scene or settings.switch_scene,
            kelvin=pick(own.kelvin, behavior.switch_kelvin),
            brightness_pct=pick(own.brightness_pct, behavior.switch_brightness_pct),
            pause_minutes=pick(own.pause_minutes, behavior.switch_pause_minutes),
            quiet_minutes=pick(own.quiet_minutes, behavior.switch_quiet_minutes),
        )
        if rule.action in ("max_on", "max_toggle"):
            rule.brightness_pct, rule.kelvin = 100, 4000
        elif rule.action == "on":
            rule.brightness_pct = rule.kelvin = None
        elif rule.action == "restore":
            rule.relay_action, rule.wled_actions = None, {}
        return rule

    def _plan_press(
        self, room: Room, groups: list[Room], switch: str, rule: SwitchOverride
    ) -> _Press:
        """Which lamps this press is for and whether they go on or off."""
        targets = list(dict.fromkeys(eid for group in groups for eid in group.lights))
        wled = {eid for eid in targets if eid.startswith(WLED_DEVICE_PREFIX)}
        primary = [eid for eid in targets if eid.startswith(("light.", "switch."))]
        relays = [eid for eid in primary if self._is_relay(eid)]
        lights = [eid for eid in primary if eid not in relays]
        split = bool(rule.relay_action and relays and (lights or wled))
        relay_on = rule.relay_action == "on" or (
            rule.relay_action == "toggle" and not any(self._is_on(eid) for eid in relays)
        )
        main = lights if split else primary

        turn_off = rule.action == "off"
        if rule.action not in ("off", "on", "max_on", "scene_on", "bright_normal"):
            # The Grundlicht counts as off: the first press gives light, the next one
            # switches everything off. A relay cannot be any brighter, so there it counts
            # as on.
            base = {t for t in self.base.shown(room.id, targets) if not self._is_relay(t)}
            shining = (set(main) or wled) - base
            turn_off = any(
                any(self._is_on(eid) for eid in group.lights if eid in shining)
                and (rule.action in _TOGGLES or self._control(group).switch_on)
                for group in groups
            )

        after: dict[str, bool] = {}
        for target in targets:
            wled_action = rule.wled_actions.get(target, {}).get("action")
            if target in wled and wled_action == "toggle":
                after[target] = not self._is_on(target)
            elif target in wled and wled_action:
                after[target] = wled_action != "off"
            elif target in wled or target in main:
                after[target] = not turn_off
            elif target in relays:
                after[target] = relay_on
        return _Press(
            rule=rule,
            groups=groups,
            targets=targets,
            main=main,
            relays=relays,
            wled=wled,
            whole_room=switch not in room.switch_targets and not split,
            split=split,
            relay_on=relay_on,
            turn_off=turn_off,
            after=after,
        )

    def _own_by_switch(self, room: Room, mode: LightProfile, press: _Press) -> None:
        """The lamps now belong to the switch and no longer to motion or the mode."""
        restore = press.rule.action == "restore"
        settings = mode.room_settings(room.id)
        before: list[tuple[str, list[ProfileItem]] | None] = [None] * len(press.groups)
        if press.rule.action == "bright_normal":
            # The Grundlicht returns by itself, its values must not be frozen.
            before = [
                (
                    "mode" if self._control(group).mode_on else "other",
                    []
                    if self.base.showing(group.id, group.lights)
                    else self._shown_items(group),
                )
                for group in press.groups
            ]
        for group, shown in zip(press.groups, before, strict=True):
            self._take_over(
                group,
                switch_on=not press.turn_off and not restore,
                mode_on=restore and settings.on_activate in MODE_LIGHT_ACTIONS,
            )
            if shown is not None:
                rs = self._control(group)
                rs.bright_over, rs.bright_before = shown
        self._release_orphans(room, press.targets)
        self._supersede_mode_items(press.targets)
        if press.turn_off:
            back = set(self.base.return_on_switch_off(room.id, press.targets))
            if drop := [t for t in press.targets if t not in back]:
                self.base.drop(room.id, drop)
        elif not restore:
            self.base.yield_to(room.id, press.targets, by_hand=True)

    async def _press_restore(self, room: Room, mode: LightProfile, press: _Press) -> None:
        if await self.base.async_resume(room, press.targets, "Lichtschalter → Grundlicht"):
            return
        settings = mode.room_settings(room.id)
        for target in [room] if press.whole_room else press.groups:
            done, _res = await self._apply_mode_light(
                target, settings, 1.0, grouped=not press.whole_room
            )
            self._note(room, f"Lichtschalter → {done or 'nichts hinterlegt'} ({mode.name})")

    async def _press_main(self, room: Room, press: _Press) -> None:
        rule = press.rule
        if (
            press.main
            and rule.action in ("scene", "scene_on")
            and rule.scene
            and not press.turn_off
            and await self._input_scene(
                room,
                press.groups,
                rule.scene,
                "Lichtschalter",
                unrestricted=press.whole_room,
                with_relays=not press.split,
                targets=press.main,
            )
        ):
            return
        fade, suffix = (0.0, " (ohne Fade)") if rule.action == "instant" else (None, "")
        plain = rule.action in _TOGGLES or rule.brightness_pct is None
        back_set = (
            set(self.base.return_on_switch_off(room.id, press.targets))
            if press.turn_off
            else set()
        )
        for group in press.groups:
            targets = [eid for eid in group.lights if eid in press.main]
            if not targets:
                if press.split or press.wled:
                    self._prepare_delivery(group, grouped=True)
            elif press.turn_off:
                back_targets = [eid for eid in targets if eid in back_set]
                off_targets = [eid for eid in targets if eid not in back_set]
                if off_targets:
                    await self._lights(group, on=False, transition=fade, targets=off_targets)
                    self._note(room, f"Lichtschalter → aus{suffix}")
                if back_targets:
                    await self.base.async_return(
                        room.id, back_targets, "Lichtschalter → Grundlicht"
                    )
            else:
                label = f"an{suffix}" if plain else f"hell ({rule.brightness_pct} %)"
                self._note(room, f"Lichtschalter → {label}")
                await self._lights(
                    group,
                    on=True,
                    brightness_pct=rule.brightness_pct,
                    transition=fade,
                    kelvin=rule.kelvin,
                    targets=targets,
                )

    async def _press_wled(self, room: Room, press: _Press) -> None:
        for group in press.groups:
            for target in group.lights:
                if target not in press.wled:
                    continue
                own = press.rule.wled_actions.get(target, {})
                if own.get("action") != "preset":
                    on = press.after[target]
                    await self._lights(group, on=on, targets=[target], append=True)
                    self._note(room, f"Lichtschalter → WLED {'an' if on else 'aus'}")
                elif preset := device_preset(self.hass, target):
                    await self.delivery.deliver_items(
                        self._scope(group),
                        [ProfileItem(entity_id=preset, state="option", option=own["preset"])],
                        power_switches=room.power_switches,
                        cancel_existing=False,
                    )

    def _hold_motion_back(self, press: _Press) -> None:
        """After a press, keep the chosen light until the relevant sensors are quiet."""
        for group in press.groups:
            if group.has_targets and not group.motion_sensors:
                continue
            lamps = [press.after[target] for target in group.lights if target in press.after]
            dark = not any(lamps) if lamps else press.turn_off
            if dark and press.rule.action != "restore":
                self._lock_group(group, press.rule.quiet_minutes)
            elif press.rule.pause_minutes > 0:
                self._lock_group(group, press.rule.pause_minutes, after_on=True)
            else:
                self.quiet.release(group.id, group.lights)

    def has_light(self, group: Room, entity_id: str) -> bool:
        return any(self._light_entity(target) == entity_id for target in group.lights)

    def _shown_items(self, group: Room) -> list[ProfileItem]:
        """What the lamps of `group` show right now; empty if they are all off."""
        if not self.lights_on(group):
            return []
        calibrations = self._get_config().light_calibrations
        items = []
        for eid in self._single_lights(group):
            st = self.hass.states.get(eid)
            if st is None or not eid.startswith(("light.", "switch.")):
                continue
            item = _state_to_item(st)
            if item is not None:
                items.append(uncalibrate_profile_item(item, calibrations.get(eid)))
        return items

    async def _restore_items(self, group: Room, items: list[ProfileItem]) -> None:
        await self.delivery.deliver_items(
            self._prepare_delivery(group, grouped=True),
            items,
            power_switches=group.power_switches,
            cancel_existing=False,
        )

    def _white_now(self) -> int:
        """The white of the Tagesverlauf right now."""
        moment = self.current_phase()
        return moment_light_values(moment)[1] if moment is not None else NORMAL_WHITE_KELVIN

    async def lamps_off(self, room: Room, lamps: list[str]) -> None:
        for group in room.control_groups():
            if targets := [t for t in group.lights if t in lamps]:
                await self._lights(group, on=False, targets=targets)

    def _choice_items(self, target: str, look: LightChoice) -> list[ProfileItem]:
        if look.mode == "preset":
            if look.preset and (selector := target_preset(self.hass, target)):
                return [ProfileItem(entity_id=selector, state="option", option=look.preset)]
            return []
        return self._uniform_items(
            [target], look.brightness_pct, kelvin=look.kelvin, rgb=look.rgb
        )

    async def apply_choice(
        self,
        room: Room,
        lamps: list[str],
        choice: LightChoice,
        source: str,
        *,
        own: dict[str, LightChoice] | None = None,
        overlay_scene: bool = False,
    ) -> ExecutionResult:
        """Switch `lamps` of the room to a chosen light (Grundlicht or its motion light).

        Several scenes may share the room, e.g. one per Hue zone. Lamps no scene covers
        get the brightness and colour of the choice, or the look they have in `own`; there
        a lamp can also have a scene of its own or stay as it is („Aus“, also a lamp that is
        not in `lamps`).
        """
        own = own if own and (choice.mode != "scene" or overlay_scene) else {}
        groups = [
            (group, targets)
            for group in room.control_groups()
            if (targets := [t for t in group.lights if t in lamps])
        ]
        self._supersede_mode_items(lamps)
        for group, _targets in groups:
            self._prepare_delivery(group, grouped=True)
            self._control(group).daylight_sent = None
        tokens = [(group, self._command_token(group)) for group, _targets in groups]

        def _drop_taken() -> None:
            """Motion, a switch or a window decided about lamps since the last step."""
            for group, token in tokens:
                if self._command_token(group) != token:
                    left[:] = [t for t in left if t not in group.lights]

        whole_room = {t for t in room.lights if t.split(".", 1)[0] in CONTROL_DOMAINS} <= {*lamps}
        left = [t for t in lamps if t not in own or own[t].mode in ("light", "preset")]
        names: list[str] = []
        total = ExecutionResult(profile_id=f"room:{room.id}")

        def _add(res: ExecutionResult) -> None:
            total.applied += res.applied
            total.skipped += res.skipped
            total.errors.extend(res.errors)

        for scene in choice.scenes if choice.mode == "scene" else []:
            _drop_taken()
            members = self._scene_members(scene)
            eligible = [t for t in left if not overlay_scene or t not in own]
            mine = (
                [t for t in eligible if self._light_entity(t) in members] if members else eligible
            )
            safe = (
                self._scene_fits_except(left, scene, own)
                if overlay_scene else whole_room or self._scene_fits(lamps, scene)
            )
            if not mine or not safe:
                continue
            left[:] = [t for t in left if t not in mine]
            scopes = {self._scope(g) for g, targets in groups if set(mine) & set(targets)}
            _add(
                await self.delivery.deliver_scene(
                    scopes.pop() if len(scopes) == 1 else room.id,
                    scene,
                    watch_candidates=mine,
                    power_switches=room.power_switches,
                    cancel_existing=False,
                )
            )
            names.append(f"Szene {scene}")
        _drop_taken()
        if overlay_scene and names:
            left = [t for t in left if t in own]
        if left and not (names and all(self._is_relay(t) and self._is_on(t) for t in left)):
            looks = {t: own.get(t, choice) for t in left if not self._is_relay(t)}
            levels = sorted({
                look.brightness_pct for look in looks.values() if look.mode != "preset"
            })
            presets = dict.fromkeys(look.preset for look in looks.values() if look.mode == "preset")
            names.extend(f"Preset {preset}" for preset in presets if preset)
            if levels or not presets:
                names.append(" / ".join(f"{pct} %" for pct in levels) or "an")
            for group, targets in groups:
                _drop_taken()
                if not (mine := [t for t in targets if t in left]):
                    continue
                items = [
                    item
                    for t in mine
                    for item in self._choice_items(t, own.get(t, choice))
                ]
                if not items:
                    continue
                _add(
                    await self.delivery.deliver_items(
                        self._scope(group),
                        self.split_groups(items, own),
                        power_switches=room.power_switches,
                        cancel_existing=False,
                    )
                )
        scope = self._scope(groups[0][0]) if len(groups) == 1 else room.id
        scenes = self._lamps_by_scene(own)
        _add(await self._own_scenes(room, scope, scenes, tokens))
        names += [f"Szene {scene}" for scene in scenes]
        if names:
            self._note(room, f"{source} → {' + '.join(names)}")
        return total

    def _motion_sensor_for(self, group: Room, mode: LightProfile) -> str | None:
        """The sensor whose rules apply to this group now, None if motion is off here."""
        if not self._behavior(mode, group).motion_enabled:
            return None
        variant = self.active_variant(group, mode)
        if variant is not None and variant.light_mode == "disabled":
            return None
        overrides = mode.room_settings(group.id).sensor_overrides
        return self._active_motion_sensor(group, mode) or next(
            (s for s in group.motion_sensors if (o := overrides.get(s)) is None or o.enabled),
            None,
        )

    async def _back_to_normal(self, room: Room, groups: list[Room], switch: str) -> None:
        """Second press on „Hell / zurück auf normal“: the light as if nobody had pressed.

        Where motion controls the light it gets it back, including the off timer.
        Otherwise the light of the mode returns, or what the lamps showed before.
        """
        mode = self._get_mode()
        settings = mode.room_settings(room.id)
        self._release_orphans(room, [eid for group in groups for eid in group.lights])
        self._supersede_mode_items([eid for group in groups for eid in group.lights])
        whole_room = switch not in room.switch_targets
        by_sensor: dict[str, list[Room]] = {}
        by_mode: list[Room] = []
        shown: list[ProfileItem] = []
        for group in groups:
            rs = self._control(group)
            over, before = rs.bright_over, rs.bright_before
            back = self.base.returning(room.id, group.lights)
            self._take_over(group, switch_on=False)
            self._end_pause(group)
            sensor = self._motion_sensor_for(group, mode)
            if back and (sensor is None or not self.motion_active(group, mode)):
                await self.lamps_off(room, [t for t in group.lights if t not in back])
                await self.base.async_return(
                    room.id, back, "Lichtschalter, zurück auf normal → Grundlicht"
                )
            elif self._has_mode_light(settings) and (over == "mode" or sensor is None):
                rs.mode_on = settings.on_activate in MODE_LIGHT_ACTIONS
                by_mode.append(group)
            elif sensor is not None:
                self._own_by_motion(
                    group,
                    self._motion_off_rule(group, mode, settings.sensor_overrides.get(sensor)),
                )
                by_sensor.setdefault(sensor, []).append(group)
                shown.extend(before)
            elif before:
                rs.switch_on = True
                await self._restore_items(group, before)
                self._note(room, "Lichtschalter → wie vorher")
            else:
                await self._lights(group, on=False)
                self._note(room, "Lichtschalter → aus")
        for target in [room] if whole_room and 0 < len(by_mode) == len(groups) else by_mode:
            done, _res = await self._apply_mode_light(
                target, settings, 1.0, grouped=not whole_room
            )
            self._note(room, f"Lichtschalter → {done or 'nichts hinterlegt'} ({mode.name})")
        for sensor, ready in by_sensor.items():
            await self._motion_light(
                room,
                ready,
                sensor,
                source="Lichtschalter, zurück auf normal",
                unrestricted=whole_room and len(ready) == len(room.control_groups()),
                plain=shown,
            )
            for group in ready:
                self._motion_cleared(group)

    async def async_window_opened(self, room: Room, window: str) -> None:
        room = self._eff(room)
        if not self.is_enabled(room.id):
            return
        key = (room.id, window)
        if (cancel := self._window_pending.pop(key, None)) is not None:
            cancel()
        delay = self.window_delay_for(room, window)
        if delay > 0:

            async def _delayed() -> None:
                self._window_pending.pop(key, None)
                if self._is_on(window):
                    await self._window_open_action(room, window)

            self._window_pending[key] = self._call_later(delay, _delayed)
            self._note(room, f"Fenster/Tür offen → reagiert nach {int(round(delay))} s")
            return
        await self._window_open_action(room, window)

    async def _window_open_action(self, room: Room, window: str) -> None:
        if not self.is_enabled(room.id):
            return
        action = self.window_action_for(room, window)
        if action in ("lights_off", "lights_off_and_block"):
            back = self.base.returning(room.id, room.lights)
            self._release_orphans(room, room.lights)
            self._supersede_mode_items(room.lights)
            for group in room.control_groups():
                rs = self._control(group)
                self._cancel_off(rs)
                self._cancel_bright_off(rs, release=True)
                rs.auto_on = False
                rs.variant_applied = False
                rs.switch_on = False
                rs.mode_on = False
                rs.off_rule = None
            with self._action("window", room, trigger=window):
                if rest := [t for t in room.lights if t not in back]:
                    await self._lights(room, on=False, grouped=False, targets=rest)
                    self._note(room, "Fenster offen → Licht aus")
                if back:
                    await self.base.async_return(room.id, back, "Fenster offen → Grundlicht")
        elif action == "block_motion":
            self._note(room, "Fenster offen → Bewegungsmelder pausiert")
        elif action == "light_on":
            await self._door_pulse(room, window)
        elif action == "light_while_open":
            await self._contact_light_on(room, window)

    async def _contact_light_on(self, room: Room, window: str) -> None:
        """Door/window set to "Auf: Licht an, Zu: Licht aus" was opened.

        A direct command like a wall switch: it does not depend on the motion rules (on/off,
        time window, lux limit, pause). Only the look of the light is that of motion.
        """
        room = self._eff(room)
        mode = self._get_mode()
        source = "Tür/Fenster auf"
        self._contact_lit.add((room.id, window))
        with self._action("window", room, trigger=window):
            self._release_orphans(room, room.lights)
            groups = room.control_groups()
            ready: list[Room] = []
            for group in groups:
                rs = self._control(group)
                self._cancel_off(rs)
                self._cancel_bright_off(rs, release=True)
                if (
                    (rs.auto_on or rs.switch_on or rs.mode_on)
                    and self._lit_by_motion(group) is group
                    and self.lights_on(group)
                    and not self.base.showing(room.id, group.lights)
                ):
                    await self._undim(group, source)
                    continue
                self.base.yield_to(room.id, group.lights)
                self._own_by_motion(group, self._motion_off_rule(group, mode, None))
                ready.append(group)
            if not ready:
                self._note(room, f"{source}, Licht war schon an")
                return
            self._supersede_mode_items([eid for group in ready for eid in group.lights])
            override = mode.room_settings(room.id).window_overrides.get(window)
            await self._motion_light(
                room,
                ready,
                window,
                source=source,
                unrestricted=len(ready) == len(groups),
                door_scene=override.scene if override else None,
            )

    async def _contact_light_off(self, room: Room, window: str, *, by_rule: bool) -> None:
        """The door/window that kept the light on was closed: light off.

        It stays on where the mode has set it, or where a motion sensor still sees someone
        (who closed the door from the inside); then motion switches it off as always.
        `by_rule` is False if the rule or the mode has changed since it was opened.
        """
        mode = self._get_mode()
        self._contact_lit.discard((room.id, window))
        with self._action("window", room, trigger=window):
            if self.holding_contacts(room, mode):
                self._note(room, "Tür/Fenster zu, noch eins offen → Licht bleibt an")
                return
            off: list[Room] = []
            for group in room.control_groups():
                rs = self._control(group)
                if rs.mode_on or (rs.switch_on and not by_rule):
                    continue
                if self.lights_on(group) and await self._leave_to_motion(group, mode):
                    continue
                off.append(group)
            lamps = [eid for group in off for eid in group.lights]
            if not by_rule:
                by_mode = self.set_by_mode(room, mode)
                lamps = [eid for eid in lamps if eid not in by_mode]
            if not lamps:
                return
            back = self.base.returning(room.id, lamps)
            for group in off:
                self._take_over(group, switch_on=False)
            self._release_orphans(room, lamps)
            self._supersede_mode_items(lamps)
            if rest := [eid for eid in lamps if eid not in back]:
                await self.lamps_off(room, rest)
                self._note(room, "Tür/Fenster zu → Licht aus")
            if back:
                await self.base.async_return(room.id, back, "Tür/Fenster zu → Grundlicht")

    async def _leave_to_motion(self, group: Room, mode: LightProfile) -> bool:
        """Hand this lit group to a motion sensor that still sees someone, if there is one."""
        sensor = self._active_motion_sensor(group, mode)
        if sensor is None:
            return False
        rs = self._control(group)
        stays = "Tür/Fenster zu, noch Bewegung → Licht bleibt an"
        if rs.switch_on and self.group_paused(group):
            self._note(group, stays)
            return True  # motion takes over by itself when the pause ends
        override = mode.room_settings(group.id).sensor_overrides.get(sensor)
        if self._motion_ignored(group, mode, sensor) is not None:
            return False
        bright = self._motion_brightness_reason(group, self._behavior(mode, group), override)
        if bright is not None and self._despite_brightness(group, mode) is None:
            return False
        self._own_by_motion(group, self._motion_off_rule(group, mode, override))
        rs.bright_off_motion_sensor = sensor
        if bright is None:
            self._note(group, stays)
        else:
            await self._off_when_bright(group, f"Tür/Fenster zu, {bright}")
        self._refresh_bright_off(group, rs)
        return True

    async def _door_pulse(self, room: Room, window: str) -> None:
        """Door/window set to "Licht an": acts like one short motion.

        Opening switches the light on and starts the normal "no motion" off timer.
        """
        room = self._eff(room)
        override = self._get_mode().room_settings(room.id).window_overrides.get(window)
        await self.async_motion_detected(
            room, window, door=True, door_scene=override.scene if override else None
        )
        for group in room.control_groups():
            if self._control(group).auto_on:
                self._motion_cleared(group)

    async def async_window_closed(self, room: Room, window: str | None = None) -> None:
        """Window closed while someone is still in the room: switch the light on now.

        Motion sensors stay "on" while people are present, so without this the
        light would only come on after the sensor clears and triggers again.
        """
        if window and (cancel := self._window_pending.pop((room.id, window), None)):
            cancel()  # closed again within the delay: nothing happened, nothing to undo
            return
        if not self.is_enabled(room.id):
            return
        mode = self._get_mode()
        room = self._eff(room, mode)
        action = self.window_action_for(room, window, mode) if window else None
        while_open = action == "light_while_open"
        if window and (while_open or (room.id, window) in self._contact_lit):
            await self._contact_light_off(room, window, by_rule=while_open)
            self._on_change()
            return
        # A contact that did not touch light or motion must not switch the light on again.
        if action not in ("normal", "light_on") and not self.blocking_windows_open(room, mode):
            sensors = dict.fromkeys(
                self._active_motion_sensor(group, mode) for group in room.control_groups()
            )
            for sensor in sensors:
                if sensor is not None:
                    await self.async_motion_detected(room, sensor)
        self._on_change()

    def _active_motion_sensor(self, room: Room, mode: LightProfile) -> str | None:
        return next((eid for eid in self._used_sensors(room, mode) if self._is_on(eid)), None)

    # ------------------------------------------------------------- Tagesverlauf
    def current_phase(self) -> DayMoment | None:
        try:
            return self._get_phase()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("IQLight Tagesphase nicht ermittelbar: %s", err)
            return None

    def daylight_phase(
        self, room: Room, mode: LightProfile | None = None
    ) -> DayMoment | None:
        """The active phase if this room follows the Tagesverlauf in `mode`, else None."""
        active_mode = mode or self._get_mode()
        if not self._behavior(active_mode, room).motion_daylight:
            return None
        return self.current_phase()

    def _scene_members(self, scene: str) -> set[str]:
        """Light entities a scene sets (members, Hue room/zone light and its members)."""
        state = self.hass.states.get(scene)
        attrs = getattr(state, "attributes", None) or {}
        out = set(group_members(state))
        group_name = attrs.get("group_name")
        async_all = getattr(self.hass.states, "async_all", None)
        if isinstance(group_name, str) and group_name.strip() and callable(async_all):
            target = group_name.strip().lower()
            for st in async_all():
                eid = str(getattr(st, "entity_id", ""))
                la = getattr(st, "attributes", None) or {}
                fname = la.get("friendly_name")
                if (
                    eid.startswith("light.")
                    and la.get("is_hue_group")
                    and isinstance(fname, str)
                    and fname.strip().lower() == target
                ):
                    out.add(eid)
        return self._expanded_light_set(sorted(out))

    def supports_kelvin(self, entity_id: str) -> bool:
        st = self.hass.states.get(entity_id)
        attrs = getattr(st, "attributes", None) or {}
        if "iqlight_combined_id" in attrs or entity_id.startswith("light.iqlight_"):
            return True
        modes = attrs.get("supported_color_modes")
        if not isinstance(modes, (list, tuple, set)) or not modes:
            # Offline or unknown: let Home Assistant decide.
            return True
        return any(str(m) not in ("onoff", "brightness", "white") for m in modes)

    def daylight_items(
        self,
        lights: list[str],
        moment: DayMoment,
        settings: ModeRoomSettings,
        *,
        exclude: set[str] | None = None,
        allow_selects: bool = True,
        values_only: bool = False,
        own: dict[str, LightChoice] | None = None,
        priority: set[str] | frozenset[str] = frozenset(),
    ) -> list[ProfileItem]:
        """Light commands for this moment: fixed per-light values win, else brightness/kelvin.

        `values_only` (curve follow-up) leaves lights with fixed values alone. `own`: lamps
        with their own look at any time of day; without a colour they take the white of now.
        Those with a scene of their own or „Aus“ get no command here.
        """
        own = own or {}
        room_phase = settings.daylight_phases.get(moment.phase.id)
        bri_pct, kelvin = moment_light_values(
            moment, settings.daylight_phases, settings.daylight_scale
        )
        bri = max(1, min(255, int(round(bri_pct * 255 / 100))))
        fixed: dict[str, ProfileItem] = {}
        for raw in room_phase.items if room_phase else []:
            try:
                item = ProfileItem.from_dict(raw)
            except ValueError:
                continue
            if item.domain != "scene":
                fixed[item.entity_id] = item
        for target in priority:
            fixed.pop(self._light_entity(target), None)
            if fixed and (selector := target_preset(self.hass, target)):
                fixed.pop(selector, None)
        skip = set(exclude or set())
        if values_only:
            skip.update(fixed)
            fixed = {}
        out: list[ProfileItem] = []
        for target in lights:
            eid = self._light_entity(target)
            if not eid or eid in skip:
                continue
            if eid in fixed:
                out.append(fixed.pop(eid))
                continue
            domain = eid.split(".", 1)[0]
            if (look := own.get(target)) is not None and look.mode == "preset":
                if not values_only:
                    out.extend(self._choice_items(target, look))
                continue
            if self._stands_out(own, target):
                continue
            if domain == "light" and (look := own.get(target)) is not None:
                follows = self.supports_kelvin(eid) and not (look.kelvin or look.rgb)
                if follows or not values_only:
                    look = look.coloured_like(LightChoice(kelvin=kelvin))
                    out.extend(
                        self._uniform_items(
                            [target], look.brightness_pct, kelvin=look.kelvin, rgb=look.rgb
                        )
                    )
            elif domain == "light":
                out.append(
                    ProfileItem(
                        entity_id=eid,
                        state="on",
                        brightness=bri,
                        color_temp_kelvin=kelvin if self.supports_kelvin(eid) else None,
                    )
                )
            elif domain == "switch":
                out.append(ProfileItem(entity_id=eid, state="on"))
        # WLED presets (select.*) are not part of light groups: only for the whole room.
        out.extend(
            item
            for item in fixed.values()
            if allow_selects and item.domain in ("select", "input_select")
        )
        return self.split_groups(out, own)

    async def _apply_daylight(
        self,
        room: Room,
        groups: list[Room],
        moment: DayMoment,
        settings: ModeRoomSettings,
        *,
        unrestricted: bool,
        source: str,
        transition: float = 1.0,
        values_only: bool = False,
        exclude: set[str] | None = None,
        own: dict[str, LightChoice] | None = None,
        priority: set[str] | frozenset[str] = frozenset(),
        following: bool = False,
    ) -> ExecutionResult:
        """Switch `groups` to the moment: optional phase scene, then every other light.

        `values_only` only nudges brightness/kelvin along the curve (no scene, no
        fixed per-light values): used between two phases. Lights in `exclude` stay
        as they are, those in `own` have their own look (motion only).
        """
        phase = moment.phase
        room_phase = settings.daylight_phases.get(phase.id)
        scene = room_phase.scene if room_phase else None
        lights = (
            list(room.lights) if unrestricted else [e for g in groups for e in g.lights]
        )
        whole_room = unrestricted and not exclude
        lights = [e for e in lights if self._light_entity(e) not in (exclude or ())]
        if unrestricted:
            self._cancel_room_delivery(room.id)
            scope = room.id
        else:
            for group in groups:
                self._prepare_delivery(group, grouped=True)
            scope = self._scope(groups[0]) if len(groups) == 1 else room.id
        tokens = [(group, self._command_token(group)) for group in groups]
        total = ExecutionResult(profile_id=f"room:{room.id}")
        covered: set[str] = set()
        if scene and (
            (whole_room and not priority) or self._scene_fits_except(lights, scene, priority)
        ):
            covered = self._scene_members(scene)
        if covered and not values_only:
            res = await self.delivery.deliver_scene(
                scope,
                scene,
                watch_candidates=[e for e in lights if e in covered],
                power_switches=room.power_switches,
                cancel_existing=False,
            )
            total.applied += res.applied
            total.errors.extend(res.errors)
        own = own or {}
        fixed = covered | self._fixed_lamps(room_phase)
        priority_looks = {t: own[t] for t in lights if t in priority and t in own}
        looks = self.own_looks(
            lights, {t: look for t, look in own.items() if t not in priority}, fixed
        ) | priority_looks
        if following:
            # A daylight update must never reselect a fixed sensor scene or WLED preset.
            looks.update({
                t: replace(look, mode="off")
                for t, look in priority_looks.items()
                if look.mode != "light" or look.kelvin or look.rgb
            })
        items = self.daylight_items(
            lights,
            moment,
            settings,
            exclude=covered,
            allow_selects=whole_room and not values_only,
            values_only=values_only,
            own=looks,
            priority=priority,
        )
        if items:
            res = await self.delivery.deliver_items(
                scope,
                items,
                power_switches=room.power_switches,
                transition=transition,
                cancel_existing=False,
            )
            total.applied += res.applied
            total.skipped += res.skipped
            total.errors.extend(res.errors)
        if not values_only:
            res = await self._own_scenes(room, scope, self._lamps_by_scene(looks), tokens)
            total.applied += res.applied
            total.errors.extend(res.errors)
        bri, kelvin = moment_light_values(
            moment, settings.daylight_phases, settings.daylight_scale
        )
        for group in groups:
            rs = self._control(group)
            rs.daylight_sent = (bri, kelvin, phase.id)
            if rs.scene_items is not None:
                own = {self._light_entity(target) for target in group.lights}
                sent = {i.entity_id: i for i in items if i.entity_id in own}
                rs.scene_items = {**rs.scene_items, **sent} if values_only else sent
                rs.scene_settled_at = self._now() + transition + SCENE_SETTLE_SECONDS
        if not values_only:
            extra = f" + Szene {scene}" if covered else ""
            self._note(room, f"{source} → {phase.name} ({bri} %, {kelvin} K){extra}")
        return total

    @staticmethod
    def _fixed_lamps(room_phase: DaylightRoomPhase | None) -> set[str]:
        """Entities with a fixed value in this phase of the Tagesverlauf."""
        items = room_phase.items if room_phase else []
        return {str(raw.get("entity_id") or "").strip() for raw in items}

    def _daylight_settings(self, room: Room, mode: LightProfile) -> ModeRoomSettings:
        """Room tweaks of the Tagesverlauf: from `mode`, or from „Natürliches Licht“ if
        the room does not use the Tagesverlauf in `mode` (the scene works in every mode)."""
        if not self._behavior(mode, room).motion_daylight:
            mode = self._get_config().profiles.get(NORMAL_PROFILE_ID, mode)
        return mode.room_settings(room.id)

    async def async_natural_light(
        self, room: Room, *, transition: float = 1.0, trigger: str | None = None
    ) -> ExecutionResult:
        """Scene „Natürliches Licht“ of a room: all lights to the day values of right now.

        A direct command (automation, dashboard, voice), so it works in every mode and
        also in rooms IQLight does not control. Afterwards the lights follow the day
        curve until someone switches them off or sets them differently.
        """
        moment = self.current_phase()
        if moment is None:
            raise ValueError("Der Tagesverlauf hat gerade keine Phase")
        room = self._eff(room)
        groups = room.control_groups()
        self.base.yield_to(room.id, room.lights)
        for group in groups:
            rs = self._control(group)
            self._cancel_bright_off(rs, release=True)
            rs.held_back = frozenset()
            if not self.lights_on(group):
                # Whoever switched this light on last has no say any more.
                self._take_over(group, switch_on=False)
            elif rs.dim_restore:
                # About to go off: bright again, and the off timer starts anew.
                rs.dim_restore = None
                rs.off_soon = False
                self._motion_cleared(group)
            rs.scene_items = {}
            rs.scene_left = set()
            rs.scene_settled_at = self._now() + transition + SCENE_SETTLE_SECONDS
        self._supersede_mode_items(room.lights)
        with self._action("daylight", room, trigger=trigger):
            return await self._apply_daylight(
                room,
                groups,
                moment,
                self._daylight_settings(room, self._get_mode()),
                unrestricted=True,
                source="Szene „Natürliches Licht“",
                transition=transition,
            )

    def _set_elsewhere(self, item: ProfileItem) -> bool:
        """True if the light no longer shows `item`: someone else has set it since."""
        st = self.hass.states.get(item.entity_id)
        state = _state(st)
        if state in _INVALID:
            return False
        if state != item.state:
            return True
        if item.domain != "light" or state != "on":
            return False
        attrs = getattr(st, "attributes", None) or {}
        want = self.delivery.calibrated(item)
        bri = attrs.get("brightness")
        if (
            bri is not None
            and want.brightness is not None
            and abs(bri - want.brightness) > SCENE_BRIGHTNESS_LIMIT
        ):
            return True
        rgb = attrs.get("rgb_color")
        if not rgb or not item.color_temp_kelvin:
            return False
        # HA reports `rgb_color` for white light too, so this also notices a colour.
        if kelvin := want.color_temp_kelvin:
            kelvin = max(kelvin, attrs.get("min_color_temp_kelvin") or kelvin)
            kelvin = min(kelvin, attrs.get("max_color_temp_kelvin") or kelvin)
            white = color_temperature_to_rgb(kelvin)
        else:
            white = want.rgbw_color[:3]  # sent without the white channel
        # Lamps with two white channels report it darker, so compare the colour alone.
        scale = 255 / (max(rgb) or 255)
        return any(
            abs(is_ * scale - want_) > SCENE_COLOR_LIMIT
            for is_, want_ in zip(rgb, white, strict=False)
        )

    def _follows_scene(self, group: Room, rs: RoomRuntimeState) -> bool:
        """Does this group still show the scene „Natürliches Licht“ and may be nudged now?"""
        if self._now() < rs.scene_settled_at:
            return False
        if not self.lights_on(group):
            lights = (self._light_entity(target) for target in group.lights)
            if all(_state(self.hass.states.get(e or "")) not in _INVALID for e in lights):
                rs.scene_items = None  # switched off: the scene is over
            return False
        for eid, item in list((rs.scene_items or {}).items()):
            if self._set_elsewhere(item):
                rs.scene_left.add(eid)
                del rs.scene_items[eid]
        if rs.scene_left and not rs.scene_items:
            rs.scene_items = None
            return False
        return True

    async def async_phase_changed(self, transition: float | None = None) -> None:
        """Follow the day curve: lights switched on by motion glide along (like Hue).

        So do lights called by the scene „Natürliches Licht“, in any mode. A new phase
        applies everything (scene, fixed values); between two phases only
        brightness/kelvin are nudged, and only when the change is noticeable.
        """
        moment = self.current_phase()
        plan = self._get_config().daylight
        if moment is None or not plan.follow:
            return
        fade = plan.transition_seconds if transition is None else transition
        mode = self._get_mode()
        for raw_room in self._get_config().ordered_rooms():
            if self.shows_test_light(raw_room.id):
                continue
            room = self._eff(raw_room, mode)
            variant = self.active_variant(room, mode)
            behavior = self._behavior(mode, room)
            by_motion = (
                self.is_enabled(room.id)
                and behavior.motion_daylight
                and (variant is None or variant.light_mode == "normal")
                and self._motion_window_reason(behavior, variant) is None
            )
            settings = self._daylight_settings(room, mode)
            bri, kelvin = moment_light_values(
                moment, settings.daylight_phases, settings.daylight_scale
            )
            new_phase: list[Room] = []
            nudge: list[Room] = []
            for g in map(self._lit_by_motion, room.control_groups()):
                rs = self.states.get(self._scope(g))
                if rs is None or rs.dim_restore:
                    continue
                if rs.scene_items is not None:
                    if not self._follows_scene(g, rs):
                        continue
                elif (
                    not by_motion
                    or not rs.auto_on
                    or rs.switch_on
                    or not self.lights_on(g)
                    or self.group_paused(g)
                ):
                    continue
                if rs.scene_items is None and rs.daylight_sent is None:
                    override = settings.sensor_overrides.get(rs.lit_by)
                    if override is not None and (override.rgb_color is not None or override.scene):
                        continue
                sent = rs.daylight_sent
                if sent is None or sent[2] != moment.phase.id:
                    new_phase.append(g)
                elif abs(sent[0] - bri) >= 2 or abs(sent[1] - kelvin) >= 50:
                    nudge.append(g)
            for groups, values_only in ((new_phase, False), (nudge, True)):
                if not groups:
                    continue
                left_alone = {
                    eid
                    for g in groups
                    if (rs := self._control(g)).scene_items is not None
                    for eid in rs.scene_left
                }
                # The scene „Natürliches Licht“ is for all lamps alike, motion is not.
                active_sensors: dict[str, set[str]] = {}
                for group in groups:
                    rs = self._control(group)
                    if rs.scene_items is None and rs.lit_by:
                        active_sensors.setdefault(rs.lit_by, set()).update(group.lights)
                sensor_looks = {
                    t: look for sensor, targets in active_sensors.items()
                    for t, look in self.sensor_looks(
                        room.motion_targets.get(sensor, room.lights),
                        settings.sensor_overrides.get(sensor),
                    ).items()
                    if t in targets
                }
                own = {
                    target: look
                    for g in groups
                    if self._control(g).scene_items is None
                    for target in g.lights
                    if (look := settings.motion_light_overrides.get(target)) is not None
                } | sensor_looks
                with self._action("daylight", room) as action:
                    action.adjusts = True
                    if values_only:
                        action.note(
                            f"Tagesverlauf nachgeführt → {moment.phase.name} "
                            f"({bri} %, {kelvin} K)"
                        )
                    await self._apply_daylight(
                        room,
                        groups,
                        moment,
                        settings,
                        unrestricted=not room.has_targets and not groups[0].part_of,
                        source="Neue Tagesphase",
                        transition=fade,
                        values_only=values_only,
                        exclude=left_alone,
                        own=own,
                        priority=set(sensor_looks),
                        following=True,
                    )

    async def async_preview_daylight(
        self, room: Room, settings: ModeRoomSettings, moment: DayMoment
    ) -> ExecutionResult:
        """Test a phase/moment in one room (whole room, independent of the active mode)."""
        room = self.with_lamps(room, settings.lamps_apart())
        with self._action("manual", room):
            return await self._apply_daylight(
                room,
                [room],
                moment,
                settings,
                unrestricted=True,
                source="Test",
                own=settings.motion_light_overrides,
            )

    # --------------------------------------------------------- Vorschalt-Schalter
    def _power_rules(self) -> Iterator[tuple[Room, str, PowerRule]]:
        """Rules of all rooms IQLight controls right now."""
        mode = self._get_mode()
        for room in self._get_config().ordered_rooms():
            if self.is_enabled(room.id):
                for eid, rule in room.power_rules_for(mode.rooms.get(room.id)).items():
                    yield room, eid, rule

    def _warm_sensors(self, rule: PowerRule) -> set[str]:
        rooms = self._get_config().rooms
        out = set(rule.warm_sensors)
        for room_id in rule.warm_rooms:
            if room_id in rooms:
                out.update(rooms[room_id].motion_sensors)
        return out

    def _warm_blocked(self, rule: PowerRule) -> bool:
        """„Nicht vorwärmen, wenn“: conditions and time window, as far as they are set."""
        has_window = bool(rule.block_from and rule.block_to)
        if not rule.block_conditions and not has_window:
            return False
        if has_window and not self._in_time_window(rule.block_from, rule.block_to):
            return False
        return not rule.block_conditions or self._conditions_hold(
            rule.block_conditions, rule.block_match
        )

    def _warmed_by(self, sensor: str) -> list[tuple[Room, str]]:
        """Vorschalt-Schalter that motion at `sensor` switches on now, with their room."""
        return [
            (room, eid)
            for room, eid, rule in self._power_rules()
            if sensor in self._warm_sensors(rule) and not self._warm_blocked(rule)
        ]

    async def _prewarm(self, sensor: str) -> None:
        """Vorwärmen: only the power comes on, so the lamps react at once later."""
        switches: dict[str, tuple[Room, list[str]]] = {}
        for room, eid in self._warmed_by(sensor):
            self._cancel_power_off(eid)  # someone is close: the time starts again
            if _state(self.hass.states.get(eid)) not in ("on", *_INVALID):
                switches.setdefault(room.id, (room, []))[1].append(eid)
        for room, off in switches.values():
            with self._action("power", room, trigger=sensor):
                self._note(room, "Vorwärmen → Strom an")
                await self.delivery.turn_on_power_switches(off)
                # Some controllers light up as soon as they get power: those go off again,
                # except where light is wanted by now.
                waiting = self._waiting_lamps(room)
                lamps = dict.fromkeys(self._light_entity(target) for target in room.lights)
                self.delivery.queue_room_items(
                    room.id,
                    [
                        ProfileItem(entity_id=eid, state="off")
                        for eid in lamps
                        if eid
                        and eid not in waiting
                        and eid.startswith(("light.", "switch."))
                        and _state(self.hass.states.get(eid)) == "unavailable"
                    ],
                )
        self.update_power()

    def _rooms_behind(self, power_switch: str) -> list[Room]:
        return [
            room
            for room in self._get_config().rooms.values()
            if power_switch in room.power_switches
        ]

    def power_switches_for(self, items: list[ProfileItem]) -> list[str]:
        """Vorschalt-Schalter in front of the lamps that `items` switch on."""
        entities: set[str] = set()
        for item in items:
            if item.domain == "scene":
                entities |= self._scene_members(item.entity_id)
            elif item.state != "off":
                entities.add(item.entity_id)
        return list(
            dict.fromkeys(
                eid
                for room in self._get_config().ordered_rooms()
                if room.power_switches
                and self.is_enabled(room.id)
                and entities.intersection(expand_targets(self.hass, room.lights))
                for eid in room.power_switches
            )
        )

    def power_state_changed(self, entity_id: str, old: Any, new: Any) -> None:
        """A lamp or a Vorschalt-Schalter went on or off, no matter who did it."""
        if (
            _state(new) == "on"
            and _state(old) not in ("on", *_INVALID)
            and self._rooms_behind(entity_id)
        ):
            self.delivery.mark_powered(entity_id)
        self.update_power()

    def light_switched_off(self, entity_id: str) -> None:
        """Stop watching lux when the motion lights have been turned off externally."""
        for rs in self.states.values():
            group = rs.motion_group
            if rs.bright_off_motion_sensor is None or group is None:
                continue
            if (
                any(self._light_entity(target) == entity_id for target in group.lights)
                and not self.lights_on(group)
            ):
                self._cancel_bright_off(rs, release=True)

    def _cancel_power_off(self, power_switch: str) -> None:
        if (timer := self._power_off.pop(power_switch, None)) is not None:
            timer[0]()

    def restart_power(self, room: Room) -> None:
        """The room's power rules were edited: its timers start again with the new time."""
        for eid in room.power_switches:
            self._cancel_power_off(eid)

    def update_power(self) -> None:
        """Start or stop the "Strom aus" timers after anything about light or power changed.

        A switch can supply several rooms: it stays on while any of them has light.
        """
        minutes: dict[str, float] = {}
        for _room, eid, rule in self._power_rules():
            if (
                rule.off_minutes
                and self._is_on(eid)
                and not any(self._needs_power(r) for r in self._rooms_behind(eid))
            ):
                minutes[eid] = max(minutes.get(eid, 0.0), rule.off_minutes)
        for eid in [e for e in self._power_off if e not in minutes]:
            self._cancel_power_off(eid)
        for eid, wait in minutes.items():
            if eid not in self._power_off:
                self._start_power_off(eid, wait)

    def _needs_power(self, room: Room) -> bool:
        return self.lights_on(room) or self.devices.holds_any(room.lights)

    def _start_power_off(self, power_switch: str, minutes: float) -> None:
        async def _due() -> None:
            self._power_off.pop(power_switch, None)
            await self._power_off_due(power_switch, minutes)
            # Still on (needed, or the switch did not react): the time starts again.
            self.update_power()

        self._power_off[power_switch] = (
            self._call_later(minutes * 60.0, _due),
            self._now() + minutes * 60.0,
        )

    async def _power_off_due(self, power_switch: str, minutes: float) -> None:
        rooms = self._rooms_behind(power_switch)
        rules = [(r, rule) for r, eid, rule in self._power_rules() if eid == power_switch]
        room = next((r for r, rule in rules if rule.off_minutes), None)
        if room is None or not self._is_on(power_switch):
            return
        if any(self._needs_power(r) or self._waiting_lamps(r) for r in rooms):
            return
        if any(
            self._is_on(sensor) and not self._warm_blocked(rule)
            for _room, rule in rules
            for sensor in self._warm_sensors(rule)
        ):
            return  # still someone nearby
        with self._action("power", room):
            self._note(room, f"{minutes:g} min ohne Licht → Strom aus")
            await self.delivery.turn_off_power_switch(power_switch)

    def _waiting_lamps(self, room: Room) -> set[str]:
        """Lamps of the room that get a command as soon as they are reachable."""
        lamps = set(expand_targets(self.hass, room.lights))
        waiting = lamps.intersection(self.delivery.pending_for_scope(PROFILE_SCOPE))
        for scope in self._room_scopes(room.id):
            waiting.update(self.delivery.pending_for_scope(scope))
        return waiting

    def _power_status(self, room: Room) -> list[dict[str, Any]]:
        return [
            {
                "entity_id": eid,
                "on": self._is_on(eid),
                "off_at": self._power_off[eid][1] if eid in self._power_off else None,
            }
            for eid in room.power_switches
        ]

    # ------------------------------------------------------------- pause/resume
    def pause(self, room: Room, minutes: float) -> None:
        room = self._eff(room)
        for group in room.control_groups():
            if group.motion_sensors or not group.has_targets:
                self._pause_group(group, minutes)

    def _end_pause(self, group: Room) -> None:
        rs = self._control(group)
        self._cancel_pause(rs)
        rs.paused_until = None
        self.quiet.release(group.id, group.lights)

    def _lock_group(self, group: Room, minutes: float, *, after_on: bool = False) -> None:
        """A wall switch keeps control until nobody was seen for `minutes`."""
        rs = self._control(group)
        if minutes > 0:
            self._end_pause(group)
            self._cancel_bright_off(rs)
            self.quiet.start(group, minutes, after_on=after_on)
        elif self.quiet.lock_for(group) is not None:
            self._end_pause(group)
        self._on_change()

    def _pause_group(self, room: Room, minutes: float) -> None:
        rs = self._control(room)
        self._end_pause(room)
        self._cancel_bright_off(rs)
        rs.paused_until = self._now() + minutes * 60.0

        async def _resume() -> None:
            rs.pause_cancel = None
            if not self.is_enabled(room.id):
                return
            self._resume_group(room)
            self._note(room, "Pause vorbei, Bewegungsmelder wieder aktiv")

        rs.pause_cancel = self._call_later(minutes * 60.0, _resume)
        self._on_change()

    async def async_resume(self, room: Room, note: str = "Bewegungsmelder wieder aktiv") -> None:
        for group in self._eff(room).control_groups():
            if (
                not group.has_targets
                or self._control(group).paused_until is not None
                or self.group_paused(group)
            ):
                self._resume_group(group)
        self._note(room, note)

    def _resume_group(self, room: Room) -> None:
        rs = self._control(room)
        self._end_pause(room)
        # Only lights assigned to motion can be handed back after a button pause.
        self._adopt_group(room, self._get_mode())
        if rs.auto_on:
            rs.switch_on = False
        self._refresh_bright_off(room, rs)

    def rules_changed(self) -> None:
        """The active mode's rules were edited: running motion timers follow at once.

        A light switched on by motion keeps the off-delay/action it got when it
        went on. After a change (e.g. in "Globale Vorgaben") the rooms take the
        new values right away instead of after the next motion.
        """
        mode = self._get_mode()
        groups = (
            g
            for r in self._get_config().ordered_rooms()
            for g in self._eff(r, mode).control_groups()
        )
        for room in groups:
            rs = self.states.get(self._scope(room))
            if rs is None or not rs.auto_on or not self.is_enabled(room.id):
                continue
            behavior = self._behavior(mode, room)
            settings = mode.room_settings(room.id)
            sensor = self._active_motion_sensor(room, mode)
            override = settings.sensor_overrides.get(sensor) if sensor else None
            rs.off_rule = self._motion_off_rule(room, mode, override)
            self._refresh_bright_off(room, rs)
            if rs.off_cancel is None or rs.dim_restore:
                continue  # no timer, or already dimmed and about to go off
            if not behavior.motion_enabled or rs.off_rule.stays_on:
                self._cancel_off(rs)
            else:
                self._schedule_off(room, self._off_time(room, mode))
        self.quiet.follow()  # a sensor may count from now on, or no longer
        self._on_change()

    def stop(self) -> None:
        for cancel in self._window_pending.values():
            cancel()
        self._window_pending.clear()
        self._contact_lit.clear()
        for eid in list(self._power_off):
            self._cancel_power_off(eid)
        self.delivery.stop()
        self.devices.stop()
        self.quiet.clear()
        self.tests.clear()
        for rs in self.states.values():
            self._cancel_off(rs)
            self._cancel_pause(rs)
            self._cancel_bright_off(rs)

    def reset_room(self, room_id: str) -> None:
        """Cancel one room's timers and forget its runtime light ownership flags."""
        self.base.forget(room_id)
        self.quiet.clear(room_id)
        for scope in self._room_scopes(room_id):
            self.delivery.cancel_scope(scope, notify=False)
            rs = self.states.pop(scope, None)
            if rs is not None:
                self._cancel_off(rs)
                self._cancel_pause(rs)
                self._cancel_bright_off(rs)

    def forget_room(self, room_id: str) -> None:
        """The room was deleted: also drop contacts still waiting for their delay."""
        self.reset_room(room_id)
        self.tests.clear(room_id)
        self.base.clear(room_id)
        self._forget_contacts(room_id)
        for key in [k for k in self._window_pending if k[0] == room_id]:
            self._window_pending.pop(key)()

    def _forget_contacts(self, room_id: str) -> None:
        self._contact_lit = {key for key in self._contact_lit if key[0] != room_id}

    def motion_owned(self, room_id: str) -> bool:
        """True if motion switched on a light of this room that still has to go off."""
        return any(
            (rs := self.states.get(scope)) is not None and rs.auto_on
            for scope in self._room_scopes(room_id)
        )

    def reset_disabled(self, room_id: str | None = None) -> None:
        """Reset the rooms IQLight no longer controls (master off and room switch off).

        `room_id`: only this room's switch changed, the others keep what they do.
        """
        for rid in [room_id] if room_id else self._get_config().rooms:
            if not self.is_enabled(rid):
                self.reset_room(rid)
                self.base.clear(rid)
                self._forget_contacts(rid)

    # ------------------------------------------------------------------- status
    def room_status(self, room: Room) -> dict[str, Any]:
        room = self._eff(room)
        mode = self._get_mode()
        behavior = self._behavior(mode, room)
        rs = self._rs(room.id)
        enabled = self.is_enabled(room.id)
        scopes = self._room_scopes(room.id)
        paused_group, partial = self._pause_status(room)
        paused = enabled and paused_group is not None
        if not enabled:
            status = "disabled"
        elif not behavior.motion_enabled:
            status = "manual"
        elif paused:
            status = "paused"
        elif self.blocking_windows_open(room, mode):
            status = "window"
        else:
            status = "motion"
        return {
            "room_id": room.id,
            "status": status,
            "enabled": enabled,
            "room_switch": self.room_switch_on(room.id),
            **self._pause_view(paused_group if paused else None),
            "partially_paused": enabled and partial,
            # The Grundlicht counts as off here too, see "base".
            "lights_on": self.devices.lights_up(room.lights)
            or any(
                self._is_on(t)
                for t in set(room.lights).difference(self.base.shown(room.id, room.lights))
            ),
            "motion": self.motion_active(room, mode),
            "windows_open": self.windows_open(room),
            "auto_on": any(self.states[k].auto_on for k in scopes),
            "pending_entities": sorted({
                eid for scope in scopes for eid in self.delivery.pending_for_scope(scope)
            }),
            "last_event": rs.last_event,
            "last_event_at": rs.last_event_at,
            "power": self._power_status(room),
            "base": self.base.status(room) if enabled else None,
            "devices": self.devices.status(room.id),
            "groups": [self._group_status(room, g, mode) for g in room.control_groups()],
            "learned": self._learned_status(room, mode) if enabled else [],
        }

    def _named_twice(
        self, inside: dict[str, str], lights_on: list[str], *kinds: list[str]
    ) -> set[str]:
        """What the panel leaves out, so that it does not name a light group and its lamps
        for the same light. `kinds`: lists that tell why a light is on."""
        out: set[str] = set()
        for group in set(inside.values()).intersection(lights_on):
            members = self.lamps_in(group)
            lit = {lamp for lamp in members if self._is_on(lamp)}
            mine = {t for t, whole in inside.items() if whole == group and t in lights_on}
            same = {t for t in mine if all((t in kind) == (group in kind) for kind in kinds)}
            if lit <= mine and (len(lit) < len(members) or same != mine):
                out.add(group)  # not the group is on, only these lamps
            else:
                out |= same
        return out

    def _learned_status(self, room: Room, mode: LightProfile) -> list[dict[str, Any]]:
        """What „Automatisch“ has learned, one entry for each group of motion sensors."""
        return [
            {"sensors": sensors, **self.auto.status(sensors)}
            for group in room.control_groups()
            if (sensors := self._auto_sensors(group, mode))
        ]

    def _group_status(self, room: Room, group: Room, mode: LightProfile) -> dict[str, Any]:
        """Live view of one light group: who switched it on and which timer runs."""
        timed = self._timed_group(room, group)
        rs = self.states.get(self._scope(timed)) or RoomRuntimeState()
        now = self._now()
        held = rs.auto_on and bool(self.holding_contacts(room, mode))
        if held:
            source = "contact"
        elif rs.auto_on:
            source = "motion"
        elif rs.switch_on:
            source = "switch"
        elif rs.mode_on:
            source = "mode"
        elif rs.scene_items is not None:
            source = "scene"
        elif self.base.showing(room.id, group.lights):
            source = "base"
        else:
            source = "other"
        by_motion = rs.auto_on and not held
        off_minutes = self._off_time(timed, mode) if by_motion else None
        if off_minutes is not None and rs.off_soon:
            off_minutes = min(off_minutes, OFF_SOON_SECONDS / 60.0)
        rule = rs.off_rule if by_motion else None
        daylight = None
        if rs.daylight_sent is not None:
            bri, kelvin, phase = rs.daylight_sent
            daylight = {"brightness_pct": bri, "kelvin": kelvin, "phase": phase}
        by_device = self.devices.shown(group.lights)
        base_lights = [t for t in self.base.shown(room.id, group.lights) if t not in by_device]
        lights_on = [t for t in group.lights if t in by_device or self._is_on(t)]
        inside = self.inside(room, group.lights)
        twice = self._named_twice(inside, lights_on, base_lights, by_device)
        lights, lights_on, base_lights, by_device = (
            [t for t in kind if t not in twice]
            for kind in (group.lights, lights_on, base_lights, by_device)
        )
        off_action = rule.action if rule else None
        if off_action not in (None, "keep") and self.base.returning(room.id, group.lights):
            off_action = "base"
        return {
            "lights": lights,
            "lights_on": lights_on,
            "base_lights": base_lights,
            # Lamp -> light group it belongs to in this room.
            **({"inside": inside} if inside else {}),
            # On because of a Gerätelicht, whatever `source` says about the group.
            "device_lights": by_device,
            "motion_sensors": list(group.motion_sensors),
            "switches": list(group.switches),
            "source": source,
            "motion": self.motion_active(group, mode),
            "off_at": rs.off_at if rs.off_at and rs.off_at > now else None,
            "off_minutes": off_minutes,
            "off_auto": bool(rule and rule.auto),
            "off_action": off_action,
            "can_shorten": self._can_shorten(timed),
            **self._pause_view(group),
            "daylight": daylight,
        }
