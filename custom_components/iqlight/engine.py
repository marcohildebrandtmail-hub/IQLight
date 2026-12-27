"""Profile execution engine for IQLight."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .activity_log import async_switch, record_failure
from .models import GlobalSettings, LightProfile, ProfileItem


def _set_transition(data: dict[str, Any], item: ProfileItem, default_transition: float) -> None:
    """Add the fade time to a light call.

    An explicit item transition is always sent, 0 included ("ohne Fade"): if it
    were left out, dimmers like Shelly would use their own configured fade.
    The general default is only sent when it is greater than 0.
    """
    if item.transition is not None:
        data["transition"] = max(0.0, float(item.transition))
    elif default_transition > 0:
        data["transition"] = default_transition


async def apply_item(
    hass: HomeAssistant,
    item: ProfileItem,
    default_transition: float,
) -> tuple[bool, str | None]:
    """Apply a single ProfileItem. Returns (applied, error_message)."""
    dom = item.domain
    eid = item.entity_id

    state_obj = hass.states.get(eid)
    if state_obj is None:
        record_failure(eid, "nicht gefunden")
        return False, f"Entität nicht gefunden: {eid}"
    if state_obj.state == "unavailable" and dom != "scene":
        record_failure(eid, "nicht erreichbar")
        return False, f"Entität nicht erreichbar: {eid}"

    try:
        if dom == "switch":
            service = "turn_on" if item.state == "on" else "turn_off"
            await async_switch(hass, "switch", service, {"entity_id": eid})
            return True, None

        if dom == "scene":
            await async_switch(hass, "scene", "turn_on", {"entity_id": eid})
            return True, None

        if dom in ("select", "input_select"):
            if not item.option:
                return False, None
            await async_switch(
                hass, dom, "select_option", {"entity_id": eid, "option": item.option}
            )
            return True, None

        if dom == "light":
            if item.state == "off":
                data: dict[str, Any] = {"entity_id": eid}
                _set_transition(data, item, default_transition)
                await async_switch(hass, "light", "turn_off", data)
                return True, None

            data = {"entity_id": eid}
            if item.brightness is not None:
                data["brightness"] = item.brightness
            if item.color_temp_kelvin is not None:
                data["color_temp_kelvin"] = item.color_temp_kelvin
            elif item.rgbww_color is not None:
                data["rgbww_color"] = list(item.rgbww_color)
            elif item.rgbw_color is not None:
                data["rgbw_color"] = list(item.rgbw_color)
            elif item.rgb_color is not None:
                data["rgb_color"] = list(item.rgb_color)
            elif item.xy_color is not None:
                data["xy_color"] = list(item.xy_color)
            elif item.hs_color is not None:
                data["hs_color"] = list(item.hs_color)
            if item.effect is not None:
                data["effect"] = item.effect
            _set_transition(data, item, default_transition)
            await async_switch(hass, "light", "turn_on", data)
            return True, None

    except Exception as err:  # noqa: BLE001
        return False, f"{eid}: {err}"

    return False, f"Unbekannte Domain: {dom}"


async def sync_external_blockers(
    hass: HomeAssistant,
    profile: LightProfile,
    settings: GlobalSettings,
) -> list[str]:
    """Optionally mirror lock_automations into explicitly configured input_boolean helpers."""
    if not settings.sync_blockers_enabled:
        return []
    targets = sorted(set(settings.global_sync_blockers) | set(profile.sync_blockers))
    if not targets:
        return []

    service = "turn_on" if profile.lock_automations else "turn_off"
    errors: list[str] = []
    for eid in targets:
        if not eid.startswith("input_boolean."):
            continue
        if hass.states.get(eid) is None:
            errors.append(f"Blocker-Helfer nicht gefunden: {eid}")
            continue
        try:
            await async_switch(hass, "input_boolean", service, {"entity_id": eid})
        except Exception as err:  # noqa: BLE001
            errors.append(f"{eid}: {err}")
    return errors
