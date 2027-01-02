"""Room and per-mode room behaviour models for IQLight.

A *room* bundles everything that belongs together physically: lights (Hue groups,
single lamps, WLED, Shelly …), wall switches / buttons, motion sensors, windows and an
optional lux sensor. Appliances have their own inputs and lamp assignments.

Every mode (profile) decides per room what happens:

* when the mode is activated (keep, all off, all on, scene, fixed light items),
* whether motion sensors switch the light (and which scene, per sensor if wanted),
* what a wall switch does (nothing, toggle, bright, scene, restore the mode scene)
  and for how long motion is paused afterwards (after "off": until nobody was seen),
* what an open window does (nothing, block motion, turn lights off or on).

A mode has *room defaults*; a room inside a mode either uses them or has its own rules.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from .daylight import DaylightRoomPhase, parse_hm
from .device_triggers import DEVICE_TRIGGER_DOMAIN, is_device_trigger_id
from .wled_devices import WLED_DEVICE_DOMAIN, WLED_DEVICE_PREFIX

_ID_RE = re.compile(r"[^a-z0-9_]+")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

ROOM_COLOR_DEFAULT = "#3b82f6"

# Entity domains allowed per room slot.
CONTROL_DOMAINS = ("light", "switch", WLED_DEVICE_DOMAIN)
LIGHT_DOMAINS = (*CONTROL_DOMAINS, "select", "input_select")
POWER_SWITCH_DOMAINS = ("switch",)
SWITCH_DOMAINS = (
    "event",
    "sensor",
    "binary_sensor",
    "switch",
    "input_boolean",
    "input_button",
    "button",
    DEVICE_TRIGGER_DOMAIN,
)
# A helper (input_boolean) counts too, e.g. one that a camera check switches on.
MOTION_DOMAINS = ("binary_sensor", "input_boolean")
WINDOW_DOMAINS = ("binary_sensor", "input_boolean")
LUX_DOMAINS = ("sensor",)

RELAY_SWITCH_ACTIONS = ("ignore", "toggle", "on", "off")
SWITCH_ACTIONS = (
    "ignore", "toggle", "instant", "bright", "bright_normal", "on", "max_on", "max_toggle",
    "off", "scene", "scene_on", "restore",
)
# "light_on" acts like one short motion (off timer), "light_while_open" keeps the light on
# until the door/window is closed again.
WINDOW_ACTIONS = (
    "normal", "block_motion", "lights_off", "lights_off_and_block", "light_on",
    "light_while_open",
)
ACTIVATE_ACTIONS = ("keep", "off", "light", "scene", "items")
BASE_LIGHT_AFTER_SWITCH = ("return", "quiet_timer")
# Mode-wide default: only what makes sense for every room (a scene belongs to one room).
GLOBAL_ACTIVATE_ACTIONS = ("keep", "off", "light")
# The mode itself defines a light for the room; motion does not take it over.
MODE_LIGHT_ACTIONS = ("light", "scene", "items")
MOTION_OFF_ACTIONS = ("off", "scene", "restore", "keep")


def _slug(text: str, fallback: str = "raum") -> str:
    raw = (
        text.strip()
        .lower()
        .replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )
    slug = _ID_RE.sub("_", raw).strip("_")
    return slug[:48] if slug else fallback


def _domain(entity_id: str) -> str:
    return entity_id.split(".", 1)[0].strip().lower() if "." in entity_id else ""


def _entity_list(raw: Any, domains: tuple[str, ...]) -> list[str]:
    """Clean, de-duplicated list of entity_ids restricted to `domains`."""
    out: list[str] = []
    if not isinstance(raw, (list, tuple)):
        return out
    for value in raw:
        if not isinstance(value, str):
            continue
        eid = value.strip()
        dom = _domain(eid)
        if dom in domains and eid not in out:
            if dom == DEVICE_TRIGGER_DOMAIN and not is_device_trigger_id(eid):
                continue
            out.append(eid)
    return out


def _optional_entity(raw: Any, domains: tuple[str, ...]) -> str | None:
    if not isinstance(raw, str):
        return None
    eid = raw.strip()
    return eid if _domain(eid) in domains else None


def _float(raw: Any, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(raw)))
    except (TypeError, ValueError):
        return default


def _choice(raw: Any, choices: tuple[str, ...], default: str) -> str:
    value = str(raw).strip().lower() if raw is not None else ""
    return value if value in choices else default


def _optional_choice(raw: Any, choices: tuple[str, ...]) -> str | None:
    if raw is None or raw == "":
        return None
    value = str(raw).strip().lower()
    return value if value in choices else None


def _optional_hhmm(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    return value if _HHMM_RE.match(value) else None


def _optional_float(raw: Any, lo: float, hi: float) -> float | None:
    if raw in ("", None):
        return None
    try:
        return max(lo, min(hi, float(raw)))
    except (TypeError, ValueError):
        return None


def _optional_int(raw: Any, lo: int, hi: int) -> int | None:
    if raw in ("", None):
        return None
    try:
        return max(lo, min(hi, int(round(float(raw)))))
    except (TypeError, ValueError, OverflowError):
        return None


def _optional_bool(raw: Any) -> bool | None:
    if raw in ("", None):
        return None
    if isinstance(raw, str):
        low = raw.strip().lower()
        if low in ("true", "1", "yes", "ja"):
            return True
        if low in ("false", "0", "no", "nein"):
            return False
        return None
    return bool(raw)


def _optional_rgb(raw: Any) -> list[int] | None:
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        return None
    try:
        return [max(0, min(255, int(v))) for v in raw]
    except (TypeError, ValueError, OverflowError):
        return None


def _room_color(raw: Any) -> str:
    if isinstance(raw, str) and _COLOR_RE.match(raw.strip()):
        return raw.strip().lower()
    return ROOM_COLOR_DEFAULT


@dataclass
class Room:
    """Physical room with all its lighting-related entities."""

    id: str
    name: str
    icon: str = "mdi:sofa-outline"
    color: str = ROOM_COLOR_DEFAULT
    area_id: str | None = None
    lights: list[str] = field(default_factory=list)
    power_switches: list[str] = field(default_factory=list)
    switches: list[str] = field(default_factory=list)
    motion_sensors: list[str] = field(default_factory=list)
    windows: list[str] = field(default_factory=list)
    lux_sensor: str | None = None
    sort_order: int = 100
    # Missing key = entire room (also future lights). An empty list means no lights.
    motion_targets: dict[str, list[str]] = field(default_factory=dict)
    switch_targets: dict[str, list[str]] = field(default_factory=dict)
    # Special-case HA automations of this room: automation entity -> mode ids in
    # which it is switched on (off in every other mode).
    automations: dict[str, list[str]] = field(default_factory=dict)
    # Pure "Automatisierungsraum": only collects automations per mode, no devices.
    automation_room: bool = False
    # Rules per Vorschalt-Schalter. A switch without an entry only comes on with the light.
    power_rules: dict[str, PowerRule] = field(default_factory=dict)
    # Appliances are assigned once. An empty selection never means every room lamp.
    light_devices: list[RoomDevice] = field(default_factory=list)
    device_targets: dict[str, list[str] | str] = field(default_factory=dict)
    # Never stored. Set if `lights` are only some lamps of a light group: the group whose
    # timers and commands they share, see `RoomEngine._part`.
    part_of: str = ""

    def automation_states(
        self, mode_id: str, settings: ModeRoomSettings | None = None
    ) -> dict[str, bool]:
        """Resolve the mode's choices over existing room-wide automation assignments."""
        states = {eid: mode_id in modes for eid, modes in self.automations.items()}
        for eid, action in (settings.automation_actions if settings else {}).items():
            if action == "keep":
                states.pop(eid, None)
            else:
                states[eid] = action == "on"
        return states

    def power_rules_for(self, settings: ModeRoomSettings | None) -> dict[str, PowerRule]:
        if settings is None or not settings.power_rules:
            return self.power_rules
        return {
            **self.power_rules,
            **{
                eid: rule for eid, rule in settings.power_rules.items()
                if eid in self.power_switches
            },
        }

    @property
    def has_targets(self) -> bool:
        return bool(self.motion_targets or self.switch_targets)

    def control_groups(self) -> list[Room]:
        """Partition the lights by their controlling inputs, keeping the real room ID.

        Overlapping selections share timers only for their common lights. Traditional
        rooms stay intact, including their scene, preset and group behaviour.
        """
        if not self.has_targets:
            return [self]
        groups: dict[tuple[tuple[str, ...], tuple[str, ...]], list[str]] = {}
        for light in self.lights:
            if _domain(light) not in CONTROL_DOMAINS:
                continue
            sensors = tuple(
                s for s in self.motion_sensors if light in self.motion_targets.get(s, self.lights)
            )
            switches = tuple(
                s for s in self.switches if light in self.switch_targets.get(s, self.lights)
            )
            groups.setdefault((sensors, switches), []).append(light)
        return [
            replace(self, lights=lights, motion_sensors=list(sensors), switches=list(switches))
            for (sensors, switches), lights in groups.items()
        ]

    def with_mode_targets(self, settings: ModeRoomSettings | None) -> Room:
        """This room with a mode's own light assignment ("Leuchtenzuordnung je Modus").

        Inputs the mode does not mention keep the room's assignment; ALL_TARGETS
        means the whole room for that input. Idempotent.
        """
        if settings is None or not (settings.motion_targets or settings.switch_targets):
            return self

        def merged(base: dict[str, list[str]], over: dict[str, Any], inputs: list[str]):
            out = {k: list(v) for k, v in base.items()}
            for source, value in over.items():
                if source not in inputs:
                    continue
                if value == ALL_TARGETS:
                    out.pop(source, None)
                else:
                    out[source] = [e for e in value if e in self.lights]
            return out

        return replace(
            self,
            motion_targets=merged(
                self.motion_targets, settings.motion_targets, self.motion_sensors
            ),
            switch_targets=merged(self.switch_targets, settings.switch_targets, self.switches),
        )

    def replace_lights(self, old: set[str], new: str | None = None) -> None:
        """Keep assignments when merging warm/cold channels or removing a light."""

        self.lights = _replace_ids(self.lights, old, new)
        replace_targets(self, old, new)

    def device_rule(
        self, rule: DeviceLight, settings: ModeRoomSettings
    ) -> DeviceLight | None:
        """Resolve this mode's behaviour against the physical device in the room."""
        if not rule.room_device:
            return rule  # legacy rules and already resolved running lights
        device = next((d for d in self.light_devices if d.id == rule.id), None)
        if device is None or self.automation_room:
            return None
        selected = settings.device_targets.get(device.id, self.device_targets.get(device.id, []))
        targets = self.lights if selected == ALL_TARGETS else selected
        return replace(
            rule,
            name=device.name,
            triggers=[
                t for t in device.conditions(rule) if t.kind != "state" or t.state
            ],
            lights=[
                eid for eid in targets
                if _domain(eid) in CONTROL_DOMAINS and eid not in self.power_switches
            ],
            room_device=False,
        )

    def bind_devices(self, settings: ModeRoomSettings) -> None:
        """Bind saved rules by ID. Older modes owned the entire device.

        A copied device may have received different targets or even different inputs.
        Preserve the former as a mode override and the latter as a separate device.
        Never add a running rule to another mode just because it has the same room.
        """
        devices = {d.id: d for d in self.light_devices}
        bound: list[DeviceLight] = []
        reserved = {entry.id for entry in settings.device_lights}
        for rule in settings.device_lights if not self.automation_room else ():
            if not rule.room_device:
                device = RoomDevice.from_rule(rule)
                base = device.id
                number = 1
                while (
                    (device.id != base and device.id in reserved)
                    or (device.id in devices and not devices[device.id].matches(device))
                ):
                    number += 1
                    suffix = f"_{number}"
                    device.id = base[:48 - len(suffix)] + suffix
                if device.id not in devices:
                    self.light_devices.append(device)
                    devices[device.id] = device
                    self.device_targets[device.id] = list(rule.lights)
                elif self.device_targets.get(device.id, []) != rule.lights:
                    settings.device_targets[device.id] = list(rule.lights)
                rule = replace(rule, id=device.id, room_device=True, lights=[])
            if device := devices.get(rule.id):
                bound.append(
                    replace(rule, name=device.name, triggers=device.conditions(rule), lights=[])
                )
        settings.device_lights = bound
        settings.device_targets = {
            key: ids for key, ids in settings.device_targets.items() if key in devices
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "icon": self.icon,
            "color": self.color,
            "area_id": self.area_id,
            "lights": list(self.lights),
            "power_switches": list(self.power_switches),
            "power_rules": {eid: rule.to_dict() for eid, rule in self.power_rules.items()},
            "switches": list(self.switches),
            "motion_sensors": list(self.motion_sensors),
            "motion_targets": {s: list(ids) for s, ids in self.motion_targets.items()},
            "switch_targets": {s: list(ids) for s, ids in self.switch_targets.items()},
            "light_devices": [d.to_dict() for d in self.light_devices],
            "device_targets": _dump_targets(self.device_targets),
            "windows": list(self.windows),
            "lux_sensor": self.lux_sensor,
            "automations": {eid: list(modes) for eid, modes in self.automations.items()},
            "automation_room": self.automation_room,
            "sort_order": self.sort_order,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Room:
        if not isinstance(raw, dict):
            raise ValueError("Raum muss ein Objekt sein")
        name = str(raw.get("name", "")).strip()
        if not name:
            raise ValueError("Raumname darf nicht leer sein")
        rid = _slug(str(raw.get("id", "")).strip() or name)
        icon = str(raw.get("icon", "")).strip()
        if not icon.startswith("mdi:"):
            icon = "mdi:sofa-outline"
        area_id = raw.get("area_id")
        area_id = area_id.strip() or None if isinstance(area_id, str) else None
        try:
            sort_order = int(raw.get("sort_order", 100))
        except (TypeError, ValueError):
            sort_order = 100
        power_switches = _entity_list(raw.get("power_switches"), POWER_SWITCH_DOMAINS)
        lights = [
            eid
            for eid in _entity_list(raw.get("lights"), LIGHT_DOMAINS)
            if eid not in power_switches
        ]
        switches = _entity_list(raw.get("switches"), SWITCH_DOMAINS)
        sensors = _entity_list(raw.get("motion_sensors"), MOTION_DOMAINS)
        windows = _entity_list(raw.get("windows"), WINDOW_DOMAINS)
        automation_room = bool(raw.get("automation_room", False))
        devices = [] if automation_room else _room_devices(raw.get("light_devices"))
        if automation_room:  # no devices at all, only the linked automations
            power_switches, lights, switches, sensors, windows = [], [], [], [], []
            area_id = None

        def targets(key: str, inputs: list[str]) -> dict[str, list[str]]:
            mapping = raw.get(key)
            if not isinstance(mapping, dict):
                return {}
            return {
                source: [
                    e for e in _entity_list(mapping[source], CONTROL_DOMAINS) if e in lights
                ]
                for source in inputs
                if source in mapping
            }

        return cls(
            id=rid,
            name=name,
            icon=icon,
            color=_room_color(raw.get("color")),
            area_id=area_id,
            lights=lights,
            power_switches=power_switches,
            power_rules=_power_rules(raw.get("power_rules"), power_switches),
            switches=switches,
            motion_sensors=sensors,
            motion_targets=targets("motion_targets", sensors),
            switch_targets=targets("switch_targets", switches),
            light_devices=devices,
            device_targets={
                k: v for k, v in _device_targets(raw.get("device_targets")).items()
                if any(d.id == k for d in devices)
            },
            windows=windows,
            lux_sensor=(
                None
                if automation_room
                else _optional_entity(raw.get("lux_sensor"), LUX_DOMAINS)
            ),
            automations=_room_automations(raw.get("automations")),
            automation_room=automation_room,
            sort_order=sort_order,
        )


@dataclass
class RoomBehavior:
    """Rules for motion, wall switches and windows (inheritable mode defaults)."""

    motion_enabled: bool = True
    motion_off_minutes: float = 5.0  # 0 = lights stay on
    # „Automatisch“: the time comes from what the room has learned, see auto_off.py. The
    # minutes only count where no motion sensor belongs to the light.
    motion_off_auto: bool = False
    motion_off_action: str = "off"  # off | scene | restore | keep
    motion_lux_sensor: str | None = None  # optional global/per-room lux sensor override
    motion_max_lux: float | None = None  # only switch on below this illuminance
    motion_bright_off_seconds: int | None = None  # switch off after this long above max lux
    motion_only_when_dark: bool = False
    motion_time_from: str | None = None
    motion_time_to: str | None = None
    motion_daylight: bool = False  # lights follow the global Tagesverlauf on motion
    motion_brightness_pct: int | None = None
    motion_kelvin: int | None = None
    motion_rgb: list[int] | None = None
    # Like Hue: before "no motion → off", dim by this % and wait; motion brings it back.
    motion_dim_before_off: bool = False
    motion_dim_percent: int = 50
    motion_dim_seconds: float = 30.0
    switch_action: str = "bright"
    switch_brightness_pct: int = 100
    switch_pause_minutes: float = 10.0  # motion paused after a press that gives light
    # After a press that switches off: motion waits until nobody was seen for this long.
    switch_quiet_minutes: float = 10.0
    switch_kelvin: int | None = None  # colour temperature on switch-on (None = unchanged)
    window_action: str = "normal"
    window_delay_seconds: float = 0.0  # react only after the contact stayed open this long
    # Global defaults for rooms whose lights only switch on/off (relays, onoff lights).
    relay_motion_enabled: bool = True
    relay_motion_off_minutes: float = 5.0
    relay_switch_action: str = "toggle"
    # When the mode starts. The action is a mode default only (a room has its own
    # `on_activate`); brightness and colour of "light" exist for both.
    activate_action: str = "keep"  # keep | off | light
    activate_brightness_pct: int = 100
    activate_kelvin: int | None = None  # white; None = colour unchanged
    activate_rgb: list[int] | None = None  # wins over activate_kelvin

    def to_dict(self) -> dict[str, Any]:
        return {
            "motion_enabled": self.motion_enabled,
            "motion_off_minutes": self.motion_off_minutes,
            "motion_off_auto": self.motion_off_auto,
            "motion_off_action": self.motion_off_action,
            "motion_lux_sensor": self.motion_lux_sensor,
            "motion_max_lux": self.motion_max_lux,
            "motion_bright_off_seconds": self.motion_bright_off_seconds,
            "motion_only_when_dark": self.motion_only_when_dark,
            "motion_time_from": self.motion_time_from,
            "motion_time_to": self.motion_time_to,
            "motion_daylight": self.motion_daylight,
            "motion_brightness_pct": self.motion_brightness_pct,
            "motion_kelvin": self.motion_kelvin,
            "motion_rgb": list(self.motion_rgb) if self.motion_rgb else None,
            "motion_dim_before_off": self.motion_dim_before_off,
            "motion_dim_percent": self.motion_dim_percent,
            "motion_dim_seconds": self.motion_dim_seconds,
            "switch_action": self.switch_action,
            "switch_brightness_pct": self.switch_brightness_pct,
            "switch_pause_minutes": self.switch_pause_minutes,
            "switch_quiet_minutes": self.switch_quiet_minutes,
            "switch_kelvin": self.switch_kelvin,
            "window_action": self.window_action,
            "window_delay_seconds": self.window_delay_seconds,
            "relay_motion_enabled": self.relay_motion_enabled,
            "relay_motion_off_minutes": self.relay_motion_off_minutes,
            "relay_switch_action": self.relay_switch_action,
            "activate_action": self.activate_action,
            "activate_brightness_pct": self.activate_brightness_pct,
            "activate_kelvin": self.activate_kelvin,
            "activate_rgb": list(self.activate_rgb) if self.activate_rgb else None,
        }

    @classmethod
    def from_dict(
        cls, raw: dict[str, Any] | None, base: RoomBehavior | None = None
    ) -> RoomBehavior:
        base = base or cls()
        if not isinstance(raw, dict):
            return cls(**base.to_dict())
        max_lux = raw.get("motion_max_lux", base.motion_max_lux)
        if max_lux in ("", None):
            max_lux = None
        else:
            max_lux = _float(max_lux, 0.0, 0.0, 100000.0)
        lux_sensor = (
            _optional_entity(raw.get("motion_lux_sensor"), LUX_DOMAINS)
            if "motion_lux_sensor" in raw
            else base.motion_lux_sensor
        )
        time_from = (
            _optional_hhmm(raw.get("motion_time_from"))
            if "motion_time_from" in raw
            else base.motion_time_from
        )
        time_to = (
            _optional_hhmm(raw.get("motion_time_to"))
            if "motion_time_to" in raw
            else base.motion_time_to
        )
        kelvin = (
            _optional_int(raw.get("switch_kelvin"), 1500, 10000)
            if "switch_kelvin" in raw
            else base.switch_kelvin
        )
        activate_rgb = _optional_rgb(raw.get("activate_rgb", base.activate_rgb))
        motion_rgb = _optional_rgb(raw.get("motion_rgb", base.motion_rgb))
        motion_brightness_pct = (
            _optional_int(raw.get("motion_brightness_pct"), 1, 100)
            if "motion_brightness_pct" in raw
            else base.motion_brightness_pct
        )
        motion_kelvin = (
            None
            if motion_rgb
            else (
                _optional_int(raw.get("motion_kelvin"), 1500, 10000)
                if "motion_kelvin" in raw
                else base.motion_kelvin
            )
        )
        try:
            bri = int(raw.get("switch_brightness_pct", base.switch_brightness_pct))
        except (TypeError, ValueError):
            bri = base.switch_brightness_pct
        return cls(
            motion_enabled=bool(raw.get("motion_enabled", base.motion_enabled)),
            motion_off_minutes=_float(
                raw.get("motion_off_minutes", base.motion_off_minutes),
                base.motion_off_minutes,
                0.0,
                720.0,
            ),
            motion_off_auto=bool(raw.get("motion_off_auto", base.motion_off_auto)),
            motion_off_action=_choice(
                raw.get("motion_off_action"), MOTION_OFF_ACTIONS, base.motion_off_action
            ),
            motion_lux_sensor=lux_sensor,
            motion_max_lux=max_lux,
            motion_bright_off_seconds=_optional_int(
                raw.get("motion_bright_off_seconds", base.motion_bright_off_seconds), 0, 43200
            ),
            motion_only_when_dark=bool(
                raw.get("motion_only_when_dark", base.motion_only_when_dark)
            ),
            motion_time_from=time_from,
            motion_time_to=time_to,
            motion_daylight=bool(raw.get("motion_daylight", base.motion_daylight)),
            motion_brightness_pct=motion_brightness_pct,
            motion_kelvin=motion_kelvin,
            motion_rgb=motion_rgb,
            motion_dim_before_off=bool(
                raw.get("motion_dim_before_off", base.motion_dim_before_off)
            ),
            motion_dim_percent=int(
                _float(
                    raw.get("motion_dim_percent", base.motion_dim_percent),
                    base.motion_dim_percent,
                    10.0,
                    90.0,
                )
            ),
            motion_dim_seconds=_float(
                raw.get("motion_dim_seconds", base.motion_dim_seconds),
                base.motion_dim_seconds,
                5.0,
                600.0,
            ),
            switch_action=_choice(raw.get("switch_action"), SWITCH_ACTIONS, base.switch_action),
            switch_brightness_pct=max(1, min(100, bri)),
            switch_pause_minutes=_float(
                raw.get("switch_pause_minutes", base.switch_pause_minutes),
                base.switch_pause_minutes,
                0.0,
                720.0,
            ),
            # Missing before v0.39.0: one time was used for both.
            switch_quiet_minutes=_float(
                raw.get(
                    "switch_quiet_minutes",
                    raw.get("switch_pause_minutes", base.switch_quiet_minutes),
                ),
                base.switch_quiet_minutes,
                0.0,
                720.0,
            ),
            switch_kelvin=kelvin,
            window_action=_choice(raw.get("window_action"), WINDOW_ACTIONS, base.window_action),
            window_delay_seconds=_float(
                raw.get("window_delay_seconds", base.window_delay_seconds),
                base.window_delay_seconds,
                0.0,
                3600.0,
            ),
            relay_motion_enabled=bool(raw.get("relay_motion_enabled", base.relay_motion_enabled)),
            relay_motion_off_minutes=_float(
                raw.get("relay_motion_off_minutes", base.relay_motion_off_minutes),
                base.relay_motion_off_minutes,
                0.0,
                720.0,
            ),
            relay_switch_action=_choice(
                raw.get("relay_switch_action"), RELAY_SWITCH_ACTIONS, base.relay_switch_action
            ),
            activate_action=_choice(
                raw.get("activate_action"), GLOBAL_ACTIVATE_ACTIONS, base.activate_action
            ),
            activate_brightness_pct=(
                _optional_int(raw.get("activate_brightness_pct"), 1, 100)
                or base.activate_brightness_pct
            ),
            activate_kelvin=(
                None
                if activate_rgb
                else _optional_int(raw.get("activate_kelvin", base.activate_kelvin), 1500, 10000)
            ),
            activate_rgb=activate_rgb,
        )


MOTION_CATEGORY_FIELDS = (
    "motion_enabled",
    "motion_off_minutes",
    "motion_off_auto",
    "motion_off_action",
    "motion_time_from",
    "motion_time_to",
    "motion_daylight",
    "motion_brightness_pct",
    "motion_kelvin",
    "motion_rgb",
    "motion_dim_before_off",
    "motion_dim_percent",
    "motion_dim_seconds",
)
SWITCH_CATEGORY_FIELDS = (
    "switch_action",
    "switch_brightness_pct",
    "switch_pause_minutes",
    "switch_quiet_minutes",
    "switch_kelvin",
)
ACTIVATE_LIGHT_FIELDS = ("activate_brightness_pct", "activate_kelvin", "activate_rgb")


@dataclass
class SensorOverride:
    """Per motion sensor tweak inside a mode/room: switch it off or tune its rules."""

    enabled: bool = True
    scene: str | None = None
    off_minutes: float | None = None
    off_action: str | None = None
    off_scene: str | None = None
    max_lux: float | None = None
    only_when_dark: bool | None = None

    rgb_color: list[int] | None = None
    brightness_pct: int = 100
    light_overrides: dict[str, LightChoice] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "scene": self.scene,
            "off_minutes": self.off_minutes,
            "off_action": self.off_action,
            "off_scene": self.off_scene,
            "max_lux": self.max_lux,
            "only_when_dark": self.only_when_dark,
            "rgb_color": self.rgb_color,
            "brightness_pct": self.brightness_pct,
            "light_overrides": {
                lamp: look.to_dict() for lamp, look in self.light_overrides.items()
            },
        }

    @classmethod
    def from_dict(cls, raw: Any) -> SensorOverride:
        if not isinstance(raw, dict):
            return cls()
        return cls(
            enabled=bool(raw.get("enabled", True)),
            scene=_optional_entity(raw.get("scene"), ("scene",)),
            off_minutes=_optional_float(raw.get("off_minutes"), 0.0, 720.0),
            off_action=_optional_choice(raw.get("off_action"), MOTION_OFF_ACTIONS),
            off_scene=_optional_entity(raw.get("off_scene"), ("scene",)),
            max_lux=_optional_float(raw.get("max_lux"), 0.0, 100000.0),
            only_when_dark=_optional_bool(raw.get("only_when_dark")),
            rgb_color=_optional_rgb(raw.get("rgb_color")),
            brightness_pct=_optional_int(raw.get("brightness_pct"), 1, 100) or 100,
            light_overrides=_own_looks(
                raw.get("light_overrides"), LightChoice(), BASE_LAMP_CHOICE_MODES
            ),
        )


