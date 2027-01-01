"""Protokoll: remembers for 7 days what IQLight switched, when and why.

Every service call that switches something goes through `async_switch`. It is added
to the action that is running right now (motion, switch press, mode change, ...),
so one entry reads "Bewegung → Licht an" plus all lights with their values.
The running action travels in a ContextVar: nothing has to be passed around.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .no_power import NO_POWER

_LOGGER = logging.getLogger(__name__)

RETENTION_DAYS = 7
DAY_SECONDS = 86400
# 7 x 24 h touch at most 8 calendar days. Each day has its own file, so saving only
# rewrites today's entries, and a file is reused (overwritten) 8 days later.
SLOT_COUNT = RETENTION_DAYS + 1
SAVE_DELAY_SECONDS = 30.0
SWITCH_TIMEOUT_SECONDS = 10
# Only a safety net against a runaway sensor filling the memory.
MAX_ENTRIES = 30000

SOURCES = (
    "motion", "switch", "window", "device", "mode", "base", "daylight", "power", "manual",
    "system", "external",
)

_current: ContextVar[Action | None] = ContextVar("iqlight_action", default=None)


def current_action() -> Action | None:
    """The action running right now. Tasks started by a finished action do not count."""
    action = _current.get()
    return None if action is None or action.closed else action


def describe_call(service: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    """Turn service data into compact log items, one per entity."""
    ids = data.get("entity_id") or []
    ids = [ids] if isinstance(ids, str) else list(ids)
    values: dict[str, Any] = {}
    if data.get("brightness_pct") is not None:
        values["brightness_pct"] = int(round(float(data["brightness_pct"])))
    elif data.get("brightness") is not None:
        values["brightness_pct"] = max(1, int(round(float(data["brightness"]) * 100 / 255)))
    if data.get("color_temp_kelvin") is not None:
        values["kelvin"] = int(data["color_temp_kelvin"])
    for key in ("rgb_color", "rgbw_color", "rgbww_color"):
        if data.get(key):
            values["rgb"] = [int(c) for c in data[key][:3]]
            break
    if option := data.get("option") or data.get("effect"):
        values["option"] = str(option)
    out = []
    for eid in ids:
        if service == "select_option":
            what = "option"
        elif eid.startswith("scene."):
            what = "scene"
        else:
            what = "off" if service == "turn_off" else "on"
        out.append({"entity_id": eid, "action": what, **values})
    return out


class Action:
    """One thing IQLight does, e.g. everything that follows a motion event."""

    def __init__(
        self,
        log: ActivityLog,
        source: str,
        *,
        room_id: str | None = None,
        room_name: str | None = None,
        trigger: str | None = None,
        mode: str | None = None,
    ) -> None:
        self.log = log
        self.source = source
        self.room_id = room_id
        self.room_name = room_name
        self.trigger = trigger
        self.mode = mode
        self.started_at = log.now()
        self.closed = False
        self._texts: list[str] = []
        self._entry: dict[str, Any] | None = None

    def note(self, text: str) -> None:
        """Add a readable description. Alone it does not create a log entry."""
        if text and text not in self._texts:
            self._texts.append(text)
            if self._entry is not None:
                self._entry["text"] = " · ".join(self._texts)

    def keep(self) -> None:
        """Log this action even if it switches nothing."""
        if self._entry is None:
            self._entry = self.log.append(
                {
                    "ts": self.started_at,
                    "source": self.source,
                    "room_id": self.room_id,
                    "room": self.room_name,
                    "mode": self.mode,
                    "trigger": self.trigger,
                    "text": " · ".join(self._texts),
                    "items": [],
                }
            )

    def add(self, items: list[dict[str, Any]]) -> None:
        if items:
            self.keep()
            self._entry["items"].extend(items)

    def close(self) -> None:
        self.closed = True
        if self._entry is not None:
            self.log.changed(self._entry)


def record_failure(entity_id: str, error: str) -> None:
    """Log that the running action could not switch `entity_id`."""
    if (action := current_action()) is not None:
        action.add([{"entity_id": entity_id, "action": "failed", "error": error}])


async def async_switch(
    hass: HomeAssistant,
    domain: str,
    service: str,
    data: dict[str, Any],
    *,
    context: Any = None,
) -> None:
    """Call a Home Assistant service that switches something, and log it.

    The Soll-Ist-Abgleich (target_check.py) learns here what the lamps should show now.
    It passes its own `context` when it repeats a command itself. Commands of the rooms
    leave out lamps that a device needs right now (device_light.py).
    """
    route = None
    if (devices := getattr(hass, "device_lights", None)) is not None:
        try:
            route = devices.route(domain, service, data)
        except Exception:  # better the wrong light than none
            _LOGGER.exception("IQLight Gerätelicht nicht möglich")
    if route is None:
        await _async_send(hass, domain, service, data, context)
        return
    if route.kept and (action := current_action()) is not None:
        action.note(f"Gerätelicht bleibt an ({devices.names(route.kept)})")
    results = await asyncio.gather(
        *(_async_send(hass, *call) for call in route.calls), return_exceptions=True
    )
    if route.again:
        await devices.async_show_again(route.again)
    for result in results:
        if isinstance(result, BaseException):
            raise result


async def _async_send(
    hass: HomeAssistant, domain: str, service: str, data: dict[str, Any], context: Any = None
) -> None:
    items: list[dict[str, Any]] = []
    ids = data.get("entity_id") or []
    ids = [ids] if isinstance(ids, str) else ids
    check = (getattr(hass, "data", None) or {}).get(DOMAIN, {}).get("target_check")
    if context is None and check is not None:
        try:
            context = check.sending(domain, service, data, current_action())
        except Exception:  # the light matters more than its check
            _LOGGER.exception("IQLight Abgleich nicht möglich")
    power = check.power if check is not None and service == "turn_off" else None
    if (action := current_action()) is not None:
        items = describe_call(service, data)
        for item in items:
            state = hass.states.get(item["entity_id"])
            if item["action"] != "scene" and getattr(state, "state", None) == "unavailable":
                if power is not None and power.lacks(item["entity_id"]):
                    item["note"] = NO_POWER
                else:
                    item["error"] = "nicht erreichbar"
        action.add(items)
    lit = {eid for eid in ids if getattr(hass.states.get(eid), "state", None) == "on"}
    try:
        extra = {} if context is None else {"context": context}
        try:
            async with asyncio.timeout(SWITCH_TIMEOUT_SECONDS):
                await hass.services.async_call(domain, service, data, blocking=True, **extra)
        except TimeoutError as err:
            # Without a limit one dead lamp would hold up all others for good.
            raise HomeAssistantError(
                f"keine Antwort nach {SWITCH_TIMEOUT_SECONDS} Sekunden"
            ) from err
    except Exception as err:
        failed, dark = list(ids), []
        if power is not None:
            # One silent lamp fails the whole command. The others are off, and if a
            # Vorschalt-Schalter is off, the silent one is as well.
            power.unanswered(ids)
            followed = [
                eid for eid in lit if getattr(hass.states.get(eid), "state", None) == "off"
            ]
            dark = [eid for eid in ids if eid not in followed and power.dark(eid)]
            failed = [eid for eid in ids if eid not in followed and eid not in dark]
        for item in items:
            if item["entity_id"] in failed:
                item["error"] = str(err) or type(err).__name__
            elif item["entity_id"] in dark:
                item["note"] = NO_POWER
        if not failed:
            return
        log_outcome(hass, failed, f"{domain}.{service}", err)
        raise
    log_outcome(hass, ids, f"{domain}.{service}")


_failing: set[str] = set()


def log_outcome(
    hass: HomeAssistant, entity_ids: Iterable[str], what: str, err: Exception | None = None
) -> None:
    """Tell the system log once when an entity stops following, and once when it is back.

    Every single failure is in the Protokoll of IQLight.
    """
    if err is not None:
        if new := sorted(set(entity_ids) - _failing):
            _failing.update(new)
            _LOGGER.warning("%s ist fehlgeschlagen für %s: %s", what, ", ".join(new), err)
        return
    # Home Assistant leaves out unreachable entities without an error.
    if back := {
        eid
        for eid in _failing.intersection(entity_ids)
        if getattr(hass.states.get(eid), "state", None) != "unavailable"
    }:
        _failing.difference_update(back)
        _LOGGER.info("Lässt sich wieder schalten: %s", ", ".join(sorted(back)))


@contextmanager
def unlogged() -> Iterator[None]:
    """Nothing switched inside this block gets into the Protokoll."""
    token = _current.set(None)
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def follow_up(origin: Action | None) -> Iterator[Action | None]:
    """Late work (retry, device came online) of an earlier action: own entry, same cause."""
    if origin is None:
        yield None
        return
    with origin.log.action(
        origin.source,
        room_id=origin.room_id,
        room_name=origin.room_name,
        trigger=origin.trigger,
        mode=origin.mode,
    ) as action:
        yield action


class ActivityLog:
    """Rolling 7 day log, kept in memory and saved to one file per day."""

    def __init__(
        self,
        *,
        make_store: Callable[[int], Any] | None = None,
        now: Callable[[], float] = time.time,
        get_mode_name: Callable[[], str] | None = None,
    ) -> None:
        self.now = now
        self._get_mode_name = get_mode_name or (lambda: "")
        self._entries: deque[dict[str, Any]] = deque()
        self._stores = [make_store(i) for i in range(SLOT_COUNT)] if make_store else []
        self._dirty: set[int] = set()
        self._next_id = 1
        self.revision = 0

    @staticmethod
    def _slot(ts: float) -> int:
        return int(ts // DAY_SECONDS) % SLOT_COUNT

    # ---------------------------------------------------------------- recording
    @contextmanager
    def action(
        self,
        source: str,
        *,
        room_id: str | None = None,
        room_name: str | None = None,
        trigger: str | None = None,
        mode: str | None = None,
        text: str = "",
        keep: bool = False,
    ) -> Iterator[Action]:
        """Everything switched inside this block belongs to one log entry.

        Blocks can be nested: the inner one gets its own entry and takes over the
        trigger and mode of the outer one if it has none.
        """
        parent = current_action()
        action = Action(
            self,
            source,
            room_id=room_id,
            room_name=room_name,
            trigger=trigger or (parent.trigger if parent else None),
            mode=mode or (parent.mode if parent else None) or self._get_mode_name(),
        )
        action.note(text)
        if keep:
            action.keep()
        token = _current.set(action)
        try:
            yield action
        finally:
            _current.reset(token)
            action.close()

    def append(self, entry: dict[str, Any]) -> dict[str, Any]:
        entry = {"id": self._next_id, **entry}
        self._next_id += 1
        self._entries.append(entry)
        self.prune()
        self.changed(entry)
        return entry

    def changed(self, entry: dict[str, Any]) -> None:
        self.revision += 1
        if not self._stores:
            return
        slot = self._slot(entry["ts"])
        if slot in self._dirty:
            return  # a save is already on its way and takes the latest entries
        self._dirty.add(slot)
        self._stores[slot].async_delay_save(lambda: self._slot_data(slot), SAVE_DELAY_SECONDS)

    def prune(self) -> None:
        cutoff = self.now() - RETENTION_DAYS * DAY_SECONDS
        while self._entries and (
            self._entries[0]["ts"] < cutoff or len(self._entries) > MAX_ENTRIES
        ):
            self._entries.popleft()

    # ------------------------------------------------------------------ storage
    def _slot_data(self, slot: int) -> dict[str, Any]:
        self._dirty.discard(slot)
        self.prune()
        return {"entries": [e for e in self._entries if self._slot(e["ts"]) == slot]}

    async def async_load(self) -> None:
        """Read the saved days. An unreadable file must never stop IQLight."""
        loaded: list[dict[str, Any]] = []
        for store in self._stores:
            try:
                data = await store.async_load()
                loaded.extend(
                    e
                    for e in (data or {}).get("entries", [])
                    if isinstance(e.get("ts"), (int, float)) and isinstance(e.get("id"), int)
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("IQLight Protokoll konnte nicht gelesen werden: %s", err)
        loaded.sort(key=lambda e: (e["ts"], e["id"]))
        self._entries = deque(loaded)
        self._next_id = max((e["id"] for e in loaded), default=0) + 1
        self.prune()

    async def async_flush(self) -> None:
        """Save pending entries now (IQLight is being unloaded or reloaded)."""
        for slot in sorted(self._dirty):
            await self._stores[slot].async_save(self._slot_data(slot))

    # ------------------------------------------------------------------ reading
    def query(
        self,
        *,
        room_id: str | None = None,
        room_lights: Iterable[str] = (),
        source: str | None = None,
        since: float | None = None,
        until: float | None = None,
        text: str = "",
        limit: int = 100,
        name_of: Callable[[str], str] = lambda eid: eid,
    ) -> dict[str, Any]:
        """Newest entries first. A room also matches house-wide entries with its lights."""
        self.prune()
        lights = set(room_lights)
        needle = text.strip().lower()

        def _matches(entry: dict[str, Any]) -> bool:
            if source and entry["source"] != source:
                return False
            if since is not None and entry["ts"] < since:
                return False
            if until is not None and entry["ts"] >= until:
                return False
            ids = [i["entity_id"] for i in entry["items"]]
            if room_id and entry["room_id"] != room_id and not lights.intersection(ids):
                return False
            if needle:
                if entry["trigger"]:
                    ids.append(entry["trigger"])
                haystack = [entry["text"], entry["room"] or "", entry["mode"] or "", *ids]
                haystack.extend(name_of(eid) for eid in ids)
                return any(needle in part.lower() for part in haystack)
            return True

        hits = [e for e in reversed(self._entries) if _matches(e)]
        return {
            "entries": hits[:limit],
            "matches": len(hits),
            "stored": len(self._entries),
            "oldest": self._entries[0]["ts"] if self._entries else None,
            "revision": self.revision,
            "retention_days": RETENTION_DAYS,
        }
