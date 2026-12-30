"""Live Home Assistant state snapshot helpers for IQLight."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .combined_lights import (
    CombinedLight,
    LightCalibration,
    detect_combined_candidates,
    uncalibrate_profile_item,
)
from .const import DOMAIN
from .device_triggers import async_discover_device_triggers
from .models import ProfileItem, entity_domain
from .wled_devices import WLED_DEVICE_PREFIX, device_light, device_preset

_UNAVAILABLE_STATES = {"unavailable", "unknown", "none", ""}


def _resolve_area_id(
    entity_id: str,
    ent_reg: er.EntityRegistry | None,
    dev_reg: dr.DeviceRegistry | None,
) -> str | None:
    if ent_reg is None:
        return None
    entry = ent_reg.async_get(entity_id)
    if entry is None:
        return None
    if entry.area_id:
        return entry.area_id
    if entry.device_id and dev_reg is not None:
        dev = dev_reg.async_get(entry.device_id)
        if dev is not None and dev.area_id:
            return dev.area_id
    return None


def _is_preset_select(entity_id: str, state: State) -> bool:
    """Return True if a select entity looks like a WLED / lighting preset selector."""
    low = entity_id.lower()
    if any(
        token in low
        for token in (
            "_voreinstellung",
            "_preset",
            "wled_",
            "_szene",
            "_scene",
        )
    ):
        return True
    fn = str(state.attributes.get("friendly_name", "")).lower()
    return any(token in fn for token in ("voreinstellung", "preset"))


def _channels(value: Any, count: int) -> list[int] | None:
    if isinstance(value, (list, tuple)) and len(value) == count:
        try:
            return [int(round(float(c))) for c in value]
        except (TypeError, ValueError):
            return None
    return None


def _state_to_item(
    state: State,
    area_id: str | None = None,
) -> ProfileItem | None:
    """Convert a live HA State object into a ProfileItem, or None if unusable."""
    eid = state.entity_id
    dom = entity_domain(eid)
    raw_state = str(state.state).strip()
    if raw_state.lower() in _UNAVAILABLE_STATES:
        return None

    friendly = str(state.attributes.get("friendly_name", eid))

    if dom == "light":
        if raw_state.lower() == "off":
            return ProfileItem(entity_id=eid, state="off", name=friendly, area_id=area_id)
        attrs = state.attributes
        color_mode = str(attrs.get("color_mode") or "").lower()
        brightness = attrs.get("brightness")
        ctk = attrs.get("color_temp_kelvin")
        rgb = attrs.get("rgb_color")
        hs = attrs.get("hs_color")
        xy = attrs.get("xy_color")
        effect = attrs.get("effect")
        if isinstance(effect, str) and effect.lower() in ("none", "solid", ""):
            effect = None

        # Prefer the active color representation to avoid conflicting parameters on turn_on
        use_ctk: int | None = None
        use_rgb: list[int] | None = None
        use_rgbw: list[int] | None = None
        use_rgbww: list[int] | None = None
        use_hs: list[float] | None = None
        use_xy: list[float] | None = None
        if color_mode == "color_temp" and ctk is not None:
            use_ctk = int(round(float(ctk)))
        elif color_mode == "rgbww" and _channels(attrs.get("rgbww_color"), 5):
            use_rgbww = _channels(attrs.get("rgbww_color"), 5)
        elif color_mode == "rgbw" and _channels(attrs.get("rgbw_color"), 4):
            use_rgbw = _channels(attrs.get("rgbw_color"), 4)
        elif color_mode in ("rgb", "rgbw", "rgbww") and rgb is not None:
            use_rgb = [int(round(float(c))) for c in rgb]
        elif color_mode == "xy" and xy is not None:
            use_xy = [float(xy[0]), float(xy[1])]
        elif color_mode == "hs" and hs is not None:
            use_hs = [float(hs[0]), float(hs[1])]
        elif rgb is not None:
            use_rgb = [int(round(float(c))) for c in rgb]
        elif ctk is not None:
            use_ctk = int(round(float(ctk)))

        return ProfileItem(
            entity_id=eid,
            state="on",
            name=friendly,
            area_id=area_id,
            brightness=int(round(float(brightness))) if brightness is not None else None,
            color_temp_kelvin=use_ctk,
            rgb_color=use_rgb,
            rgbw_color=use_rgbw,
            rgbww_color=use_rgbww,
            hs_color=use_hs,
            xy_color=use_xy,
            effect=str(effect) if effect else None,
        )

    if dom == "switch":
        return ProfileItem(
            entity_id=eid,
            state="on" if raw_state.lower() == "on" else "off",
            name=friendly,
            area_id=area_id,
        )

    if dom in ("select", "input_select"):
        return ProfileItem(
            entity_id=eid,
            state="option",
            name=friendly,
            area_id=area_id,
            option=raw_state,
        )

    if dom == "scene":
        return ProfileItem(entity_id=eid, state="activate", name=friendly, area_id=area_id)

    return None


def capture_live_items(
    hass: HomeAssistant,
    *,
    areas: list[str] | None = None,
    entities: list[str] | None = None,
    include_off: bool = False,
    include_presets: bool = True,
    skip_light_groups: bool = True,
    exclude_entities: set[str] | None = None,
    calibrations: dict[str, LightCalibration] | None = None,
) -> list[ProfileItem]:
    """Capture live lighting states from Home Assistant into ProfileItems."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    area_filter = {a.strip() for a in (areas or []) if a and a.strip()}
    explicit_entities = [e.strip() for e in (entities or []) if e and e.strip()]

    candidates: list[State] = []
    if explicit_entities:
        for eid in explicit_entities:
            st = hass.states.get(eid)
            if st is not None:
                candidates.append(st)
    else:
        for st in hass.states.async_all():
            if exclude_entities and st.entity_id in exclude_entities:
                continue
            dom = entity_domain(st.entity_id)
            if dom == "light":
                if skip_light_groups and (
                    st.attributes.get("is_hue_group")
                    or isinstance(st.attributes.get("entity_id"), (list, tuple))
                ):
                    continue
                if not include_off and st.state.lower() != "on":
                    continue
                candidates.append(st)
            elif include_presets and dom in ("select", "input_select"):
                if _is_preset_select(st.entity_id, st):
                    candidates.append(st)

    items: list[ProfileItem] = []
    seen: set[str] = set()
    for st in sorted(candidates, key=lambda s: s.entity_id):
        if st.entity_id in seen:
            continue
        area_id = _resolve_area_id(st.entity_id, ent_reg, dev_reg)
        if area_filter and not explicit_entities and area_id not in area_filter:
            continue
        item = _state_to_item(st, area_id=area_id)
        if item is None:
            continue
        if not explicit_entities and not include_off and item.state == "off":
            continue
        seen.add(st.entity_id)
        items.append(uncalibrate_profile_item(item, (calibrations or {}).get(st.entity_id)))

    return items