@dataclass
class SwitchOverride:
    """Per wall switch / button tweak inside a mode/room."""

    enabled: bool = True
    action: str | None = None
    scene: str | None = None
    relay_action: str | None = None
    wled_actions: dict[str, dict[str, str]] = field(default_factory=dict)
    brightness_pct: int | None = None
    pause_minutes: float | None = None
    quiet_minutes: float | None = None  # see RoomBehavior.switch_quiet_minutes
    kelvin: int | None = None  # own colour temperature for this switch (None = like room)

    def is_active(self) -> bool:
        return bool(
            not self.enabled
            or self.action
            or self.relay_action
            or self.wled_actions
            or self.scene
            or self.brightness_pct is not None
            or self.pause_minutes is not None
            or self.quiet_minutes is not None
            or self.kelvin is not None
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "action": self.action,
            "scene": self.scene,
            "relay_action": self.relay_action,
            "wled_actions": {target: dict(action) for target, action in self.wled_actions.items()},
            "brightness_pct": self.brightness_pct,
            "pause_minutes": self.pause_minutes,
            "quiet_minutes": self.quiet_minutes,
            "kelvin": self.kelvin,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> SwitchOverride:
        if not isinstance(raw, dict):
            return cls()
        wled_actions = {}
        configured_wled = raw.get("wled_actions")
        if isinstance(configured_wled, dict):
            for target, rule in configured_wled.items():
                if not target.startswith(WLED_DEVICE_PREFIX) or not isinstance(rule, dict):
                    continue
                action = _optional_choice(rule.get("action"), ("on", "off", "toggle", "preset"))
                preset = rule.get("preset")
                if action == "preset" and isinstance(preset, str) and preset.strip():
                    wled_actions[target] = {"action": action, "preset": preset}
                elif action in ("on", "off", "toggle"):
                    wled_actions[target] = {"action": action}
        return cls(
            enabled=bool(raw.get("enabled", True)),
            action=_optional_choice(raw.get("action"), SWITCH_ACTIONS),
            wled_actions=wled_actions,
            relay_action=_optional_choice(raw.get("relay_action"), ("on", "off", "toggle")),
            scene=_optional_entity(raw.get("scene"), ("scene",)),
            brightness_pct=_optional_int(raw.get("brightness_pct"), 1, 100),
            pause_minutes=_optional_float(raw.get("pause_minutes"), 0.0, 720.0),
            quiet_minutes=_optional_float(
                raw.get("quiet_minutes", raw.get("pause_minutes")), 0.0, 720.0
            ),
            kelvin=_optional_int(raw.get("kelvin"), 1500, 10000),
        )


@dataclass
class WindowOverride:
    """Per window / door tweak inside a mode/room."""

    action: str | None = None
    # "light_on" / "light_while_open": this scene instead of the motion light
    scene: str | None = None
    delay_seconds: float | None = None  # None = like the room

    def to_dict(self) -> dict[str, Any]:
        return {"action": self.action, "scene": self.scene, "delay_seconds": self.delay_seconds}

    @classmethod
    def from_dict(cls, raw: Any) -> WindowOverride:
        if not isinstance(raw, dict):
            return cls()
        return cls(
            action=_optional_choice(raw.get("action"), WINDOW_ACTIONS),
            scene=_optional_entity(raw.get("scene"), ("scene",)),
            delay_seconds=_optional_float(raw.get("delay_seconds"), 0.0, 3600.0),
        )


@dataclass
class VariantCondition:
    """One condition of a room variant: entity is in `state` (case-insensitive)."""

    entity_id: str
    state: str = "on"

    def to_dict(self) -> dict[str, Any]:
        return {"entity_id": self.entity_id, "state": self.state}

    @classmethod
    def from_dict(cls, raw: Any) -> VariantCondition | None:
        if not isinstance(raw, dict):
            return None
        eid = str(raw.get("entity_id") or "").strip()
        if "." not in eid:
            return None
        state = str(raw.get("state") if raw.get("state") is not None else "on").strip()
        return cls(entity_id=eid, state=state or "on")


def _conditions(raw: Any) -> list[VariantCondition]:
    if not isinstance(raw, list):
        return []
    return [c for c in (VariantCondition.from_dict(x) for x in raw) if c]


@dataclass
class PowerRule:
    """Rules of one Vorschalt-Schalter (relay or plug in front of lamps).

    LED controllers need several seconds after power-on. Motion nearby can therefore
    switch the power on early, without any light. It goes off again once the room has
    been without light for a while.
    """

    # Motion in these rooms / of these sensors switches the power on.
    warm_rooms: list[str] = field(default_factory=list)
    warm_sensors: list[str] = field(default_factory=list)
    # ... but not while the conditions hold and the time is within the window. Only one
    # of the two set: that one alone decides. It never holds back power for real light.
    block_match: str = "any"  # any (ODER) | all (UND)
    block_conditions: list[VariantCondition] = field(default_factory=list)
    block_from: str | None = None
    block_to: str | None = None
    off_minutes: float | None = None  # without light in the room; None = stays on

    def to_dict(self) -> dict[str, Any]:
        return {
            "warm_rooms": list(self.warm_rooms),
            "warm_sensors": list(self.warm_sensors),
            "block_match": self.block_match,
            "block_conditions": [c.to_dict() for c in self.block_conditions],
            "block_from": self.block_from,
            "block_to": self.block_to,
            "off_minutes": self.off_minutes,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> PowerRule:
        if not isinstance(raw, dict):
            return cls()
        rooms = raw.get("warm_rooms")
        block_from = _optional_hhmm(raw.get("block_from"))
        block_to = _optional_hhmm(raw.get("block_to"))
        if not (block_from and block_to):
            block_from = block_to = None
        off_minutes = _optional_float(raw.get("off_minutes"), 0.0, 720.0)
        return cls(
            warm_rooms=(
                list(dict.fromkeys(r.strip() for r in rooms if isinstance(r, str) and r.strip()))
                if isinstance(rooms, list)
                else []
            ),
            warm_sensors=_entity_list(raw.get("warm_sensors"), MOTION_DOMAINS),
            block_match=_choice(raw.get("block_match"), ("any", "all"), "any"),
            block_conditions=_conditions(raw.get("block_conditions")),
            block_from=block_from,
            block_to=block_to,
            off_minutes=max(1.0, off_minutes) if off_minutes else None,
        )


def _power_rules(raw: Any, power_switches: list[str]) -> dict[str, PowerRule]:
    """Rules of the room's Vorschalt-Schalter; those without any setting are dropped."""
    if not isinstance(raw, dict):
        return {}
    rules = {eid: PowerRule.from_dict(raw[eid]) for eid in power_switches if eid in raw}
    return {eid: rule for eid, rule in rules.items() if rule != PowerRule()}


# "disabled": motion is ignored while the variant holds (e.g. helper "Melder aus").
VARIANT_LIGHT_MODES = ("normal", "scene", "color", "disabled")


@dataclass
class RoomVariant:
    """Zustandsvariante: special motion behaviour while its conditions hold.

    Example "Im Bett": input_boolean.im_bett on OR alarm armed_night → motion
    only switches light.bett_rechts red at 10 % and switches it off right away.
    """

    name: str = "Variante"
    match: str = "any"  # any (ODER) | all (UND)
    conditions: list[VariantCondition] = field(default_factory=list)
    lights: list[str] = field(default_factory=list)  # empty = like normal
    light_mode: str = "normal"  # normal | scene | color
    scene: str | None = None
    rgb_color: list[int] | None = None
    brightness_pct: int | None = None
    off_seconds: float | None = None  # None = like normal, 0 = right away
    motion_time_from: str | None = None
    motion_time_to: str | None = None
    enabled: bool = True
    apply_immediately: bool = False  # react right away when condition becomes true/false

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "match": self.match,
            "conditions": [c.to_dict() for c in self.conditions],
            "lights": list(self.lights),
            "light_mode": self.light_mode,
            "scene": self.scene,
            "rgb_color": list(self.rgb_color) if self.rgb_color else None,
            "brightness_pct": self.brightness_pct,
            "off_seconds": self.off_seconds,
            "motion_time_from": self.motion_time_from,
            "motion_time_to": self.motion_time_to,
            "enabled": self.enabled,
            "apply_immediately": self.apply_immediately,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> RoomVariant | None:
        if not isinstance(raw, dict):
            return None
        time_from = _optional_hhmm(raw.get("motion_time_from"))
        time_to = _optional_hhmm(raw.get("motion_time_to"))
        if not (time_from and time_to):
            time_from = time_to = None
        return cls(
            name=str(raw.get("name") or "Variante").strip()[:60] or "Variante",
            match=_choice(raw.get("match"), ("any", "all"), "any"),
            conditions=_conditions(raw.get("conditions")),
            lights=_entity_list(raw.get("lights"), CONTROL_DOMAINS),
            light_mode=_choice(raw.get("light_mode"), VARIANT_LIGHT_MODES, "normal"),
            scene=_optional_entity(raw.get("scene"), ("scene",)),
            rgb_color=_optional_rgb(raw.get("rgb_color")),
            brightness_pct=_optional_int(raw.get("brightness_pct"), 1, 100),
            off_seconds=_optional_float(raw.get("off_seconds"), 0.0, 43200.0),
            motion_time_from=time_from,
            motion_time_to=time_to,
            enabled=bool(raw.get("enabled", True)),
            apply_immediately=bool(raw.get("apply_immediately", False)),
        )


# "rule": what the motion rule says (Tagesverlauf, scene or plain "Licht an").
LIGHT_CHOICE_MODES = ("light", "scene", "rule")
# „Ausnahme für eine Leuchte“. "off": motion does not switch it on, it has no Grundlicht.
LAMP_CHOICE_MODES = ("light", "scene", "off")
BASE_LAMP_CHOICE_MODES = (*LAMP_CHOICE_MODES, "preset")
BASE_LIGHT_KELVIN = 2200  # the warmest white most lamps can do
# „Ausnahme für eine Leuchte“ of the card „Helligkeit“. "always": however bright it is, motion
# switches it on and it stays on.
BRIGHTNESS_CHOICES = ("always",)


@dataclass
class LightChoice:
    """How a light looks: brightness and colour, scenes or a WLED preset."""

    mode: str = "light"
    brightness_pct: int = 100
    kelvin: int | None = None  # white; None = colour unchanged
    rgb: list[int] | None = None  # wins over kelvin
    scenes: list[str] = field(default_factory=list)
    preset: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "brightness_pct": self.brightness_pct,
            "kelvin": self.kelvin,
            "rgb": list(self.rgb) if self.rgb else None,
            "scenes": list(self.scenes),
            **({"preset": self.preset} if self.mode == "preset" else {}),
        }

    @classmethod
    def from_dict(
        cls, raw: Any, default: LightChoice, *, allow_rule: bool = False
    ) -> LightChoice:
        if not isinstance(raw, dict):
            return replace(default, scenes=list(default.scenes))
        modes = LIGHT_CHOICE_MODES if allow_rule else LIGHT_CHOICE_MODES[:2]
        scenes = _entity_list(raw.get("scenes"), ("scene",))
        mode = _choice(raw.get("mode"), modes, default.mode)
        rgb = _optional_rgb(raw.get("rgb"))
        return cls(
            mode=default.mode if mode == "scene" and not scenes else mode,
            brightness_pct=(
                _optional_int(raw.get("brightness_pct"), 1, 100) or default.brightness_pct
            ),
            kelvin=None if rgb else _optional_int(raw.get("kelvin"), 1500, 10000),
            rgb=rgb,
            scenes=scenes,
        )

    def coloured_like(self, other: LightChoice) -> LightChoice:
        """Without a colour of its own a lamp takes the one the other lamps get."""
        if self.kelvin or self.rgb:
            return self
        return replace(self, kelvin=other.kelvin, rgb=other.rgb)


def _own_looks(
    raw: Any, default: LightChoice, modes: tuple[str, ...] = ("light",)
) -> dict[str, LightChoice]:
    """Lamps with a light of their own, including choices that are still incomplete."""
    out: dict[str, LightChoice] = {}
    for lamp, value in raw.items() if isinstance(raw, dict) else ():
        if not isinstance(lamp, str) or _domain(lamp) not in CONTROL_DOMAINS:
            continue
        look = LightChoice.from_dict(value, default)
        value = value if isinstance(value, dict) else {}
        mode = _choice(value.get("mode"), modes, "light")
        preset = value.get("preset") if mode == "preset" else None
        out[lamp.strip()] = replace(
            look,
            mode=mode,
            scenes=look.scenes[:1] if mode == "scene" else [],
            preset=preset if isinstance(preset, str) and preset.strip() else None,
        )
    return out


DAY_POINT_TYPES = ("time", "sunrise", "sunset")


@dataclass
class DayPoint:
    """A time of day: a clock time, or sunrise/sunset plus/minus some minutes."""

    type: str = "time"
    time: str = "00:00"
    offset_minutes: int = 0

    def minute(self, sunrise: int | None, sunset: int | None) -> int | None:
        """Minutes after midnight today, None while the sun times are unknown."""
        if self.type == "time":
            return parse_hm(self.time)
        sun = sunrise if self.type == "sunrise" else sunset
        return None if sun is None else max(0, min(1439, sun + self.offset_minutes))

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "time": self.time, "offset_minutes": self.offset_minutes}

    @classmethod
    def from_dict(cls, raw: Any, default: DayPoint) -> DayPoint:
        if not isinstance(raw, dict):
            return default
        offset = _optional_int(raw.get("offset_minutes"), -720, 720)
        return cls(
            type=_choice(raw.get("type"), DAY_POINT_TYPES, default.type),
            time=_optional_hhmm(raw.get("time")) or default.time,
            offset_minutes=default.offset_minutes if offset is None else offset,
        )


