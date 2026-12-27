"""Keeps open pages and cards up to date.

One motion can change the state several times. Changes are collected for a moment, the state
is built once and every page gets only what is new for it. `snapshot()` has to return new
objects every time, otherwise a change is not noticed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN

if TYPE_CHECKING:
    from .runtime import IQLightRuntime

COLLECT_SECONDS = 0.1

type State = dict[str, Any]


def state_changes(old: State, new: State) -> dict[str, Any]:
    """What a page with `old` needs to get to `new`. Of the rooms only those that changed."""
    changes = {key: value for key, value in new.items() if key not in old or old[key] != value}
    message: dict[str, Any] = {"changes": changes}
    before, after = old.get("room_status", {}), changes.get("room_status")
    if after is not None and before.keys() == after.keys():
        del changes["room_status"]
        message["room_status"] = {rid: st for rid, st in after.items() if before[rid] != st}
    return message


@dataclass(eq=False)
class _Page:
    send: Callable[[dict[str, Any]], None]
    state: State
    whole: bool


class OpenPages:
    """All open pages. They live on while IQLight is reloaded."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._pages: list[_Page] = []
        self._cancel: CALLBACK_TYPE | None = None

    @callback
    def open(
        self, send: Callable[[dict[str, Any]], None], state: State, *, whole: bool = False
    ) -> CALLBACK_TYPE:
        """Start with `state`, then send changes. Returns what to call when the page closes.

        `whole`: a page of an older version, it only understands the complete state.
        """
        page = _Page(send, state, whole)
        self._pages.append(page)
        send(state if whole else {"state": state})
        return lambda: self._pages.remove(page)

    @callback
    def changed(self, runtime: IQLightRuntime) -> None:
        """Something is new: tell the pages in a moment."""
        if not self._pages or self._cancel is not None:
            return

        @callback
        def _send(_now: Any) -> None:
            self._cancel = None
            self._send(runtime.snapshot())

        self._cancel = async_call_later(
            self._hass, COLLECT_SECONDS, HassJob(_send, cancel_on_shutdown=True)
        )

    @callback
    def stop(self) -> None:
        """IQLight is being unloaded: nothing may ask it for its state any more."""
        if self._cancel is not None:
            self._cancel()
            self._cancel = None

    def _send(self, state: State) -> None:
        messages: dict[int, dict[str, Any]] = {}  # pages usually have the same state
        for page in list(self._pages):
            old = page.state
            message = messages.get(id(old))
            if message is None:
                message = messages[id(old)] = state_changes(old, state)
            page.state = state
            if any(message.values()):
                page.send(state if page.whole else message)


PAGES: HassKey[OpenPages] = HassKey(f"{DOMAIN}_pages")
