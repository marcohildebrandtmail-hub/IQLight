"""Profile execution engine for IQLight."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.core import HomeAssistant

from .models import ExecutionResult, GlobalSettings, LightProfile, ProfileItem

_LOGGER = logging.getLogger(__name__)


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
        return False, f"Entität nicht gefunden: {eid}"
    if state_obj.state == "unavailable" and dom != "scene":
        return False, f"Entität nicht erreichbar: {eid}"

    try:
        if dom == "switch":
            service = "turn_on" if item.state == "on" else "turn_off"
            await hass.services.async_call(
                "switch", service, {"entity_id": eid}, blocking=True
            )
            return True, None

        if dom == "scene":
            await hass.services.async_call(
                "scene", "turn_on", {"entity_id": eid}, blocking=True
            )
            return True, None

        if dom in ("select", "input_select"):
            if not item.option:
                return False, None
            await hass.services.async_call(
                dom,
                "select_option",
                {"entity_id": eid, "option": item.option},
                blocking=True,
            )
            return True, None

        if dom == "light":
            if item.state == "off":
                data: dict[str, Any] = {"entity_id": eid}
                _set_transition(data, item, default_transition)
                await hass.services.async_call("light", "turn_off", data, blocking=True)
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
            await hass.services.async_call("light", "turn_on", data, blocking=True)
            return True, None

    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("IQLight Fehler beim Anwenden von %s: %s", eid, err)
        return False, f"{eid}: {err}"

    return False, f"Unbekannte Domain: {dom}"


async def apply_items(
    hass: HomeAssistant,
    profile_id: str,
    items: list[ProfileItem],
    *,
    transition: float = 1.0,
    switch_settle_seconds: float = 2.0,
) -> ExecutionResult:
    """Apply ProfileItems in deterministic staged order."""
    result = ExecutionResult(profile_id=profile_id)
    if not items:
        return result

    switches_on = [i for i in items if i.domain == "switch" and i.state == "on"]
    switches_off = [i for i in items if i.domain == "switch" and i.state != "on"]
    scenes = [i for i in items if i.domain == "scene"]
    selects = [i for i in items if i.domain in ("select", "input_select")]
    lights = [i for i in items if i.domain == "light"]

    async def _run_batch(batch: list[ProfileItem]) -> None:
        if not batch:
            return
        outcomes = await asyncio.gather(
            *(apply_item(hass, item, transition) for item in batch),
            return_exceptions=False,
        )
        for applied, err in outcomes:
            if applied:
                result.applied += 1
            elif err:
                result.errors.append(err)
            else:
                result.skipped += 1

    # Stage 1: Power switches ON (e.g. Pergola / LED controllers)
    if switches_on:
        await _run_batch(switches_on)
        if switch_settle_seconds > 0 and (scenes or selects or lights):
            await asyncio.sleep(switch_settle_seconds)

    # Stage 2: Scenes & WLED/Select presets
    await _run_batch(scenes)
    await _run_batch(selects)

    # Stage 3: Individual lights & switches OFF
    await _run_batch(lights)
    await _run_batch(switches_off)

    return result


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
            await hass.services.async_call(
                "input_boolean", service, {"entity_id": eid}, blocking=True
            )
        except Exception as err:  # noqa: BLE001
            errors.append(f"{eid}: {err}")
    return errors
