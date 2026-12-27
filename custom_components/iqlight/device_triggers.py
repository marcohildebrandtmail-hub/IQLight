"""Home Assistant device-trigger support for IQLight wall switches and buttons.

Devices integrated via Zigbee2MQTT/MQTT, ZHA, BTHome, Z-Wave Central Scene, etc.
often expose button presses only as HA device triggers (no ``event.*`` or
``sensor.*_action`` entity). This module provides:

- a compact, URL-safe canonical switch ID (``device_trigger.<d>:<id>:<type>:<sub>``)
  free of ``|`` and ``~`` so frontend attribute splits remain safe,
- discovery + classification of device triggers for the IQLight catalog,
- YAML/dict parsing so users can also paste HA trigger YAML directly.
"""

from __future__ import annotations

import logging
import re
import textwrap
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, unquote

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

_LOGGER = logging.getLogger(__name__)

DEVICE_TRIGGER_DOMAIN = "device_trigger"
_PREFIX = f"{DEVICE_TRIGGER_DOMAIN}."

_EXCLUDED_DOMAINS = frozenset({"bambu_lab", "samsungtv", "webostv"})
_EXCLUDED_TYPES = frozenset(
    {
        "battery_level",
        "voltage",
        "temperature",
        "power",
        "current",
        "energy",
    }
)
_BUTTON_DOMAINS = frozenset(
    {
        "zha",
        "deconz",
        "homematicip_local",
        "hcu_integration",
        "bthome",
        "shelly",
        "hue",
        "lutron_caseta",
        "insteon",
        "knx",
        "esphome",
        "tuya",
        "matter",
    }
)
_BUTTON_TYPE_RE = re.compile(
    r"action|button|press|push|click|tap|single|double|triple|hold|short|long|toggle",
    re.I,
)
_MQTT_PRIMARY_SUB_RE = re.compile(
    r"click|press|single|double|triple|hold|up|down|left|right|toggle|\bon\b|\boff\b|\d",
    re.I,
)
_MQTT_SECONDARY_SUB_RE = re.compile(r"release|vibration|tilt|drop", re.I)
_SECONDARY_TYPE_RE = re.compile(
    r"release|repeat|btn_up|btn_down|press_long_stop",
    re.I,
)


def _enc(value: str | int | None) -> str:
    if value is None:
        return ""
    return quote(str(value).strip(), safe="-_.")


def encode_device_trigger(
    domain: str,
    device_id: str,
    trig_type: str,
    subtype: str | int | None = "",
) -> str:
    """Encode a Home Assistant device trigger into a canonical IQLight switch ID."""
    dom = str(domain or "").strip()
    dev = str(device_id or "").strip()
    ttype = str(trig_type or "").strip()
    if not dom or not dev or not ttype:
        raise ValueError("domain, device_id und type dürfen nicht leer sein")
    return f"{_PREFIX}{_enc(dom)}:{_enc(dev)}:{_enc(ttype)}:{_enc(subtype)}"


def parse_device_trigger(switch_id: str) -> dict[str, Any] | None:
    """Decode a canonical ``device_trigger.*`` ID into an HA trigger config dict."""
    if not isinstance(switch_id, str) or not switch_id.startswith(_PREFIX):
        return None
    rest = switch_id[len(_PREFIX) :]
    parts = rest.split(":")
    if len(parts) != 4:
        return None
    dom, dev, trig_type, subtype = (unquote(p).strip() for p in parts)
    if not dom or not dev or not trig_type:
        return None
    cfg: dict[str, Any] = {
        "platform": "device",
        "domain": dom,
        "device_id": dev,
        "type": trig_type,
    }
    if subtype != "":
        cfg["subtype"] = int(subtype) if dom == "hue" and subtype.isdigit() else subtype
    return cfg


def device_exists(hass: HomeAssistant, device_id: str) -> bool:
    return dr.async_get(hass).async_get(device_id) is not None


