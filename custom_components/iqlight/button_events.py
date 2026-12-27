"""Stay attached to the button events of devices (Zigbee2MQTT, ZHA, Z-Wave, Tasmota, …).

A button must not stay dead because its integration starts later than IQLight, was
reloaded or was unreachable for a moment. What could not be attached is tried again.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Coroutine, Iterable
from typing import Any

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN
from .device_triggers import device_exists, parse_device_trigger, trigger_config

_LOGGER = logging.getLogger(__name__)

RETRY_SECONDS = (10, 30, 60, 120, 300, 600)
WARN_AFTER_TRIES = 3


class ButtonEvents:
    """Attaches the wanted button events and keeps them attached."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        on_pressed: Callable[[str], Awaitable[None]],
        on_deleted: Callable[[set[str]], None],
        create_task: Callable[[Coroutine[Any, Any, Any]], Any],
        call_later: Callable[[float, Callable[[], Coroutine[Any, Any, None]]], CALLBACK_TYPE],
    ) -> None:
        self.hass = hass
        self._on_pressed = on_pressed
        self._on_deleted = on_deleted
        self._create_task = create_task
        self._call_later = call_later
        self._wanted: dict[str, dict[str, Any]] = {}
        self._attached: dict[str, CALLBACK_TYPE] = {}
        self._busy: set[str] = set()
        self._warned: set[str] = set()
        self._unloaded: set[str] = set()
        self._tries = 0
        self._cancel_retry: CALLBACK_TYPE | None = None
        self._listeners: list[CALLBACK_TYPE] = []

    @callback
    def track(self, switch_ids: Iterable[str]) -> None:
        """Attach exactly these events. What is attached already stays as it is."""
        self._wanted = {
            sid: parsed for sid in switch_ids if (parsed := parse_device_trigger(sid)) is not None
        }
        for sid in self._attached.keys() - self._wanted.keys():
            self._detach(sid)
        if not self._wanted:
            self.stop()
            return
        if not self._listeners:
            self._listeners = [
                async_dispatcher_connect(
                    self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._on_integration_changed
                ),
                self.hass.bus.async_listen(
                    dr.EVENT_DEVICE_REGISTRY_UPDATED, self._on_device_changed
                ),
            ]
        self._attach_missing()

    def status(self) -> dict[str, bool]:
        """Which of the wanted events are attached."""
        return {sid: sid in self._attached for sid in sorted(self._wanted)}

    @callback
    def stop(self) -> None:
        self._wanted = {}
        for sid in list(self._attached):
            self._detach(sid)
        self._stop_retry()
        for unsub in self._listeners:
            unsub()
        self._listeners = []

    @callback
    def _attach_missing(self) -> None:
        """Try everything that is not attached now, starting with short waiting times."""
        self._stop_retry()
        self._try_missing()

    def _stop_retry(self) -> None:
        self._tries = 0
        if self._cancel_retry is not None:
            self._cancel_retry()
            self._cancel_retry = None

    def _try_missing(self) -> None:
        deleted = {
            sid
            for sid, config in self._wanted.items()
            if not device_exists(self.hass, config["device_id"])
        }
        self._on_deleted(deleted)
        for sid in self._wanted.keys() - self._attached.keys() - self._busy - deleted:
            self._busy.add(sid)
            self._create_task(self._async_attach(sid))

    async def _async_retry(self) -> None:
        self._cancel_retry = None
        self._tries += 1
        self._try_missing()

    def _detach(self, sid: str) -> None:
        if (unsub := self._attached.pop(sid, None)) is None:
            return
        try:
            unsub()
        except Exception as err:  # noqa: BLE001 - the integration may be gone already
            _LOGGER.debug("Taster-Ereignis %s ließ sich nicht abmelden: %s", sid, err)

    async def _async_attach(self, sid: str) -> None:
        problem = "keine Antwort"
        unsub: CALLBACK_TYPE | None = None
        try:
            unsub = await self._async_initialize(sid)
        except Exception as err:  # noqa: BLE001 - every integration has its own errors
            problem = str(err) or type(err).__name__
        finally:
            self._busy.discard(sid)
        if unsub is not None:
            if sid not in self._wanted:
                unsub()
                return
            self._attached[sid] = unsub
            if sid in self._warned:
                self._warned.discard(sid)
                _LOGGER.info("Taster-Ereignis %s ist jetzt verbunden", sid)
            return
        if sid not in self._wanted:
            return
        if self._tries + 1 >= WARN_AFTER_TRIES and sid not in self._warned:
            self._warned.add(sid)
            _LOGGER.warning(
                "Taster-Ereignis %s ist noch nicht verbunden, IQLight versucht es weiter: %s",
                sid,
                problem,
            )
        if self._cancel_retry is None:
            delay = RETRY_SECONDS[min(self._tries, len(RETRY_SECONDS) - 1)]
            self._cancel_retry = self._call_later(delay, self._async_retry)

    async def _async_initialize(self, sid: str) -> CALLBACK_TYPE | None:
        from homeassistant.helpers import trigger as ha_trigger

        problems: list[str] = []

        async def _pressed(_variables: dict[str, Any], _context: Any = None) -> None:
            if sid in self._wanted:
                await self._on_pressed(sid)

        def _log(level: int, message: str, **kwargs: Any) -> None:
            if level >= logging.WARNING:
                problems.append(str(kwargs.get("exc_info") or message))

        config = await trigger_config(self.hass, self._wanted[sid])
        unsub = await ha_trigger.async_initialize_triggers(
            self.hass,
            await ha_trigger.async_validate_trigger_config(self.hass, [config]),
            _pressed,
            DOMAIN,
            "IQLight Taster",
            _log,
        )
        if unsub is None and problems:
            raise RuntimeError(problems[0])
        return unsub

    @callback
    def _on_integration_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        """Attach again when the integration of a button has (re)started."""
        if change is not ConfigEntryChange.UPDATED:
            return
        if entry.state is not ConfigEntryState.LOADED:
            self._unloaded.add(entry.entry_id)
            return
        if entry.entry_id not in self._unloaded:
            return
        self._unloaded.discard(entry.entry_id)
        sids = [s for s, config in self._wanted.items() if config["domain"] == entry.domain]
        for sid in sids:
            self._detach(sid)
        if sids:
            self._attach_missing()

    @callback
    def _on_device_changed(self, event: Event) -> None:
        device_id, action = event.data["device_id"], event.data["action"]
        sids = [s for s, config in self._wanted.items() if config["device_id"] == device_id]
        if not sids or action == "update":
            return
        if action == "remove":
            for sid in sids:
                self._detach(sid)
        self._attach_missing()
