"""Room engine: reacts to motion sensors, wall switches and windows per active mode.

This replaces the usual pile of one-automation-per-motion-sensor plus blocker helpers:
IQLight is the single place that decides what a room does, based on the active mode.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import HomeAssistant

from .delivery import SmartDelivery, is_available
from .models import Configuration, ExecutionResult, LightProfile, ProfileItem
from .room_models import ModeRoomSettings, Room, RoomBehavior, SensorOverride

_LOGGER = logging.getLogger(__name__)

_INVALID = ("unavailable", "unknown", None)
SWITCH_DEBOUNCE_SECONDS = 1.5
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
        # Zigbee2MQTT style action sensors fall back to "" after each press.
        return new_s not in ("", "None", "none")
    if domain == "event":
        attrs = getattr(new, "attributes", None) or {}
        ev_type = str(attrs.get("event_type") or "").strip().lower()
        if ev_type:
            if ev_type in _IGNORED_EVENT_TYPES or ev_type.endswith(("_release", "_stop")):
                return False
            ev_types = [str(x).strip().lower() for x in (attrs.get("event_types") or [])]
            if ev_type == "btn_down" and "single_push" in ev_types:
                return False
        return True
    # button / input_button carry a timestamp; binary_sensor / switch /
    # input_boolean flip between on and off. Every change counts as one press.
    return True


@dataclass
class RoomRuntimeState:
    paused_until: float | None = None
    auto_on: bool = False  # lights were switched on by motion → motion may switch them off
    switch_on: bool = False  # lights were switched on by the wall switch
    mode_on: bool = False  # lights were set by the mode itself (scene / fixed light)
    active_off_minutes: float | None = None
    active_off_action: str | None = None
    active_off_scene: str | None = None
    last_switch_press: dict[str, float] = field(default_factory=dict)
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
        call_later: CallLater | None = None,
        delivery: SmartDelivery | None = None,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        self.hass = hass
        self._get_config = get_config
        self._get_mode = get_mode
        self._now = now
        self._now_hm = now_hm or (lambda: time.strftime("%H:%M", time.localtime(self._now())))
        self._call_later = call_later or self._default_call_later
        self._on_change = on_change or (lambda: None)
        self.delivery = delivery or SmartDelivery(
            hass,
            now=self._now,
            call_later=self._call_later,
            on_change=self._on_change,
        )
        self.delivery.add_note_listener(self.record_delivery_note)
        self.states: dict[str, RoomRuntimeState] = {}

    # ------------------------------------------------------------------ helpers
    def _default_call_later(
        self, delay: float, factory: Callable[[], Coroutine[Any, Any, None]]
    ) -> Callable[[], None]:
        handle = self.hass.loop.call_later(delay, lambda: self.hass.async_create_task(factory()))
        return handle.cancel

    def _rs(self, room_id: str) -> RoomRuntimeState:
        return self.states.setdefault(room_id, RoomRuntimeState())

    def _note(self, room: Room, text: str) -> None:
        rs = self._rs(room.id)
        rs.last_event = text
        rs.last_event_at = self._now()
        _LOGGER.debug("IQLight %s: %s", room.name, text)
        self._on_change()

    def record_delivery_note(self, scope: str, text: str) -> None:
        """Store Smart Delivery status notes on the matching room card."""
        room = self._get_config().rooms.get(scope)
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

    def _is_on(self, entity_id: str) -> bool:
        return _state(self.hass.states.get(entity_id)) == "on"

    def lights_on(self, room: Room) -> bool:
        return any(self._is_on(eid) for eid in room.lights)

    def motion_active(self, room: Room, mode: LightProfile | None = None) -> bool:
        settings = (mode or self._get_mode()).room_settings(room.id)
        for eid in room.motion_sensors:
            override = settings.sensor_overrides.get(eid)
            if override is not None and not override.enabled:
                continue
            if self._is_on(eid):
                return True
        return False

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
        return active_mode.room_behavior(room.id).window_action

    def blocking_windows_open(self, room: Room, mode: LightProfile | None = None) -> list[str]:
        active_mode = mode or self._get_mode()
        return [
            eid
            for eid in self.windows_open(room)
            if self.window_action_for(room, eid, active_mode)
            in ("block_motion", "lights_off_and_block")
        ]

    def is_paused(self, room_id: str) -> bool:
        rs = self.states.get(room_id)
        return bool(rs and rs.paused_until and rs.paused_until > self._now())

    def _cancel_off(self, rs: RoomRuntimeState) -> None:
        if rs.off_cancel is not None:
            rs.off_cancel()
            rs.off_cancel = None

    def _cancel_pause(self, rs: RoomRuntimeState) -> None:
        if rs.pause_cancel is not None:
            rs.pause_cancel()
            rs.pause_cancel = None

    def rooms_for(self, entity_id: str) -> list[tuple[Room, str]]:
        """Rooms an entity belongs to, with its role there."""
        found: list[tuple[Room, str]] = []
        for room in self._get_config().rooms.values():
            if entity_id in room.motion_sensors:
                found.append((room, "motion"))
            if entity_id in room.switches:
                found.append((room, "switch"))
            if entity_id in room.windows:
                found.append((room, "window"))
        return found

    def tracked_entities(self) -> list[str]:
        out: set[str] = set()
        for room in self._get_config().rooms.values():
            out.update(room.motion_sensors)
            out.update(room.switches)
            out.update(room.windows)
        return sorted(out)

    async def _call(self, domain: str, service: str, data: dict[str, Any]) -> str | None:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
            return None
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("IQLight %s.%s fehlgeschlagen: %s", domain, service, err)
            return f"{domain}.{service}: {err}"

    async def _lights(
        self,
        room: Room,
        on: bool,
        brightness_pct: int | None = None,
        transition: float | None = None,
        kelvin: int | None = None,
    ) -> tuple[int, list[str]]:
        # Always cancel pending ON/scene/verify work for this room (last write wins).
        self.delivery.cancel_scope(room.id, notify=False)
        lights = [e for e in room.lights if e.startswith("light.")]
        switches = [e for e in room.lights if e.startswith("switch.")]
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
            room.power_switches
        )
        applied += sw_applied
        errors.extend(sw_errors)

        bri_255 = (
            max(1, min(255, int(round(brightness_pct * 255 / 100))))
            if brightness_pct is not None
            else None
        )
        online_lights: list[str] = []
        scaled_lights: list[tuple[str, int]] = []
        online_switches: list[str] = []
        offline_items: list[ProfileItem] = []
        verify_items: list[ProfileItem] = []
        cfg = self._get_config()
        calibrations = cfg.light_calibrations

        for eid in lights:
            st = self.hass.states.get(eid)
            item = ProfileItem(
                entity_id=eid, state="on", brightness=bri_255, color_temp_kelvin=kelvin
            )
            if st is not None and not is_available(st):
                offline_items.append(item)
            else:
                attrs = getattr(st, "attributes", None) or {}
                cal = calibrations.get(eid)
                is_combined = "iqlight_combined_id" in attrs or eid.startswith("light.iqlight_")
                if (
                    brightness_pct is not None
                    and cal is not None
                    and cal.brightness_scale != 100
                    and not is_combined
                ):
                    scaled_pct = max(
                        1, min(100, int(round(brightness_pct * cal.brightness_scale / 100.0)))
                    )
                    scaled_lights.append((eid, scaled_pct))
                else:
                    online_lights.append(eid)
                if power_switched_on:
                    verify_items.append(item)

        for eid in switches:
            st = self.hass.states.get(eid)
            item = ProfileItem(entity_id=eid, state="on")
            if st is not None and not is_available(st):
                offline_items.append(item)
            else:
                online_switches.append(eid)
                if power_switched_on:
                    verify_items.append(item)

        if online_lights:
            data: dict[str, Any] = {"entity_id": online_lights, **fade}
            if kelvin is not None:
                data["color_temp_kelvin"] = kelvin
            if brightness_pct is not None:
                data["brightness_pct"] = brightness_pct
            err = await self._call("light", service, data)
            if err:
                errors.append(err)
            else:
                applied += len(online_lights)
        for eid, scaled_pct in scaled_lights:
            err = await self._call(
                "light",
                service,
                {
                    "entity_id": eid,
                    "brightness_pct": scaled_pct,
                    **fade,
                    **({"color_temp_kelvin": kelvin} if kelvin is not None else {}),
                },
            )
            if err:
                errors.append(err)
            else:
                applied += 1
        if online_switches:
            err = await self._call("switch", service, {"entity_id": online_switches})
            if err:
                errors.append(err)
            else:
                applied += len(online_switches)

        self.delivery.queue_room_items(
            room.id,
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
        behavior = mode.room_behavior(room.id)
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
        return action, off_scene

    async def _scene(self, room: Room, scene: str) -> tuple[int, list[str]]:
        res = await self.delivery.deliver_scene(
            room.id,
            scene,
            watch_candidates=room.lights,
            power_switches=room.power_switches,
        )
        return res.applied, res.errors

    async def _apply_mode_light(
        self, room: Room, settings: ModeRoomSettings, transition: float
    ) -> tuple[str | None, ExecutionResult]:
        """Apply what the mode defines for this room. Returns (description, result)."""
        res = ExecutionResult(profile_id=f"room:{room.id}")
        if settings.on_activate == "off":
            applied, errors = await self._lights(room, on=False)
            res.applied += applied
            res.errors.extend(errors)
            return "Licht aus", res
        if settings.on_activate == "scene" and settings.activate_scene:
            res = await self.delivery.deliver_scene(
                room.id,
                settings.activate_scene,
                watch_candidates=room.lights,
                power_switches=room.power_switches,
            )
            return f"Szene {settings.activate_scene}", res
        if settings.on_activate == "items" and settings.items:
            items = [ProfileItem.from_dict(i) for i in settings.items]
            need_power = any(
                i.domain in ("scene", "select", "input_select")
                or (i.domain == "light" and i.state == "on")
                for i in items
            )
            res = await self.delivery.deliver_items(
                room.id,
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
        rooms = self._get_config().ordered_rooms()
        if not rooms:
            return total
        outcomes = await asyncio.gather(
            *(
                self._apply_mode_light(room, mode.room_settings(room.id), transition)
                for room in rooms
            )
        )
        for _desc, res in outcomes:
            total.applied += res.applied
            total.skipped += res.skipped
            total.errors.extend(res.errors)
        return total

    async def async_preview_room(
        self, room: Room, settings: ModeRoomSettings, transition: float = 1.0
    ) -> ExecutionResult:
        """Live-test one room's 'on activate' light setting without changing the active mode."""
        desc, res = await self._apply_mode_light(room, settings, transition)
        if desc:
            self._note(room, f"Vorschau: {desc}")
        return res

    async def async_mode_activated(
        self, mode: LightProfile, transition: float = 1.0, *, apply_lights: bool = True
    ) -> ExecutionResult:
        """Reset room timers and apply each room's 'on activate' action of the new mode."""
        for room in self._get_config().ordered_rooms():
            rs = self._rs(room.id)
            self._cancel_off(rs)
            self._cancel_pause(rs)
            self.delivery.cancel_scope(room.id, notify=False)
            rs.paused_until = None
            rs.auto_on = False
            rs.switch_on = False
            rs.active_off_minutes = None
            rs.active_off_action = None
            rs.active_off_scene = None
            rs.mode_on = False
            rs.last_switch_press.clear()
        total = (
            await self.async_apply_mode_lights(mode, transition)
            if apply_lights
            else ExecutionResult(profile_id=mode.id)
        )
        for room in self._get_config().ordered_rooms():
            rs = self._rs(room.id)
            settings = mode.room_settings(room.id)
            if apply_lights and settings.on_activate in ("scene", "items"):
                rs.mode_on = True
            elif settings.on_activate == "keep":
                # Lights left on by the previous mode (e.g. party → Natürliches Licht)
                # are handed to motion control so they do not stay on forever.
                self.adopt_leftover_light(room, mode)
        self._on_change()
        return total

    def adopt_leftover_light(self, room: Room, mode: LightProfile) -> None:
        behavior = mode.room_behavior(room.id)
        if (
            not room.motion_sensors
            or not behavior.motion_enabled
            or behavior.motion_off_minutes <= 0
            or not self.lights_on(room)
        ):
            return
        off_action, off_scene = self._effective_motion_off(room, mode)
        if off_action == "keep":
            return
        rs = self._rs(room.id)
        rs.auto_on = True
        rs.active_off_minutes = behavior.motion_off_minutes
        rs.active_off_action = off_action
        rs.active_off_scene = off_scene
        if not self.motion_active(room, mode):
            self._schedule_off(room, behavior.motion_off_minutes)

    # -------------------------------------------------------------------- events
    async def async_handle_state_change(self, entity_id: str, old: Any, new: Any) -> None:
        for room, role in self.rooms_for(entity_id):
            if not self.is_enabled(room.id):
                continue
            if role == "motion":
                old_s, new_s = _state(old), _state(new)
                if new_s == "on" and old_s != "on":
                    await self.async_motion_detected(room, entity_id)
                elif old_s == "on" and new_s != "on":
                    await self.async_motion_cleared(room)
            elif role == "switch":
                if is_switch_press(entity_id, old, new):
                    await self.async_switch_pressed(room, entity_id)
            elif role == "window":
                old_s, new_s = _state(old), _state(new)
                if new_s == "on" and old_s not in ("on", *_INVALID):
                    await self.async_window_opened(room, entity_id)
                elif old_s == "on" and new_s != "on":
                    await self.async_window_closed(room)

    async def async_motion_detected(self, room: Room, sensor: str) -> None:
        if not self.is_enabled(room.id):
            return
        mode = self._get_mode()
        behavior = mode.room_behavior(room.id)
        settings = mode.room_settings(room.id)
        rs = self._rs(room.id)

        if not behavior.motion_enabled:
            self._note(room, f"Bewegung ignoriert ({mode.name}: Bewegungsmelder aus)")
            return
        override = settings.sensor_overrides.get(sensor)
        if override is not None and not override.enabled:
            self._note(room, f"Bewegung ignoriert ({sensor} in {mode.name} deaktiviert)")
            return
        if self.is_paused(room.id):
            self._note(room, "Bewegung ignoriert (nach Lichtschalter pausiert)")
            return
        if self.blocking_windows_open(room, mode):
            self._note(room, "Bewegung ignoriert (Fenster offen)")
            return

        eff_off = (
            override.off_minutes
            if (override is not None and override.off_minutes is not None)
            else behavior.motion_off_minutes
        )
        eff_off_action, eff_off_scene = self._effective_motion_off(room, mode, override)

        # Motion keeps motion-switched lights alive.
        self._cancel_off(rs)
        if self.lights_on(room):
            if rs.auto_on:
                if rs.active_off_minutes is not None and rs.active_off_minutes > 0 and eff_off > 0:
                    rs.active_off_minutes = max(rs.active_off_minutes, eff_off)
                else:
                    rs.active_off_minutes = eff_off
                if rs.active_off_action is None:
                    rs.active_off_action = eff_off_action
                    rs.active_off_scene = eff_off_scene
                return
            if rs.switch_on:
                return
            if eff_off_action in ("scene", "restore"):
                # Scene A -> Scene B / boost-and-restore must still fire even when
                # the room's base light (e.g. Scene B) is already on.
                pass
            elif not rs.mode_on:
                # Light was on without IQLight (app, voice, HA restart): from now on
                # motion controls it, so it switches off once the room is empty.
                rs.auto_on = True
                rs.active_off_minutes = eff_off
                rs.active_off_action = eff_off_action
                rs.active_off_scene = eff_off_scene
                self._note(room, "Bewegung erkannt, Licht war schon an → Bewegung übernimmt")
                return
            else:
                return
        reason = self._motion_criteria_reason(room, behavior, override)
        if reason is not None:
            self._note(room, f"Bewegung ignoriert ({reason})")
            return

        scene = (override.scene if override and override.scene else None) or settings.motion_scene
        rs.auto_on = True
        rs.switch_on = False
        rs.mode_on = False
        rs.active_off_minutes = eff_off
        rs.active_off_action = eff_off_action
        rs.active_off_scene = eff_off_scene
        self._note(room, f"Bewegung → {'Szene ' + scene if scene else 'Licht an'}")
        if scene:
            await self._scene(room, scene)
        else:
            await self._lights(room, on=True)

    def _motion_criteria_reason(
        self, room: Room, behavior: RoomBehavior, override: SensorOverride | None
    ) -> str | None:
        only_dark = (
            override.only_when_dark
            if (override is not None and override.only_when_dark is not None)
            else behavior.motion_only_when_dark
        )
        if only_dark and _state(self.hass.states.get("sun.sun")) == "above_horizon":
            return "noch hell / Tag"

        if behavior.motion_time_from and behavior.motion_time_to:
            cur = self._now_hm()
            t_from, t_to = behavior.motion_time_from, behavior.motion_time_to
            in_window = (
                (t_from <= cur <= t_to) if t_from <= t_to else (cur >= t_from or cur <= t_to)
            )
            if not in_window:
                return f"außerhalb Zeitfenster {t_from}–{t_to}"

        max_lux = (
            override.max_lux
            if (override is not None and override.max_lux is not None)
            else behavior.motion_max_lux
        )
        lux_sensor = behavior.motion_lux_sensor or room.lux_sensor
        if max_lux is not None and lux_sensor:
            try:
                lux = float(_state(self.hass.states.get(lux_sensor)) or "")
            except ValueError:
                return None
            if lux > max_lux:
                return "hell genug"
        return None

    async def async_motion_cleared(self, room: Room) -> None:
        if not self.is_enabled(room.id):
            return
        mode = self._get_mode()
        behavior = mode.room_behavior(room.id)
        rs = self._rs(room.id)
        off_min = (
            rs.active_off_minutes
            if rs.active_off_minutes is not None
            else behavior.motion_off_minutes
        )
        off_action = rs.active_off_action or self._effective_motion_off(room, mode)[0]
        if not rs.auto_on or not behavior.motion_enabled or off_min <= 0 or off_action == "keep":
            self._on_change()
            return
        if not self.motion_active(room, mode):
            self._schedule_off(room, off_min)
        self._on_change()

    def _schedule_off(self, room: Room, minutes: float) -> None:
        rs = self._rs(room.id)
        self._cancel_off(rs)

        async def _off() -> None:
            rs.off_cancel = None
            if (
                not self.is_enabled(room.id)
                or not rs.auto_on
                or self.is_paused(room.id)
                or self.motion_active(room)
            ):
                return
            mode = self._get_mode()
            default_action, default_scene = self._effective_motion_off(room, mode)
            off_action = rs.active_off_action or default_action
            off_scene = rs.active_off_scene if rs.active_off_action == "scene" else default_scene
            rs.auto_on = False
            rs.active_off_minutes = None
            rs.active_off_action = None
            rs.active_off_scene = None
            if off_action == "keep":
                self._on_change()
                return
            if off_action == "scene" and off_scene:
                self._note(room, f"Keine Bewegung mehr → Szene {off_scene}")
                await self._scene(room, off_scene)
            elif off_action == "restore":
                settings = mode.room_settings(room.id)
                done, _res = await self._apply_mode_light(room, settings, 1.0)
                rs.mode_on = settings.on_activate in ("scene", "items")
                if not self.delivery.pending_for_scope(room.id):
                    self._note(
                        room, f"Keine Bewegung mehr → Modus-Licht ({done or 'nichts hinterlegt'})"
                    )
            else:
                await self._lights(room, on=False)
                self._note(room, "Keine Bewegung mehr → Licht aus")

        rs.off_cancel = self._call_later(minutes * 60.0, _off)

    async def async_switch_pressed(self, room: Room, switch: str) -> None:
        if not self.is_enabled(room.id):
            return
        mode = self._get_mode()
        behavior = mode.room_behavior(room.id)
        settings = mode.room_settings(room.id)
        rs = self._rs(room.id)
        now = self._now()
        last = rs.last_switch_press.get(switch, 0.0)
        if now - last < SWITCH_DEBOUNCE_SECONDS:
            return
        rs.last_switch_press[switch] = now

        sw_ov = settings.switch_overrides.get(switch)
        if sw_ov is not None and not sw_ov.enabled:
            self._note(room, f"Lichtschalter gesperrt ({switch} in {mode.name})")
            return

        action = sw_ov.action if (sw_ov is not None and sw_ov.action) else behavior.switch_action
        sw_kelvin = (
            sw_ov.kelvin
            if (sw_ov is not None and sw_ov.kelvin is not None)
            else behavior.switch_kelvin
        )
        bri_pct = (
            sw_ov.brightness_pct
            if (sw_ov is not None and sw_ov.brightness_pct is not None)
            else behavior.switch_brightness_pct
        )
        pause_min = (
            sw_ov.pause_minutes
            if (sw_ov is not None and sw_ov.pause_minutes is not None)
            else behavior.switch_pause_minutes
        )
        sw_scene = (
            sw_ov.scene if (sw_ov is not None and sw_ov.scene) else None
        ) or settings.switch_scene

        if action == "ignore":
            self._note(room, f"Lichtschalter gesperrt ({mode.name})")
            return

        self._cancel_off(rs)
        if action == "restore":
            done, _res = await self._apply_mode_light(room, settings, 1.0)
            if not self.delivery.pending_for_scope(room.id):
                self._note(room, f"Lichtschalter → {done or 'nichts hinterlegt'} ({mode.name})")
        elif action == "off":
            await self._lights(room, on=False)
            rs.switch_on = False
            self._note(room, "Lichtschalter → aus")
        elif action in ("toggle", "instant"):
            # "instant" = like an old house: hard on/off, no fade at all.
            fade = 0.0 if action == "instant" else None
            suffix = " (ohne Fade)" if action == "instant" else ""
            if self.lights_on(room):
                await self._lights(room, on=False, transition=fade)
                rs.switch_on = False
                self._note(room, f"Lichtschalter → aus{suffix}")
            else:
                rs.switch_on = True
                self._note(room, f"Lichtschalter → an{suffix}")
                await self._lights(
                    room,
                    on=True,
                    brightness_pct=bri_pct,
                    transition=fade,
                    kelvin=sw_kelvin,
                )
        else:  # bright / scene: first press on, second press off
            if rs.switch_on and self.lights_on(room):
                await self._lights(room, on=False)
                rs.switch_on = False
                self._note(room, "Lichtschalter → aus")
            elif action == "scene" and sw_scene:
                rs.switch_on = True
                self._note(room, f"Lichtschalter → Szene {sw_scene}")
                await self._scene(room, sw_scene)
            else:
                rs.switch_on = True
                self._note(room, f"Lichtschalter → hell ({bri_pct} %)")
                await self._lights(
                    room, on=True, brightness_pct=bri_pct, kelvin=sw_kelvin
                )
        rs.auto_on = False
        rs.mode_on = action == "restore" and settings.on_activate in ("scene", "items")
        rs.active_off_minutes = None
        rs.active_off_action = None
        rs.active_off_scene = None

        if pause_min > 0 and behavior.motion_enabled:
            self.pause(room, pause_min)

    async def async_window_opened(self, room: Room, window: str) -> None:
        if not self.is_enabled(room.id):
            return
        action = self.window_action_for(room, window)
        if action in ("lights_off", "lights_off_and_block"):
            rs = self._rs(room.id)
            self._cancel_off(rs)
            await self._lights(room, on=False)
            rs.auto_on = False
            rs.switch_on = False
            rs.mode_on = False
            rs.active_off_minutes = None
            rs.active_off_action = None
            rs.active_off_scene = None
            self._note(room, "Fenster offen → Licht aus")
        elif action == "block_motion":
            self._note(room, "Fenster offen → Bewegungsmelder pausiert")

    async def async_window_closed(self, room: Room) -> None:
        """Window closed while someone is still in the room: switch the light on now.

        Motion sensors stay "on" while people are present, so without this the
        light would only come on after the sensor clears and triggers again.
        """
        if not self.is_enabled(room.id):
            return
        mode = self._get_mode()
        if not self.blocking_windows_open(room, mode):
            sensor = self._active_motion_sensor(room, mode)
            if sensor is not None and not self.is_paused(room.id):
                await self.async_motion_detected(room, sensor)
                return
        self._on_change()

    def _active_motion_sensor(self, room: Room, mode: LightProfile) -> str | None:
        settings = mode.room_settings(room.id)
        for eid in room.motion_sensors:
            override = settings.sensor_overrides.get(eid)
            if override is not None and not override.enabled:
                continue
            if self._is_on(eid):
                return eid
        return None

    # ------------------------------------------------------------- pause/resume
    def pause(self, room: Room, minutes: float) -> None:
        rs = self._rs(room.id)
        self._cancel_pause(rs)
        rs.paused_until = self._now() + minutes * 60.0

        async def _resume() -> None:
            rs.pause_cancel = None
            if not self.is_enabled(room.id):
                return
            await self.async_resume(room, note="Pause vorbei, Bewegungsmelder wieder aktiv")

        rs.pause_cancel = self._call_later(minutes * 60.0, _resume)
        self._on_change()

    async def async_resume(self, room: Room, note: str = "Bewegungsmelder wieder aktiv") -> None:
        rs = self._rs(room.id)
        self._cancel_pause(rs)
        rs.paused_until = None
        mode = self._get_mode()
        behavior = mode.room_behavior(room.id)
        off_action, off_scene = self._effective_motion_off(room, mode)
        # Hand the room back to motion control: lights left on time out like motion light.
        if (
            behavior.motion_enabled
            and behavior.motion_off_minutes > 0
            and off_action != "keep"
            and self.lights_on(room)
        ):
            rs.auto_on = True
            rs.switch_on = False
            rs.active_off_minutes = behavior.motion_off_minutes
            rs.active_off_action = off_action
            rs.active_off_scene = off_scene
            if not self.motion_active(room):
                self._schedule_off(room, behavior.motion_off_minutes)
        self._note(room, note)

    def rules_changed(self) -> None:
        """The active mode's rules were edited: running motion timers follow at once.

        A light switched on by motion keeps the off-delay/action it got when it
        went on. After a change (e.g. in "Globale Vorgaben") the rooms take the
        new values right away instead of after the next motion.
        """
        mode = self._get_mode()
        for room in self._get_config().ordered_rooms():
            rs = self.states.get(room.id)
            if rs is None or not rs.auto_on or not self.is_enabled(room.id):
                continue
            behavior = mode.room_behavior(room.id)
            settings = mode.room_settings(room.id)
            sensor = self._active_motion_sensor(room, mode)
            override = settings.sensor_overrides.get(sensor) if sensor else None
            off_minutes = (
                override.off_minutes
                if (override is not None and override.off_minutes is not None)
                else behavior.motion_off_minutes
            )
            off_action, off_scene = self._effective_motion_off(room, mode, override)
            rs.active_off_minutes = off_minutes
            rs.active_off_action = off_action
            rs.active_off_scene = off_scene
            if rs.off_cancel is None:
                continue
            if not behavior.motion_enabled or off_minutes <= 0 or off_action == "keep":
                self._cancel_off(rs)
            else:
                self._schedule_off(room, off_minutes)
        self._on_change()

    def stop(self) -> None:
        self.delivery.stop()
        for rs in self.states.values():
            self._cancel_off(rs)
            self._cancel_pause(rs)

    def reset_room(self, room_id: str) -> None:
        """Cancel one room's timers and forget its runtime light ownership flags."""
        self.delivery.cancel_scope(room_id, notify=False)
        rs = self.states.get(room_id)
        if rs is None:
            return
        self._cancel_off(rs)
        self._cancel_pause(rs)
        rs.paused_until = None
        rs.auto_on = False
        rs.switch_on = False
        rs.mode_on = False
        rs.active_off_minutes = None
        rs.active_off_action = None
        rs.active_off_scene = None
        rs.last_switch_press.clear()

    def reset_disabled(self) -> None:
        """Reset every room IQLight no longer controls (master off and room switch off)."""
        for room_id in list(self.states):
            if not self.is_enabled(room_id):
                self.reset_room(room_id)

    def reset_all(self) -> None:
        """Cancel all timers and forget runtime light ownership flags."""
        self.stop()
        for rs in self.states.values():
            rs.paused_until = None
            rs.auto_on = False
            rs.switch_on = False
            rs.mode_on = False
            rs.active_off_minutes = None
            rs.active_off_action = None
            rs.active_off_scene = None
            rs.last_switch_press.clear()

    # ------------------------------------------------------------------- status
    def room_status(self, room: Room) -> dict[str, Any]:
        mode = self._get_mode()
        behavior = mode.room_behavior(room.id)
        rs = self._rs(room.id)
        enabled = self.is_enabled(room.id)
        paused = enabled and self.is_paused(room.id)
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
            "paused_until": rs.paused_until if paused else None,
            "lights_on": self.lights_on(room),
            "motion": self.motion_active(room, mode),
            "windows_open": self.windows_open(room),
            "auto_on": rs.auto_on,
            "pending_entities": self.delivery.pending_for_scope(room.id),
            "last_event": rs.last_event,
            "last_event_at": rs.last_event_at,
        }
