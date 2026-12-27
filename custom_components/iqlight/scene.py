"""One scene „Natürliches Licht“ per room: calls the Tagesverlauf from anywhere.

Automations, scripts, dashboards and voice assistants know scenes, so nothing about
IQLight has to be learned there: "activate scene" is enough.
"""

from __future__ import annotations

from functools import partial
from typing import Any

from homeassistant.components.scene import ATTR_TRANSITION, Scene
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import IQLightRoomEntity, async_sync_entities
from .room_models import Room
from .runtime import IQLightRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data
    async_sync_entities(
        hass,
        entry,
        "scene",
        async_add_entities,
        lambda: {
            f"natural_light_{room.id}": partial(IQLightNaturalLightScene, runtime, room)
            for room in runtime.config.ordered_rooms()
            if room.lights
        },
    )


class IQLightNaturalLightScene(IQLightRoomEntity, Scene):
    """Puts the lights of one room on the Tagesverlauf, in every mode."""

    _attr_icon = "mdi:weather-sunset"

    def __init__(self, runtime: IQLightRuntime, room: Room) -> None:
        super().__init__(runtime, f"natural_light_{room.id}", room, "Natürliches Licht")

    @property
    def available(self) -> bool:
        room = self.runtime.config.rooms.get(self._room_id)
        return room is not None and bool(room.lights)

    def _caller(self) -> str:
        """For the Protokoll: the automation that runs with our context, else this scene."""
        if self._context is not None:
            for state in self.hass.states.async_all("automation"):
                if state.context.id == self._context.id:
                    return state.entity_id
        return self.entity_id

    async def async_activate(self, **kwargs: Any) -> None:
        try:
            await self.runtime.natural_light(
                self._room_id,
                transition=kwargs.get(ATTR_TRANSITION),
                trigger=self._caller(),
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
