"""Soll-Ist-Abgleich: did the lamps really do what IQLight told them?

Every command IQLight sends passes `TargetCheck.sending` first. It remembers for every
single lamp (also inside Hue zones and light groups) what it should show now. Once the
lamps have settled, and whenever one of them reports something new during the next
minutes, the real state is compared with it. A lamp that did not follow gets the same
command again.

Bridges make this harder than it sounds: they first report what the lamp *should* show
and correct that up to two minutes later, when they ask the lamp itself. So a lamp that
looked right at first may still turn out to be wrong. To never fight against people, a
later change only counts as "did not follow" when nobody else can have caused it:

- Any other service call for the lamp in Home Assistant (dashboard, voice, automation)
  ends the check for it at once.
- Lamps lose brightness and colour when they are switched on: they come on with the light
  they had when they were last on. Only this fall back gets the command again, and only
  once, because a lamp that is on follows. A lamp that was on before is left alone.
- Bridges notice this lamp by lamp. If a whole group goes back at once, or a lamp changes
  to anything else, on and off included, it was someone, e.g. in the Hue app.

WLED presets are checked the same way in preset_check.py.
"""

from __future__ import annotations

import colorsys
import logging
import time
from collections import deque
from collections.abc import Callable, Coroutine, Iterable
from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import HomeAssistant

from .activity_log import Action, async_switch, follow_up, record_failure
from .const import DOMAIN
from .group_members import group_members
from .preset_check import PresetCheck, PresetTarget
from .wled_devices import WLED_DEVICE_PREFIX, device_light, strip_of

_LOGGER = logging.getLogger(__name__)

# Lamps and bridges report their first new state this long after a fade at the latest.
SETTLE_SECONDS = 6.0
# Hue bridges may report a value from the middle of the fade and the final one up to 15 s
# later. A lamp that shows neither its old nor the wanted value gets that much time.
FADE_SECONDS = 16.0
# Brightness and colour arrive as separate reports, the lamps of a group one by one.
REPORT_SECONDS = 2.0
# Hue bridges ask every lamp for its real state about every two to three minutes.
WATCH_SECONDS = 240.0
MAX_TRIES = 3
# Commands sent again should not fade for minutes.
RETRY_TRANSITION = 1.0

MIRED_TOLERANCE = 15
XY_TOLERANCE = 0.03
RGB_TOLERANCE = 40
# How many earlier looks of a lamp are kept.
MAX_BEFORE = 5

_UNREACHABLE = ("unavailable", "unknown")
_TARGET_KEYS = ("area_id", "device_id", "floor_id", "label_id")
# Services with an `entity_id` that switch nothing.
_HARMLESS = {("homeassistant", "update_entity")}

CallLater = Callable[[float, Callable[[], Coroutine[Any, Any, None]]], Callable[[], None]]


@dataclass(frozen=True)
class Look:
    """What a lamp shows or should show. None = unknown or not part of the command."""

    on: bool
    brightness: int | None = None
    kelvin: int | None = None
    xy: tuple[float, float] | None = None
    rgb: tuple[float, float, float] | None = None
    rgbw: tuple[float, float, float, float] | None = None  # told or shown with its white channel
    # Only known for a real lamp:
    min_kelvin: int | None = None
    max_kelvin: int | None = None
    white: bool = False  # can show white by colour temperature
    dynamic: bool = False  # a scene keeps changing it


def _tuple(value: Any, size: int) -> tuple[Any, ...] | None:
    if isinstance(value, (list, tuple)) and len(value) == size:
        return tuple(value)
    return None


def look_of(state: Any) -> Look | None:
    """What the lamp shows right now, None if it cannot be reached."""
    if state is None or str(state.state) in _UNREACHABLE:
        return None
    if str(state.state) != "on":
        return Look(on=False)
    attrs = getattr(state, "attributes", None) or {}
    mode = attrs.get("color_mode")
    brightness = attrs.get("brightness")
    return Look(
        on=True,
        brightness=None if brightness is None else round(float(brightness)),
        kelvin=attrs.get("color_temp_kelvin") if mode in (None, "color_temp") else None,
        xy=_tuple(attrs.get("xy_color"), 2),
        rgb=_tuple(attrs.get("rgb_color"), 3),
        rgbw=_tuple(attrs.get("rgbw_color"), 4),
        min_kelvin=attrs.get("min_color_temp_kelvin"),
        max_kelvin=attrs.get("max_color_temp_kelvin"),
        white="color_temp" in (attrs.get("supported_color_modes") or ()),
        dynamic=str(attrs.get("dynamics") or "none").lower() not in ("none", "false"),
    )