_UNDO_DOMAINS = ("light", "switch", "select", "input_select")


def affected_entities(hass: HomeAssistant, items: list[ProfileItem]) -> list[str]:
    """Return all entities a profile will change, including the members of its scenes.

    Scenes cannot be "undone" themselves, but their member entities (listed in the
    scene's ``entity_id`` attribute) can be backed up and restored individually.
    """
    result: list[str] = []
    seen: set[str] = set()

    def _add(eid: str) -> None:
        if eid not in seen and entity_domain(eid) in _UNDO_DOMAINS:
            seen.add(eid)
            result.append(eid)

    for item in items:
        if item.domain == "scene":
            st = hass.states.get(item.entity_id)
            members = st.attributes.get("entity_id") if st is not None else None
            if isinstance(members, (list, tuple)):
                for member in members:
                    if isinstance(member, str):
                        _add(member)
        else:
            _add(item.entity_id)
    return result


MOTION_CLASSES = ("motion", "occupancy", "presence")
WINDOW_CLASSES = ("window", "door", "opening", "garage_door")
_MOTION_NAME_RE = re.compile(
    r"motion|beweg|pr[äa]senz|belegung|occupancy|presence|\bbwm\b", re.I
)
_WINDOW_NAME_RE = re.compile(r"fenster|t[üu]r|window|door|kontakt", re.I)
_BUTTON_EVENT_HINT_RE = re.compile(
    r"press|push|click|release|hold|tap|button|turn|rotate|single|double|triple|long|short",
    re.I,
)


