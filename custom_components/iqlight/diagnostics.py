"""Diagnostics download: everything that helps to understand a problem.

The user downloads the file and decides who gets it. It holds no credentials and no
position, but the names of rooms and modes.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .entity_refs import strings_in
from .runtime import IQLightConfigEntry

LOG_ENTRIES = 200
# The times and height of the sun would tell where the house is.
TO_REDACT = {"sunrise", "sunset", "sun_elevation", "sun_factor", "schedule"}
# Other attributes can be private, e.g. the position of a person.
ATTRIBUTES = (
    "brightness",
    "color_mode",
    "color_temp_kelvin",
    "device_class",
    "effect",
    "entity_id",
    "event_type",
    "max_color_temp_kelvin",
    "min_color_temp_kelvin",
    "supported_color_modes",
    "supported_features",
)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: IQLightConfigEntry
) -> dict[str, Any]:
    runtime = entry.runtime_data
    return {
        "snapshot": async_redact_data(runtime.snapshot(), TO_REDACT),
        "unreadable_entries": runtime.config.unreadable,
        "buttons_connected": runtime.buttons.status(),
        "states": {
            text: {
                "state": state.state,
                **{key: state.attributes[key] for key in ATTRIBUTES if key in state.attributes},
            }
            for text in sorted(strings_in(runtime.config.to_dict()))
            if "." in text and (state := hass.states.get(text)) is not None
        },
        "log": runtime.query_log(limit=LOG_ENTRIES),
    }
