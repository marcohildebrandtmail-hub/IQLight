"""Gerätelicht: lamps that are bright while a device is running or its door is open.

It goes before everything else IQLight does in a room (Grundlicht, motion, wall switches,
a new mode), but only for its own lamps. Like every light of IQLight it is switched once
and checked by target_check.py. What others do with the lamp afterwards stays, e.g. the Hue
app or an automation. The rooms do not have to know about it:

- Every command of IQLight passes `DeviceLightControl.route`. What it says about a held
  lamp is only remembered, all other lamps get it as always. A light group or Hue room is
  taken apart for this, a scene is run and the held lamps get their light again right away.
- `RoomView` shows a held lamp the way it would look without the device. So a wall switch
  still toggles the other lamps, and motion does not take the oven light for room light.

Once the last device that needs a lamp is finished, the lamp shows what the room wanted
last, or what it showed before, or it goes off. „Alle Leuchten“ aus ends every Gerätelicht.
So does whoever switches such a lamp off outside IQLight, but only for this lamp: from then
on it is a normal lamp of the room. Both hold until the device has been off once.

A WLED strip can load a preset instead. It is held as a whole (`Hold.strip`), because
presets add and remove segments and with them lamps in Home Assistant. Until the device is
finished IQLight does not touch it again, also if it goes off: an automation may use it as
a progress bar.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from .activity_log import async_switch, current_action
from .engine import service_for
from .group_members import group_members
from .models import ProfileItem
from .room_models import DeviceLight, DeviceTrigger, Room
from .snapshot import _state_to_item
from .target_check import (
    differences,
    entity_ids,
    look_of,
    scene_lamps,
    single_lamps,
    wanted_look,
)
from .wled_devices import (
    WLED_DEVICE_PREFIX,
    device_light,
    device_preset,
    expand_targets,
    strip_of,
    target_preset,
)

if TYPE_CHECKING:
    from .delivery import SmartDelivery
    from .room_engine import RoomEngine

_LOGGER = logging.getLogger(__name__)

# Lamps report their new state this long after a command at the latest.
SETTLE_SECONDS = 10.0
# Entities may still be missing while Home Assistant starts.
BOOT_SECONDS = 120.0
# A device that cannot be reached for this long counts as finished. A finished light waits
# this long for a lamp that cannot be reached.
GONE_SECONDS = 600.0
# A scene of the room that does not tell its lamps: look at the held ones after this time.
RECHECK_SECONDS = 3.0
BACK_TRANSITION = 1.0
TEST_SECONDS = 10.0

_UNREACHABLE = ("unavailable", "unknown")
# Services of these domains can change a lamp.
_SWITCHING = ("light", "switch", "select", "scene", "homeassistant")
_COLOURS = (
    "color_temp_kelvin", "rgb_color", "rgbw_color", "rgbww_color", "hs_color", "xy_color",
)
# Attributes of a lamp that say how it looks right now.
_LOOK = ("brightness", "color_mode", "effect", *_COLOURS)

RunKey = tuple[str, str]
Call = tuple[str, str, dict[str, Any]]


def _is_on(state: Any) -> bool:
    return state is not None and str(state.state) == "on"


def _reachable(state: Any) -> bool:
    return state is not None and str(state.state) not in _UNREACHABLE


def _gone(state: Any) -> bool:
    """Like "not reachable", but `unknown` only says that a strip shows no preset."""
    return state is None or str(state.state) == "unavailable"


def _off(lamp: str) -> ProfileItem:
    return ProfileItem(entity_id=lamp, state="off")


def _is_preset(item: ProfileItem) -> bool:
    return item.domain == "select" and item.state != "off"


class SeenState:
    """The state of a lamp or light group as it would be without the device."""

    def __init__(self, real: Any, item_state: str, attributes: dict[str, Any]) -> None:
        self._real = real
        self.state = item_state
        self.attributes = attributes

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class _SeenStates:
    def __init__(self, hass: Any, devices: DeviceLightControl) -> None:
        self._hass = hass
        self._devices = devices

    def get(self, entity_id: str) -> Any:
        return self._devices.seen(entity_id, self._hass.states.get(entity_id))

    def __getattr__(self, name: str) -> Any:
        found = getattr(self._hass.states, name)
        if name != "async_all":
            return found
        return lambda *args: [self._devices.seen(s.entity_id, s) for s in found(*args)]


class RoomView:
    """Home Assistant as the rooms see it: held lamps show what the room wants of them."""

    def __init__(self, hass: Any, devices: DeviceLightControl) -> None:
        self._hass = hass
        self.states = _SeenStates(hass, devices)
        self.device_lights = devices  # `async_switch` asks it before it sends anything

    def __getattr__(self, name: str) -> Any:
        return getattr(self._hass, name)


@dataclass
class DeviceRun:
    """One device that needs its light right now."""

    key: RunKey  # room and rule
    rule: DeviceLight
    since: float
    trigger: str | None = None
    until: float | None = None  # the device is finished, the light stays on until then
    # Lamps someone has switched off meanwhile.
    let_go: set[str] = field(default_factory=set)
    test: bool = False
    resumed: bool = False  # the device was already running when IQLight started
    cut: bool = False  # ended by the rules while the device goes on

    @property
    def name(self) -> str:
        return self.rule.name or "Gerät"


@dataclass
class Hold:
    """A lamp that shows a Gerätelicht."""

    run: RunKey  # the device that decides how it looks
    shown: ProfileItem
    before: ProfileItem  # what it showed when the first device came
    room: ProfileItem | None = None  # what the room has wanted of it since then
    after: str = "room"
    sent_at: float = 0.0
    taken: bool = False  # it has shown the light of the device, so it is left alone
    over_at: float | None = None  # finished, but the lamp could not be reached
    strip: str | None = None  # the WLED device that shows a preset
    resume: ProfileItem | None = None  # what the strip showed before a scene of the room
    # It was lit already when IQLight found the device running: `before` is no real light.
    unsure: bool = False

    @property
    def wanted(self) -> ProfileItem:
        return self.room or self.before

    @property
    def next(self) -> ProfileItem:
        """What it shows when the device is finished."""
        if self.after == "off" or (self.unsure and self.room is None):
            return _off(self.before.entity_id)
        return self.before if self.after == "before" and not self.unsure else self.wanted


@dataclass
class Route:
    """What becomes of a command that would have reached a held lamp."""

    calls: list[Call]
    again: list[str] = field(default_factory=list)  # held lamps a scene has overwritten
    kept: list[str] = field(default_factory=list)


def _same_values(items: Iterable[ProfileItem]) -> bool:
    return len({(i.brightness, i.color_temp_kelvin) for i in items}) == 1


class DeviceLightControl:
    """Decides which lamps a device needs; the engine asks it, `async_switch` obeys it."""

    def __init__(self, engine: RoomEngine, hass: Any, delivery: SmartDelivery) -> None:
        self.engine = engine
        self.hass = hass  # the real one
        self.view = RoomView(hass, self)
        # The rooms' delivery sees the lamps like the rooms, this one as they are.
        self.delivery = delivery.beside(hass)
        self.runs: dict[RunKey, DeviceRun] = {}
        self.holds: dict[str, Hold] = {}
        # Devices that are still running, but must be off once before they get light again.
        self.blocked: dict[str, tuple[str, DeviceLight]] = {}
        # The last light of a lamp without the device. Lamps remember their brightness and
        # colour: a plain "on" would only bring back the light of the device ...
        self.looks: dict[str, ProfileItem] = {}
        # ... in these lamps, with that light.
        self.stale: dict[str, ProfileItem] = {}
        self.on_changed: Callable[[], None] = lambda: None
        self.started_at = engine._now()
        # Lamp -> last command of IQLight: the lamp may not have reported it yet.
        self._recent: dict[str, tuple[float, ProfileItem]] = {}
        # Power triggers that are on: between the two limits nothing changes.
        self._level: dict[str, bool] = {}
        self._gone: dict[str, float] = {}
        # The lamps of all devices.
        self._watched: set[str] = set()
        # Devices that may have been running before IQLight started.
        self._running_before: set[str] | None = None
        # Went off with their device („Ausschalten“), until somebody wants light again.
        self._dark: set[str] = set()
        self._cancel: Callable[[], None] | None = None

    # ----------------------------------------------------------------- storage
    def dump(self) -> dict[str, Any]:
        """Kept over a restart, so that a lamp still finds back afterwards."""
        return {
            "runs": [
                {
                    "room": run.key[0],
                    "rule": run.rule.to_dict(),
                    "since": run.since,
                    "trigger": run.trigger,
                    "until": run.until,
                    "let_go": sorted(run.let_go),
                }
                for run in self.runs.values()
                if not run.test
            ],
            "holds": {
                lamp: {
                    "run": list(hold.run),
                    "shown": hold.shown.to_dict(),
                    "before": hold.before.to_dict(),
                    "room": hold.room.to_dict() if hold.room else None,
                    "after": hold.after,
                    "taken": hold.taken,
                    "strip": hold.strip,
                    "unsure": hold.unsure,
                }
                for lamp, hold in self.holds.items()
            },
            "blocked": [
                {"room": room_id, "rule": rule.to_dict()}
                for room_id, rule in self.blocked.values()
            ],
            "looks": {lamp: item.to_dict() for lamp, item in self.looks.items()},
            "stale": {lamp: item.to_dict() for lamp, item in self.stale.items()},
        }

    def load(self, data: Any) -> None:
        """An unreadable file must never stop IQLight."""
        if not isinstance(data, dict):
            return
        try:
            self._load(data)
        except (AttributeError, KeyError, TypeError, ValueError) as err:
            _LOGGER.warning("IQLight Gerätelicht konnte nicht gelesen werden: %s", err)
            self.runs.clear()
            self.holds.clear()

    def _load(self, data: dict[str, Any]) -> None:
        for raw in data.get("runs") or []:
            if (rule := DeviceLight.from_dict(raw["rule"])) is None:
                continue
            run = DeviceRun(
                key=(str(raw["room"]), rule.id),
                rule=rule,
                since=float(raw["since"]),
                trigger=raw.get("trigger"),
                until=None if raw.get("until") is None else float(raw["until"]),
                let_go=set(raw.get("let_go") or []),
            )
            self.runs[run.key] = run
            if run.until is None:
                self._level.update((_signature(t), True) for t in rule.triggers)
        for raw in data.get("blocked") or []:
            if (rule := DeviceLight.from_dict(raw["rule"])) is not None:
                self.blocked[_block_key(raw["room"], rule)] = (str(raw["room"]), rule)
                self._level.update((_signature(t), True) for t in rule.triggers)
        for lamp, raw in (data.get("holds") or {}).items():
            room_id, rule_id = raw["run"]
            self.holds[lamp] = Hold(
                run=(str(room_id), str(rule_id)),
                shown=ProfileItem.from_dict(raw["shown"]),
                before=ProfileItem.from_dict(raw["before"]),
                room=ProfileItem.from_dict(raw["room"]) if raw.get("room") else None,
                after=str(raw.get("after") or "room"),
                taken=bool(raw.get("taken", True)),
                strip=raw.get("strip"),
                unsure=bool(raw.get("unsure")),
            )
        for name in ("looks", "stale"):
            getattr(self, name).update(
                (lamp, ProfileItem.from_dict(raw)) for lamp, raw in (data.get(name) or {}).items()
            )

    def rename(self, old: str, new: str) -> None:
        """A lamp got a new ID in Home Assistant."""
        for lamps in (self.holds, self.looks, self.stale):
            if old in lamps:
                lamps[new] = lamps.pop(old)
        if hold := self.holds.get(new):
            for name in ("shown", "before", "room"):
                item = getattr(hold, name)
                if item is not None and item.entity_id == old:
                    setattr(hold, name, replace(item, entity_id=new))
        self.on_changed()

    # ------------------------------------------------------------ held strips
    def _key(self, entity_id: str) -> str:
        """The name in `holds`: a strip with a preset has one for all its entities."""
        if entity_id in self.holds or all(hold.strip is None for hold in self.holds.values()):
            return entity_id
        if (strip := strip_of(self.hass, entity_id)) is None:
            return entity_id
        held = (lamp for lamp, hold in self.holds.items() if hold.strip == strip)
        return next(held, entity_id)

    def _entity(self, lamp: str, hold: Hold | None = None) -> str:
        """The light entity that switches this held lamp right now."""
        hold = hold or self.holds.get(lamp)
        found = device_light(self.hass, hold.strip) if hold and hold.strip else None
        return found or lamp

    def _state(self, lamp: str) -> Any:
        """What this held lamp really shows."""
        return self.hass.states.get(self._entity(lamp))

    # ---------------------------------------------------- what the rooms see
    def seen(self, entity_id: str, state: Any) -> Any:
        """`state`, or what it would be if no device held this lamp (or a part of it)."""
        if not self.holds or not entity_id.startswith(("light.", "switch.", "select.")):
            return state
        hold = self.holds.get(self._key(entity_id))
        if entity_id.startswith("select."):
            if hold is None or _gone(state):
                return state
            mine = hold.wanted.entity_id == entity_id
            return SeenState(state, hold.wanted.option if mine else "unknown", state.attributes)
        if not _reachable(state):
            return state
        if hold is not None:
            return self._without_device(state, hold.wanted)
        if not (getattr(state, "attributes", None) or {}).get("entity_id"):
            return state
        lamps = single_lamps(self.hass, [entity_id])
        if self.holds.keys().isdisjoint(map(self._key, lamps)):
            return state
        shown = [(eid, self.seen(eid, self.hass.states.get(eid))) for eid in lamps]
        lit = [(eid, st) for eid, st in shown if _is_on(st)]
        attrs = {k: v for k, v in state.attributes.items() if k not in _LOOK}
        if not lit:
            return SeenState(state, "off", attrs)
        levels = [b for _eid, st in lit if (b := st.attributes.get("brightness")) is not None]
        if levels:
            attrs["brightness"] = round(sum(levels) / len(levels))
        # The colour of a lamp that really shows it.
        _eid, sample = min(lit, key=lambda pair: self._key(pair[0]) in self.holds)
        attrs.update(
            (key, sample.attributes[key])
            for key in ("color_mode", *_COLOURS)
            if key in sample.attributes
        )
        return SeenState(state, "on", attrs)

    @staticmethod
    def _without_device(state: Any, item: ProfileItem) -> SeenState:
        attrs = {k: v for k, v in state.attributes.items() if k not in _LOOK}
        if item.state == "off":
            return SeenState(state, "off", attrs)
        if item.domain == "light":
            if item.brightness is not None:
                attrs["brightness"] = item.brightness
            for key in _COLOURS:
                if (value := getattr(item, key)) is not None:
                    attrs[key] = value
                    attrs["color_mode"] = (
                        "color_temp"
                        if key == "color_temp_kelvin"
                        else key.removesuffix("_color")
                    )
        return SeenState(state, "on", attrs)

    # ------------------------------------------------- commands of the rooms
    def route(self, domain: str, service: str, data: dict[str, Any]) -> Route | None:
        """IQLight is about to call this service. None: as it is."""
        if domain == "scene" and service == "turn_on":
            return self._route_scene(data)
        if domain == "select" and service == "select_option":
            return self._route_preset(data)
        if domain not in ("light", "switch") or service not in ("turn_on", "turn_off"):
            return None
        now, on, dark = self.engine._now(), service == "turn_on", False
        rest: list[str] = []
        kept: list[str] = []
        own: list[ProfileItem] = []  # they would come on with the light of the device
        for eid in entity_ids(data):
            lamps = single_lamps(self.hass, [eid]) or [eid]
            others = []
            for lamp in lamps:
                item = self._item_of(lamp, on, data)
                if (hold := self.holds.get(key := self._key(lamp))) is not None:
                    hold.room = self._complete(lamp, item)
                    self.remember(lamp, hold.room)
                    kept.append(key)
                    continue
                if on and self._stays_dark(lamp):
                    dark = True
                    continue
                if on and lamp in self.stale:
                    full = self._complete(lamp, item)
                    del self.stale[lamp]
                    if full != item:
                        item = full
                        own.append(item)
                    else:
                        others.append(lamp)
                else:
                    others.append(lamp)
                self._recent[lamp] = (now, item)
            rest.extend([eid] if len(others) == len(lamps) else others)
        if kept or own:
            self.on_changed()
        if len(rest) == len(entity_ids(data)) and not (kept or own or dark):
            return None
        calls = [(domain, service, {**data, "entity_id": rest})] if rest else []
        return Route([*calls, *self._bundled(own)], kept=kept)

    def _route_preset(self, data: dict[str, Any]) -> Route | None:
        """The room wants a preset on a strip."""
        kept: list[str] = []
        rest: list[str] = []
        dark = False
        for eid in entity_ids(data):
            strip = strip_of(self.hass, eid)
            lamp = device_light(self.hass, strip) if strip else None
            if lamp is None:
                rest.append(eid)
                continue
            item = ProfileItem(entity_id=eid, state="option", option=str(data.get("option")))
            if (hold := self.holds.get(key := self._key(lamp))) is not None:
                hold.room = item
                kept.append(key)
                continue
            if self._stays_dark(lamp):
                dark = True
                continue
            self._recent[lamp] = (self.engine._now(), item)
            self.stale.pop(lamp, None)
            rest.append(eid)
        if not kept and not dark:
            return None
        self.on_changed()
        calls = [("select", "select_option", {**data, "entity_id": rest})] if rest else []
        return Route(calls, kept=kept)

    def _stays_dark(self, lamp: str) -> bool:
        """It went off with its device, and this command only adjusts the light of the room
        (Tagesverlauf). Whoever switches light on gets this lamp as well."""
        key = strip_of(self.hass, lamp) or lamp
        if key not in self._dark:
            return False
        action = current_action()
        if action is not None and action.adjusts and not _is_on(self.hass.states.get(lamp)):
            return True
        self._dark.discard(key)
        return False

    def _route_scene(self, data: dict[str, Any]) -> Route | None:
        """A scene cannot leave out a lamp."""
        now = self.engine._now()
        again: list[str] = []
        for scene in entity_ids(data):
            lamps = scene_lamps(self.hass, [scene])
            if lamps is None:
                self._look_after_scene()
                continue
            item = ProfileItem(entity_id=scene, state="activate")
            # A scene may also list the preset of a strip.
            presets = [
                eid for eid in group_members(self.hass.states.get(scene))
                if eid.startswith("select.")
            ]
            for lamp in dict.fromkeys(map(self._key, [*lamps, *presets])):
                self._recent[lamp] = (now, item)
                self.stale.pop(lamp, None)
                if (hold := self.holds.get(lamp)) is not None:
                    hold.resume = self._showing(lamp, hold) if hold.strip else None
                    hold.room = item
                    hold.sent_at = now
                    again.append(lamp)
        if not again:
            return None
        self.on_changed()
        return Route([("scene", "turn_on", data)], again=again, kept=again)

    def _showing(self, lamp: str, hold: Hold) -> ProfileItem:
        """What a held strip shows right now, perhaps no longer the preset of the device."""
        if not _is_on(state := self._state(lamp)) and _reachable(state):
            return _off(self._entity(lamp))
        selector = self.hass.states.get(hold.shown.entity_id)
        if selector is None or str(selector.state) in _UNREACHABLE:
            return hold.shown
        return replace(hold.shown, option=str(selector.state))

    def _look_after_scene(self) -> None:
        """This scene does not tell its lamps: perhaps it switches held ones as well."""
        before = {
            lamp: look
            for lamp, hold in self.holds.items()
            if not hold.strip and (look := look_of(self.hass.states.get(lamp))) is not None
        }
        if not before:
            return
        for lamp in before:
            self.holds[lamp].sent_at = self.engine._now()

        async def _compare() -> None:
            await self.async_show_again(
                [
                    lamp
                    for lamp, look in before.items()
                    if (now := look_of(self.hass.states.get(lamp))) is not None
                    and differences(look, now)
                ]
            )

        self.engine._call_later(RECHECK_SECONDS, _compare)

    def names(self, lamps: Iterable[str]) -> str:
        """The devices these lamps are bright for."""
        keys = dict.fromkeys(self.holds[lamp].run for lamp in lamps if lamp in self.holds)
        return ", ".join(self.runs[key].name for key in keys if key in self.runs)

    @staticmethod
    def _item_of(lamp: str, on: bool, data: dict[str, Any]) -> ProfileItem:
        """The part of a service call that is about this lamp."""
        if not on:
            return _off(lamp)
        brightness = data.get("brightness")
        if brightness is None and data.get("brightness_pct") is not None:
            brightness = max(1, round(float(data["brightness_pct"]) * 255 / 100))
        return ProfileItem(
            entity_id=lamp,
            state="on",
            brightness=brightness,
            effect=data.get("effect"),
            **{key: data[key] for key in _COLOURS if data.get(key) is not None},
        )

    def _complete(self, lamp: str, item: ProfileItem) -> ProfileItem:
        """A plain "on" means the light the lamp had last, but not that of the device."""
        if item.state != "on" or item.domain != "light" or item.effect:
            return item
        state = self.hass.states.get(lamp)
        attrs = getattr(state, "attributes", None) or {}
        if set(attrs.get("supported_color_modes") or ()) == {"onoff"}:
            return item
        last: ProfileItem | None = None
        if (hold := self.holds.get(self._key(lamp))) is not None:
            last = hold.wanted
        elif _is_on(state) and lamp not in self.stale:
            last = _state_to_item(state)
        if last is None or last.state != "on" or last.domain != "light":
            last = self.looks.get(lamp)
        if item.brightness is None:
            item = replace(item, brightness=(last and last.brightness) or 255)
        if all(getattr(item, key) is None for key in _COLOURS):
            colour = {key: getattr(last, key) for key in _COLOURS} if last else {}
            if any(value is not None for value in colour.values()):
                item = replace(item, **colour)
            elif self.engine.supports_kelvin(lamp):
                item = replace(item, color_temp_kelvin=self.engine._white_now())
        return item

    def remember(self, lamp: str, item: ProfileItem | None) -> None:
        if item is not None and item.state == "on" and item.domain == "light":
            self.looks[lamp] = replace(item, name="", area_id=None, transition=None)

    def test_light_shown(self, targets: Iterable[str]) -> None:
        """These lamps have just got a test light (light_test.py): a plain "on" afterwards
        must not bring it back, no matter who sends it."""
        for lamp in self._lamps_of(targets):
            _sent_at, item = self._recent.get(lamp, (0.0, None))
            held = self._key(lamp) in self.holds
            if item is None or held or _is_preset(item) or not lamp.startswith("light."):
                continue
            values = (item.brightness, *(getattr(item, key) for key in _COLOURS))
            if item.domain == "scene" or any(value is not None for value in values):
                self.stale[lamp] = item
        self.on_changed()

    @staticmethod
    def _bundled(items: list[ProfileItem], transition: float = 0.0) -> list[Call]:
        """Lamps that get the same light share one service call."""
        calls: dict[str, Call] = {}
        for item in items:
            if (call := service_for(item, transition)) is None:
                continue
            domain, service, data = call
            values = {k: v for k, v in data.items() if k != "entity_id"}
            key = json.dumps([domain, service, values], sort_keys=True)
            calls.setdefault(key, (domain, service, {"entity_id": [], **values}))
            calls[key][2]["entity_id"].append(item.entity_id)
        return list(calls.values())

    # ----------------------------------------------------------------- devices
    def rules(self) -> dict[RunKey, DeviceLight]:
        """The Gerätelicht rules that count right now."""
        rooms = self.engine._get_config().rooms
        return {key: rule for room_id in rooms for key, rule in self._rules_of(room_id).items()}

    def _rules_of(self, room_id: str) -> dict[RunKey, DeviceLight]:
        room = self.engine._get_config().rooms.get(room_id)
        if room is None or room.automation_room or not self.engine.is_enabled(room_id):
            return {}
        settings = self.engine._get_mode().room_settings(room_id)
        return {
            (room_id, rule.id): rule
            for entry in settings.device_lights
            if (rule := room.device_rule(entry, settings)) is not None and rule.usable
        }

    def tracked(self) -> set[str]:
        """Everything that tells whether a device is running."""
        rules = [*self.rules().values(), *(rule for _room, rule in self.blocked.values())]
        rules += [run.rule for run in self.runs.values()]
        return {trigger.entity_id for rule in rules for trigger in rule.triggers}

    def _trigger_on(self, trigger: DeviceTrigger, state: Any) -> bool | None:
        """None: not known right now."""
        eid = trigger.entity_id
        value = "" if state is None else str(state.state).strip()
        wanted = {part.strip().casefold() for part in trigger.state.split(",")} - {""}
        if trigger.kind == "state" and value and value.casefold() in wanted:
            on = True
        elif state is None or value in ("", *_UNREACHABLE):
            now = self.engine._now()
            if state is None and now - self.started_at >= BOOT_SECONDS:
                return False
            return None if now - self._gone.setdefault(eid, now) < GONE_SECONDS else False
        elif trigger.kind == "power":
            try:
                watt = float(value)
            except ValueError:
                return None
            if (getattr(state, "attributes", None) or {}).get("unit_of_measurement") == "kW":
                watt *= 1000
            key = _signature(trigger)
            on = watt >= (trigger.off_watt if self._level.get(key) else trigger.on_watt)
            self._level[key] = on
        else:
            on = trigger.kind == "contact" and value == "on"
        self._gone.pop(eid, None)
        return on

    def _running(
        self, rule: DeviceLight, event: dict[str, Any]
    ) -> tuple[bool | None, str | None]:
        """(does the device need its light, None = not known; what says so)."""
        unknown = False
        for trigger in rule.triggers:
            eid = trigger.entity_id
            state = event[eid] if eid in event else self.hass.states.get(eid)
            on = self._trigger_on(trigger, state)
            if on:
                return True, eid
            unknown = unknown or on is None
        return (None if unknown else False), None

    def _sun_is_up(self) -> bool | None:
        """Between today's sunrise and sunset; None while these are unknown."""
        day = self.engine.base.get_day()
        if day is None or day.sunrise is None or day.sunset is None:
            return None
        now = day.now.hour * 60 + day.now.minute
        if day.sunrise <= day.sunset:
            return day.sunrise <= now < day.sunset
        return now >= day.sunrise or now < day.sunset  # the far north, sunset after midnight

    def _in_time(self, rule: DeviceLight) -> bool:
        if rule.sun:
            up = self._sun_is_up()
            # Rather light too often than never when nobody knows where the sun is.
            return up is None or up == (rule.sun == "up")
        return not rule.time_from or self.engine._in_time_window(rule.time_from, rule.time_to)

    async def async_update(self, entity_id: str | None = None, state: Any = None) -> None:
        """Every minute, and at once when a device, the mode or the rules change.

        `state`: what `entity_id` has just reported, it may already show something else.
        """
        rules = self.rules()
        if self._running_before is None:
            self._running_before = {_block_key(key[0], rule) for key, rule in rules.items()}
        self._watched = {
            lamp for (rid, _), rule in rules.items() for lamp in self._lamps(rid, rule)
        }
        if not (rules or self.runs or self.holds or self.blocked):
            return
        event = {} if entity_id is None else {entity_id: state}
        now = self.engine._now()
        before = {key: (run.until, run.rule) for key, run in self.runs.items()}
        for key, (_room_id, rule) in list(self.blocked.items()):
            if self._running(rule, event)[0] is False:
                del self.blocked[key]
        begun: list[DeviceRun] = []
        ended: list[tuple[DeviceRun, str]] = []
        for key, rule in rules.items():
            running, trigger = self._running(rule, event)
            run, block = self.runs.get(key), _block_key(key[0], rule)
            in_time = self._in_time(rule)
            if running is False or not in_time:
                self._running_before.discard(block)
            if not in_time:
                if run is not None:
                    why = {"down": "Sonne ist aufgegangen", "up": "Sonne ist untergegangen"}
                    ended.append((run, why.get(rule.sun or "", "Zeit vorbei")))
            elif run is None:
                if running and block not in self.blocked:
                    run = self.runs[key] = DeviceRun(key, deepcopy(rule), now, trigger)
                    run.resumed = block in self._running_before
                    self._running_before.discard(block)
                    begun.append(run)
            else:
                ended += self._follow(run, rule, running, block, now)
        for key, run in self.runs.items():
            if run.test:
                if now >= (run.until or 0):
                    ended.append((run, "Test beendet"))
            elif key not in rules:
                run.cut = True
                off = not self.engine.is_enabled(key[0])
                ended.append((run, "IQLight ist hier aus" if off else "Regel gilt nicht mehr"))
        for run, _why in ended:
            del self.runs[run.key]
        if ended or begun or before != {k: (r.until, r.rule) for k, r in self.runs.items()}:
            self.on_changed()
        await self._apply(begun, ended)

    def _follow(
        self, run: DeviceRun, rule: DeviceLight, running: bool | None, block: str, now: float
    ) -> list[tuple[DeviceRun, str]]:
        if run.rule != rule:
            run.rule = deepcopy(rule)
        if running:
            run.until = None
        elif running is False and run.until is None:
            run.until = now + rule.follow_seconds
        if rule.max_minutes and now >= run.since + rule.max_minutes * 60:
            if run.until is None:
                self.blocked[block] = (run.key[0], deepcopy(rule))
            return [(run, "maximale Laufzeit erreicht")]
        if run.until is not None and now >= run.until:
            return [(run, "fertig")]
        return []

    # ------------------------------------------------------------------- lamps
    def _lamps(self, room_id: str, rule: DeviceLight) -> list[str]:
        # A group can also contain a relay reserved for power. It must never
        # become an appliance lamp, including during a ten-second preview.
        room = self.engine._get_config().rooms.get(room_id)
        targets = (self.engine._light_entity(target) for target in rule.lights)
        lamps = single_lamps(self.hass, [eid for eid in targets if eid])
        return [eid for eid in lamps if not room or eid not in room.power_switches]

    def _claims(self) -> dict[str, DeviceRun]:
        """Which device decides about a lamp: the one that began last."""
        claims: dict[str, DeviceRun] = {}
        booting = self.engine._now() - self.started_at < BOOT_SECONDS
        for run in sorted(self.runs.values(), key=lambda run: run.since):
            lamps = self._lamps(run.key[0], run.rule)
            if booting and len(lamps) < len(run.rule.lights):
                # A lamp or its group is not there yet.
                lamps += [lamp for lamp, hold in self.holds.items() if hold.run == run.key]
            lamps = [self._claimed(run.rule, lamp) for lamp in lamps]
            claims.update((lamp, run) for lamp in lamps if lamp not in run.let_go)
        return claims

    def _claimed(self, rule: DeviceLight, lamp: str) -> str:
        """`lamp`, or the strip as a whole if it loads a preset."""
        key = self._key(lamp)
        if key not in self.holds and self._selector(rule, lamp):
            key = device_light(self.hass, strip_of(self.hass, lamp)) or lamp
        return key

    def _strip(self, lamp: str) -> str | None:
        hold = self.holds.get(lamp)
        return hold.strip if hold and hold.strip else strip_of(self.hass, lamp)

    def _selector(self, rule: DeviceLight, lamp: str) -> str | None:
        """Where this lamp gets the preset of the rule, None if it gets a light."""
        strip = self._strip(lamp) if rule.preset else None
        return device_preset(self.hass, strip) if strip else None

    def _look(self, rule: DeviceLight, lamp: str) -> ProfileItem:
        if selector := self._selector(rule, lamp):
            return ProfileItem(entity_id=selector, state="option", option=rule.preset)
        attrs = getattr(self.hass.states.get(lamp), "attributes", None) or {}
        if self.engine._is_relay(lamp):
            return ProfileItem(entity_id=lamp, state="on")
        kelvin = rule.kelvin if self.engine.supports_kelvin(lamp) else None
        if kelvin:
            kelvin = max(kelvin, attrs.get("min_color_temp_kelvin") or kelvin)
            kelvin = min(kelvin, attrs.get("max_color_temp_kelvin") or kelvin)
        return ProfileItem(
            entity_id=lamp,
            state="on",
            brightness=max(1, round(rule.brightness_pct * 255 / 100)),
            color_temp_kelvin=kelvin,
        )

    def _take(self, lamp: str, run: DeviceRun, look: ProfileItem) -> Hold:
        """The first device needs this lamp: remember what it shows."""
        state = self.hass.states.get(lamp)
        sent_at, item = self._recent.get(lamp, (0.0, None))
        if item is not None and self.engine._now() - sent_at < SETTLE_SECONDS:
            shown = self._complete(lamp, item)  # perhaps not reported yet
        else:
            shown = _state_to_item(state) if _reachable(state) else None
            if lamp in self.stale and shown is not None and shown.state == "on":
                # It still shows the light of a device, e.g. switched on by hand.
                shown = replace(self.looks.get(lamp) or shown, entity_id=lamp)
        shown = replace(shown or _off(lamp), name="", area_id=None, transition=None)
        self.remember(lamp, shown)
        if shown.state == "on" and lamp not in self.stale:
            shown = self._preset_of(lamp, state, item) or shown
        self.stale.pop(lamp, None)
        return Hold(run.key, look, shown)

    def _preset_of(self, lamp: str, state: Any, told: ProfileItem | None) -> ProfileItem | None:
        """The preset a strip shows, it says more than the brightness and colour. WLED goes
        on reporting it if only the brightness changes: what IQLight has set counts then."""
        selector = self.hass.states.get(target_preset(self.hass, lamp) or "")
        preset = _state_to_item(selector) if selector is not None else None
        as_told = told is not None and told.domain == "light" and told.brightness is not None
        if preset is None or (as_told and not self._differs(told, state)):
            return None
        return replace(preset, name="", area_id=None)

    async def _apply(
        self, begun: list[DeviceRun], ended: list[tuple[DeviceRun, str]]
    ) -> None:
        """Bring the lamps in line with the devices that are running."""
        now = self.engine._now()
        claims = self._claims()
        show: dict[RunKey, list[str]] = {}
        back: dict[RunKey, dict[str, Hold]] = {}
        for lamp, run in claims.items():
            look = self._look(run.rule, lamp)
            # „Ausschalten“ is for the end of the device, not for the end of a test.
            after = "room" if run.test and run.rule.after == "off" else run.rule.after
            hold = self.holds.get(lamp)
            if hold is None:
                hold = self.holds[lamp] = self._take(lamp, run, look)
                state = self.hass.states.get(lamp)
                if run.resumed and _is_preset(look) and (_is_on(state) or not _reachable(state)):
                    # A lit strip has had its preset before IQLight started, and by now it
                    # may show something else. Otherwise `_back_online` decides.
                    hold.after, hold.strip = after, self._strip(lamp)
                    hold.sent_at, hold.taken, hold.unsure = now, _is_on(state), True
                    continue
            elif hold.over_at is None and _same_look(hold.shown, look):
                if (hold.run, hold.after) != (run.key, after):
                    hold.run, hold.after = run.key, after
                    self.on_changed()
                hold.shown = look  # the preset selector may have got a new ID
                continue
            hold.strip = self._strip(lamp) if _is_preset(look) else None
            hold.run, hold.shown, hold.after = run.key, look, after
            hold.over_at = None
            show.setdefault(run.key, []).append(lamp)
        done = {run.key for run, _why in ended if not (run.test or run.cut)}
        for lamp, hold in list(self.holds.items()):
            if lamp in claims:
                continue
            state = self._state(lamp)
            if state is None and hold.strip and hold.run in self.runs:
                continue  # WLED is being reloaded: the strip goes on showing its light
            if hold.over_at is None and hold.after == "off" and hold.run not in done:
                hold.after = "room"
            reachable = _reachable(state)
            if not reachable:
                hold.over_at = now if hold.over_at is None else hold.over_at
                if now - hold.over_at < GONE_SECONDS:
                    continue
            self._release(lamp)
            if reachable:
                back.setdefault(hold.run, {})[lamp] = hold
        self._arm()
        if not (show or back or begun or ended):
            return
        jobs = [self._finish(run, why, back.pop(run.key, {})) for run, why in ended]
        jobs += [self._return(key, lamps) for key, lamps in back.items()]
        for run in begun:
            text = f"{run.name} → Gerätelicht an"
            jobs.append(self._show(run, show.pop(run.key, []), text, keep=True))
        for key, lamps in show.items():
            run = self.runs[key]
            jobs.append(self._show(run, lamps, f"{run.name} → Gerätelicht angepasst"))
        self.on_changed()
        self.engine._on_change()
        await asyncio.gather(*jobs)
        self.engine.update_power()
        self.engine._on_change()

    def _release(self, lamp: str) -> str:
        """Returns the light entity the rooms switch this lamp with."""
        entity = self._entity(lamp)
        hold = self.holds.pop(lamp)
        self.delivery.drop([lamp, entity, hold.shown.entity_id])
        if entity != lamp and (look := self.looks.get(lamp)) is not None:
            self.looks[entity] = replace(look, entity_id=entity)
        self.stale[entity] = hold.shown
        self.on_changed()
        return entity

    def _action(self, key: RunKey, **kwargs: Any) -> Any:
        """One entry in the Protokoll, also if the room has been deleted meanwhile."""
        room = self.engine._get_config().rooms.get(key[0])
        if room is None:
            return self.engine.log.action("device", **kwargs)
        return self.engine._action("device", room, **kwargs)

    def _note(self, key: RunKey, text: str) -> None:
        if (room := self.engine._get_config().rooms.get(key[0])) is not None:
            self.engine._note(room, text)

    def _power_for(self, lamps: list[str]) -> list[str]:
        """Vorschalt-Schalter in front of these lamps."""
        return list(
            dict.fromkeys(
                eid
                for room in self._rooms()
                if room.power_switches
                and self.engine.is_enabled(room.id)
                and not set(lamps).isdisjoint(map(self._key, self._lamps_of(room.lights)))
                for eid in room.power_switches
            )
        )

    def _lamps_of(self, targets: Iterable[str]) -> set[str]:
        entities = expand_targets(self.hass, list(targets))
        return {*entities, *single_lamps(self.hass, entities)}

    async def _show(
        self, run: DeviceRun, lamps: list[str], text: str, *, keep: bool = False
    ) -> None:
        """Give these held lamps the light of the device."""
        now = self.engine._now()
        lamps = [lamp for lamp in lamps if lamp in self.holds]
        looks: dict[str, ProfileItem] = {}
        for lamp in lamps:
            hold = self.holds[lamp]
            looks[lamp], hold.resume = hold.resume or hold.shown, None
            hold.sent_at = now
            hold.taken = False
        selectors = [look.entity_id for look in looks.values() if _is_preset(look)]
        items: list[ProfileItem] = []
        for target in run.rule.lights:
            # A group that belongs to the device as a whole gets one command.
            eid = self.engine._light_entity(target)
            members = single_lamps(self.hass, [eid]) if eid else []
            mine = [looks[m] for m in members if m in looks and not _is_preset(looks[m])]
            if len(members) > 1 and len(mine) == len(members) and _same_values(mine):
                items.append(replace(mine[0], entity_id=eid))
                for lamp in members:
                    del looks[lamp]
        items += looks.values()
        with self._action(run.key, trigger=run.trigger, keep=keep):
            self._note(run.key, text)
            if not items:
                return
            self.delivery.drop([*lamps, *selectors])
            await self.delivery.deliver_items(
                _scope(run.key),
                items,
                power_switches=self._power_for(lamps),
                transition=0.0,
                cancel_existing=False,
            )

    async def _finish(self, run: DeviceRun, why: str, lamps: dict[str, Hold]) -> None:
        with self._action(run.key, trigger=run.trigger, keep=True):
            text = f"{run.name}: {why}"
            mine = map(self._key, self._lamps(run.key[0], run.rule))
            others = [lamp for lamp in dict.fromkeys(mine) if lamp in self.holds]
            if lamps:
                text += f" → {_back_text(lamps)}"
            elif others and (names := self.names(others)):
                text += f" → Licht bleibt an für {names}"
            self._note(run.key, text)
            await self._bring_back(lamps)

    async def _return(self, key: RunKey, lamps: dict[str, Hold]) -> None:
        with self._action(key):
            self._note(key, f"Gerätelicht aus → {_back_text(lamps)}")
            await self._bring_back(lamps)

    async def _bring_back(self, lamps: dict[str, Hold]) -> None:
        """Nobody needs these lamps any more."""
        dark = {self._entity(lamp, hold) for lamp, hold in lamps.items() if hold.after == "off"}
        self._dark.update(strip_of(self.hass, lamp) or lamp for lamp in dark)
        for room in self._rooms() if dark else ():
            # Like after a person: the Grundlicht only returns after motion or a switch.
            mine = [
                target for target in room.lights
                if (eid := self.engine._light_entity(target))
                and dark.issuperset(single_lamps(self.hass, [eid]) or [eid])
            ]
            self.engine.base.drop(room.id, mine)
        items: list[ProfileItem] = []
        scenes: dict[str, list[str]] = {}
        for lamp, hold in lamps.items():
            item, entity = hold.next, self._entity(lamp, hold)
            if item.domain == "scene":
                scenes.setdefault(item.entity_id, []).append(entity)
            elif item.state != "off" or _is_on(self.hass.states.get(entity)):
                items.append(item if _is_preset(item) else replace(item, entity_id=entity))
        calls: list[Call] = []
        for scene, mine in scenes.items():
            others = {*(scene_lamps(self.hass, [scene]) or [])} - {*mine, *self.holds}
            others = {eid for eid in others if self._key(eid) not in self.holds}
            if others and not any(_is_on(self.hass.states.get(lamp)) for lamp in others):
                # Meanwhile the room is dark: the scene would switch it on again.
                items += [_off(lamp) for lamp in mine]
            else:
                calls.append(("scene", "turn_on", {"entity_id": scene}))
        for domain, service, data in [*calls, *self._bundled(items, BACK_TRANSITION)]:
            try:
                await async_switch(self.view, domain, service, data)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("IQLight Gerätelicht: %s.%s: %s", domain, service, err)

    def _arm(self) -> None:
        """Wake up when the next follow-up time or maximum time is over."""
        if self._cancel is not None:
            self._cancel()
            self._cancel = None
        due = [run.until for run in self.runs.values() if run.until is not None]
        due += [
            run.since + run.rule.max_minutes * 60
            for run in self.runs.values()
            if run.rule.max_minutes and not run.test
        ]
        if due:
            delay = max(0.0, min(due) - self.engine._now())
            self._cancel = self.engine._call_later(delay, self.async_update)

    # -------------------------------------------- what others do with the lamps
    def follows_lamp(self, entity_id: str) -> bool:
        """Cheap filter for the state changes of the whole house."""
        return (
            entity_id in self.holds
            or entity_id in self.stale
            or entity_id in self._watched
            or (entity_id.startswith(("light.", "select.")) and self._key(entity_id) in self.holds)
        )

    async def async_lamp_changed(self, entity_id: str, old: Any, new: Any) -> None:
        lamp = self._key(entity_id)
        hold = self.holds.get(lamp)
        if hold is not None and hold.strip:
            await self._strip_changed(lamp, hold, entity_id, old, new)
        elif not _reachable(new):
            return
        elif hold is None:
            self._other_light(entity_id, old, new)
        elif not _reachable(old):
            await self._back_online(lamp, hold)
        elif _is_on(new):
            self._note_taken(hold, new)
        elif _is_on(old) and self._settled(hold):
            await self._let_go(lamp)

    async def _strip_changed(
        self, lamp: str, hold: Hold, entity_id: str, old: Any, new: Any
    ) -> None:
        """Its lamps come and go with the presets."""
        selector = hold.shown.entity_id
        if entity_id == selector and str(getattr(new, "state", "")) == hold.shown.option:
            self.delivery.drop([selector])  # whatever it shows later is the work of others
        if _gone(old) and not _gone(new):
            if _reachable(self._state(lamp)) and not _gone(self.hass.states.get(selector)):
                await self._back_online(lamp, hold)
        elif entity_id != selector and _is_on(new):
            self._note_taken(hold, new)

    async def _back_online(self, lamp: str, hold: Hold) -> None:
        cared_for = self.delivery.takes_care_of(_scope(hold.run))
        if hold.over_at is not None:
            await self.async_update()
        elif hold.unsure and _is_on(self._state(lamp)):
            hold.taken = True
        elif not hold.taken and cared_for.isdisjoint((lamp, hold.shown.entity_id)):
            # It was away all the time since the device began.
            await self.async_show_again([lamp], "nachgeholt")

    def _settled(self, hold: Hold) -> bool:
        return self.engine._now() - hold.sent_at >= SETTLE_SECONDS

    def _note_taken(self, hold: Hold, state: Any) -> None:
        """The lamp is on: does it show the light of the device?"""
        if not hold.taken and (self._settled(hold) or not self._differs(hold.shown, state)):
            hold.taken = True
            self.on_changed()

    def _other_light(self, lamp: str, old: Any, new: Any) -> None:
        """Remember the light a lamp had last, as long as it was not that of a device."""
        if (shown := self.stale.get(lamp)) is not None:
            # Whatever a strip shows now may still come from the device, e.g. the last
            # position of a progress bar.
            if _is_on(new) and not _is_preset(shown) and self._differs(shown, new):
                del self.stale[lamp]
                self.on_changed()
        elif _is_on(old) and not _is_on(new):
            self.remember(lamp, _state_to_item(old))

    def _differs(self, item: ProfileItem, state: Any) -> bool:
        """Does the lamp show something else than this light? Unreachable: no."""
        if _is_preset(item):
            selector = self.hass.states.get(item.entity_id)
            return selector is None or str(selector.state) != item.option
        call = service_for(self.delivery.calibrated(item), 0.0)
        look = look_of(state)
        return bool(call and look and differences(wanted_look(call[1], call[2]), look))

    def _rooms(self) -> list[Room]:
        return self.engine._get_config().ordered_rooms()

    async def _let_go(self, lamp: str) -> None:
        """Somebody else has switched this lamp off: leave it alone until its devices have
        been off."""
        hold = self.holds[lamp]
        runs = [
            run for run in self.runs.values() if lamp in self._lamps(run.key[0], run.rule)
        ]
        name = self.names([lamp])
        for run in runs:
            run.let_go.add(lamp)
        self._release(lamp)
        text = f"{name or 'Gerätelicht'}: Leuchte wurde woanders ausgeschaltet"
        with self._action(hold.run, trigger=lamp, keep=True):
            self._note(hold.run, f"{text} → bleibt so, bis das Gerät aus war")
        self.engine._on_change()

    def service_called(self, domain: str, service: str, data: dict[str, Any], context: Any) -> None:
        """Somebody else switches held lamps: what still waits for them is out of date.

        A lamp that is not reachable yet does not get the command of the others either.
        """
        if not self.holds or service == "update_entity" or domain not in _SWITCHING:
            return
        ids = entity_ids(data)
        ids += [member for eid in ids for member in group_members(self.hass.states.get(eid))]
        devices = entity_ids({"entity_id": data.get("device_id")})
        strips = {WLED_DEVICE_PREFIX + device for device in devices}
        named = {self._key(eid) for eid in [*ids, *single_lamps(self.hass, ids)]}
        mine = [
            lamp
            for lamp, hold in self.holds.items()
            if (lamp in named or "all" in ids or hold.strip in strips)
            and _reachable(self._state(lamp))
        ]
        if mine:
            self.delivery.drop([*mine, *(self.holds[lamp].shown.entity_id for lamp in mine)])

    async def async_show_again(self, lamps: list[str], what: str = "bleibt an") -> None:
        """A scene of the room has overwritten these held lamps, or they have missed the
        light of the device."""
        by_run: dict[RunKey, list[str]] = {}
        for lamp in lamps:
            if (hold := self.holds.get(lamp)) is not None and hold.run in self.runs:
                by_run.setdefault(hold.run, []).append(lamp)
        for key, mine in by_run.items():
            run = self.runs[key]
            await self._show(run, mine, f"{run.name} → Gerätelicht {what}")

    async def async_tick(self) -> None:
        """Every minute, and when IQLight starts."""
        fresh = [lamp for lamp, hold in self.holds.items() if not hold.sent_at]
        await self.async_update()
        now = self.engine._now()
        missed: list[str] = []
        for lamp in fresh:  # held since before the restart
            if (hold := self.holds.get(lamp)) is None or hold.sent_at:
                continue
            hold.sent_at = now
            state = self._state(lamp)
            if not hold.taken and _reachable(state):
                if (hold.strip and _is_on(state)) or not self._differs(hold.shown, state):
                    hold.taken = True
                else:
                    missed.append(lamp)
        await self.async_show_again(missed, "nachgeholt")
        for lamp, hold in list(self.holds.items()):
            state = self._state(lamp)
            if not self._settled(hold) or not _reachable(state):
                continue
            if _is_on(state):
                self._note_taken(hold, state)
            elif hold.taken and not hold.strip:
                await self._let_go(lamp)

    # ------------------------------------------------------------- the engine
    def mode_changed(self) -> None:
        """What the lamps showed in the old mode is not worth going back to."""
        for hold in self.holds.values():
            hold.before = hold.wanted
        if self.holds:
            self.on_changed()

    def end_all(self) -> list[str]:
        """„Alle Leuchten“ aus. A device has to be off once before it gets light again.

        Returns the lamps that were held.
        """
        for run in self.runs.values():
            if not run.test and run.until is None:
                self.blocked[_block_key(run.key[0], run.rule)] = (run.key[0], run.rule)
        self.runs.clear()
        lamps = [self._release(lamp) for lamp in list(self.holds)]
        self._arm()
        self.on_changed()
        return lamps

    async def async_test(self, room: Room, rule: DeviceLight) -> int:
        """Show the light of this (perhaps unsaved) rule for a few seconds."""
        now = self.engine._now()
        run = DeviceRun((room.id, f"test:{rule.id}"), rule, now, until=now + TEST_SECONDS)
        run.test = True
        if not (lamps := self._lamps(room.id, rule)):
            return 0
        self.runs[run.key] = run
        await self._apply([run], [])
        return len(lamps)

    def stop(self) -> None:
        if self._cancel is not None:
            self._cancel()
            self._cancel = None
        self.delivery.stop()

    # ------------------------------------------------------------------ status
    def _held(self, targets: Iterable[str]) -> set[str]:
        """The held lamps among these targets."""
        return {self._key(e) for e in self._lamps_of(targets)} & self.holds.keys()

    def holds_any(self, targets: Iterable[str]) -> bool:
        """Does a device need one of these lamps right now?"""
        return bool(self.holds) and bool(self._held(targets))

    def lights_up(self, targets: Iterable[str]) -> bool:
        """Is one of these lamps on for a device?"""
        return bool(self.holds) and any(_is_on(self._state(lamp)) for lamp in self._held(targets))

    def shown(self, targets: Iterable[str]) -> list[str]:
        """Those of `targets` that are only on, or completely, because of a device."""
        out = []
        for target in targets if self.holds else ():
            eid = self.engine._light_entity(target) or ""
            lamps = single_lamps(self.hass, [eid])
            held = [lamp for lamp in lamps if self._key(lamp) in self.holds]
            if held and any(_is_on(self.hass.states.get(lamp)) for lamp in held):
                if len(held) == len(lamps) or not self.engine._is_on(target):
                    out.append(target)
        return out

    def status(self, room_id: str) -> list[dict[str, Any]]:
        """For the panel: what each device of the room does right now."""
        out = []
        for key, rule in self._rules_of(room_id).items():
            run = self.runs.get(key)
            state = "waiting"
            if run is not None:
                state = "running" if run.until is None else "follow"
            elif _block_key(room_id, rule) in self.blocked:
                state = "blocked"
            elif not self._in_time(rule):
                state = "outside"
            ends = None
            if run is not None and rule.max_minutes:
                ends = run.since + rule.max_minutes * 60
            out.append(
                {
                    "id": rule.id,
                    "name": rule.name,
                    "state": state,
                    "since": run.since if run else None,
                    "until": run.until if run else None,
                    "ends_at": ends,
                    "lights": [
                        lamp
                        for lamp, hold in self.holds.items()
                        if hold.run == key and _is_on(self._state(lamp))
                    ],
                }
            )
        return out


def _signature(trigger: DeviceTrigger) -> str:
    detail = {
        "state": trigger.state.casefold(),
        "power": f"{trigger.on_watt:g}/{trigger.off_watt:g}",
    }.get(trigger.kind, "")
    return f"{trigger.kind}:{trigger.entity_id}:{detail}"


def _scope(key: RunKey) -> str:
    """For the delivery."""
    return f"{key[0]}:device:{key[1]}"


def _same_look(one: ProfileItem, other: ProfileItem) -> bool:
    if _is_preset(one) and _is_preset(other):
        return one.option == other.option
    return one == other


def _block_key(room_id: str, rule: DeviceLight) -> str:
    """The same device in every mode, whatever its rule is called there."""
    return "|".join([str(room_id), *sorted(_signature(t) for t in rule.triggers)])


def _back_text(lamps: dict[str, Hold]) -> str:
    after = {hold.after for hold in lamps.values()}
    if after == {"off"}:
        return "Licht aus"
    return "zurück zum vorherigen Licht" if after == {"before"} else "zurück zum Raumlicht"
