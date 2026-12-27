"""Select entity for choosing the active IQLight profile."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import IQLightEntity, user_errors
from .runtime import IQLightConfigEntry, IQLightRuntime

# Everything is pushed and IQLight orders its commands itself.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IQLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data
    async_add_entities([IQLightProfileSelect(runtime)])


class IQLightProfileSelect(IQLightEntity, SelectEntity):
    """Dropdown selector for all configured IQLight profiles."""

    _attr_icon = "mdi:lightbulb-group"

    def __init__(self, runtime: IQLightRuntime) -> None:
        super().__init__(runtime, "profile_select", "Profil")

    def _modes(self) -> dict[str, str]:
        """Name in the list -> ID. Modes stored with the same name get a number."""
        modes: dict[str, str] = {}
        for mode in self.runtime.config.ordered_profiles():
            label, number = mode.name, 2
            while label in modes:
                label, number = f"{mode.name} ({number})", number + 1
            modes[label] = mode.id
        return modes

    @property
    def options(self) -> list[str]:
        return list(self._modes())

    @property
    def current_option(self) -> str | None:
        active = self.runtime.active_profile_id
        return next((label for label, mode in self._modes().items() if mode == active), None)

    async def async_select_option(self, option: str) -> None:
        with user_errors():
            await self.runtime.activate_profile(self._modes().get(option, option))
