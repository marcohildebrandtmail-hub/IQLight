"""Modes and rooms in the fields of the IQLight services: dropdowns, and names as input.

services.yaml is static, so it can only offer a text field for an ID. Home Assistant
takes over a description set at runtime, which is how the names get into the
automation editor. The services still receive the ID, so existing automations keep
working and a renamed mode or room stays linked.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from homeassistant.const import EVENT_SERVICE_REGISTERED
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.service import async_set_service_schema
from homeassistant.util.yaml import load_yaml_dict

from .const import DOMAIN
from .models import Configuration, LightProfile
from .room_models import Room

SERVICES_FILE = Path(__file__).parent / "services.yaml"

Options = list[dict[str, str]]


def _name_key(name: str) -> str:
    return "".join(name.casefold().split())


def id_from_input(entries: Mapping[str, LightProfile] | Mapping[str, Room], text: str) -> str:
    """ID of the mode or room somebody named by ID or by name.

    Names are typed by hand in YAML, so case and spaces do not matter. An unknown
    name comes back unchanged, the caller reports it.
    """
    if text in entries:
        return text
    exact = [eid for eid, entry in entries.items() if entry.name == text]
    found = exact or [
        eid for eid, entry in entries.items() if _name_key(entry.name) == _name_key(text)
    ]
    if len(found) > 1:
        raise ValueError(f"Der Name „{text}“ ist nicht eindeutig, bitte im Dropdown auswählen")
    return found[0] if found else text


def field_options(config: Configuration) -> dict[tuple[str, str], Options]:
    """Choices per (service, field), in the order IQLight lists them everywhere."""
    modes = [{"value": p.id, "label": p.name} for p in config.ordered_profiles()]
    # A room that only collects automations has no motion sensor to pause.
    rooms = [
        {"value": r.id, "label": r.name} for r in config.ordered_rooms() if not r.automation_room
    ]
    return {
        ("activate_profile", "profile_id"): modes,
        ("pause_room", "room_id"): rooms,
        ("resume_room", "room_id"): rooms,
    }


def with_dropdown(description: dict[str, Any], field: str, options: Options) -> dict[str, Any]:
    """Copy of a service description whose `field` is a dropdown.

    Without any choice the text field stays, an empty dropdown would be a dead end.
    """
    result = deepcopy(description)
    if options:
        result["fields"][field]["selector"] = {
            "select": {"options": options, "mode": "dropdown"}
        }
    return result


async def async_setup_service_fields(
    hass: HomeAssistant,
    get_config: Callable[[], Configuration],
    subscribe: Callable[[Callable[[], None]], Callable[[], None]],
) -> Callable[[], None]:
    """Offer modes and rooms by name and keep the lists current; returns the unsubscriber."""
    descriptions = await hass.async_add_executor_job(load_yaml_dict, SERVICES_FILE)
    shown: dict[tuple[str, str], Options] = {}

    @callback
    def _refresh() -> None:
        # Runs on every publish (each light change), so only real changes go further.
        for key, options in field_options(get_config()).items():
            if shown.get(key) == options:
                continue
            service, field = key
            shown[key] = options
            async_set_service_schema(
                hass, DOMAIN, service, with_dropdown(descriptions[service], field, options)
            )
            # Open browsers and apps read the descriptions again only after this event.
            hass.bus.async_fire(
                EVENT_SERVICE_REGISTERED, {"domain": DOMAIN, "service": service}
            )

    _refresh()
    return subscribe(_refresh)