def wanted_look(service: str, data: dict[str, Any]) -> Look:
    """What a lamp shows after this command, as far as the command says so."""
    if service == "turn_off":
        return Look(on=False)
    brightness = data.get("brightness")
    if brightness is None and data.get("brightness_pct") is not None:
        brightness = float(data["brightness_pct"]) * 255 / 100
    if brightness is not None and float(brightness) <= 0:
        return Look(on=False)  # Home Assistant switches the lamp off then
    if data.get("effect"):
        return Look(on=True)  # effects bring their own brightness and colours
    rgb = _tuple(data.get("rgb_color"), 3)
    if rgb is None and (hs := _tuple(data.get("hs_color"), 2)) is not None:
        rgb = tuple(255 * c for c in colorsys.hsv_to_rgb(hs[0] / 360, hs[1] / 100, 1))
    return Look(
        on=True,
        brightness=None if brightness is None else round(float(brightness)),
        kelvin=data.get("color_temp_kelvin"),
        xy=_tuple(data.get("xy_color"), 2),
        rgb=rgb,
        rgbw=_tuple(data.get("rgbw_color"), 4),
    )


def _same_kelvin(one: float, other: float) -> bool:
    return abs(1_000_000 / one - 1_000_000 / other) <= MIRED_TOLERANCE


def _same_channels(want: tuple[float, ...], shown: tuple[float, ...]) -> bool:
    # Compare the colour alone: lamps report dimmed colours differently.
    one, other = ([c * 255 / (max(color) or 255) for c in color] for color in (want, shown))
    return all(abs(a - b) <= RGB_TOLERANCE for a, b in zip(one, other, strict=True))


def _same_color(want: Look, shown: Look) -> bool | None:
    """None if the two cannot be compared."""
    if want.kelvin:
        kelvin = max(want.kelvin, shown.min_kelvin or want.kelvin)
        kelvin = min(kelvin, shown.max_kelvin or kelvin)
        if shown.kelvin:
            return _same_kelvin(kelvin, shown.kelvin)
        if want.xy is None:
            # A command for white, but the lamp shows a colour.
            return False if shown.white and shown.xy is not None else None
    if want.rgbw and shown.rgbw:
        return _same_channels(want.rgbw, shown.rgbw)
    if want.xy and shown.xy:
        return all(abs(a - b) <= XY_TOLERANCE for a, b in zip(want.xy, shown.xy, strict=True))
    if want.rgb and shown.rgb:
        return _same_channels(want.rgb, shown.rgb)
    return None


def _same_brightness(want: Look, shown: Look) -> bool | None:
    if want.brightness is None or shown.brightness is None:
        return None
    # A few steps are rounding. In dimmed light the eye notices less of a difference.
    return abs(want.brightness - shown.brightness) <= 4 + want.brightness // 25


def differences(want: Look, shown: Look) -> set[str]:
    """What the lamp shows differently: "on", "brightness" and/or "color"."""
    if want.on != shown.on:
        return {"on"}
    if not want.on:
        return set()
    out = set()
    if _same_brightness(want, shown) is False:
        out.add("brightness")
    if _same_color(want, shown) is False:
        out.add("color")
    return out


def _went_back(shown: Look, before: Iterable[Look], diff: set[str]) -> bool:
    """True if everything that differs is what the lamp showed before the command."""
    same = {"brightness": _same_brightness, "color": _same_color}
    return "on" not in diff and any(
        look.on and all(same[part](look, shown) for part in diff) for look in before
    )


def _on_its_way(target: Target, shown: Look, diff: set[str]) -> bool:
    """True if this may be a value from the middle of the fade."""
    return "on" not in diff and not _went_back(shown, [*target.reported, *target.before], diff)


def single_lamps(hass: HomeAssistant, entities: Iterable[str]) -> list[str]:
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


def scene_lamps(hass: HomeAssistant, scenes: Iterable[str]) -> list[str] | None:
    """Lamps of these scenes, None if one of them does not tell."""
    out: list[str] = []
    for scene in scenes:
        state = hass.states.get(scene)
        attrs = getattr(state, "attributes", None) or {}
        # Hue scenes only name their room or zone.
        members = group_members(state) or _hue_group(hass, attrs.get("group_name"))
        if not members:
            return None
        out.extend(single_lamps(hass, members))
    return list(dict.fromkeys(out))


