"""Base entity class for IQLight."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, NAME, VERSION
from .room_models import Room
from .runtime import IQLightRuntime


@contextmanager
def user_errors() -> Iterator[None]:
    """Show the user why IQLight refuses something, instead of "unknown error"."""
    try:
        yield
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err


@callback
def async_sync_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    platform: str,
    async_add_entities: AddEntitiesCallback,
    wanted: Callable[[], dict[str, Callable[[], IQLightEntity]]],
) -> Callable[[], None]:
    """Keep the entities of a platform in step with the rooms, lights or areas they show.

    `wanted` returns every entity that should exist now, as key -> how to create it.
    All others are removed, also those left over from an earlier start.
    """
    registry = er.async_get(hass)
    known: set[str] = set()

    @callback
    def _sync() -> None:
        entities = wanted()
        if not known or known - entities.keys():
            unique_ids = {f"{DOMAIN}_{key}" for key in entities}
            for old in er.async_entries_for_config_entry(registry, entry.entry_id):
                if old.domain == platform and old.unique_id not in unique_ids:
                    registry.async_remove(old.entity_id)  # removes the running entity too
        new = [create() for key, create in entities.items() if key not in known]
        known.clear()
        known.update(entities)
        if new:
            async_add_entities(new)

    _sync()
    entry.async_on_unload(entry.runtime_data.subscribe(_sync))
    return _sync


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

    @callback
    def async_entity_id_changed(self, old_entity_id: str) -> None:
        """Nothing here depends on the entity ID. Without this, HA would add it anew."""


class IQLightRoomEntity(IQLightEntity):
    """An entity of one room. Its name follows the room."""

    def __init__(self, runtime: IQLightRuntime, key: str, room: Room, prefix: str) -> None:
        super().__init__(runtime, key, f"{prefix} {room.name}")
        self._room_id = room.id
        self._prefix = prefix

    @property
    def name(self) -> str:
        room = self.runtime.config.rooms.get(self._room_id)
        return f"{self._prefix} {room.name}" if room else self._attr_name

    @property
    def available(self) -> bool:
        return self._room_id in self.runtime.config.rooms
