"""One scene „Natürliches Licht“ per room: calls the Tagesverlauf from anywhere.

Automations, scripts, dashboards and voice assistants know scenes, so nothing about
IQLight has to be learned there: "activate scene" is enough.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.scene import ATTR_TRANSITION, Scene
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import IQLightEntity
from .room_models import Room
from .runtime import IQLightRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data
    known: set[str] = set()

    def _new_rooms() -> list[IQLightNaturalLightScene]:
        # A deleted room may come back under the same name (and so the same id).
        known.intersection_update(runtime.config.rooms)
        new = []
        for room in runtime.config.ordered_rooms():
            if room.lights and room.id not in known:
                known.add(room.id)
                new.append(IQLightNaturalLightScene(runtime, room))
        return new

    async_add_entities(_new_rooms())

    @callback
    def _on_update() -> None:
        if new := _new_rooms():
            async_add_entities(new)

    entry.async_on_unload(runtime.subscribe(_on_update))


class IQLightNaturalLightScene(IQLightEntity, Scene):
    """Puts the lights of one room on the Tagesverlauf, in every mode."""

    _attr_icon = "mdi:weather-sunset"

    def __init__(self, runtime: IQLightRuntime, room: Room) -> None:
        super().__init__(runtime, f"natural_light_{room.id}", f"Natürliches Licht {room.name}")
        self._room_id = room.id

    @property
    def name(self) -> str:
        room = self.runtime.config.rooms.get(self._room_id)
        return f"Natürliches Licht {room.name}" if room else self._attr_name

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
