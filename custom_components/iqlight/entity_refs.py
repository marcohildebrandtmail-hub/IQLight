"""Find or replace an entity ID everywhere in the stored configuration."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .models import Configuration


_PER_DEVICE = ("_overrides", "_targets")


def replace_entity_id(raw: Any, old: str, new: str) -> Any:
    """Return a copy of the JSON data `raw` that refers to `new` instead of `old`.

    Works on keys and values, so every room, mode and correction is covered. A list that
    already had `new` does not get it twice.
    """
    if isinstance(raw, str):
        return new if raw == old else raw
    if isinstance(raw, dict):
        out = {k: replace_entity_id(v, old, new) for k, v in raw.items() if k != old}
        if old in raw:
            out.setdefault(new, replace_entity_id(raw[old], old, new))
        return out
    if isinstance(raw, list):
        items = [replace_entity_id(item, old, new) for item in raw]
        if old in raw and new in raw:
            first = items.index(new)
            items = [item for i, item in enumerate(items) if item != new or i == first]
        return items
    return raw


def strings_in(raw: Any) -> set[str]:
    """Every key and text in the JSON data `raw`, entity IDs among them."""
    if isinstance(raw, str):
        return {raw}
    if isinstance(raw, dict):
        return set().union(raw, *(strings_in(value) for value in raw.values()))
    if isinstance(raw, list):
        return set().union(*(strings_in(item) for item in raw))
    return set()


def places_of(config: Configuration, entity_id: str) -> list[str]:
    """Where the user finds `entity_id` in IQLight, e.g. "Raum „Bad“"."""

    def _uses(raw: Any) -> bool:
        return replace_entity_id(raw, entity_id, "") != raw

    places = [f"Raum „{r.name}“" for r in config.ordered_rooms() if _uses(r.to_dict())]
    for mode in config.ordered_profiles():
        raw = mode.to_dict()
        # Rules of devices that are no longer in the room stay stored, but nobody sees them.
        raw["rooms"] = [
            {k: v for k, v in rules.items() if k != "parked" and not k.endswith(_PER_DEVICE)}
            for rules in raw["rooms"].values()
        ]
        if _uses(raw):
            places.append(f"Modus „{mode.name}“")
    places += [
        f"Kombi-Leuchte „{cl.name}“"
        for cl in config.ordered_combined_lights()
        if _uses(cl.to_dict())
    ]
    if _uses(config.daylight.to_dict()):
        places.append("Tagesverlauf")
    if _uses(config.settings.to_dict()):
        places.append("Einstellungen")
    return places
