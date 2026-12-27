"""Replace an entity ID everywhere in the stored configuration."""

from __future__ import annotations

from typing import Any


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
