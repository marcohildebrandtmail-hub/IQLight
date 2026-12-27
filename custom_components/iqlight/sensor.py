"""Diagnostic status sensor for IQLight."""

from __future__ import annotations

from functools import partial
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import IQLightEntity, IQLightRoomEntity, async_sync_entities
from .room_models import Room
from .runtime import IQLightConfigEntry, IQLightRuntime

# Everything is pushed and IQLight orders its commands itself.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IQLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data
    async_sync_entities(
        hass,
        entry,
        "sensor",
        async_add_entities,
        lambda: {
            "active_profile": partial(IQLightActiveProfileSensor, runtime),
            **{
                f"room_{room.id}": partial(IQLightRoomSensor, runtime, room)
                for room in runtime.config.ordered_rooms()
            },
        },
    )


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


class IQLightRoomSensor(IQLightRoomEntity, SensorEntity):
    """Shows how a room is currently controlled (motion, paused, window, mode light)."""

    # Timers and texts that change with every motion. The Protokoll has them for 7 days.
    _unrecorded_attributes = frozenset({MATCH_ALL})

    def __init__(self, runtime: IQLightRuntime, room: Room) -> None:
        super().__init__(runtime, f"room_{room.id}", room, "Raum")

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