def _entity_platform(entity_id: str, ent_reg: er.EntityRegistry | None) -> str:
    if ent_reg is None:
        return ""
    entry = ent_reg.async_get(entity_id)
    if entry is None:
        return ""
    return str(getattr(entry, "platform", "") or "").lower()


def _integration_namer(hass: HomeAssistant):
    """Return a cached lookup platform -> human integration name (e.g. "Z-Wave")."""
    try:
        from homeassistant.loader import async_get_loaded_integration
    except ImportError:  # pragma: no cover - test stub without loader
        async_get_loaded_integration = None
    cache: dict[str, str] = {}

    def name(platform: str) -> str:
        if not platform:
            return ""
        if platform not in cache:
            title = ""
            if async_get_loaded_integration is not None:
                try:
                    title = str(async_get_loaded_integration(hass, platform).name or "")
                except Exception:  # noqa: BLE001 - integration not loaded / unknown
                    title = ""
            cache[platform] = title or platform.replace("_", " ").title()
        return cache[platform]

    return name


def _detect_light_kind(
    entity_id: str, state: State, ent_reg: er.EntityRegistry | None
) -> tuple[str, str]:
    platform = _entity_platform(entity_id, ent_reg)
    low = entity_id.lower()
    if platform == "iqlight" or "iqlight_combined_id" in state.attributes:
        return "iqlight_cct", "iqlight"
    if state.attributes.get("is_hue_group"):
        return "hue_group", platform or "hue"
    if isinstance(state.attributes.get("entity_id"), (list, tuple)) or platform == "group":
        return "group", platform or "group"
    if platform == "hue":
        return "hue", "hue"
    if platform == "wled" or "wled" in low:
        return "wled", platform or "wled"
    if platform == "shelly" or "shelly" in low:
        return "shelly", platform or "shelly"
    if platform == "matter":
        return "matter", "matter"
    return "other", platform


def _iter_devices(dev_reg: dr.DeviceRegistry) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for dev in dev_reg.devices:
        if isinstance(dev, str):  # older Home Assistant versions iterate over the IDs
            dev = dev_reg.async_get(dev)
        if dev is None or dev.disabled_by:
            continue
        name = str(dev.name_by_user or dev.name or dev.id).strip()
        out.append({"device_id": dev.id, "name": name, "area_id": dev.area_id})
    out.sort(key=lambda d: (d["name"].lower(), d["device_id"]))
    return out


# Entities offered as conditions of Zustandsvarianten (state is compared as text).
_CONDITION_DOMAINS = (
    "input_boolean",
    "switch",
    "binary_sensor",
    "alarm_control_panel",
    "input_select",
    "select",
    "person",
    "media_player",
)
# Besides these, what can tell that a device is running (Gerätelicht).
_DEVICE_DOMAINS = ("vacuum", "fan", "climate", "humidifier", "water_heater", "cover", "lock")


