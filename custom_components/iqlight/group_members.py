"""The lamps behind a light group or a scene."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def group_members(state: Any) -> list[str]:
    """What the state of a group or scene lists as its members, empty if it does not tell.

    Hue rooms and zones list them as a set (Home Assistant up to 2026.12), others as a list.
    """
    members = (getattr(state, "attributes", None) or {}).get("entity_id")
    if isinstance(members, (set, frozenset)):
        members = sorted(members, key=str)
    if not isinstance(members, (list, tuple)):
        return []
    return [eid for eid in members if isinstance(eid, str)]


def single_lamps(hass: Any, entities: Iterable[str]) -> list[str]:
    """The single lamps and relays behind these entities, groups resolved."""
    out: dict[str, None] = {}
    seen: set[str] = set()

    def _add(eid: str) -> None:
        if eid in seen or not eid.startswith(("light.", "switch.")):
            return
        seen.add(eid)
        state = hass.states.get(eid)
        if state is None:
            return
        if members := group_members(state):
            for member in members:
                _add(member)
        else:
            out[eid] = None

    for eid in entities:
        _add(eid)
    return list(out)
