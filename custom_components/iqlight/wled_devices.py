"""Resolve a saved WLED device to the current Home Assistant controls."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.helpers import entity_registry as er

WLED_DEVICE_DOMAIN = "wled_device"
WLED_DEVICE_PREFIX = f"{WLED_DEVICE_DOMAIN}."
_SEGMENT_ID = re.compile(r"_\d+$")


def device_entities(hass: Any, target: str) -> list[Any]:
    """Get enabled WLED entities by device, including currently unavailable ones."""
    registry = er.async_get(hass)
    if registry is None:
        return []
    device_id = target.removeprefix(WLED_DEVICE_PREFIX)
    entries = (
        er.async_entries_for_device(registry, device_id)
        if hasattr(er, "async_entries_for_device")
        else registry.entities.values()
    )
    return [
        entry for entry in entries
        if entry.device_id == device_id and entry.platform == "wled"
        and not getattr(entry, "disabled_by", None)
    ]


def expand_targets(hass: Any, targets: list[str]) -> list[str]:
    """Entity ids of `targets`; a WLED device stands for all its entities."""
    out: list[str] = []
    for target in targets:
        if target.startswith(WLED_DEVICE_PREFIX):
            out.extend(entry.entity_id for entry in device_entities(hass, target))
        else:
            out.append(target)
    return out


def device_light(hass: Any, target: str) -> str | None:
    """Prefer the master light, falling back to whole-strip control in single-segment mode."""
    master = None
    segments = []
    for entry in device_entities(hass, target):
        if not entry.entity_id.startswith("light."):
            continue
        if _SEGMENT_ID.search(entry.unique_id):
            segments.append(entry.entity_id)
        else:
            master = entry.entity_id

    def available(entity_id: str) -> bool:
        state = hass.states.get(entity_id)
        return state is not None and state.state in ("on", "off")

    if master and available(master):
        return master
    active = [entity_id for entity_id in segments if available(entity_id)]
    if len(active) == 1:
        return active[0]
    return master or (segments[0] if len(segments) == 1 else None)


def device_preset(hass: Any, target: str) -> str | None:
    """Find the device-wide preset selector independently of its translated name."""
    return next(
        (
            entry.entity_id for entry in device_entities(hass, target)
            if entry.entity_id.startswith("select.") and entry.unique_id.endswith("_preset")
        ),
        None,
    )


def strip_of(hass: Any, entity_id: str) -> str | None:
    """The WLED device (`wled_device.…`) this light or preset selector belongs to."""
    registry = er.async_get(hass) if entity_id.startswith(("light.", "select.")) else None
    entry = registry.entities.get(entity_id) if registry else None
    if entry is None or entry.platform != "wled" or not entry.device_id:
        return None
    return WLED_DEVICE_PREFIX + entry.device_id


def target_preset(hass: Any, target: str) -> str | None:
    """Resolve a device or a directly assigned whole-strip light to its preset selector."""
    if target.startswith(WLED_DEVICE_PREFIX):
        return device_preset(hass, target)
    if not target.startswith("light.") or (device := strip_of(hass, target)) is None:
        return None
    if _SEGMENT_ID.search(er.async_get(hass).entities.get(target).unique_id) and (
        device_light(hass, device) != target
    ):
        return None
    return device_preset(hass, device)