def build_catalog(
    hass: HomeAssistant,
    *,
    combined_lights: list[CombinedLight] | None = None,
    device_triggers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return HA areas, lights, scenes, preset selects, and blocker input_booleans for the UI."""
    area_reg = ar.async_get(hass)
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    backing_channels = {
        eid
        for cl in (combined_lights or [])
        for eid in (cl.warm_entity_id, cl.cold_entity_id)
    }
    devices = _iter_devices(dev_reg)
    catalog: dict[str, list[dict[str, Any]]] = {
        "areas": [
            {"area_id": a.id, "name": a.name}
            for a in sorted(area_reg.async_list_areas(), key=lambda x: x.name.lower())
        ],
        "devices": devices,
        "wled_devices": _wled_devices(hass, devices, ent_reg),
        "lights": [],
        "scenes": [],
        "presets": [],
        "switches": [],
        "blockers": [],
        "motion": [],
        "windows": [],
        "buttons": [],
        "lux": [],
        "automations": [],
        "condition_entities": [],
        "device_states": [],
        "power_sensors": [],
        "combined_candidates": detect_combined_candidates(hass, combined_lights),
    }
    integration_name = _integration_namer(hass)

    for st in sorted(hass.states.async_all(), key=lambda s: s.entity_id):
        eid = st.entity_id
        dom = entity_domain(eid)
        platform = _entity_platform(eid, ent_reg)
        entry = {
            "entity_id": eid,
            "name": str(st.attributes.get("friendly_name", eid)),
            "area_id": _resolve_area_id(eid, ent_reg, dev_reg),
            "platform": platform,
            "integration": integration_name(platform),
        }
        named = {"entity_id": eid, "name": entry["name"], "state": st.state}
        # Lamp and preset of one strip belong together.
        wled = {}
        if platform == "wled" and ent_reg and (device_id := ent_reg.async_get(eid).device_id):
            wled["device_id"] = device_id

        if dom == "light":
            light = _light_entry(st, entry, ent_reg) | wled
            if eid in backing_channels:
                light |= {"secondary": True, "combined_backing": True}
            catalog["lights"].append(light)
        elif dom == "scene":
            if platform == DOMAIN:
                continue  # our own „Natürliches Licht“: in IQLight that is the Tagesverlauf
            catalog["scenes"].append(
                {
                    "entity_id": eid,
                    "name": entry["name"],
                    "area_id": entry["area_id"],
                    "group_name": st.attributes.get("group_name"),
                    "members": _members(st),
                }
            )
        elif dom in ("select", "input_select") and _is_preset_select(eid, st):
            catalog["presets"].append(_preset_entry(st, entry) | wled)
        elif dom == "switch":
            catalog["switches"].append(
                {**entry, "state": st.state, "kind": "switch", "secondary": True}
            )
        elif dom == "input_boolean":
            catalog["blockers"].append(named)
        elif dom == "automation":
            catalog["automations"].append({**named, "area_id": entry["area_id"]})

        if dom in _CONDITION_DOMAINS:
            catalog["condition_entities"].append(named)
        if platform != DOMAIN:
            _add_device_states(catalog, st, named)
        _add_room_inputs(catalog, st, entry)

    known = {b["entity_id"] for b in catalog["buttons"]}
    for trigger in device_triggers or []:
        eid = trigger.get("entity_id")
        if isinstance(eid, str) and eid not in known:
            known.add(eid)
            catalog["buttons"].append(trigger)
    return catalog


def _members(st: State) -> list[str]:
    """What a light group or a scene consists of; Hue scenes do not say it."""
    members = st.attributes.get("entity_id")
    return [m for m in members if isinstance(m, str)] if isinstance(members, (list, tuple)) else []


def _light_entry(
    st: State, entry: dict[str, Any], ent_reg: er.EntityRegistry | None
) -> dict[str, Any]:
    kind, platform = _detect_light_kind(st.entity_id, st, ent_reg)
    attrs = st.attributes
    return {
        **entry,
        "state": st.state,
        "brightness": attrs.get("brightness"),
        "rgb_color": attrs.get("rgb_color"),
        "color_temp_kelvin": attrs.get("color_temp_kelvin"),
        "is_group": kind in ("hue_group", "group"),
        "members": _members(st),
        "kind": kind,
        "platform": platform,
        "supported_color_modes": list(attrs.get("supported_color_modes") or []),
        "effect_list": list(attrs.get("effect_list") or [])[:60],
    }


def _preset_entry(st: State, entry: dict[str, Any]) -> dict[str, Any]:
    low = st.entity_id.lower()
    is_wled = entry["platform"] == "wled" or any(
        part in low for part in ("wled", "_voreinstellung", "_preset")
    )
    return {
        **entry,
        "state": st.state,
        "options": list(st.attributes.get("options", [])),
        "kind": "wled_preset" if is_wled else "scene_select",
    }


def _add_device_states(
    catalog: dict[str, list[dict[str, Any]]], st: State, named: dict[str, Any]
) -> None:
    """What tells that a device is running: its power, or a state in words."""
    dom, attrs = entity_domain(st.entity_id), st.attributes
    device_class = attrs.get("device_class")
    unit = attrs.get("unit_of_measurement")
    if dom == "sensor" and (device_class == "power" or unit in ("W", "kW")):
        catalog["power_sensors"].append({**named, "unit": unit})
    elif dom in _DEVICE_DOMAINS or (
        dom == "sensor"
        and not unit
        and not attrs.get("state_class")
        and device_class not in ("timestamp", "date")
        and len(st.state) <= 60
    ):
        options = attrs.get("options")
        options = [str(o) for o in options][:40] if isinstance(options, (list, tuple)) else []
        catalog["device_states"].append({**named, "options": options})


def _add_room_inputs(
    catalog: dict[str, list[dict[str, Any]]], st: State, entry: dict[str, Any]
) -> None:
    """Sensors, windows and buttons of a room. An entity may appear in several lists."""
    eid = st.entity_id
    dom = entity_domain(eid)
    device_class = str(st.attributes.get("device_class") or "")
    entry = {**entry, "device_class": device_class}
    secondary = {**entry, "secondary": True}
    label = f"{eid} {entry['name']}"

    if dom == "binary_sensor" and (
        device_class in MOTION_CLASSES or (not device_class and _MOTION_NAME_RE.search(label))
    ):
        catalog["motion"].append(entry)
    elif dom == "input_boolean":
        catalog["motion"].append(secondary)
    elif dom == "binary_sensor" and (
        device_class in WINDOW_CLASSES or (not device_class and _WINDOW_NAME_RE.search(label))
    ):
        catalog["windows"].append(entry)
    elif dom == "sensor" and device_class == "illuminance":
        catalog["lux"].append(entry)

    if dom == "event":
        types = st.attributes.get("event_types")
        no_button = (
            isinstance(types, (list, tuple))
            and types
            and not any(_BUTTON_EVENT_HINT_RE.search(str(t)) for t in types)
        )
        catalog["buttons"].append(secondary if no_button else entry)
    elif dom in ("input_button", "button") or (
        dom == "sensor" and eid.endswith(("_action", "_click"))
    ):
        catalog["buttons"].append(entry)
    elif dom in ("switch", "input_boolean") or (
        dom == "binary_sensor" and device_class not in (*MOTION_CLASSES, *WINDOW_CLASSES)
    ):
        catalog["buttons"].append(secondary)


def _wled_devices(
    hass: HomeAssistant, devices: list[dict[str, Any]], ent_reg: er.EntityRegistry | None
) -> list[dict[str, Any]]:
    """WLED strips as one target each, whatever segments they are divided into."""
    if not devices or ent_reg is None:
        return []
    wled_ids = {
        entry.device_id
        for entry in ent_reg.entities.values()
        if getattr(entry, "platform", None) == "wled" and entry.device_id
    }
    out = []
    for device in devices:
        if device["device_id"] not in wled_ids:
            continue
        target = WLED_DEVICE_PREFIX + device["device_id"]
        light = device_light(hass, target)
        preset = device_preset(hass, target)
        if not (light or preset):
            continue
        state = hass.states.get(light) if light else None
        preset_state = hass.states.get(preset) if preset else None
        out.append(
            {
                **device,
                "entity_id": target,
                "kind": "wled_device",
                "platform": "wled",
                "state": state.state if state else "unavailable",
                "light_entity_id": light,
                "preset_entity_id": preset,
                "options": (
                    list(preset_state.attributes.get("options") or []) if preset_state else []
                ),
            }
        )
    return out


async def async_build_catalog(
    hass: HomeAssistant,
    *,
    combined_lights: list[CombinedLight] | None = None,
    configured_switches: set[str] | list[str] | None = None,
) -> dict[str, Any]:
    """Build catalog including asynchronously discovered HA device triggers."""
    dev_triggers = await async_discover_device_triggers(
        hass,
        configured_ids=set(configured_switches or ()),
        integration_name=_integration_namer(hass),
    )
    return build_catalog(
        hass,
        combined_lights=combined_lights,
        device_triggers=dev_triggers,
    )
