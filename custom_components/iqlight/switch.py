"""Switch entities for IQLight master toggle and quick 'Freies Design' toggle."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import FREE_DESIGN_PROFILE_ID, NORMAL_PROFILE_ID
from .entity import IQLightEntity
from .runtime import IQLightRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data
    async_add_entities([IQLightMasterSwitch(runtime), IQLightFreeDesignSwitch(runtime)])


class IQLightMasterSwitch(IQLightEntity, SwitchEntity):
    """Master ON/OFF switch so IQLight can be configured and tested safely."""

    def __init__(self, runtime: IQLightRuntime) -> None:
        super().__init__(runtime, "master_enabled", "Hauptschalter")

    @property
    def is_on(self) -> bool:
        return self.runtime.enabled

    @property
    def icon(self) -> str:
        return "mdi:power" if self.is_on else "mdi:power-off"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "active_profile_id": self.runtime.active_profile_id,
            "active_profile_name": self.runtime.active_profile.name,
            "rooms_count": len(self.runtime.config.rooms),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.runtime.set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.runtime.set_enabled(False)


class IQLightFreeDesignSwitch(IQLightEntity, SwitchEntity):
    """Quick 1-click switch to freeze lighting without changing any light."""

    _attr_icon = "mdi:palette-outline"

    def __init__(self, runtime: IQLightRuntime) -> None:
        super().__init__(runtime, "free_design", "Freies Design")

    @property
    def is_on(self) -> bool:
        return self.runtime.active_profile_id == FREE_DESIGN_PROFILE_ID

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.runtime.activate_profile(FREE_DESIGN_PROFILE_ID)

    async def async_turn_off(self, **kwargs: Any) -> None:
        if self.runtime.active_profile_id == FREE_DESIGN_PROFILE_ID:
            await self.runtime.activate_profile(NORMAL_PROFILE_ID)
