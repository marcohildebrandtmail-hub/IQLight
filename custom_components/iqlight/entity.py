"""Base entity class for IQLight."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, NAME, VERSION
from .runtime import IQLightRuntime


class IQLightEntity(Entity):
    """Base entity synced via IQLightRuntime push subscriptions."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, runtime: IQLightRuntime, key: str, name: str) -> None:
        self.runtime = runtime
        self._attr_unique_id = f"{DOMAIN}_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, runtime.entry.entry_id)},
            name=NAME,
            manufacturer="IQLight",
            model="Lichtprofil-Zentrale",
            sw_version=VERSION,
            entry_type=DeviceEntryType.SERVICE,
        )
        self._unsub: Callable[[], None] | None = None

    async def async_added_to_hass(self) -> None:
        self._unsub = self.runtime.subscribe(self.async_write_ha_state)

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
