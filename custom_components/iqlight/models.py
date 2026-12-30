"""Data models and serialization for IQLight."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from .combined_lights import CombinedLight, LightCalibration
from .const import (
    DEFAULT_TRANSITION,
    FREE_DESIGN_PROFILE_ID,
    NORMAL_PROFILE_ID,
    SEED_VERSION,
    SUPPORTED_ITEM_DOMAINS,
)
from .daylight import DaylightPlan
from .room_models import (
    ACTIVATE_LIGHT_FIELDS,
    DEVICE_LIGHTS,
    OFF_BEHAVIOR,
    BaseLight,
    ModeRoomSettings,
    Room,
    RoomBehavior,
)

_LOGGER = logging.getLogger(__name__)

_ID_RE = re.compile(r"[^a-z0-9_]+")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def slugify_id(text: str, fallback: str = "profil") -> str:
    """Create a clean lowercase slug ID from a German display name."""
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


def normalize_hex_color(color: str | None, default: str = "#3b82f6") -> str:
    """Validate #RRGGBB color strings."""
    if isinstance(color, str) and _COLOR_RE.match(color.strip()):
        return color.strip().lower()
    return default


def entity_domain(entity_id: str) -> str:
    """Return the Home Assistant domain prefix for an entity_id."""
    if "." not in entity_id:
        return ""
    return entity_id.split(".", 1)[0].strip().lower()


def _parse_channels(value: Any, count: int, label: str, eid: str) -> list[int] | None:
    """Validate a colour tuple with `count` 0..255 channels (RGBW, RGBWW)."""
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != count:
        raise ValueError(f"Ungültige {label} für {eid}")
    return [max(0, min(255, int(round(float(c))))) for c in value]


@dataclass
class ProfileItem:
    """Single entity target inside a lighting profile."""

    entity_id: str
    state: str = "on"  # "on" | "off" | "activate" | "option"
    name: str = ""
    area_id: str | None = None
    brightness: int | None = None  # 1..255
    color_temp_kelvin: int | None = None
    rgb_color: list[int] | None = None
    rgbw_color: list[int] | None = None
    rgbww_color: list[int] | None = None
    hs_color: list[float] | None = None
    xy_color: list[float] | None = None
    effect: str | None = None
    option: str | None = None
    transition: float | None = None

    @property
    def domain(self) -> str:
        return entity_domain(self.entity_id)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "entity_id": self.entity_id,
            "state": self.state,
        }
        if self.name:
            data["name"] = self.name
        if self.area_id:
            data["area_id"] = self.area_id
        if self.brightness is not None:
            data["brightness"] = self.brightness
        if self.color_temp_kelvin is not None:
            data["color_temp_kelvin"] = self.color_temp_kelvin
        if self.rgb_color is not None:
            data["rgb_color"] = list(self.rgb_color)
        if self.rgbw_color is not None:
            data["rgbw_color"] = list(self.rgbw_color)
        if self.rgbww_color is not None:
            data["rgbww_color"] = list(self.rgbww_color)
        if self.hs_color is not None:
            data["hs_color"] = list(self.hs_color)
        if self.xy_color is not None:
            data["xy_color"] = list(self.xy_color)
        if self.effect is not None:
            data["effect"] = self.effect
        if self.option is not None:
            data["option"] = self.option
        if self.transition is not None:
            data["transition"] = self.transition
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ProfileItem:
        if not isinstance(raw, dict):
            raise ValueError("Profil-Eintrag muss ein Objekt sein")
        eid = str(raw.get("entity_id", "")).strip()
        dom = entity_domain(eid)
        if dom not in SUPPORTED_ITEM_DOMAINS:
            raise ValueError(f"Nicht unterstützte Entität: {eid!r}")

        state = str(raw.get("state", "on")).strip().lower()
        if dom == "scene":
            state = "activate"
        elif dom in ("select", "input_select"):
            state = "option"
        elif state not in ("on", "off"):
            state = "on"

        bri = raw.get("brightness")
        if bri is not None:
            bri = max(1, min(255, int(round(float(bri)))))

        ctk = raw.get("color_temp_kelvin")
        if ctk is not None:
            ctk = max(1500, min(10000, int(round(float(ctk)))))

        rgb = raw.get("rgb_color")
        if rgb is not None:
            if not isinstance(rgb, (list, tuple)) or len(rgb) != 3:
                raise ValueError(f"Ungültige rgb_color für {eid}")
            rgb = [max(0, min(255, int(round(float(c))))) for c in rgb]

        rgbw = _parse_channels(raw.get("rgbw_color"), 4, "rgbw_color", eid)
        rgbww = _parse_channels(raw.get("rgbww_color"), 5, "rgbww_color", eid)

        hs = raw.get("hs_color")
        if hs is not None:
            if not isinstance(hs, (list, tuple)) or len(hs) != 2:
                raise ValueError(f"Ungültige hs_color für {eid}")
            hs = [float(hs[0]), float(hs[1])]

        xy = raw.get("xy_color")
        if xy is not None:
            if not isinstance(xy, (list, tuple)) or len(xy) != 2:
                raise ValueError(f"Ungültige xy_color für {eid}")
            xy = [float(xy[0]), float(xy[1])]

        effect = raw.get("effect")
        if effect is not None:
            effect = str(effect).strip() or None

        option = raw.get("option")
        if option is not None:
            option = str(option).strip() or None

        trans = raw.get("transition")
        if trans is not None:
            trans = max(0.0, min(60.0, float(trans)))

        return cls(
            entity_id=eid,
            state=state,
            name=str(raw.get("name", "")).strip(),
            area_id=(str(raw["area_id"]).strip() or None) if raw.get("area_id") else None,
            brightness=bri,
            color_temp_kelvin=ctk,
            rgb_color=rgb,
            rgbw_color=rgbw,
            rgbww_color=rgbww,
            hs_color=hs,
            xy_color=xy,
            effect=effect,
            option=option,
            transition=trans,
        )


