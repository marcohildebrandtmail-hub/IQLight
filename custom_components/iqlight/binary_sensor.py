"""Binary sensor indicating whether automatic lighting should pause."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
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
    async_add_entities([IQLightAutomationLockBinarySensor(runtime)])


class IQLightAutomationLockBinarySensor(IQLightEntity, BinarySensorEntity):
    """ON when the active profile locks automatic lighting."""

    _attr_icon = "mdi:lock-outline"

    def __init__(self, runtime: IQLightRuntime) -> None:
        super().__init__(runtime, "automations_locked", "Automatik gesperrt")

    @property
    def is_on(self) -> bool:
        return self.runtime.automations_locked

    @property
    def icon(self) -> str:
        return "mdi:lock" if self.is_on else "mdi:lock-open-variant-outline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        profile = self.runtime.active_profile
        return {
            "profile_id": profile.id,
            "profile_name": profile.name,
            "locked_areas": list(profile.locked_areas),
            "all_areas_locked": profile.lock_automations and not profile.locked_areas,
        }
