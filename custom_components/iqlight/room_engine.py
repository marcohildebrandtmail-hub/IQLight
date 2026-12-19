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

from .engine import apply_items
from .models import Configuration, LightProfile, ProfileItem
from .room_models import ModeRoomSettings, Room, RoomBehavior

_LOGGER = logging.getLogger(__name__)

_INVALID = ("unavailable", "unknown", None)
SWITCH_DEBOUNCE_SECONDS = 1.5

CallLater = Callable[[float, Callable[[], Coroutine[Any, Any, None]]], Callable[[], None]]


def _state(obj: Any) -> str | None:
    return None if obj is None else str(obj.state)


def is_switch_press(entity_id: str, old: Any, new: Any) -> bool:
    """True if a state change of a wall switch / button entity is a real press."""
    old_s, new_s = _state(old), _state(new)
    if old_s in _INVALID or new_s in _INVALID or old_s == new_s:
        return False
    domain = entity_id.split(".", 1)[0]
    if domain == "sensor":
        # Zigbee2MQTT style action sensors fall back to "" after each press.
        return new_s not in ("", "None", "none")
    # event / button / input_button carry a timestamp; binary_sensor / switch /
    # input_boolean flip between on and off. Every change counts as one press.
    return True


@dataclass
class RoomRuntimeState:
    paused_until: float | None = None
    auto_on: bool = False  # lights were switched on by motion → motion may switch them off
    switch_on: bool = False  # lights were switched on by the wall switch
    last_switch_press: float = 0.0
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
        call_later: CallLater | None = None,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        self.hass = hass
        self._get_config = get_config
        self._get_mode = get_mode
        self._now = now
        self._call_later = call_later or self._default_call_later
        self._on_change = on_change or (lambda: None)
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

    async def _call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("IQLight %s.%s fehlgeschlagen: %s", domain, service, err)

    async def _lights(self, room: Room, on: bool, brightness_pct: int | None = None) -> None:
        lights = [e for e in room.lights if e.startswith("light.")]
        switches = [e for e in room.lights if e.startswith("switch.")]
        service = "turn_on" if on else "turn_off"
        if lights:
            data: dict[str, Any] = {"entity_id": lights}
            if on and brightness_pct is not None:
                data["brightness_pct"] = brightness_pct
            await self._call("light", service, data)
        if switches:
            await self._call("switch", service, {"entity_id": switches})

    async def _scene(self, scene: str) -> None:
        await self._call("scene", "turn_on", {"entity_id": scene})

    async def _apply_mode_light(
        self, room: Room, settings: ModeRoomSettings, transition: float
    ) -> str | None:
        """Apply what the mode defines for this room. Returns a description or None."""
        if settings.on_activate == "off":
            await self._lights(room, on=False)
            return "Licht aus"
        if settings.on_activate == "scene" and settings.activate_scene:
            await self._scene(settings.activate_scene)
            return f"Szene {settings.activate_scene}"
        if settings.on_activate == "items" and settings.items:
            items = [ProfileItem.from_dict(i) for i in settings.items]
            await apply_items(
                self.hass,
                f"room:{room.id}",
                items,
                transition=transition,
                switch_settle_seconds=1.0,
            )
            return "Lichtstimmung gesetzt"
        return None

    # --------------------------------------------------------------- mode switch
    async def async_mode_activated(
        self, mode: LightProfile, transition: float = 1.0, *, apply_lights: bool = True
    ) -> None:
        """Reset room timers and apply each room's 'on activate' action of the new mode."""
        jobs = []
        for room in self._get_config().ordered_rooms():
            rs = self._rs(room.id)
            self._cancel_off(rs)
            self._cancel_pause(rs)
            rs.paused_until = None
            rs.auto_on = False
            rs.switch_on = False
            if apply_lights:
                jobs.append(self._apply_mode_light(room, mode.room_settings(room.id), transition))
        if jobs:
            await asyncio.gather(*jobs)
        self._on_change()

    # -------------------------------------------------------------------- events
    async def async_handle_state_change(self, entity_id: str, old: Any, new: Any) -> None:
        for room, role in self.rooms_for(entity_id):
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

    async def async_motion_detected(self, room: Room, sensor: str) -> None:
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
        if behavior.window_action == "block_motion" and self.windows_open(room):
            self._note(room, "Bewegung ignoriert (Fenster offen)")
            return

        # Motion keeps motion-switched lights alive.
        self._cancel_off(rs)
        if self.lights_on(room):
            if not rs.switch_on and not rs.auto_on:
                self._note(room, "Bewegung erkannt, Licht war schon an")
            return
        if not self._dark_enough(room, behavior):
            self._note(room, "Bewegung ignoriert (hell genug)")
            return

        scene = (override.scene if override and override.scene else None) or settings.motion_scene
        if scene:
            await self._scene(scene)
        else:
            await self._lights(room, on=True)
        rs.auto_on = True
        rs.switch_on = False
        self._note(room, f"Bewegung → {'Szene ' + scene if scene else 'Licht an'}")

    def _dark_enough(self, room: Room, behavior: RoomBehavior) -> bool:
        if behavior.motion_max_lux is None or not room.lux_sensor:
            return True
        try:
            lux = float(_state(self.hass.states.get(room.lux_sensor)) or "")
        except ValueError:
            return True
        return lux <= behavior.motion_max_lux

    async def async_motion_cleared(self, room: Room) -> None:
        mode = self._get_mode()
        behavior = mode.room_behavior(room.id)
        rs = self._rs(room.id)
        if not rs.auto_on or not behavior.motion_enabled or behavior.motion_off_minutes <= 0:
            return
        if self.motion_active(room, mode):
            return
        self._schedule_off(room, behavior.motion_off_minutes)

    def _schedule_off(self, room: Room, minutes: float) -> None:
        rs = self._rs(room.id)
        self._cancel_off(rs)

        async def _off() -> None:
            rs.off_cancel = None
            if not rs.auto_on or self.is_paused(room.id) or self.motion_active(room):
                return
            await self._lights(room, on=False)
            rs.auto_on = False
            self._note(room, "Keine Bewegung mehr → Licht aus")

        rs.off_cancel = self._call_later(minutes * 60.0, _off)

    async def async_switch_pressed(self, room: Room, switch: str) -> None:
        mode = self._get_mode()
        behavior = mode.room_behavior(room.id)
        settings = mode.room_settings(room.id)
        rs = self._rs(room.id)
        now = self._now()
        if now - rs.last_switch_press < SWITCH_DEBOUNCE_SECONDS:
            return
        rs.last_switch_press = now

        action = behavior.switch_action
        if action == "ignore":
            self._note(room, f"Lichtschalter gesperrt ({mode.name})")
            return

        self._cancel_off(rs)
        if action == "restore":
            done = await self._apply_mode_light(room, settings, 1.0)
            self._note(room, f"Lichtschalter → {done or 'nichts hinterlegt'} ({mode.name})")
        elif action == "toggle":
            if self.lights_on(room):
                await self._lights(room, on=False)
                rs.switch_on = False
                self._note(room, "Lichtschalter → aus")
            else:
                await self._lights(room, on=True, brightness_pct=behavior.switch_brightness_pct)
                rs.switch_on = True
                self._note(room, "Lichtschalter → an")
        else:  # bright / scene: first press on, second press off
            if rs.switch_on and self.lights_on(room):
                await self._lights(room, on=False)
                rs.switch_on = False
                self._note(room, "Lichtschalter → aus")
            elif action == "scene" and settings.switch_scene:
                await self._scene(settings.switch_scene)
                rs.switch_on = True
                self._note(room, f"Lichtschalter → Szene {settings.switch_scene}")
            else:
                await self._lights(room, on=True, brightness_pct=behavior.switch_brightness_pct)
                rs.switch_on = True
                self._note(room, f"Lichtschalter → hell ({behavior.switch_brightness_pct} %)")
        rs.auto_on = False

        if behavior.switch_pause_minutes > 0 and behavior.motion_enabled:
            self.pause(room, behavior.switch_pause_minutes)

    async def async_window_opened(self, room: Room, window: str) -> None:
        behavior = self._get_mode().room_behavior(room.id)
        if behavior.window_action != "lights_off":
            return
        rs = self._rs(room.id)
        self._cancel_off(rs)
        await self._lights(room, on=False)
        rs.auto_on = False
        rs.switch_on = False
        self._note(room, "Fenster offen → Licht aus")

    # ------------------------------------------------------------- pause/resume
    def pause(self, room: Room, minutes: float) -> None:
        rs = self._rs(room.id)
        self._cancel_pause(rs)
        rs.paused_until = self._now() + minutes * 60.0

        async def _resume() -> None:
            rs.pause_cancel = None
            await self.async_resume(room, note="Pause vorbei, Bewegungsmelder wieder aktiv")

        rs.pause_cancel = self._call_later(minutes * 60.0, _resume)
        self._on_change()

    async def async_resume(self, room: Room, note: str = "Bewegungsmelder wieder aktiv") -> None:
        rs = self._rs(room.id)
        self._cancel_pause(rs)
        rs.paused_until = None
        behavior = self._get_mode().room_behavior(room.id)
        # Hand the room back to motion control: lights left on time out like motion light.
        if behavior.motion_enabled and behavior.motion_off_minutes > 0 and self.lights_on(room):
            rs.auto_on = True
            rs.switch_on = False
            if not self.motion_active(room):
                self._schedule_off(room, behavior.motion_off_minutes)
        self._note(room, note)

    def stop(self) -> None:
        for rs in self.states.values():
            self._cancel_off(rs)
            self._cancel_pause(rs)

    # ------------------------------------------------------------------- status
    def room_status(self, room: Room) -> dict[str, Any]:
        mode = self._get_mode()
        behavior = mode.room_behavior(room.id)
        rs = self._rs(room.id)
        paused = self.is_paused(room.id)
        if not behavior.motion_enabled:
            status = "manual"
        elif paused:
            status = "paused"
        elif behavior.window_action == "block_motion" and self.windows_open(room):
            status = "window"
        else:
            status = "motion"
        return {
            "room_id": room.id,
            "status": status,
            "paused_until": rs.paused_until if paused else None,
            "lights_on": self.lights_on(room),
            "motion": self.motion_active(room, mode),
            "windows_open": self.windows_open(room),
            "auto_on": rs.auto_on,
            "last_event": rs.last_event,
            "last_event_at": rs.last_event_at,
        }