@dataclass
class BaseLight:
    """Grundlicht: a dimmed light that is on when nobody needs light, e.g. at night.

    For the rules it counts as "off": motion and switches work as always, and wherever
    IQLight would switch the light off, the base light returns. Only a wall switch (or
    anyone else outside IQLight) switches it off completely.
    """

    enabled: bool = False
    always: bool = False  # day and night, `start` and `end` do not count then
    start: DayPoint = field(default_factory=lambda: DayPoint("sunset", "17:00"))
    end: DayPoint = field(default_factory=lambda: DayPoint("sunrise", "08:00"))
    light: LightChoice = field(
        default_factory=lambda: LightChoice(brightness_pct=1, kelvin=BASE_LIGHT_KELVIN)
    )
    lights: list[str] = field(default_factory=list)  # empty = every light of the room
    # Lamps with a light or a scene of their own (not used if `light` is a scene), or „Aus“:
    # without Grundlicht.
    own: dict[str, LightChoice] = field(default_factory=dict)
    # What motion switches on in this room, also while the base light itself is off;
    # see `ModeRoomSettings.motion_light`.
    motion: LightChoice = field(default_factory=lambda: LightChoice(mode="rule"))
    # Only while all of them hold (e.g. someone is at home), otherwise it goes off.
    conditions: list[VariantCondition] = field(default_factory=list)
    # While one of them holds the base light keeps its hands off (party, effect light).
    pause_conditions: list[VariantCondition] = field(default_factory=list)
    # Once switched off completely, it returns after the next time the light was on.
    # True: not before the next evening, motion then only gives light for its own time.
    stay_off: bool = False
    # What happens when a wall switch turns the light off: "return" goes back to
    # Grundlicht right away; "quiet_timer" turns off and restores Grundlicht once the
    # quiet-lock timer expires.
    after_switch: str = "quiet_timer"
    # Motion here brings it back right away (e.g. in the morning on the stairs).
    wake_sensors: list[str] = field(default_factory=list)
    # The mode's global default (never stored): a relay would be fully on, so it stays off.
    dim_only: bool = False

    def look(self, lamp: str) -> LightChoice:
        return self.own.get(lamp, self.light)

    def with_exceptions(self, lamps: dict[str, LightChoice]) -> BaseLight:
        """The mode's Grundlicht in a room where some lamps differ from it."""
        own = {lamp: look.coloured_like(self.light) for lamp, look in lamps.items()}
        return replace(self, own=own)

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "always": self.always,
            "start": self.start.to_dict(),
            "end": self.end.to_dict(),
            "light": self.light.to_dict(),
            "lights": list(self.lights),
            "own": {lamp: look.to_dict() for lamp, look in self.own.items()},
            "motion": self.motion.to_dict(),
            "conditions": [c.to_dict() for c in self.conditions],
            "pause_conditions": [c.to_dict() for c in self.pause_conditions],
            "stay_off": self.stay_off,
            "after_switch": self.after_switch,
            "wake_sensors": list(self.wake_sensors),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> BaseLight:
        base = cls()
        if not isinstance(raw, dict):
            return base
        light = LightChoice.from_dict(raw.get("light"), base.light)
        return cls(
            enabled=bool(raw.get("enabled", False)),
            always=bool(raw.get("always", False)),
            start=DayPoint.from_dict(raw.get("start"), base.start),
            end=DayPoint.from_dict(raw.get("end"), base.end),
            light=light,
            lights=_entity_list(raw.get("lights"), CONTROL_DOMAINS),
            own=_own_looks(raw.get("own"), light, BASE_LAMP_CHOICE_MODES),
            motion=LightChoice.from_dict(raw.get("motion"), base.motion, allow_rule=True),
            conditions=_conditions(raw.get("conditions")),
            pause_conditions=_conditions(raw.get("pause_conditions")),
            stay_off=bool(raw.get("stay_off", False)),
            after_switch=_choice(
                raw.get("after_switch"), BASE_LIGHT_AFTER_SWITCH, base.after_switch
            ),
            wake_sensors=_entity_list(raw.get("wake_sensors"), MOTION_DOMAINS),
        )

    @classmethod
    def global_from_dict(cls, raw: Any) -> BaseLight:
        """The mode's default for every room: nothing in it belongs to a single room."""
        base = cls.from_dict(raw)
        return replace(
            cls(),
            enabled=base.enabled,
            always=base.always,
            start=base.start,
            end=base.end,
            light=replace(base.light, mode="light", scenes=[]),
            conditions=base.conditions,
            pause_conditions=base.pause_conditions,
            stay_off=base.stay_off,
            after_switch=base.after_switch,
            dim_only=True,
        )


