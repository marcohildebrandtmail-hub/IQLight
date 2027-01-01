"""Lamps that are late or silent, two saves at once, and damaged settings."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

import custom_components.iqlight.activity_log as activity_log
import custom_components.iqlight.delivery as delivery
import custom_components.iqlight.target_check as target_check

BACKUP = "iqlight.configuration_backup"


async def _until(done: Callable[[], Any]) -> None:
    async with asyncio.timeout(3):
        while not done():
            await asyncio.sleep(0.01)


@pytest.fixture
async def party(add_lights, add_iqlight) -> tuple[Any, Any]:
    """A mode that switches the lights a and b on."""
    lamps = await add_lights("a", "b")
    rt = (await add_iqlight()).runtime_data
    items = [{"entity_id": f"light.{name}", "state": "on"} for name in lamps]
    await rt.save_profile({"id": "party", "name": "Party", "items": items})
    return rt, lamps


async def test_a_late_lamp_stays_off_when_the_window_opens(
    hass: HomeAssistant, party, monkeypatch
) -> None:
    monkeypatch.setattr(delivery, "VERIFY_DELAYS_SECONDS", (0.05, 0.05))
    rt, lamps = party
    hass.states.async_set("binary_sensor.window", "off")
    mode = rt.config.profiles["party"].to_dict()
    mode["room_defaults"]["window_action"] = "lights_off_and_block"
    await rt.save_profile(mode)
    # The second lamp keeps the delivery waiting. It must be outside of the room.
    await rt.save_room({"name": "Bad", "lights": ["light.a"], "windows": ["binary_sensor.window"]})
    for lamp in lamps.values():
        lamp.go(online=False)
    await rt.activate_profile("party")
    await hass.async_block_till_done()

    lamp = lamps["a"]
    lamp.gate = asyncio.Event()
    lamp.go(online=True)
    await _until(lambda: lamp.calls)
    hass.states.async_set("binary_sensor.window", "on")
    await _until(lambda: len(lamp.calls) == 2)
    lamp.gate.set()
    await hass.async_block_till_done()
    await asyncio.sleep(0.2)
    await hass.async_block_till_done()
    assert [service for service, _ in lamp.calls] == ["on", "off"]
    assert hass.states.get("light.a").state == "off"


async def test_a_silent_lamp_does_not_block_the_mode(
    hass: HomeAssistant, party, monkeypatch
) -> None:
    monkeypatch.setattr(activity_log, "SWITCH_TIMEOUT_SECONDS", 0.1)
    rt, lamps = party
    lamps["a"].gate = asyncio.Event()  # never answers
    work = hass.async_create_task(rt.activate_profile("party"))
    await _until(lambda: lamps["a"].calls)
    assert hass.states.get("select.iqlight_profil").state == "Party"

    result = await work
    assert [error for error in result.errors if "keine Antwort" in error]
    assert hass.states.get("light.b").state == "on"
    lamps["a"].gate.set()
    assert not (await rt.activate_profile("normal")).errors


async def test_two_saves_at_once_keep_both_changes(hass: HomeAssistant, party, monkeypatch) -> None:
    rt, _ = party
    write, waiting = rt.store._store.async_save, asyncio.Event()

    async def slow(data: dict[str, Any]) -> None:
        await waiting.wait()
        await write(data)

    monkeypatch.setattr(rt.store._store, "async_save", slow)
    first = hass.async_create_task(rt.store.async_save(active_profile_id="party"))
    second = hass.async_create_task(rt.store.async_save(last_applied_at=5.0))
    waiting.set()
    await asyncio.gather(first, second)
    assert (rt.store.active_profile_id, rt.store.last_applied_at) == ("party", 5.0)
    assert rt.store._store._data is None  # written
    await rt.store.async_load()
    assert (rt.store.active_profile_id, rt.store.last_applied_at) == ("party", 5.0)


async def test_damaged_entries_are_left_out_with_a_notice(
    hass: HomeAssistant, hass_storage: dict[str, Any], add_iqlight
) -> None:
    broken = {"name": "Party", "transition": "lang"}
    entry = await add_iqlight(
        {"rooms": {"bad": {"name": "Bad"}, "x": {}}, "profiles": {"party": broken}}
    )
    assert entry.state is ConfigEntryState.LOADED
    assert list(entry.runtime_data.config.rooms) == ["bad"]
    issue = ir.async_get(hass).async_get_issue("iqlight", "unreadable_entries")
    assert issue.translation_placeholders["entries"] == "Modus „Party“, Raum „x“"
    assert hass_storage[BACKUP]["data"]["config"]["profiles"]["party"] == broken

    assert await async_setup_component(hass, "repairs", {})
    await hass.async_block_till_done()
    flows = repairs_flow_manager(hass)
    flow = await flows.async_init("iqlight", data={"issue_id": issue.issue_id})
    assert (flow["step_id"], flow["description_placeholders"]["entries"]) == (
        "confirm",
        "Modus „Party“, Raum „x“",
    )
    await flows.async_configure(flow["flow_id"], {})
    assert ir.async_get(hass).async_get_issue("iqlight", "unreadable_entries") is None


async def test_damaged_settings_are_not_replaced(
    hass: HomeAssistant, hass_storage: dict[str, Any], add_iqlight
) -> None:
    config = {"settings": {"default_transition": "schnell"}}
    entry = await add_iqlight(config)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert hass_storage["iqlight.configuration"]["data"]["config"] == config


async def test_reload_waits_for_running_commands(hass: HomeAssistant, party) -> None:
    rt, lamps = party
    hass.states.async_set("binary_sensor.motion", "off")
    await rt.save_room(
        {"name": "Flur", "lights": ["light.a"], "motion_sensors": ["binary_sensor.motion"]}
    )
    lamps["a"].gate = asyncio.Event()
    hass.states.async_set("binary_sensor.motion", "on")
    await _until(lambda: lamps["a"].calls)
    reload = hass.async_create_task(hass.config_entries.async_reload(rt.entry.entry_id))
    await asyncio.sleep(0.05)
    assert not reload.done()
    lamps["a"].gate.set()
    assert await reload


async def test_a_lamp_without_power_is_off_and_no_error(
    hass: HomeAssistant, add_lights, add_iqlight, monkeypatch
) -> None:
    monkeypatch.setattr(activity_log, "SWITCH_TIMEOUT_SECONDS", 0.1)
    monkeypatch.setattr(target_check, "SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(target_check, "ANSWER_SECONDS", 0.2)
    lamps = await add_lights("a", "b")
    rt = (await add_iqlight()).runtime_data
    hass.states.async_set("switch.plug", "on")
    await rt.save_room(
        {"name": "Wohnzimmer", "lights": ["light.a", "light.b"], "power_switches": ["switch.plug"]}
    )
    await rt.rooms.async_switch_all(True)
    lamps["a"].gate = asyncio.Event()  # never answers again
    hass.states.async_set("switch.plug", "off")

    result = await rt.rooms.async_switch_all(False)
    await _until(lambda: len(lamps["a"].calls) == 3)
    await asyncio.sleep(0.5)
    assert [service for service, _ in lamps["a"].calls] == ["on", "off", "off"]
    assert [service for service, _ in lamps["b"].calls] == ["on", "off"]
    assert result.errors == []
    entry = rt.log.query()["entries"][0]
    assert {i["entity_id"]: (i.get("note"), i.get("error")) for i in entry["items"]} == {
        "light.a": ("ohne Strom", None),
        "light.b": (None, None),
    }
    assert hass.states.get("light.a").state == "on"  # Home Assistant knows nothing
    assert not rt.snapshot()["room_status"]["wohnzimmer"]["lights_on"]

    hass.states.async_set("switch.plug", "on")
    await hass.async_block_till_done()
    assert rt.snapshot()["room_status"]["wohnzimmer"]["lights_on"]
