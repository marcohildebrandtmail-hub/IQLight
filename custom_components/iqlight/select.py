"""Select entity for choosing the active IQLight profile."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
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
    async_add_entities([IQLightProfileSelect(runtime)])


class IQLightProfileSelect(IQLightEntity, SelectEntity):
    """Dropdown selector for all configured IQLight profiles."""

    _attr_icon = "mdi:lightbulb-group"

    def __init__(self, runtime: IQLightRuntime) -> None:
        super().__init__(runtime, "profile_select", "Profil")

    @property
    def options(self) -> list[str]:
        return [p.name for p in self.runtime.config.ordered_profiles()]

    @property
    def current_option(self) -> str | None:
        return self.runtime.active_profile.name

    async def async_select_option(self, option: str) -> None:
        for profile in self.runtime.config.ordered_profiles():
            if profile.name == option or profile.id == option:
                await self.runtime.activate_profile(profile.id)
                return
        raise ValueError(f"Unbekanntes IQLight-Profil: {option}")
