"""Switch entities: IQLight master toggle, per-room switches and 'Freies Design' toggle."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import FREE_DESIGN_PROFILE_ID, NORMAL_PROFILE_ID
from .entity import IQLightEntity, IQLightRoomEntity, async_sync_entities, user_errors
from .room_models import Room
from .runtime import IQLightConfigEntry, IQLightRuntime

FREE_DESIGN_KEY = "free_design"

# Everything is pushed and IQLight orders its commands itself.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IQLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data

    def _switches() -> dict[str, Callable[[], IQLightEntity]]:
        switches: dict[str, Callable[[], IQLightEntity]] = {
            "master_enabled": partial(IQLightMasterSwitch, runtime)
        }
        if FREE_DESIGN_PROFILE_ID in runtime.config.profiles:
            switches[FREE_DESIGN_KEY] = partial(IQLightFreeDesignSwitch, runtime)
        for room in runtime.config.ordered_rooms():
            switches[f"room_enabled_{room.id}"] = partial(IQLightRoomSwitch, runtime, room)
        return switches

    async_sync_entities(hass, entry, "switch", async_add_entities, _switches)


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


class IQLightRoomSwitch(IQLightRoomEntity, SwitchEntity):
    """Room switch: hands one room to IQLight while the master switch is off.

    With the master switch on every room is controlled, so the room switches are
    not needed and become unavailable.
    """

    def __init__(self, runtime: IQLightRuntime, room: Room) -> None:
        super().__init__(runtime, f"room_enabled_{room.id}", room, "Raumschalter")

    @property
    def available(self) -> bool:
        return super().available and not self.runtime.enabled

    @property
    def is_on(self) -> bool:
        return self.runtime.room_switch_on(self._room_id)

    @property
    def icon(self) -> str:
        return "mdi:home-lightbulb" if self.is_on else "mdi:home-off-outline"

    async def async_turn_on(self, **kwargs: Any) -> None:
        with user_errors():
            await self.runtime.set_room_enabled(self._room_id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        with user_errors():
            await self.runtime.set_room_enabled(self._room_id, False)


class IQLightFreeDesignSwitch(IQLightEntity, SwitchEntity):
    """Quick 1-click switch to freeze lighting without changing any light."""

    _attr_icon = "mdi:palette-outline"

    def __init__(self, runtime: IQLightRuntime) -> None:
        super().__init__(runtime, FREE_DESIGN_KEY, "Freies Design")

    @property
    def is_on(self) -> bool:
        return self.runtime.active_profile_id == FREE_DESIGN_PROFILE_ID

    async def async_turn_on(self, **kwargs: Any) -> None:
        with user_errors():
            await self.runtime.activate_profile(FREE_DESIGN_PROFILE_ID)

    async def async_turn_off(self, **kwargs: Any) -> None:
        if self.runtime.active_profile_id == FREE_DESIGN_PROFILE_ID:
            with user_errors():
                await self.runtime.activate_profile(NORMAL_PROFILE_ID)