DEVICE_TRIGGER_KINDS = ("contact", "state", "power")
DEVICE_LIGHT_AFTER = ("room", "before", "off")
DEVICE_LIGHT_SUN = ("down", "up")
DEVICE_LIGHT_KELVIN = 6500  # white working light


@dataclass
class DeviceTrigger:
    """How a device tells that it needs its light."""

    entity_id: str
    # "contact": its door is open, "state": it reports one of `state` (several separated
    # by commas), "power": it uses at least `on_watt`, until it falls below `off_watt`.
    kind: str = "contact"
    state: str = "on"
    on_watt: float = 15.0
    off_watt: float = 10.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "entity_id": self.entity_id,
            "state": self.state,
            "on_watt": self.on_watt,
            "off_watt": self.off_watt,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> DeviceTrigger | None:
        if not isinstance(raw, dict):
            return None
        kind = _choice(raw.get("kind"), DEVICE_TRIGGER_KINDS, "contact")
        eid = str(raw.get("entity_id") or "").strip()
        wrong_kind = {
            "contact": _domain(eid) not in WINDOW_DOMAINS,
            "power": _domain(eid) != "sensor",
        }
        if "." not in eid or wrong_kind.get(kind):
            return None
        on_watt = _float(raw.get("on_watt"), cls.on_watt, 0.1, 100_000.0)
        return cls(
            entity_id=eid,
            kind=kind,
            state=str(raw.get("state", "on") or "").strip() if kind == "state" else "on",
            on_watt=on_watt,
            # Above the limit for "on" the light would go on and off all the time.
            off_watt=min(on_watt, _float(raw.get("off_watt"), cls.off_watt, 0.0, 100_000.0)),
        )