@dataclass
class LightProfile:
    """Complete lighting profile with snapshot items and lock policy."""

    id: str
    name: str
    icon: str = "mdi:lightbulb-group"
    color: str = "#3b82f6"
    description: str = ""
    builtin: bool = False
    lock_automations: bool = True
    locked_areas: list[str] = field(default_factory=list)
    sync_blockers: list[str] = field(default_factory=list)
    items: list[ProfileItem] = field(default_factory=list)
    transition: float = DEFAULT_TRANSITION
    switch_settle_seconds: float = 2.0
    repeat_count: int = 1
    repeat_delay_seconds: float = 20.0
    auto_reset_entity: str | None = None
    auto_reset_state: str = "on"
    sort_order: int = 100
    room_defaults: RoomBehavior = field(default_factory=RoomBehavior)
    # Grundlicht of every room on "Global".
    base_light: BaseLight = field(default_factory=lambda: BaseLight(dim_only=True))
    rooms: dict[str, ModeRoomSettings] = field(default_factory=dict)
    updated_at: float = field(default_factory=time.time)

    def room_settings(self, room_id: str) -> ModeRoomSettings:
        """Per-room settings of this mode (fresh defaults if the room is not configured)."""
        settings = self.rooms.get(room_id)
        if settings is None:
            settings = ModeRoomSettings(behavior=RoomBehavior.from_dict(None, self.room_defaults))
        tweaked = settings.daylight_phases or settings.daylight_scale != 100
        if settings.use_global_motion and tweaked:
            # "Global": the room follows the global Tagesverlauf; room tweaks stay
            # stored (back on "Eigene") but do not apply.
            settings = replace(settings, daylight_phases={}, daylight_scale=100)
        if settings.use_global_activate:
            d = self.room_defaults
            settings = replace(
                settings,
                on_activate=d.activate_action,
                behavior=replace(
                    settings.behavior, **{key: getattr(d, key) for key in ACTIVATE_LIGHT_FIELDS}
                ),
            )
        if settings.use_global_base_light:
            base = self.base_light.with_exceptions(settings.base_light_overrides)
            settings = replace(settings, base_light=base)
        for flag in settings.off:
            if flag == "use_global_activate":
                settings = replace(settings, on_activate="keep")
            elif flag == "use_global_base_light":
                settings = replace(settings, base_light=replace(settings.base_light, enabled=False))
            elif flag == "use_global_switch":
                settings = replace(settings, switch_overrides={})
            elif flag == "use_global_window":
                settings = replace(settings, window_overrides={})
            elif flag == DEVICE_LIGHTS:
                settings = replace(settings, device_lights=[])
        return settings

    def room_behavior(self, room_id: str, relay: bool = False) -> RoomBehavior:
        """Effective rules for a room: merged per category from mode defaults or room rules.

        `relay`: the room only has on/off lights; categories on Global then use the
        mode's relay defaults (motion on + off timer, switch action) instead of the
        light ones (no daylight, no dimming).
        """
        settings = self.rooms.get(room_id)
        if settings is None:
            settings = ModeRoomSettings(behavior=RoomBehavior(**self.room_defaults.to_dict()))
        merged = self._merged_behavior(settings)
        if self.room_settings(room_id).motion_light is not None:
            merged.motion_daylight = False  # the Grundlicht says how bright motion makes it
        if relay:
            d = self.room_defaults
            if settings.use_global_motion:
                merged.motion_enabled = d.relay_motion_enabled
                merged.motion_off_minutes = d.relay_motion_off_minutes
                merged.motion_off_action = "off"
            merged.motion_daylight = False
            merged.motion_dim_before_off = False
            if settings.use_global_switch:
                merged.switch_action = d.relay_switch_action
        for flag in settings.off:
            merged = replace(merged, **OFF_BEHAVIOR.get(flag, {}))
        return merged

    def _merged_behavior(self, settings: ModeRoomSettings) -> RoomBehavior:
        d = self.room_defaults
        b = settings.behavior
        g_motion = settings.use_global_motion
        g_bright = settings.use_global_brightness
        g_switch = settings.use_global_switch
        g_window = settings.use_global_window
        return RoomBehavior(
            motion_enabled=d.motion_enabled if g_motion else b.motion_enabled,
            motion_off_minutes=d.motion_off_minutes if g_motion else b.motion_off_minutes,
            motion_off_auto=d.motion_off_auto if g_motion else b.motion_off_auto,
            motion_off_action=d.motion_off_action if g_motion else b.motion_off_action,
            motion_lux_sensor=d.motion_lux_sensor if g_bright else b.motion_lux_sensor,
            motion_max_lux=d.motion_max_lux if g_bright else b.motion_max_lux,
            motion_bright_off_seconds=(
                d.motion_bright_off_seconds if g_bright else b.motion_bright_off_seconds
            ),
            motion_only_when_dark=d.motion_only_when_dark if g_bright else b.motion_only_when_dark,
            motion_time_from=(
                settings.motion_time_from
                if settings.motion_time_from
                else (d.motion_time_from if g_motion else None)
            ),
            motion_time_to=(
                settings.motion_time_to
                if settings.motion_time_from
                else (d.motion_time_to if g_motion else None)
            ),
            motion_daylight=d.motion_daylight if g_motion else b.motion_daylight,
            motion_brightness_pct=(
                d.motion_brightness_pct if g_motion else b.motion_brightness_pct
            ),
            motion_kelvin=d.motion_kelvin if g_motion else b.motion_kelvin,
            motion_rgb=d.motion_rgb if g_motion else b.motion_rgb,
            motion_dim_before_off=(
                d.motion_dim_before_off if g_motion else b.motion_dim_before_off
            ),
            motion_dim_percent=d.motion_dim_percent if g_motion else b.motion_dim_percent,
            motion_dim_seconds=d.motion_dim_seconds if g_motion else b.motion_dim_seconds,
            switch_action=d.switch_action if g_switch else b.switch_action,
            switch_brightness_pct=d.switch_brightness_pct if g_switch else b.switch_brightness_pct,
            switch_pause_minutes=d.switch_pause_minutes if g_switch else b.switch_pause_minutes,
            switch_quiet_minutes=d.switch_quiet_minutes if g_switch else b.switch_quiet_minutes,
            switch_kelvin=d.switch_kelvin if g_switch else b.switch_kelvin,
            window_action=d.window_action if g_window else b.window_action,
            window_delay_seconds=(
                d.window_delay_seconds if g_window else b.window_delay_seconds
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "icon": self.icon,
            "color": self.color,
            "description": self.description,
            "builtin": self.builtin,
            "lock_automations": self.lock_automations,
            "locked_areas": list(self.locked_areas),
            "sync_blockers": list(self.sync_blockers),
            "items": [item.to_dict() for item in self.items],
            "transition": self.transition,
            "switch_settle_seconds": self.switch_settle_seconds,
            "repeat_count": self.repeat_count,
            "repeat_delay_seconds": self.repeat_delay_seconds,
            "auto_reset_entity": self.auto_reset_entity,
            "auto_reset_state": self.auto_reset_state,
            "sort_order": self.sort_order,
            "room_defaults": self.room_defaults.to_dict(),
            "base_light": self.base_light.to_dict(),
            "rooms": {rid: r.to_dict() for rid, r in self.rooms.items()},
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> LightProfile:
        if not isinstance(raw, dict):
            raise ValueError("Profil muss ein Objekt sein")
        name = str(raw.get("name", "")).strip()
        if not name:
            raise ValueError("Profilname darf nicht leer sein")
        pid = str(raw.get("id", "")).strip() or slugify_id(name)
        if not pid:
            raise ValueError("Profil-ID darf nicht leer sein")

        icon = str(raw.get("icon", "mdi:lightbulb-group")).strip() or "mdi:lightbulb-group"
        if not icon.startswith("mdi:"):
            icon = "mdi:lightbulb-group"

        sync_blockers = [
            str(b).strip()
            for b in raw.get("sync_blockers", [])
            if isinstance(b, str) and b.strip().startswith("input_boolean.")
        ]
        locked_areas = [
            str(a).strip() for a in raw.get("locked_areas", []) if isinstance(a, str) and a.strip()
        ]
        items = [ProfileItem.from_dict(item) for item in raw.get("items", [])]

        auto_reset_entity = raw.get("auto_reset_entity")
        if isinstance(auto_reset_entity, str):
            auto_reset_entity = auto_reset_entity.strip() or None
        else:
            auto_reset_entity = None

        room_defaults = RoomBehavior.from_dict(
            raw.get("room_defaults"), _default_behavior(pid)
        )
        rooms: dict[str, ModeRoomSettings] = {}
        raw_rooms = raw.get("rooms")
        if isinstance(raw_rooms, dict):
            for rid, rdata in raw_rooms.items():
                if not isinstance(rid, str) or not rid.strip():
                    continue
                settings = ModeRoomSettings.from_dict(rdata, room_defaults)
                # Validate fixed light items with the same rules as profile items.
                settings.items = [ProfileItem.from_dict(i).to_dict() for i in settings.items]
                if settings.on_activate == "scene" and not settings.activate_scene:
                    settings.on_activate = "keep"
                rooms[rid.strip()] = settings

        return cls(
            id=pid,
            name=name,
            icon=icon,
            color=normalize_hex_color(raw.get("color")),
            description=str(raw.get("description", "")).strip(),
            builtin=bool(raw.get("builtin", pid == NORMAL_PROFILE_ID)),
            lock_automations=bool(raw.get("lock_automations", pid != NORMAL_PROFILE_ID)),
            locked_areas=locked_areas,
            sync_blockers=sync_blockers,
            items=items,
            transition=max(0.0, min(60.0, float(raw.get("transition", DEFAULT_TRANSITION)))),
            switch_settle_seconds=max(0.0, min(30.0, float(raw.get("switch_settle_seconds", 2.0)))),
            repeat_count=max(1, min(3, int(raw.get("repeat_count", 1)))),
            repeat_delay_seconds=max(1.0, min(120.0, float(raw.get("repeat_delay_seconds", 20.0)))),
            auto_reset_entity=auto_reset_entity,
            auto_reset_state=str(raw.get("auto_reset_state", "on")).strip() or "on",
            sort_order=int(raw.get("sort_order", 100)),
            room_defaults=room_defaults,
            base_light=BaseLight.global_from_dict(raw.get("base_light")),
            rooms=rooms,
            updated_at=float(raw.get("updated_at", time.time())),
        )


# Behaviour of a freshly created mode: party-like modes own the light, so motion
# sensors and wall switches leave it alone. Only "Natürliches Licht" runs on motion.
_EVENT_BEHAVIOR = {
    "motion_enabled": False,
    "switch_action": "ignore",
    "switch_pause_minutes": 0.0,
    "window_action": "normal",
}


COPY_PARTS = (DEVICE_LIGHTS,)


def copy_mode_rules(
    source: LightProfile,
    target: LightProfile,
    room_ids: list[str] | None = None,
    include_defaults: bool = False,
    part: str | None = None,
) -> LightProfile:
    """Return ``target`` with room rules copied from ``source``.

    ``room_ids`` limits the copy to these rooms; ``None`` makes the target's
    room rules identical to the source's. ``include_defaults`` also copies the mode's global
    room defaults (Globale Vorgaben incl. Grundlicht). Name, icon, scenes/items and all other
    mode settings of the target stay untouched. ``part`` copies only this part of the rules
    of these rooms (``COPY_PARTS``), the others stay as they are in the target.
    """
    src = source.to_dict()
    data = target.to_dict()
    src_rooms = src.get("rooms") or {}
    if part is not None:
        rooms = data.setdefault("rooms", {})
        for rid in src_rooms if room_ids is None else room_ids:
            rules = src_rooms.get(rid) or {}
            own = rooms.setdefault(rid, {})
            own[part] = rules.get(part) or []
            own["off"] = [flag for flag in own.get("off") or [] if flag != part]
            if part in (rules.get("off") or []):
                own["off"].append(part)
        data["updated_at"] = time.time()
        return LightProfile.from_dict(data)
    if room_ids is None:
        data["rooms"] = dict(src_rooms)
        if include_defaults:
            data["room_defaults"] = src.get("room_defaults")
            data["base_light"] = src.get("base_light")
        data["updated_at"] = time.time()
        return LightProfile.from_dict(data)
    rooms = dict(data.get("rooms") or {})
    for rid in room_ids:
        if rid in src_rooms:
            rooms[rid] = src_rooms[rid]
        else:
            # Source has no own rules for this room: target falls back to defaults too.
            rooms.pop(rid, None)
    data["rooms"] = rooms
    if include_defaults:
        data["room_defaults"] = src.get("room_defaults")
        data["base_light"] = src.get("base_light")
    data["updated_at"] = time.time()
    return LightProfile.from_dict(data)


def _default_behavior(profile_id: str) -> RoomBehavior:
    if profile_id == NORMAL_PROFILE_ID:
        return RoomBehavior()
    if profile_id == FREE_DESIGN_PROFILE_ID:
        return RoomBehavior.from_dict(
            {"motion_enabled": False, "switch_action": "toggle", "switch_pause_minutes": 0}
        )
    return RoomBehavior.from_dict(_EVENT_BEHAVIOR)


OLD_NORMAL_NAME = "Normal / Automatik"
NORMAL_NAME = "Natürliches Licht"

# Starter modes Marco asked for. They are ordinary modes: editable and deletable.
STARTER_MODES: tuple[dict[str, Any], ...] = (
    {
        "id": "besuch_abends",
        "name": "Besuch abends",
        "icon": "mdi:account-group",
        "color": "#f97316",
        "description": "Feste Lichtstimmung für Gäste, Bewegungsmelder und Schalter ruhen.",
        "sort_order": 20,
    },
    {
        "id": "besuch_draussen",
        "name": "Besuch draußen",
        "icon": "mdi:pine-tree-variant-outline",
        "color": "#14b8a6",
        "description": "Garten und Terrasse fest beleuchtet, innen läuft die Bewegung weiter.",
        "sort_order": 30,
        "room_defaults": {
            "motion_enabled": True,
            "switch_action": "bright",
            "switch_pause_minutes": 10,
            "window_action": "normal",
        },
    },
    {
        "id": "halloween",
        "name": "Halloween",
        "icon": "mdi:halloween",
        "color": "#ea580c",
        "description": "Gruselige Farben, keine Bewegungsmelder.",
        "sort_order": 40,
    },
    {
        "id": "weihnachten",
        "name": "Weihnachten",
        "icon": "mdi:pine-tree",
        "color": "#dc2626",
        "description": "Warme Weihnachtsstimmung, keine Bewegungsmelder.",
        "sort_order": 50,
    },
    {
        "id": "geburtstag",
        "name": "Geburtstag",
        "icon": "mdi:cake-variant",
        "color": "#ec4899",
        "description": "Partylicht zum Geburtstag, Schalter gesperrt.",
        "sort_order": 60,
    },
    {
        "id": "silvester",
        "name": "Silvester",
        "icon": "mdi:party-popper",
        "color": "#eab308",
        "description": "Partylicht zum Jahreswechsel, Schalter gesperrt.",
        "sort_order": 70,
    },
)


def starter_modes() -> dict[str, LightProfile]:
    out: dict[str, LightProfile] = {}
    for raw in STARTER_MODES:
        profile = LightProfile.from_dict({**raw, "builtin": False, "lock_automations": True})
        out[profile.id] = profile
    return out


def default_profiles() -> dict[str, LightProfile]:
    """Return the profiles of a new installation; only "Natürliches Licht" is protected."""
    return {
        NORMAL_PROFILE_ID: LightProfile(
            id=NORMAL_PROFILE_ID,
            name=NORMAL_NAME,
            icon="mdi:white-balance-sunny",
            color="#10b981",
            description=(
                "Alltag: Bewegungsmelder schalten pro Raum die hinterlegte Szene, "
                "Lichtschalter pausieren die Bewegung."
            ),
            builtin=True,
            lock_automations=False,
            items=[],
            sort_order=0,
        ),
        FREE_DESIGN_PROFILE_ID: LightProfile(
            id=FREE_DESIGN_PROFILE_ID,
            name="Freies Design",
            icon="mdi:palette-outline",
            color="#8b5cf6",
            description=(
                "Sperrt die Automatik, ohne ein Licht zu verändern – "
                "ideal zum freien Gestalten."
            ),
            lock_automations=True,
            items=[],
            sort_order=10,
            room_defaults=_default_behavior(FREE_DESIGN_PROFILE_ID),
        ),
    }


@dataclass
class GlobalSettings:
    """Global non-intrusive settings for IQLight."""

    enabled: bool = True
    # Room switches: only used while the master switch is off, so single rooms can be
    # handed to IQLight one by one while the old automations are being replaced.
    enabled_rooms: list[str] = field(default_factory=list)
    default_transition: float = DEFAULT_TRANSITION
    auto_backup_before_activate: bool = True
    sync_blockers_enabled: bool = False  # Off by default: never touch existing helpers unasked
    global_sync_blockers: list[str] = field(default_factory=list)
    default_auto_reset_entity: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "enabled_rooms": list(self.enabled_rooms),
            "default_transition": self.default_transition,
            "auto_backup_before_activate": self.auto_backup_before_activate,
            "sync_blockers_enabled": self.sync_blockers_enabled,
            "global_sync_blockers": list(self.global_sync_blockers),
            "default_auto_reset_entity": self.default_auto_reset_entity,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> GlobalSettings:
        if not isinstance(raw, dict):
            return cls()
        blockers = [
            str(b).strip()
            for b in raw.get("global_sync_blockers", [])
            if isinstance(b, str) and b.strip().startswith("input_boolean.")
        ]
        reset_ent = raw.get("default_auto_reset_entity")
        reset_ent = reset_ent.strip() or None if isinstance(reset_ent, str) else None
        enabled_rooms: list[str] = []
        for rid in raw.get("enabled_rooms") or []:
            if isinstance(rid, str) and rid.strip() and rid.strip() not in enabled_rooms:
                enabled_rooms.append(rid.strip())
        return cls(
            enabled=bool(raw.get("enabled", True)),
            enabled_rooms=enabled_rooms,
            default_transition=max(
                0.0, min(60.0, float(raw.get("default_transition", DEFAULT_TRANSITION)))
            ),
            auto_backup_before_activate=bool(raw.get("auto_backup_before_activate", True)),
            sync_blockers_enabled=bool(raw.get("sync_blockers_enabled", False)),
            global_sync_blockers=blockers,
            default_auto_reset_entity=reset_ent,
        )


@dataclass
class UndoSnapshot:
    """Automatic backup captured right before activating a profile."""

    captured_at: float
    previous_profile_id: str
    target_profile_id: str
    items: list[ProfileItem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "captured_at": self.captured_at,
            "previous_profile_id": self.previous_profile_id,
            "target_profile_id": self.target_profile_id,
            "items": [item.to_dict() for item in self.items],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> UndoSnapshot | None:
        if not isinstance(raw, dict):
            return None
        items = []
        for entry in raw.get("items", []):
            try:
                items.append(ProfileItem.from_dict(entry))
            except ValueError:
                continue
        return cls(
            captured_at=float(raw.get("captured_at", time.time())),
            previous_profile_id=str(raw.get("previous_profile_id", NORMAL_PROFILE_ID)),
            target_profile_id=str(raw.get("target_profile_id", NORMAL_PROFILE_ID)),
            items=items,
        )


@dataclass
class Configuration:
    """Top-level persisted IQLight configuration."""

    profiles: dict[str, LightProfile] = field(default_factory=default_profiles)
    settings: GlobalSettings = field(default_factory=GlobalSettings)
    rooms: dict[str, Room] = field(default_factory=dict)
    combined_lights: dict[str, CombinedLight] = field(default_factory=dict)
    light_calibrations: dict[str, LightCalibration] = field(default_factory=dict)
    daylight: DaylightPlan = field(default_factory=DaylightPlan)
    seed_version: int = 0
    # Placement in the overview and companion apps. Never controls any light.
    display_rooms: dict[str, str] = field(default_factory=dict)
    # What `from_dict` had to leave out because it is damaged.
    unreadable: list[str] = field(default_factory=list)

    def ensure_seeded(self) -> None:
        """Add starter modes once; deleted starter modes stay deleted afterwards."""
        if self.seed_version >= SEED_VERSION:
            return
        if self.seed_version < 2:
            for pid, profile in {**default_profiles(), **starter_modes()}.items():
                self.profiles.setdefault(pid, profile)
            normal = self.profiles.get(NORMAL_PROFILE_ID)
            if normal is not None and normal.name == OLD_NORMAL_NAME:
                normal.name = NORMAL_NAME
                normal.icon = "mdi:white-balance-sunny"
        if self.seed_version < 3:
            self._adopt_shared_lux_sensor()
        if self.seed_version < 4:
            # Marco: with motion the light simply goes on, following the Tagesverlauf.
            normal = self.profiles.get(NORMAL_PROFILE_ID)
            if normal is not None:
                normal.room_defaults.motion_daylight = True
        self.seed_version = SEED_VERSION

    def _adopt_shared_lux_sensor(self) -> None:
        """Make the one lux sensor all rooms share the global one (once).

        Older versions kept the house sensor only on the rooms, so the room view
        showed it under "Global" while the global defaults said "no sensor".
        """
        sensors = {r.lux_sensor for r in self.rooms.values() if r.lux_sensor}
        if len(sensors) != 1:
            return
        sensor = sensors.pop()
        for profile in self.profiles.values():
            if not profile.room_defaults.motion_lux_sensor:
                profile.room_defaults.motion_lux_sensor = sensor

    def valid_display_rooms(self, values: Any) -> dict[str, str]:
        """Forget removed rooms/lights, including overrides left by old clients."""
        if not isinstance(values, dict) or not values:
            return {}
        lights = {light for room in self.rooms.values() for light in room.lights}
        return {
            light: dest
            for light, dest in values.items()
            if light in lights and isinstance(dest, str) and dest in self.rooms
        }

    def ordered_rooms(self) -> list[Room]:
        return sorted(self.rooms.values(), key=lambda r: (r.sort_order, r.name.lower(), r.id))

    def bind_devices(self, profile: LightProfile) -> None:
        for rid, settings in profile.rooms.items():
            if room := self.rooms.get(rid):
                room.bind_devices(settings)

    def ordered_combined_lights(self) -> list[CombinedLight]:
        return sorted(self.combined_lights.values(), key=lambda cl: (cl.name.lower(), cl.id))

    def ensure_builtins(self) -> None:
        if NORMAL_PROFILE_ID not in self.profiles:
            self.profiles[NORMAL_PROFILE_ID] = default_profiles()[NORMAL_PROFILE_ID]
        normal = self.profiles[NORMAL_PROFILE_ID]
        normal.builtin = True
        normal.lock_automations = False
        # These two never switch lights themselves.
        normal.items = []
        free_design = self.profiles.get(FREE_DESIGN_PROFILE_ID)
        if free_design is not None:
            free_design.items = []
            # Protected up to v0.32.2, deletable since then.
            free_design.builtin = False

    def ordered_profiles(self) -> list[LightProfile]:
        return sorted(
            self.profiles.values(),
            key=lambda p: (p.sort_order, p.name.lower(), p.id),
        )

    def to_dict(self) -> dict[str, Any]:
        self.ensure_builtins()
        return {
            "profiles": {pid: p.to_dict() for pid, p in self.profiles.items()},
            "settings": self.settings.to_dict(),
            "rooms": {rid: r.to_dict() for rid, r in self.rooms.items()},
            "combined_lights": {cid: cl.to_dict() for cid, cl in self.combined_lights.items()},
            "light_calibrations": {
                eid: cal.to_dict() for eid, cal in self.light_calibrations.items()
            },
            "daylight": self.daylight.to_dict(),
            "seed_version": self.seed_version,
            "display_rooms": dict(self.display_rooms),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> Configuration:
        if not isinstance(raw, dict):
            cfg = cls()
            cfg.ensure_builtins()
            cfg.ensure_seeded()
            return cfg
        unreadable: list[str] = []

        def _entries(key: str, kind: str, parse: Callable[[dict[str, Any]], Any]) -> dict[str, Any]:
            """One damaged entry must not keep all others from loading."""
            entries: dict[str, Any] = {}
            stored = raw.get(key)
            for eid, data in stored.items() if isinstance(stored, dict) else ():
                if not isinstance(data, dict):
                    continue
                try:
                    entry = parse({**data, "id": data.get("id") or eid})
                except (TypeError, ValueError) as err:
                    name = f"{kind} „{data.get('name') or eid}“"
                    _LOGGER.error("IQLight kann %s nicht lesen: %s", name, err)
                    unreadable.append(name)
                    continue
                entries[entry.id] = entry
            return entries

        light_calibrations: dict[str, LightCalibration] = {}
        raw_cals = raw.get("light_calibrations", {})
        if isinstance(raw_cals, dict):
            for eid, cdata in raw_cals.items():
                if not isinstance(eid, str) or entity_domain(eid) != "light":
                    continue
                if not isinstance(cdata, dict):
                    continue
                cal = LightCalibration.from_dict(cdata)
                if cal != LightCalibration():
                    light_calibrations[eid] = cal
        try:
            seed_version = int(raw.get("seed_version", 0))
        except (TypeError, ValueError):
            seed_version = 0
        cfg = cls(
            profiles=_entries("profiles", "Modus", LightProfile.from_dict),
            settings=GlobalSettings.from_dict(raw.get("settings")),
            rooms=_entries("rooms", "Raum", Room.from_dict),
            combined_lights=_entries(
                "combined_lights", "Kombi-Leuchte", CombinedLight.from_dict
            ),
            light_calibrations=light_calibrations,
            daylight=DaylightPlan.from_dict(raw.get("daylight")),
            seed_version=seed_version,
            unreadable=unreadable,
        )
        cfg.display_rooms = cfg.valid_display_rooms(raw.get("display_rooms"))
        cfg.ensure_builtins()
        cfg.ensure_seeded()
        # A legacy device in several modes takes its base lamps from Natürliches Licht
        # if present, independently of the user's mode order.
        for profile in sorted(cfg.ordered_profiles(), key=lambda p: p.id != NORMAL_PROFILE_ID):
            cfg.bind_devices(profile)
        return cfg


@dataclass
class ExecutionResult:
    """Outcome summary of applying a profile or restoring a snapshot."""

    profile_id: str
    applied: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "applied": self.applied,
            "skipped": self.skipped,
            "errors": list(self.errors),
            "timestamp": self.timestamp,
        }
