"""Did a WLED strip really load its preset? The Soll-Ist-Abgleich for presets.

A preset does not tell its brightness or colours, but the strip reports which one it
shows. Once it has reported the wanted one the check is over: whatever it shows later was
someone else, e.g. an automation that turns it into a progress bar. The same is true if it
shows any other preset or light than before the command. Only a strip on which nothing has
happened gets the command again.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine, Iterable
from dataclasses import dataclass, field
from typing import Any

from .activity_log import Action
from .wled_devices import device_light, device_preset, strip_of


@dataclass(eq=False)
class PresetTarget:
    """What one strip should load, and what it showed before."""

    strip: str
    data: dict[str, Any]
    origin: Action | None
    before: str
    light: tuple[str, dict[str, Any]] | None
    until: float
    settle_at: float
    tries: int = 0
    cancel: Callable[[], None] | None = field(default=None, repr=False)

    @property
    def option(self) -> str:
        return str(self.data["option"])


class PresetCheck:
    """Part of `TargetCheck`, which also knows who else switches the strip."""

    def __init__(
        self,
        hass: Any,
        *,
        now: Callable[[], float],
        call_later: Callable[..., Callable[[], None]],
        retry: Callable[[PresetTarget, str, bool], Coroutine[Any, Any, None]],
        settle: float,
        report: float,
        watch: float,
        tries: int,
    ) -> None:
        self.hass = hass
        self._now = now
        self._call_later = call_later
        self._retry = retry
        self._settle, self._report, self._watch, self._tries = settle, report, watch, tries
        self._targets: dict[str, PresetTarget] = {}  # selector -> the last preset sent

    def __contains__(self, selector: str) -> bool:
        return selector in self._targets

    def __bool__(self) -> bool:
        return bool(self._targets)

    def sending(self, selector: str, data: dict[str, Any], origin: Action | None) -> None:
        """IQLight is about to choose this preset."""
        self._drop(selector)
        strip = strip_of(self.hass, selector)
        if strip is None or device_preset(self.hass, strip) != selector or not data.get("option"):
            return
        now = self._now()
        settle_at = now + self._settle
        target = self._targets[selector] = PresetTarget(
            strip,
            {**data, "entity_id": selector},
            origin,
            self._shown(selector) or "unknown",
            self._light(strip),
            until=settle_at + self._watch,
            settle_at=settle_at,
        )
        self._arm(selector, target, self._settle)

    def release(self, strips: Iterable[str | None] | None = None) -> None:
        """Somebody else decides about these strips from now on (default: all)."""
        wanted = None if strips is None else set(strips)
        for selector, target in list(self._targets.items()):
            if wanted is None or target.strip in wanted:
                self._drop(selector)

    def release_mode_commands(self) -> None:
        """The mode that wanted these presets is over."""
        for selector, target in list(self._targets.items()):
            if target.origin is not None and target.origin.source == "mode":
                self._drop(selector)

    def state_changed(self, selector: str) -> None:
        target = self._targets.get(selector)
        if target is None:
            return
        if self._shown(selector) == target.option:
            self._drop(selector)
        elif target.settle_at <= self._now() < target.until:
            self._arm(selector, target, self._report)

    # ------------------------------------------------------------------ details
    def _arm(self, selector: str, target: PresetTarget, delay: float) -> None:
        if target.cancel is not None:
            target.cancel()
        target.cancel = self._call_later(max(0.0, delay), lambda: self._compare(selector, target))

    def _drop(self, selector: str) -> None:
        target = self._targets.pop(selector, None)
        if target is not None and target.cancel is not None:
            target.cancel()

    def _shown(self, selector: str) -> str | None:
        """The preset the strip shows ("unknown": none), None if it cannot be reached."""
        state = self.hass.states.get(selector)
        return None if state is None or state.state == "unavailable" else str(state.state)

    def _light(self, strip: str) -> tuple[str, dict[str, Any]] | None:
        state = self.hass.states.get(device_light(self.hass, strip) or "")
        if state is None or state.state not in ("on", "off"):
            return None
        return str(state.state), dict(getattr(state, "attributes", None) or {})

    async def _compare(self, selector: str, target: PresetTarget) -> None:
        target.cancel = None
        if self._targets.get(selector) is not target:
            return
        now, shown = self._now(), self._shown(selector)
        if now >= target.until:
            self._drop(selector)
        elif shown is None:
            self._arm(selector, target, target.until - now)  # or as soon as it is back
        elif shown not in (target.before, "unknown") or shown == target.option:
            self._drop(selector)
        elif target.light is not None and self._light(target.strip) not in (None, target.light):
            self._drop(selector)  # not every preset reports itself, but the light is another
        elif target.tries >= self._tries:
            self._drop(selector)
            if shown != "unknown":
                await self._retry(target, shown, False)
        else:
            target.tries += 1
            target.settle_at = now + self._settle
            target.until = target.settle_at + self._watch
            self._arm(selector, target, self._settle)
            await self._retry(target, shown, True)
