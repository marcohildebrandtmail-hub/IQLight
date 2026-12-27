"""Combine an edited copy with what was saved elsewhere in the meantime."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator
from typing import Any

_MISSING: Any = object()


class ConflictError(ValueError):
    """The same setting was changed in two places."""


def _plain(raw: dict[str, Any]) -> dict[str, Any]:
    """The form a browser sends back, so that comparing works."""
    return json.loads(json.dumps(raw))


def merge_edited(
    base: dict[str, Any],
    edited: dict[str, Any],
    current: dict[str, Any],
    *,
    nested: Collection[str] = (),
) -> tuple[dict[str, Any], list[tuple[str, ...]]]:
    """Apply only what changed from `base` to `edited` onto `current`.

    Settings are compared field by field, those in `nested` one level deeper. Returns the
    result and the path of every field that was changed on both sides; there `edited` wins.
    """
    current = _plain(current)
    merged = dict(current)
    conflicts: list[tuple[str, ...]] = []
    for path, target, old, new in _pairs(base, edited, merged, nested):
        now = target.get(path[-1], _MISSING)
        if new == old or new == now:
            continue
        if now != old:
            conflicts.append(path)
        if new is _MISSING:
            target.pop(path[-1], None)
        else:
            target[path[-1]] = new
    return merged, conflicts


def _pairs(
    base: dict[str, Any], edited: dict[str, Any], merged: dict[str, Any], nested: Collection[str]
) -> Iterator[tuple[tuple[str, ...], dict[str, Any], Any, Any]]:
    for key in dict.fromkeys([*base, *edited]):
        old, new = base.get(key, _MISSING), edited.get(key, _MISSING)
        if key in nested and isinstance(old, dict) and isinstance(new, dict):
            inner = merged[key] = dict(merged.get(key) or {})
            for sub in dict.fromkeys([*old, *new]):
                yield (key, sub), inner, old.get(sub, _MISSING), new.get(sub, _MISSING)
        else:
            yield (key,), merged, old, new