def _hue_group(hass: HomeAssistant, name: Any) -> list[str]:
    async_all = getattr(hass.states, "async_all", None)
    if not isinstance(name, str) or not name.strip() or not callable(async_all):
        return []
    wanted = name.strip().lower()
    for state in async_all():
        attrs = getattr(state, "attributes", None) or {}
        if (
            attrs.get("is_hue_group")
            and str(attrs.get("friendly_name") or "").strip().lower() == wanted
        ):
            return [state.entity_id]
    return []


def _describe(look: Look, diff: set[str]) -> str:
    if "on" in diff:
        return "an" if look.on else "aus"
    parts = []
    if "brightness" in diff and look.brightness is not None:
        parts.append(f"{max(1, round(look.brightness * 100 / 255))} %")
    if "color" in diff:
        parts.append(f"{round(look.kelvin)} K" if look.kelvin else "Farbe")
    return ", ".join(parts)


@dataclass(eq=False)
class Target:
    """What one lamp should show since the last command for it."""

    entity_id: str
    want: Look | None  # None: a scene, only known once the lamps have settled
    before: list[Look]  # what it showed earlier and may fall back to
    # False if it was off and nobody knows what it showed when it was last on.
    before_known: bool
    # It was off (or not reachable), so it may have come on with its old light.
    fresh: bool
    # Wrong values it has reported since the command, often what it showed earlier.
    reported: list[Look] = field(default_factory=list)
    seen: bool = False  # it has shown the wanted state since the command
    settled: bool = False  # and still did when it was compared
    tries: int = 0
    last_try: Look | None = None  # what it showed when the command was sent again


@dataclass(eq=False)
class Command:
    """One service call of IQLight and the lamps it still stands for."""

    domain: str
    service: str
    data: dict[str, Any]
    origin: Action | None
    targets: dict[str, Target]
    settle_at: float = 0.0
    faded_at: float = 0.0
    until: float = 0.0
    complete: bool = True  # False: someone else decides about one of the lamps by now
    cancel: Callable[[], None] | None = field(default=None, repr=False)

    @property
    def is_scene(self) -> bool:
        return self.domain == "scene"

    @property
    def from_mode(self) -> bool:
        return self.origin is not None and self.origin.source == "mode"