@dataclass
class RoomDevice:
    """The device's identity and inputs. States and watt limits belong to the mode."""

    id: str
    name: str
    triggers: list[tuple[str, str]]

    @classmethod
    def from_rule(cls, rule: DeviceLight) -> RoomDevice:
        return cls(rule.id, rule.name, [(t.kind, t.entity_id) for t in rule.triggers])

    def matches(self, other: RoomDevice) -> bool:
        return self.name == other.name and sorted(self.triggers) == sorted(other.triggers)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name,
            "triggers": [{"kind": kind, "entity_id": eid} for kind, eid in self.triggers],
        }

    def conditions(self, rule: DeviceLight) -> list[DeviceTrigger]:
        """Reordering/removing a sensor must never move its threshold to another sensor."""
        own = {(t.kind, t.entity_id): t for t in rule.triggers}
        result = []
        for kind, eid in self.triggers:
            if trigger := own.get((kind, eid)):
                result.append(trigger)
                continue
            # Never guess that e.g. a coffee machine's current status means "running".
            binary = _domain(eid) in ("binary_sensor", "switch", "input_boolean", "light")
            state = "" if kind == "state" and not binary else "on"
            result.append(DeviceTrigger(eid, kind, state=state))
        return result


@dataclass
class DeviceLight:
    """Gerätelicht: lamps that are bright while a device is running or its door is open.

    It goes before the Grundlicht, motion and wall switches, but only for its own lamps.
    """

    id: str
    name: str = ""
    enabled: bool = True
    triggers: list[DeviceTrigger] = field(default_factory=list)  # one of them is enough
    lights: list[str] = field(default_factory=list)
    brightness_pct: int = 100
    kelvin: int | None = DEVICE_LIGHT_KELVIN  # None: the lamps keep their colour
    # WLED strips load this preset once instead, other lamps get the light above.
    preset: str | None = None
    # The light stays on this long after the device. A short impulse is enough to see it.
    follow_seconds: float = 2.0
    max_minutes: float | None = None
    # What comes next: "room" = what the lamps would show without the device by now,
    # "before" = what they showed when it began, "off" = dark until the room needs light.
    after: str = "room"
    time_from: str | None = None
    time_to: str | None = None
    # Only while the sun is "down" or "up". The times above are kept, but do not count then.
    sun: str | None = None
    # True for saved mode rules. Running lights and older versions carry their own targets.
    room_device: bool = False

    @property
    def usable(self) -> bool:
        return bool(self.enabled and self.triggers and self.lights)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "triggers": [t.to_dict() for t in self.triggers],
            **({"room_device": True} if self.room_device else {"lights": list(self.lights)}),
            "brightness_pct": self.brightness_pct,
            "kelvin": self.kelvin,
            "preset": self.preset,
            "follow_seconds": self.follow_seconds,
            "max_minutes": self.max_minutes,
            "after": self.after,
            "time_from": self.time_from,
            "time_to": self.time_to,
            "sun": self.sun,
        }

    @classmethod
    def from_dict(cls, raw: Any, fallback_id: str = "geraet") -> DeviceLight | None:
        if not isinstance(raw, dict):
            return None
        triggers = raw.get("triggers")
        found = [DeviceTrigger.from_dict(t) for t in triggers] if isinstance(triggers, list) else []
        time_from = _optional_hhmm(raw.get("time_from"))
        time_to = _optional_hhmm(raw.get("time_to"))
        if not (time_from and time_to) or time_from == time_to:
            time_from = time_to = None
        preset = raw.get("preset")
        return cls(
            id=_slug(str(raw.get("id") or ""), fallback_id),
            name=str(raw.get("name") or "").strip()[:60],
            enabled=bool(raw.get("enabled", True)),
            triggers=[t for t in found if t][:10],
            lights=_entity_list(raw.get("lights"), CONTROL_DOMAINS),
            brightness_pct=_optional_int(raw.get("brightness_pct"), 1, 100) or 100,
            kelvin=(
                _optional_int(raw["kelvin"], 1500, 10000)
                if "kelvin" in raw
                else DEVICE_LIGHT_KELVIN
            ),
            preset=preset if isinstance(preset, str) and preset.strip() else None,
            follow_seconds=_float(raw.get("follow_seconds"), cls.follow_seconds, 0.0, 3600.0),
            max_minutes=_optional_float(raw.get("max_minutes"), 0.5, 1440.0),
            after=_choice(raw.get("after"), DEVICE_LIGHT_AFTER, "room"),
            room_device=raw.get("room_device") is True,
            time_from=time_from,
            time_to=time_to,
            sun=_choice(raw.get("sun"), DEVICE_LIGHT_SUN, "") or None,
        )


