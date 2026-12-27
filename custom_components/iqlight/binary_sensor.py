"""Binary sensors indicating whether automatic lighting should pause."""

from __future__ import annotations

from functools import partial
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import IQLightEntity, async_sync_entities
from .runtime import IQLightConfigEntry, IQLightRuntime

# Everything is pushed and IQLight orders its commands itself.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IQLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data
    area_reg = ar.async_get(hass)
    sync = async_sync_entities(
        hass,
        entry,
        "binary_sensor",
        async_add_entities,
        lambda: {
            "automations_locked": partial(IQLightAutomationLockBinarySensor, runtime),
            **{
                f"area_lock_{area.id}": partial(
                    IQLightAreaLockBinarySensor, runtime, area_reg, area
                )
                for area in area_reg.async_list_areas()
            },
        },
    )

    @callback
    def _on_areas_changed(_event: Event) -> None:
        sync()
        runtime.publish()  # an area may have a new name

    entry.async_on_unload(
        hass.bus.async_listen(ar.EVENT_AREA_REGISTRY_UPDATED, _on_areas_changed)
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

    def __init__(
        self, runtime: IQLightRuntime, areas: ar.AreaRegistry, area: ar.AreaEntry
    ) -> None:
        super().__init__(runtime, f"area_lock_{area.id}", f"Automatik gesperrt {area.name}")
        self._areas = areas
        self._area_id = area.id

    @property
    def name(self) -> str:
        area = self._areas.async_get_area(self._area_id)
        return f"Automatik gesperrt {area.name}" if area else self._attr_name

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
