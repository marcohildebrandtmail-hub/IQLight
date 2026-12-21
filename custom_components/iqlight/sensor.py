"""Diagnostic status sensor for IQLight."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import IQLightEntity
from .runtime import IQLightRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data
    known: set[str] = set()

    def _new_rooms() -> list[IQLightRoomSensor]:
        # A deleted room may come back under the same name (and so the same id).
        known.intersection_update(runtime.config.rooms)
        new = []
        for room in runtime.config.ordered_rooms():
            if room.id not in known:
                known.add(room.id)
                new.append(IQLightRoomSensor(runtime, room.id, room.name))
        return new

    async_add_entities([IQLightActiveProfileSensor(runtime), *_new_rooms()])

    @callback
    def _on_update() -> None:
        if new := _new_rooms():
            async_add_entities(new)

    entry.async_on_unload(runtime.subscribe(_on_update))


ROOM_STATUS_TEXT = {
    "disabled": "Aus (Hauptschalter und Raumschalter aus)",
    "motion": "Bewegungsmelder aktiv",
    "paused": "Pausiert",
    "window": "Fenster offen",
    "manual": "Modus-Licht",
}


class IQLightActiveProfileSensor(IQLightEntity, SensorEntity):
    """Reports the active IQLight profile name and rich attributes."""

    def __init__(self, runtime: IQLightRuntime) -> None:
        super().__init__(runtime, "active_profile", "Aktives Profil")

    @property
    def native_value(self) -> str:
        return self.runtime.active_profile.name

    @property
    def icon(self) -> str:
        return self.runtime.active_profile.icon

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        profile = self.runtime.active_profile
        return {
            "enabled": self.runtime.enabled,
            "profile_id": profile.id,
            "lock_automations": self.runtime.automations_locked,
            "locked_areas": list(profile.locked_areas),
            "item_count": len(profile.items),
            "total_profiles": len(self.runtime.config.profiles),
            "last_applied_at": self.runtime.store.last_applied_at,
            "undo_available": (
                self.runtime.store.last_undo is not None
                and len(self.runtime.store.last_undo.items) > 0
            ),
        }


class IQLightRoomSensor(IQLightEntity, SensorEntity):
    """Shows how a room is currently controlled (motion, paused, window, mode light)."""

    def __init__(self, runtime: IQLightRuntime, room_id: str, room_name: str) -> None:
        super().__init__(runtime, f"room_{room_id}", f"Raum {room_name}")
        self._room_id = room_id

    @property
    def available(self) -> bool:
        return self._room_id in self.runtime.config.rooms

    @property
    def native_value(self) -> str | None:
        room = self.runtime.config.rooms.get(self._room_id)
        if room is None:
            return None
        status = self.runtime.rooms.room_status(room)["status"]
        return ROOM_STATUS_TEXT.get(status, status)

    @property
    def icon(self) -> str:
        room = self.runtime.config.rooms.get(self._room_id)
        return room.icon if room else "mdi:sofa-outline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        room = self.runtime.config.rooms.get(self._room_id)
        if room is None:
            return {"room_id": self._room_id}
        status = self.runtime.rooms.room_status(room)
        behavior = self.runtime.active_profile.room_behavior(
            room.id, relay=self.runtime.rooms.relay_only(room)
        )
        return {
            **status,
            "mode": self.runtime.active_profile.name,
            "motion_enabled": behavior.motion_enabled,
            "switch_action": behavior.switch_action,
            "window_action": behavior.window_action,
        }