async def trigger_config(hass: HomeAssistant, parsed: dict[str, Any]) -> dict[str, Any]:
    """Return the complete trigger of a parsed ID, as the device itself describes it.

    An ID holds device, type and subtype. Z-Wave and Tasmota need more fields (endpoint,
    property, discovery_id, …), which only the device knows.
    """
    from homeassistant.components.device_automation import (
        DeviceAutomationType,
        async_get_device_automation_platform,
    )

    platform = await async_get_device_automation_platform(
        hass, parsed["domain"], DeviceAutomationType.TRIGGER
    )
    wanted = (parsed["type"], str(parsed.get("subtype", "")))
    for trigger in await platform.async_get_triggers(hass, parsed["device_id"]):
        subtype = trigger.get("subtype")
        if (trigger["type"], "" if subtype is None else str(subtype).strip()) == wanted:
            return dict(trigger)
    return parsed


def is_device_trigger_id(value: str) -> bool:
    """Return True if `value` is a valid encoded ``device_trigger.*`` ID."""
    return parse_device_trigger(value) is not None


def _unwrap_trigger_mapping(raw_obj: Any) -> dict[str, Any] | None:
    if isinstance(raw_obj, list):
        if len(raw_obj) != 1 or not isinstance(raw_obj[0], dict):
            return None
        raw_obj = raw_obj[0]
    if not isinstance(raw_obj, dict):
        return None
    for key in ("triggers", "trigger"):
        inner = raw_obj.get(key)
        if isinstance(inner, (dict, list)):
            unwrapped = _unwrap_trigger_mapping(inner)
            if unwrapped is not None:
                return unwrapped
    return raw_obj


def parse_device_trigger_input(raw: str | dict[str, Any]) -> str:
    """Parse pasted HA trigger YAML or a dict into a canonical ``device_trigger.*`` ID."""
    if isinstance(raw, str):
        text = textwrap.dedent(raw).strip()
        if not text:
            raise ValueError("Bitte ein Geräte-Event oder YAML einfügen")
        if is_device_trigger_id(text):
            return text
        import yaml

        try:
            loaded = yaml.safe_load(text)
        except yaml.YAMLError as err:
            raise ValueError(f"Ungültiges YAML: {err}") from err
        data = _unwrap_trigger_mapping(loaded)
    elif isinstance(raw, dict):
        data = _unwrap_trigger_mapping(raw)
    else:
        data = None

    if not isinstance(data, dict):
        raise ValueError("YAML muss ein Trigger-Objekt mit device_id, domain und type sein")

    dev = str(data.get("device_id") or "").strip()
    dom = str(data.get("domain") or "").strip()
    trig_type = str(data.get("type") or "").strip()
    subtype = data.get("subtype")
    if not dev or not dom or not trig_type:
        missing = [
            k
            for k, v in (("device_id", dev), ("domain", dom), ("type", trig_type))
            if not v
        ]
        raise ValueError(f"Fehlende Felder im Geräte-Event: {', '.join(missing)}")
    return encode_device_trigger(dom, dev, trig_type, "" if subtype is None else subtype)


def classify_device_trigger(trig: dict[str, Any]) -> tuple[bool, bool]:
    """Return ``(include, is_secondary)`` for a raw HA device trigger dict."""
    if not isinstance(trig, dict):
        return False, False
    if trig.get("platform") != "device" or "entity_id" in trig:
        return False, False
    dom = str(trig.get("domain") or "").strip().lower()
    dev = str(trig.get("device_id") or "").strip()
    trig_type = str(trig.get("type") or "").strip()
    if not dom or not dev or not trig_type:
        return False, False

    tlow = trig_type.lower()
    if dom in _EXCLUDED_DOMAINS or tlow in _EXCLUDED_TYPES:
        return False, False
    if tlow.startswith(("zwave_js.value_updated.", "event.notification.")):
        return False, False

    if dom == "mqtt":
        if tlow != "action":
            return False, False
        sub = str(trig.get("subtype") or "").strip()
        if _MQTT_SECONDARY_SUB_RE.search(sub):
            return True, True
        return True, not bool(_MQTT_PRIMARY_SUB_RE.search(sub))

    if dom == "zwave_js":
        return (True, True) if tlow == "event.value_notification.central_scene" else (False, False)

    if dom in _BUTTON_DOMAINS or _BUTTON_TYPE_RE.search(tlow):
        is_secondary = dom in ("hue", "shelly") or bool(_SECONDARY_TYPE_RE.search(tlow))
        return True, is_secondary

    return False, False


