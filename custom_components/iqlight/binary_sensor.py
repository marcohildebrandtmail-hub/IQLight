"""Binary sensors indicating whether automatic lighting should pause."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import IQLightEntity
from .runtime import IQLightRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data
    area_reg = ar.async_get(hass)
    known: set[str] = set()

    def _area_entities(areas: list[ar.AreaEntry]) -> list[IQLightAreaLockBinarySensor]:
        new = []
        for area in areas:
            if area.id not in known:
                known.add(area.id)
                new.append(IQLightAreaLockBinarySensor(runtime, area.id, area.name))
        return new

    async_add_entities(
        [IQLightAutomationLockBinarySensor(runtime)]
        + _area_entities(sorted(area_reg.async_list_areas(), key=lambda a: a.name.lower()))
    )

    @callback
    def _on_area_created(event: Event) -> None:
        if event.data.get("action") != "create":
            return
        area = area_reg.async_get_area(event.data.get("area_id", ""))
        if area is not None:
            async_add_entities(_area_entities([area]))

    entry.async_on_unload(
        hass.bus.async_listen(ar.EVENT_AREA_REGISTRY_UPDATED, _on_area_created)
    )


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


class IQLightAreaLockBinarySensor(IQLightEntity, BinarySensorEntity):
    """ON when the active profile locks automatic lighting in one area.

    Automations for a room can check e.g. binary_sensor.iqlight_automatik_gesperrt_kueche.
    """

    def __init__(self, runtime: IQLightRuntime, area_id: str, area_name: str) -> None:
        super().__init__(runtime, f"area_lock_{area_id}", f"Automatik gesperrt {area_name}")
        self._area_id = area_id

    @property
    def is_on(self) -> bool:
        return self.runtime.is_area_locked(self._area_id)

    @property
    def icon(self) -> str:
        return "mdi:lock" if self.is_on else "mdi:lock-open-variant-outline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "area_id": self._area_id,
            "profile_id": self.runtime.active_profile_id,
        }
