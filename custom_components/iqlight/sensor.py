"""Diagnostic status sensor for IQLight."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import IQLightEntity
from .runtime import IQLightRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data
    async_add_entities([IQLightActiveProfileSensor(runtime)])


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
            "profile_id": profile.id,
            "lock_automations": profile.lock_automations,
            "locked_areas": list(profile.locked_areas),
            "item_count": len(profile.items),
            "total_profiles": len(self.runtime.config.profiles),
            "last_applied_at": self.runtime.store.last_applied_at,
            "undo_available": (
                self.runtime.store.last_undo is not None
                and len(self.runtime.store.last_undo.items) > 0
            ),
        }