class TargetCheck:
    """Compares what IQLight wanted with what the lamps show, and repeats what got lost."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        new_context: Callable[[], Any],
        now: Callable[[], float] = time.time,
        call_later: CallLater,
        on_note: Callable[[str, str], None] | None = None,
        area_of: Callable[[str], str | None] | None = None,
    ) -> None:
        self.hass = hass
        self._new_context = new_context
        self._now = now
        self._call_later = call_later
        self._on_note = on_note or (lambda _room_id, _text: None)
        self._area_of = area_of or (lambda _entity_id: None)
        self._commands: dict[str, Command] = {}  # lamp -> the last command for it
        # Lamp that went off -> what it may come back with, and whether that is certain.
        self._last_on: dict[str, tuple[list[Look], bool]] = {}
        self._own_contexts: deque[str] = deque(maxlen=500)
        # Lamp -> (wanted, shown) for lamps that answer with their own values, e.g. because
        # they cannot dim that low. Asking again would not change that.
        self._accepted: dict[str, deque[tuple[Look, Look]]] = {}
        self.presets = PresetCheck(
            hass,
            now=now,
            call_later=call_later,
            retry=self._retry_preset,
            settle=SETTLE_SECONDS,
            report=REPORT_SECONDS,
            watch=WATCH_SECONDS,
            tries=MAX_TRIES,
        )

    # ----------------------------------------------------------------- commands
    def sending(
        self, domain: str, service: str, data: dict[str, Any], origin: Action | None
    ) -> Any:
        """IQLight is about to call this service. Returns the context to call it with."""
        ids = entity_ids(data)
        want: Look | None = None
        lamps: list[str] = []
        if domain in ("light", "switch") and service in ("turn_on", "turn_off"):
            lamps = self.lamps(ids)
            want = wanted_look(service, data)
        elif domain == "scene" and service == "turn_on":
            lamps = self._scene_lamps(ids) or []
        # A strip follows the last command, no matter whether it was a preset or a light.
        strips = {strip_of(self.hass, eid) for eid in [*ids, *lamps]}
        self.presets.release(strips)
        if domain == "select" and service == "select_option":
            self._release_strips(strips)
            for eid in ids:
                self.presets.sending(eid, data, origin)
        if lamps:
            rest = {key: value for key, value in data.items() if key != "entity_id"}
            if domain == "scene":
                rest["entity_id"] = data["entity_id"]
            self._start(
                Command(
                    domain,
                    service,
                    rest,
                    origin,
                    {eid: self._new_target(eid, want) for eid in lamps},
                )
            )
        return self._own_context()

    def _release_strips(self, strips: set[str | None]) -> None:
        """Somebody else decides about these WLED devices, by a preset or a light."""
        if strips := strips - {None}:
            self.presets.release(strips)
            for eid in [eid for eid in self._commands if strip_of(self.hass, eid) in strips]:
                self._release(eid)

    def is_own(self, context: Any) -> bool:
        """Did IQLight call this service itself?"""
        return getattr(context, "id", None) in self._own_contexts

    def _own_context(self) -> Any:
        context = self._new_context()
        self._own_contexts.append(context.id)
        return context

    def _new_target(self, entity_id: str, want: Look | None) -> Target:
        look = look_of(self.hass.states.get(entity_id))
        if look is not None and look.on:
            before, known, fresh = [look], True, False
        else:
            (before, known), fresh = self._last_on.get(entity_id, ([], False)), True
        if (command := self._commands.get(entity_id)) is not None:
            # The last command may have got lost too: the lamp still shows older values.
            last = command.targets[entity_id]
            before = [*before, *last.reported, *last.before]
            known = known and last.before_known
            fresh = fresh or last.fresh
        return Target(entity_id, want, list(dict.fromkeys(before))[:MAX_BEFORE], known, fresh)

    def _start(self, command: Command) -> None:
        for eid in command.targets:
            self._release(eid)
            self._commands[eid] = command
        self._settle(command)

    def _settle(self, command: Command) -> None:
        now = self._now()
        fade = float(command.data.get("transition") or 0)
        command.faded_at = now + fade + FADE_SECONDS
        # A scene does not tell its values, so its lamps have to be done with the fade.
        command.settle_at = command.faded_at if command.is_scene else now + fade + SETTLE_SECONDS
        command.until = command.settle_at + WATCH_SECONDS
        self._arm(command, command.settle_at - now)

    def _arm(self, command: Command, delay: float) -> None:
        if command.cancel is not None:
            command.cancel()
        command.cancel = self._call_later(max(0.0, delay), lambda: self._compare(command))

    def _release(self, entity_id: str) -> None:
        """Someone else (or a newer command) decides about this lamp from now on."""
        command = self._commands.pop(entity_id, None)
        if command is None:
            return
        command.targets.pop(entity_id, None)
        command.complete = False
        if not command.targets and command.cancel is not None:
            command.cancel()
            command.cancel = None

    def release(self, entities: Iterable[str] | None = None) -> None:
        """Stop checking these lamps (default: all)."""
        self.presets.release(
            None if entities is None else {strip_of(self.hass, eid) for eid in entities}
        )
        for eid in list(self._commands) if entities is None else self.lamps(entities):
            self._release(eid)

    def release_mode_commands(self) -> None:
        """A mode switch or manual whole-house command ends checks for the old mode."""
        for eid, command in list(self._commands.items()):
            if command.from_mode:
                self._release(eid)
        self.presets.release_mode_commands()

    # ------------------------------------------------------------------- lookup
    def lamps(self, entities: Iterable[str]) -> list[str]:
        return single_lamps(self.hass, entities)

    def _scene_lamps(self, scenes: Iterable[str]) -> list[str] | None:
        return scene_lamps(self.hass, scenes)

    def _name(self, entity_id: str) -> str:
        attrs = getattr(self.hass.states.get(entity_id), "attributes", None) or {}
        return str(attrs.get("friendly_name") or entity_id).strip()

    # ------------------------------------------------------------------- events
    def wants_state(self, entity_id: str, old: Any, new: Any) -> bool:
        """Cheap filter for the state changes of the whole house."""
        return entity_id in self._commands or entity_id in self.presets or (
            entity_id.startswith("light.")
            and getattr(old, "state", None) == "on"
            and getattr(new, "state", None) == "off"
        )

    def state_changed(self, entity_id: str, old: Any, new: Any) -> None:
        self.presets.state_changed(entity_id)
        look, last = look_of(new), look_of(old)
        command = self._commands.get(entity_id)
        target = command.targets.get(entity_id) if command is not None else None
        if last is not None and last.on and look is not None and not look.on:
            older = [*target.reported, *target.before] if target is not None else []
            self._last_on[entity_id] = (
                list(dict.fromkeys([last, *older]))[:MAX_BEFORE],
                target is None or target.before_known,
            )
        if command is None or target is None or look is None:
            return
        if target.want is not None:
            if not differences(target.want, look):
                target.seen = True
            elif not target.seen and look.on and last is not None and not last.on:
                # Many lamps first report what they showed when they were last on.
                target.reported.append(look)
        # A lamp that reports all the time must not put the end of the check off for ever.
        if command.settle_at <= self._now() < command.until:
            self._arm(command, REPORT_SECONDS)

    def service_called(self, domain: str, service: str, data: dict[str, Any], context: Any) -> None:
        """Any service call in Home Assistant. Others may switch our lamps as they like."""
        if (
            not (self._commands or self.presets)
            or self.is_own(context)
            or domain == DOMAIN
            or (domain, service) in _HARMLESS
        ):
            return
        ids = entity_ids(data)
        if "all" in ids:
            self.release()
            return
        scenes = [eid for eid in ids if eid.startswith("scene.")]
        if scenes:
            members = self._scene_lamps(scenes)
            self.release(members)  # None: this scene could switch any lamp
        devices = [WLED_DEVICE_PREFIX + device for device in _as_list(data.get("device_id"))]
        self._release_strips({*devices, *(strip_of(self.hass, eid) for eid in ids)})
        lamps = set(self.lamps(ids))
        if domain == "select" and any(data.get(key) for key in _TARGET_KEYS):
            self.presets.release()
        if any(data.get(key) for key in _TARGET_KEYS) and domain in (
            "light", "switch", "scene", "homeassistant",
        ):
            self.presets.release()
            areas = set(_as_list(data.get("area_id")))
            if any(data.get(key) for key in _TARGET_KEYS if key != "area_id"):
                self.release()  # devices, floors and labels: better too many than too few
                return
            lamps.update(eid for eid in self._commands if self._area_of(eid) in (None, *areas))
        for eid in list(self._commands):
            attrs = getattr(self.hass.states.get(eid), "attributes", None) or {}
            # The two white channels behind a Kombi-Leuchte belong to it.
            if eid in lamps or lamps & {attrs.get("warm_entity_id"), attrs.get("cold_entity_id")}:
                self._release(eid)

    async def _retry_preset(self, target: PresetTarget, shown: str, again: bool) -> None:
        """The strip did not load its preset: once more, or tell that it does not react."""
        name = self._name(device_light(self.hass, target.strip) or target.data["entity_id"])
        showing = "kein Preset" if shown == "unknown" else f"Preset {shown}"
        text = (
            f"Abgleich: {name} zeigt {showing} statt Preset {target.option} → "
            f"{'erneut gesendet' if again else 'reagiert nicht'}"
        )
        _LOGGER.info("IQLight %s", text)
        with follow_up(target.origin) as action:
            if action is not None:
                action.note(text)
                if action.room_id:
                    self._on_note(action.room_id, text)
            if again:
                await self._retry("select", "select_option", target.data)
            else:
                record_failure(target.data["entity_id"], "reagiert nicht")

    # --------------------------------------------------------------- comparison
    async def _compare(self, command: Command) -> None:
        command.cancel = None
        if self._now() >= command.until:
            for eid in list(command.targets):
                self._release(eid)
            return
        again: dict[str, tuple[Target, Look, set[str]]] = {}
        failed: dict[str, tuple[Target, Look, set[str]]] = {}
        fading = False
        for eid, target in list(command.targets.items()):
            look = look_of(self.hass.states.get(eid))
            if look is None:
                continue  # not reachable: compared as soon as it reports again
            if target.want is None:
                self._learn(target, look)
                continue
            diff = differences(target.want, look)
            if not diff:
                target.seen = target.settled = True
            elif self._now() < command.faded_at and _on_its_way(target, look, diff):
                fading = True
            elif not self._missed(command, target, look, diff):
                self._release(eid)
            elif target.tries >= MAX_TRIES:
                failed[eid] = (target, look, diff)
            else:
                again[eid] = (target, look, diff)
        everyone = len(again) > 1 and len(again) == len(command.targets)
        if (everyone and all(target.settled for target, _look, _diff in again.values())) or (
            # Somebody has changed a lamp since: the scene would overwrite it.
            command.is_scene and not command.from_mode and not command.complete
        ):
            for eid in again:
                self._release(eid)
            again = {}
        for eid in failed:
            self._release(eid)
        if not command.targets:
            if failed:
                await self._report(command, again, failed)
            return
        if again:
            for target, look, _diff in again.values():
                target.tries += 1
                target.last_try = look
                target.seen = target.settled = False
                if look.on and look not in target.reported:
                    target.reported.append(look)
            if command.data.get("transition"):
                command.data["transition"] = min(command.data["transition"], RETRY_TRANSITION)
            self._settle(command)
        else:
            self._arm(command, (command.faded_at if fading else command.until) - self._now())
        if again or failed:
            await self._report(command, again, failed)

    def _learn(self, target: Target, look: Look) -> None:
        """A scene does not tell its values: they are what the lamps show afterwards."""
        if look.dynamic or not target.before or not differences(target.before[0], look):
            # Nothing it could fall back to visibly, so there is nothing to compare.
            command = self._commands.pop(target.entity_id)
            del command.targets[target.entity_id]
            return
        target.want = look
        target.seen = target.settled = True

    def _missed(self, command: Command, target: Target, look: Look, diff: set[str]) -> bool:
        """True if the command did not reach the lamp, False if someone else changed it."""
        if target.seen or command.is_scene:
            return (
                target.fresh
                and not target.tries
                and "on" not in diff
                and (
                    _went_back(look, [*target.reported, *target.before], diff)
                    or not (command.is_scene or target.before_known)
                )
            )
        if "on" in diff:
            return True
        accepted = self._accepted.setdefault(target.entity_id, deque(maxlen=10))
        if any(
            not differences(want, target.want) and not differences(shown, look)
            for want, shown in accepted
        ):
            return False
        if (
            target.tries
            and not differences(target.last_try, look)
            and not _went_back(look, target.before, diff)
        ):
            # It answered, just not with our value: that is the best it can do.
            accepted.append((target.want, look))
            return False
        return True

    async def _report(
        self,
        command: Command,
        again: dict[str, tuple[Target, Look, set[str]]],
        failed: dict[str, tuple[Target, Look, set[str]]],
    ) -> None:
        """Send the command once more and write both into the Protokoll."""
        with follow_up(command.origin) as action:
            for lamps, result in ((again, "erneut gesendet"), (failed, "reagiert nicht")):
                for eid, (target, look, diff) in lamps.items():
                    text = (
                        f"Abgleich: {self._name(eid)} zeigt {_describe(look, diff)} "
                        f"statt {_describe(target.want, diff)} → {result}"
                    )
                    _LOGGER.info("IQLight %s", text)
                    if action is not None:
                        action.note(text)
                        if action.room_id:
                            self._on_note(action.room_id, text)
            for eid in failed:
                record_failure(eid, "reagiert nicht")
            if not again:
                return
            if command.is_scene and command.from_mode:
                # Restore only the part of the learned scene that the lamp lost.
                # Recalling the scene would also change its other members.
                for eid, (target, _look, diff) in again.items():
                    if self._commands.get(eid) is command and target.want is not None:
                        await self._restore_scene_lamp(eid, target.want, diff)
                return
            data = dict(command.data)
            if not command.is_scene:
                data["entity_id"] = list(again)
            await self._retry(command.domain, command.service, data)

    async def _restore_scene_lamp(self, eid: str, want: Look, diff: set[str]) -> None:
        data: dict[str, Any] = {"entity_id": eid}
        if "brightness" in diff and want.brightness is not None:
            data["brightness"] = want.brightness
        if "color" in diff:
            if want.kelvin is not None:
                data["color_temp_kelvin"] = want.kelvin
            elif want.rgbw is not None:
                data["rgbw_color"] = list(want.rgbw)
            elif want.xy is not None:
                data["xy_color"] = list(want.xy)
            elif want.rgb is not None:
                data["rgb_color"] = list(want.rgb)
        if len(data) > 1:
            await self._retry("light", "turn_on", data)

    async def _retry(self, domain: str, service: str, data: dict[str, Any]) -> None:
        try:
            await async_switch(self.hass, domain, service, data, context=self._own_context())
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("IQLight Abgleich fehlgeschlagen: %s", err)


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return [str(part) for part in value] if isinstance(value, (list, tuple, set)) else []


def entity_ids(data: dict[str, Any]) -> list[str]:
    return _as_list((data or {}).get("entity_id"))