def format_device_trigger_name(
    dev_name: str, trig_type: str, subtype: str | int | None
) -> str:
    """Format a human-readable switch event label."""
    sub_str = "" if subtype is None else str(subtype).strip()
    suffix = sub_str if sub_str else str(trig_type).strip()
    return f"{dev_name} · {suffix}" if suffix else dev_name


async def async_discover_device_triggers(
    hass: HomeAssistant,
    *,
    configured_ids: set[str] | None = None,
    integration_name: Callable[[str], str] | None = None,
) -> list[dict[str, Any]]:
    """Discover button-capable HA device triggers and preserve any configured IDs."""
    dev_reg = dr.async_get(hass)
    namer = integration_name or (lambda p: p.replace("_", " ").title())
    entries: dict[str, dict[str, Any]] = {}

    try:
        from homeassistant.components.device_automation import (
            DeviceAutomationType,
            async_get_device_automations,
        )

        by_device = await async_get_device_automations(hass, DeviceAutomationType.TRIGGER)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("IQLight device_automation Discovery übersprungen: %s", err)
        by_device = {}

    for dev_id, trigs in (by_device or {}).items():
        dev = dev_reg.async_get(dev_id) if dev_reg is not None else None
        if dev is not None and getattr(dev, "disabled_by", None):
            continue
        dev_name = str(
            (getattr(dev, "name_by_user", None) if dev else None)
            or (getattr(dev, "name", None) if dev else None)
            or dev_id
        ).strip()
        area_id = getattr(dev, "area_id", None) if dev is not None else None
        for trig in trigs or ():
            include, is_secondary = classify_device_trigger(trig)
            if not include:
                continue
            dom = str(trig["domain"]).strip()
            trig_type = str(trig["type"]).strip()
            subtype = trig.get("subtype")
            try:
                switch_id = encode_device_trigger(dom, dev_id, trig_type, subtype)
            except ValueError:
                continue
            entries[switch_id] = {
                "entity_id": switch_id,
                "name": format_device_trigger_name(dev_name, trig_type, subtype),
                "area_id": area_id,
                "device_id": dev_id,
                "platform": dom,
                "integration": f"{namer(dom)} · Event",
                "kind": DEVICE_TRIGGER_DOMAIN,
                "secondary": is_secondary,
            }

    for switch_id in sorted(configured_ids or ()):
        if switch_id in entries:
            continue
        parsed = parse_device_trigger(switch_id)
        if parsed is None:
            continue
        dev_id = parsed["device_id"]
        dom = parsed["domain"]
        trig_type = parsed["type"]
        subtype = parsed.get("subtype")
        dev = dev_reg.async_get(dev_id) if dev_reg is not None else None
        dev_name = str(
            (getattr(dev, "name_by_user", None) if dev else None)
            or (getattr(dev, "name", None) if dev else None)
            or dev_id
        ).strip()
        area_id = getattr(dev, "area_id", None) if dev is not None else None
        entries[switch_id] = {
            "entity_id": switch_id,
            "name": format_device_trigger_name(dev_name, trig_type, subtype),
            "area_id": area_id,
            "device_id": dev_id,
            "platform": dom,
            "integration": f"{namer(dom)} · Event",
            "kind": DEVICE_TRIGGER_DOMAIN,
            "secondary": False,
        }

    return sorted(entries.values(), key=lambda e: (str(e["name"]).lower(), e["entity_id"]))