def _device_lights(raw: Any) -> list[DeviceLight]:
    out: dict[str, DeviceLight] = {}
    for number, value in enumerate(raw if isinstance(raw, list) else [], start=1):
        rule = DeviceLight.from_dict(value, f"geraet_{number}")
        if rule is None:
            continue
        while rule.id in out:
            rule.id += "_2"
        out[rule.id] = rule
    return list(out.values())


def _room_devices(raw: Any) -> list[RoomDevice]:
    # A room may contain the union of devices from several older modes.
    devices: dict[str, RoomDevice] = {}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("id") and (rule := DeviceLight.from_dict(item)):
                devices.setdefault(rule.id, RoomDevice.from_rule(rule))
    return list(devices.values())


def _device_targets(raw: Any) -> dict[str, list[str] | str]:
    if not isinstance(raw, dict):
        return {}
    return {
        key: ALL_TARGETS if ids == ALL_TARGETS else _entity_list(ids, CONTROL_DOMAINS)
        for key, ids in raw.items() if isinstance(key, str) and key
    }


@dataclass
class ModeRoomSettings:
    """How one room behaves while one mode is active."""

    use_defaults: bool = True
    use_global_motion: bool | None = None
    use_global_brightness: bool | None = None
    use_global_switch: bool | None = None
    use_global_window: bool | None = None
    # Not part of `use_defaults`: a room that already had its own start light before
    # this existed keeps it, every other room follows the mode.
    use_global_activate: bool | None = None
    # Not part of `use_defaults` either: the Grundlicht of the mode or the room's own one.
    use_global_base_light: bool | None = None
    # „Aus“: these rules do nothing in this room, named by their flag above. The flag and
    # the own values stay as they are for the way back; see `LightProfile.room_settings`.
    off: list[str] = field(default_factory=list)
    behavior: RoomBehavior = field(default_factory=RoomBehavior)
    on_activate: str = "keep"
    activate_scene: str | None = None
    # Fixed light settings for this room (ProfileItem dicts, validated in models.py).
    items: list[dict[str, Any]] = field(default_factory=list)
    motion_scene: str | None = None
    motion_off_action: str | None = None
    motion_off_scene: str | None = None
    switch_scene: str | None = None
    # Room time window for motion; works with "Global" and "Eigene" alike.
    motion_time_from: str | None = None
    motion_time_to: str | None = None
    sensor_overrides: dict[str, SensorOverride] = field(default_factory=dict)
    # „Ausnahmen“: lamps that do something else on motion (LAMP_CHOICE_MODES), under "Global"
    # and "Eigene" alike. Without a colour they take the one of the other lamps. A scene for
    # the room decides about all of its lamps.
    motion_light_overrides: dict[str, LightChoice] = field(default_factory=dict)
    switch_overrides: dict[str, SwitchOverride] = field(default_factory=dict)
    window_overrides: dict[str, WindowOverride] = field(default_factory=dict)
    # Tagesverlauf tweaks (room level, independent of Global/Eigene like the time window).
    daylight_scale: int = 100  # % of the plan brightness
    daylight_phases: dict[str, DaylightRoomPhase] = field(default_factory=dict)
    # Own ("Eigene") values of a category while it is set to "Global", so switching
    # back to "Eigene" brings them back. Key = use_global_* flag; only the panel reads it.
    parked: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Zustandsvarianten: the first enabled variant whose conditions hold wins.
    variants: list[RoomVariant] = field(default_factory=list)
    # Own light assignment in this mode, per motion sensor / switch: a list of
    # lights or ALL_TARGETS. Inputs not listed follow the room's assignment.
    motion_targets: dict[str, list[str] | str] = field(default_factory=dict)
    switch_targets: dict[str, list[str] | str] = field(default_factory=dict)
    power_rules: dict[str, PowerRule] = field(default_factory=dict)
    automation_actions: dict[str, str] = field(default_factory=dict)
    # Grundlicht: dimmed light without motion. The room's own one, it stays stored while the
    # room follows the mode (`use_global_base_light`).
    base_light: BaseLight = field(default_factory=BaseLight)
    # Gerätelicht, one entry for each device. Always the room's own, there is no global one.
    device_lights: list[DeviceLight] = field(default_factory=list)
    device_targets: dict[str, list[str] | str] = field(default_factory=dict)
    # „Ausnahmen“ while the room follows the mode: lamps with another Grundlicht or none.
    base_light_overrides: dict[str, LightChoice] = field(default_factory=dict)
    # „Ausnahmen“ of the brightness rules, under "Global" and "Eigene" alike: lamp -> one of
    # BRIGHTNESS_CHOICES.
    brightness_overrides: dict[str, str] = field(default_factory=dict)

    def lamps_apart(self) -> list[str]:
        """Lamps that have something of their own on motion, as Grundlicht or when it is
        bright. The room may only have them as part of a light group."""
        base = self.base_light_overrides if self.use_global_base_light else self.base_light.own
        sensors = (sensor.light_overrides for sensor in self.sensor_overrides.values())
        own = (self.motion_light_overrides, base, self.brightness_overrides, *sensors)
        return list(dict.fromkeys(lamp for lamps in own for lamp in lamps))

    @property
    def has_base_light(self) -> bool:
        """A light the mode itself sets in this room goes before the Grundlicht."""
        return self.base_light.enabled and self.on_activate not in MODE_LIGHT_ACTIONS

    @property
    def motion_light(self) -> LightChoice | None:
        """What motion gives in a room with Grundlicht, None = the normal motion rule."""
        if not self.has_base_light or self.base_light.motion.mode == "rule":
            return None
        return self.base_light.motion

    def __post_init__(self) -> None:
        if self.use_global_motion is None:
            self.use_global_motion = self.use_defaults
        if self.use_global_brightness is None:
            self.use_global_brightness = self.use_defaults
        if self.use_global_switch is None:
            self.use_global_switch = self.use_defaults
        if self.use_global_window is None:
            self.use_global_window = self.use_defaults
        if self.use_global_activate is None:
            self.use_global_activate = self.on_activate == "keep"
        if self.use_global_base_light is None:
            self.use_global_base_light = not self.base_light.enabled
        self.use_defaults = bool(
            self.use_global_motion
            and self.use_global_brightness
            and self.use_global_switch
            and self.use_global_window
        )

    def replace_lights(self, old: set[str], new: str | None = None) -> None:
        """Keep the mode's own light assignment when channels merge or a light goes."""
        replace_targets(self, old, new)
        for variant in self.variants:
            # An empty list means "all lights": never widen a variant by removing a light.
            variant.lights = _replace_ids(variant.lights, old, new) or variant.lights
        base = self.base_light
        base.lights = _replace_ids(base.lights, old, new) or base.lights
        _replace_keys(base.own, old, new)
        _replace_keys(self.motion_light_overrides, old, new)
        for sensor in self.sensor_overrides.values():
            _replace_keys(sensor.light_overrides, old, new)
        for device in self.device_lights:
            device.lights = _replace_ids(device.lights, old, new)
        _replace_keys(self.base_light_overrides, old, new)
        _replace_keys(self.brightness_overrides, old, new)
        parked = self.parked.get("use_global_motion", {}).get("motion_light_overrides")
        if isinstance(parked, dict):
            _replace_keys(parked, old, new)
        parked_sensors = self.parked.get("use_global_motion", {}).get("sensor_overrides")
        if isinstance(parked_sensors, dict):
            for sensor in parked_sensors.values():
                looks = sensor.get("light_overrides") if isinstance(sensor, dict) else None
                if isinstance(looks, dict):
                    _replace_keys(looks, old, new)

    def to_dict(self) -> dict[str, Any]:
        return {
            "use_defaults": self.use_defaults,
            "use_global_motion": bool(self.use_global_motion),
            "use_global_brightness": bool(self.use_global_brightness),
            "use_global_switch": bool(self.use_global_switch),
            "use_global_window": bool(self.use_global_window),
            "use_global_activate": bool(self.use_global_activate),
            "use_global_base_light": bool(self.use_global_base_light),
            "off": list(self.off),
            "behavior": self.behavior.to_dict(),
            "on_activate": self.on_activate,
            "activate_scene": self.activate_scene,
            "items": [dict(i) for i in self.items],
            "motion_scene": self.motion_scene,
            "motion_off_action": self.motion_off_action,
            "motion_off_scene": self.motion_off_scene,
            "switch_scene": self.switch_scene,
            "motion_time_from": self.motion_time_from,
            "motion_time_to": self.motion_time_to,
            "sensor_overrides": {k: v.to_dict() for k, v in self.sensor_overrides.items()},
            "motion_light_overrides": {
                k: v.to_dict() for k, v in self.motion_light_overrides.items()
            },
            "switch_overrides": {k: v.to_dict() for k, v in self.switch_overrides.items()},
            "window_overrides": {k: v.to_dict() for k, v in self.window_overrides.items()},
            "daylight_scale": self.daylight_scale,
            "daylight_phases": {
                k: v.to_dict() for k, v in self.daylight_phases.items() if not v.is_empty()
            },
            "parked": {k: dict(v) for k, v in self.parked.items()},
            "variants": [v.to_dict() for v in self.variants],
            "power_rules": {eid: rule.to_dict() for eid, rule in self.power_rules.items()},
            "automation_actions": dict(self.automation_actions),
            "motion_targets": _dump_targets(self.motion_targets),
            "switch_targets": _dump_targets(self.switch_targets),
            "base_light": self.base_light.to_dict(),
            "device_lights": [d.to_dict() for d in self.device_lights],
            "device_targets": _dump_targets(self.device_targets),
            "base_light_overrides": {k: v.to_dict() for k, v in self.base_light_overrides.items()},
            "brightness_overrides": dict(self.brightness_overrides),
        }

    @classmethod
    def from_dict(cls, raw: Any, defaults: RoomBehavior | None = None) -> ModeRoomSettings:
        if not isinstance(raw, dict):
            return cls(behavior=RoomBehavior.from_dict(None, defaults))
        sensors = _overrides(raw.get("sensor_overrides"), MOTION_DOMAINS, SensorOverride.from_dict)
        switches = _overrides(raw.get("switch_overrides"), SWITCH_DOMAINS, SwitchOverride.from_dict)
        windows = _overrides(raw.get("window_overrides"), WINDOW_DOMAINS, WindowOverride.from_dict)
        lamps = _own_looks(raw.get("motion_light_overrides"), LightChoice(), LAMP_CHOICE_MODES)
        off = raw.get("off")
        on_activate = _choice(raw.get("on_activate"), ACTIVATE_ACTIONS, "keep")
        behavior = RoomBehavior.from_dict(raw.get("behavior"), defaults)
        base = defaults or RoomBehavior()

        def flag(key: str, default: bool) -> bool:
            return bool(raw[key]) if key in raw else default

        legacy_default = bool(raw.get("use_defaults", True))
        use_global = {
            "use_global_motion": flag("use_global_motion", legacy_default),
            "use_global_brightness": flag("use_global_brightness", legacy_default),
            "use_global_switch": flag("use_global_switch", legacy_default),
            "use_global_window": flag("use_global_window", legacy_default),
        }

        def make_own(category: str, fields: tuple[str, ...]) -> None:
            """From "Global" to "Eigene" with the global values, so nothing changes."""
            use_global[category] = False
            for key in fields:
                setattr(behavior, key, getattr(base, key))

        # Sensor rules can override the shared defaults without changing their source.
        # Older switch and contact rules still move to a room-specific category.
        motion_scene = _optional_entity(raw.get("motion_scene"), ("scene",))
        if use_global["use_global_switch"] and any(o.is_active() for o in switches.values()):
            make_own("use_global_switch", SWITCH_CATEGORY_FIELDS)
        if use_global["use_global_window"] and any(
            o.action or o.scene or o.delay_seconds is not None for o in windows.values()
        ):
            make_own("use_global_window", ("window_action", "window_delay_seconds"))

        # Legacy room-level "Keine Bewegung" action: it used to win over the
        # global value even while the room was on "Global", so changing the global
        # rule did not reach that room. It now lives in the motion category:
        # dropped when it matches the global value, otherwise the room keeps it
        # visibly under "Eigene".
        legacy_off_action = _optional_choice(raw.get("motion_off_action"), MOTION_OFF_ACTIONS)
        if legacy_off_action:
            if use_global["use_global_motion"] and legacy_off_action != base.motion_off_action:
                make_own("use_global_motion", MOTION_CATEGORY_FIELDS)
            if not use_global["use_global_motion"]:
                behavior.motion_off_action = legacy_off_action

        # Time window: stored on room level (independent of Global/Eigene).
        time_from = time_to = None
        if "motion_time_from" in raw or "motion_time_to" in raw:
            time_from = _optional_hhmm(raw.get("motion_time_from"))
            time_to = _optional_hhmm(raw.get("motion_time_to"))
        elif not use_global["use_global_motion"]:
            time_from, time_to = behavior.motion_time_from, behavior.motion_time_to
        if not (time_from and time_to):
            time_from = time_to = None

        use_defaults = all(use_global.values())
        use_global["use_global_activate"] = flag("use_global_activate", on_activate == "keep")
        items = raw.get("items")
        variants = [RoomVariant.from_dict(x) for x in raw.get("variants") or []]
        return cls(
            use_defaults=use_defaults,
            **use_global,
            # Missing before v0.37.0: a room that uses its own Grundlicht keeps it.
            use_global_base_light=(
                bool(raw["use_global_base_light"]) if "use_global_base_light" in raw else None
            ),
            off=[flag for flag in CATEGORIES if isinstance(off, list) and flag in off],
            behavior=behavior,
            on_activate=on_activate,
            activate_scene=_optional_entity(raw.get("activate_scene"), ("scene",)),
            items=[i for i in items if isinstance(i, dict)] if isinstance(items, list) else [],
            motion_scene=motion_scene,
            motion_off_action=None,
            motion_off_scene=_optional_entity(raw.get("motion_off_scene"), ("scene",)),
            switch_scene=_optional_entity(raw.get("switch_scene"), ("scene",)),
            motion_time_from=time_from,
            motion_time_to=time_to,
            sensor_overrides=sensors,
            motion_light_overrides=lamps,
            switch_overrides=switches,
            window_overrides=windows,
            daylight_scale=int(_optional_int(raw.get("daylight_scale"), 10, 200) or 100),
            daylight_phases=_room_phases(raw.get("daylight_phases")),
            variants=[v for v in variants if v is not None][:10],
            power_rules=_overrides(raw.get("power_rules"), ("switch",), PowerRule.from_dict),
            automation_actions={
                eid: action for eid, action in _overrides(
                    raw.get("automation_actions"), ("automation",),
                    lambda action: _optional_choice(action, ("on", "off", "keep")),
                ).items() if action is not None
            },
            motion_targets=_mode_targets(raw.get("motion_targets"), MOTION_DOMAINS),
            switch_targets=_mode_targets(raw.get("switch_targets"), SWITCH_DOMAINS),
            base_light=BaseLight.from_dict(raw.get("base_light")),
            device_lights=_device_lights(raw.get("device_lights")),
            device_targets=_device_targets(raw.get("device_targets")),
            base_light_overrides=_own_looks(
                raw.get("base_light_overrides"), LightChoice(brightness_pct=1),
                BASE_LAMP_CHOICE_MODES,
            ),
            brightness_overrides={
                lamp: choice for lamp, choice in _overrides(
                    raw.get("brightness_overrides"), CONTROL_DOMAINS,
                    lambda choice: _optional_choice(choice, BRIGHTNESS_CHOICES),
                ).items() if choice is not None
            },
            # A category on "Eigene" uses its live values; a parked copy is stale then.
            parked=_parked(raw.get("parked"), use_global),
        )


