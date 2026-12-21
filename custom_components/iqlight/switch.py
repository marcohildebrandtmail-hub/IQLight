"""Switch entities: IQLight master toggle, per-room switches and 'Freies Design' toggle."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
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
    known: set[str] = set()

    def _new_rooms() -> list[IQLightRoomSwitch]:
        # A deleted room may come back under the same name (and so the same id).
        known.intersection_update(runtime.config.rooms)
        new = []
        for room in runtime.config.ordered_rooms():
            if room.id not in known:
                known.add(room.id)
                new.append(IQLightRoomSwitch(runtime, room.id, room.name))
        return new

    async_add_entities(
        [IQLightMasterSwitch(runtime), IQLightFreeDesignSwitch(runtime), *_new_rooms()]
    )

    @callback
    def _on_update() -> None:
        if new := _new_rooms():
            async_add_entities(new)

    entry.async_on_unload(runtime.subscribe(_on_update))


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


class IQLightRoomSwitch(IQLightEntity, SwitchEntity):
    """Room switch: hands one room to IQLight while the master switch is off.

    With the master switch on every room is controlled, so the room switches are
    not needed and become unavailable.
    """

    def __init__(self, runtime: IQLightRuntime, room_id: str, room_name: str) -> None:
        super().__init__(runtime, f"room_enabled_{room_id}", f"Raumschalter {room_name}")
        self._room_id = room_id

    @property
    def available(self) -> bool:
        return self._room_id in self.runtime.config.rooms and not self.runtime.enabled

    @property
    def is_on(self) -> bool:
        return self.runtime.room_switch_on(self._room_id)

    @property
    def icon(self) -> str:
        return "mdi:home-lightbulb" if self.is_on else "mdi:home-off-outline"

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.runtime.set_room_enabled(self._room_id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.runtime.set_room_enabled(self._room_id, False)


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