def _overrides[T](raw: Any, domains: tuple[str, ...], parse: Callable[[Any], T]) -> dict[str, T]:
    """Own rules of single sensors, switches or windows."""
    out: dict[str, T] = {}
    for eid, value in raw.items() if isinstance(raw, dict) else ():
        if not isinstance(eid, str) or _domain(eid) not in domains:
            continue
        if _domain(eid) == DEVICE_TRIGGER_DOMAIN and not is_device_trigger_id(eid.strip()):
            continue
        out[eid.strip()] = parse(value)
    return out


def _room_phases(raw: Any) -> dict[str, DaylightRoomPhase]:
    out: dict[str, DaylightRoomPhase] = {}
    for pid, value in raw.items() if isinstance(raw, dict) else ():
        phase = DaylightRoomPhase.from_dict(value)
        if isinstance(pid, str) and pid.strip() and not phase.is_empty():
            out[pid.strip()] = phase
    return out


def _parked(raw: Any, use_global: dict[str, bool]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for key in PARKED_KEYS if isinstance(raw, dict) else ():
        value = raw.get(key)
        if isinstance(value, dict) and value and use_global[key]:
            out[key] = _with_quiet(value) if key == "use_global_switch" else value
    return out


def _with_quiet(parked: dict[str, Any]) -> dict[str, Any]:
    """Own switch rules parked before v0.39.0: one time was used for both, see RoomBehavior."""
    behavior = parked.get("behavior")
    if not isinstance(behavior, dict) or "switch_pause_minutes" not in behavior:
        return parked
    quiet = behavior.get("switch_quiet_minutes", behavior["switch_pause_minutes"])
    return {**parked, "behavior": {**behavior, "switch_quiet_minutes": quiet}}


def _room_automations(raw: Any) -> dict[str, list[str]]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for eid, modes in raw.items():
        if not isinstance(eid, str) or _domain(eid.strip()) != "automation":
            continue
        ids = modes if isinstance(modes, list) else []
        out[eid.strip()] = list(dict.fromkeys(str(m).strip() for m in ids if str(m).strip()))
    return out


ALL_TARGETS = "all"


def replace_targets(
    owner: Room | ModeRoomSettings, old: set[str], new: str | None = None
) -> None:
    """Keep empty selections explicit. Removing the last lamp must not select all."""
    for mapping in (owner.motion_targets, owner.switch_targets, owner.device_targets):
        for source, targets in mapping.items():
            if targets != ALL_TARGETS:
                mapping[source] = _replace_ids(targets, old, new)


def _replace_ids(ids: list[str], old: set[str], new: str | None) -> list[str]:
    """`ids` with every entity of `old` replaced by `new` (or dropped)."""
    replaced = (new if e in old else e for e in ids)
    return list(dict.fromkeys(e for e in replaced if e is not None))


def _replace_keys(mapping: dict[str, Any], old: set[str], new: str | None) -> None:
    """The settings of every entity of `old` go to `new` (or are dropped)."""
    for lamp in [t for t in mapping if t in old]:
        value = mapping.pop(lamp)
        if new is not None:
            mapping[new] = value


def _dump_targets(mapping: dict[str, list[str] | str]) -> dict[str, list[str] | str]:
    return {k: (v if v == ALL_TARGETS else list(v)) for k, v in mapping.items()}


def _mode_targets(raw: Any, input_domains: tuple[str, ...]) -> dict[str, list[str] | str]:
    """Validate a mode's own light assignment (input -> lights or ALL_TARGETS)."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str] | str] = {}
    for source, value in raw.items():
        if not isinstance(source, str) or _domain(source.strip()) not in input_domains:
            continue
        if value == ALL_TARGETS:
            out[source.strip()] = ALL_TARGETS
        elif isinstance(value, list):
            out[source.strip()] = _entity_list(value, CONTROL_DOMAINS)
    return out


PARKED_KEYS = (
    "use_global_motion",
    "use_global_brightness",
    "use_global_switch",
    "use_global_window",
    "use_global_activate",
)
# Not a flag like the others: the Gerätelicht has no global rule, it can only be „Aus“.
DEVICE_LIGHTS = "device_lights"
CATEGORIES = (*PARKED_KEYS, "use_global_base_light", DEVICE_LIGHTS)
# What „Aus“ means for the rules of a room, see `ModeRoomSettings.off`.
OFF_BEHAVIOR: dict[str, dict[str, Any]] = {
    "use_global_motion": {"motion_enabled": False},
    "use_global_brightness": {
        "motion_max_lux": None,
        "motion_bright_off_seconds": None,
        "motion_only_when_dark": False,
    },
    "use_global_switch": {"switch_action": "ignore"},
    "use_global_window": {"window_action": "normal", "window_delay_seconds": 0.0},
}


def new_room_id(name: str, existing: set[str] | dict[str, Any]) -> str:
    base = _slug(name)
    rid = base
    suffix = 2
    while rid in existing:
        rid = f"{base}_{suffix}"
        suffix += 1
    return rid
