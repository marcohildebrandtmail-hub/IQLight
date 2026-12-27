"""Every command of the IQLight page, in the order somebody would set up a house."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components.light import ColorMode
from homeassistant.core import HomeAssistant

try:
    from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
except ImportError:  # Home Assistant before 2026.12
    from pytest_homeassistant_custom_component.components.diagnostics import (
        get_diagnostics_for_config_entry,
    )


@pytest.fixture
async def page(hass: HomeAssistant, add_lights, add_iqlight, hass_ws_client) -> Any:
    """Sends a command and returns the answer. `error` is the code of an expected refusal."""
    await add_lights("a", "b")
    await add_iqlight()
    client = await hass_ws_client(hass)

    async def send(command: str, *, error: str | None = None, **data: Any) -> Any:
        await client.send_json_auto_id({"type": f"iqlight/{command}", **data})
        answer = await client.receive_json()
        await hass.async_block_till_done()
        assert answer["success"] == (error is None), answer
        if error is not None:
            assert answer["error"]["code"] == error
            assert answer["error"]["message"]
            return None
        return answer["result"]

    return send


def _on(hass: HomeAssistant, name: str) -> bool:
    return hass.states.get(f"light.{name}").state == "on"


async def test_modes(hass: HomeAssistant, page) -> None:
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.a"}, blocking=True)
    assert [i["entity_id"] for i in (await page("preview_capture"))["items"]] == ["light.a"]
    saved = (await page("profile/capture", name="Party", include_off=True))["profile"]
    assert {i["entity_id"]: i["state"] for i in saved["items"]} == {
        "light.a": "on",
        "light.b": "off",
    }
    await page("profile/capture", name="party", error="capture_failed")
    await page("profile/save", profile={**saved, "description": "Gäste"})
    await page("profile/save", profile={"name": " "}, error="save_failed")
    copy = (await page("profile/duplicate", profile_id="party"))["profile"]
    await page("profile/duplicate", profile_id="gibt_es_nicht", error="duplicate_failed")

    await hass.services.async_call("light", "turn_off", {"entity_id": "light.a"}, blocking=True)
    assert (await page("profile/activate", profile_id="party"))["result"]["applied"]
    assert _on(hass, "a")
    await page("profile/activate", profile_id="gibt_es_nicht", error="activate_failed")
    assert (await page("get"))["undo_available"]
    await page("undo", switch_to_normal=True)
    assert not _on(hass, "a")
    assert (await page("get"))["active_profile_id"] == "normal"

    order = [mode["id"] for mode in (await page("get"))["profiles"]]
    await page("profile/reorder", profile_ids=order[::-1], expected=order)
    await page(
        "profile/reorder", profile_ids=order[1:], expected=order, error="profile_reorder_failed"
    )
    await page("profile/delete", profile_id=copy["id"])
    await page("profile/delete", profile_id="normal", error="delete_failed")
    assert copy["id"] not in [mode["id"] for mode in (await page("get"))["profiles"]]


async def test_rooms_and_rules(hass: HomeAssistant, page) -> None:
    room = (await page("room/save", room={"name": "Flur", "lights": ["light.a"]}))["room"]["id"]
    other = (await page("room/save", room={"name": "Bad", "lights": ["light.b"]}))["room"]["id"]
    await page("room/save", room={"name": ""}, error="room_save_failed")
    await page("room/reorder", room_ids=[other, room], expected=[room, other])
    await page("room/reorder", room_ids=[room], expected=[other, room], error="room_reorder_failed")

    party = (await page("profile/save", profile={"name": "Party"}))["profile"]["id"]
    lamp = {"entity_id": "light.a", "state": "on", "brightness": 100}
    rules = {room: {"on_activate": "items", "items": [lamp], "use_global_activate": False}}
    normal = (await page("get"))["profiles"][0]
    await page("profile/save", profile={**normal, "rooms": rules})
    await page("profile/copy_rules", source_id=normal["id"], target_ids=[party])
    await page("profile/copy_rules", source_id=party, target_ids=[], error="copy_failed")
    modes = {mode["id"]: mode for mode in (await page("get"))["profiles"]}
    assert modes[party]["rooms"][room]["items"][0]["brightness"] == 100

    await page("room/preview", room_id=room, settings=rules[room])
    assert _on(hass, "a")
    base = {"base_light": {"enabled": True, "light": {"brightness_pct": 20}}}
    for part in ("light", "motion"):
        await page("room/preview", room_id=room, settings=base, base_part=part)
    await page("room/preview", room_id="gibt_es_nicht", settings={}, error="room_preview_failed")
    await page("room/pause", room_id=room, minutes=5)
    assert (await page("get"))["room_status"][room]["paused_until"]
    await page("room/resume", room_id=room)
    assert not (await page("get"))["room_status"][room]["paused_until"]
    await page("room/pause", room_id="gibt_es_nicht", error="room_pause_failed")
    await page("room/resume", room_id="gibt_es_nicht", error="room_resume_failed")
    await page("room/shorten_off", room_id=room, light="light.a", error="shorten_off_failed")

    await page("set_enabled", enabled=False)
    await page("profile/activate", profile_id=party, error="activate_failed")
    assert (await page("room/set_enabled", room_id=room, enabled=True))["enabled"]
    await page(
        "room/set_enabled", room_id="gibt_es_nicht", enabled=True, error="set_room_enabled_failed"
    )
    assert (await page("set_enabled", enabled=True))["enabled"]
    await page("lights/switch_all", on=False)
    assert not _on(hass, "a")
    await page("room/delete", room_id=room)
    await page("room/delete", room_id=room, error="room_delete_failed")


async def test_lamps(hass: HomeAssistant, page, add_lights) -> None:
    room = (await page("room/save", room={"name": "Flur", "lights": ["light.a"]}))["room"]["id"]
    points = {"brightness_mode": "points", "brightness_low": 2, "brightness_high": 90}
    values = {"entity_id": "light.a", "kelvin_offset": 100, "brightness_scale": 80, **points}
    saved = (await page("calibration/save", **values))["calibration"]
    assert saved["brightness_high"] == 90
    await page("calibration/save", **{**values, "entity_id": "x"}, error="calibration_save_failed")
    await page("calibration/preview", entity_id="light.a", test_kelvin=3000)
    assert _on(hass, "a")
    await page(
        "calibration/preview", entity_id="x", test_kelvin=3000, error="calibration_preview_failed"
    )
    await page("room/test_kelvin", room_id=room, kelvin=2700)
    assert hass.states.get("light.a").attributes["color_temp_kelvin"] == 2800
    await page("room/test_kelvin", room_id="x", kelvin=2700, error="room_test_kelvin_failed")


async def test_combined_lights(
    hass: HomeAssistant, add_lights, add_iqlight, hass_ws_client
) -> None:
    await add_lights("warm", "cold", mode=ColorMode.BRIGHTNESS)
    await add_iqlight()
    client = await hass_ws_client(hass)

    async def send(command: str, **data: Any) -> Any:
        await client.send_json_auto_id({"type": f"iqlight/combined_light/{command}", **data})
        answer = await client.receive_json()
        await hass.async_block_till_done()
        return answer.get("result") or answer["error"]["code"]

    channels = {"warm_entity_id": "light.warm", "cold_entity_id": "light.cold"}
    light = (await send("save", light={"name": "Tresen", **channels}))["light"]
    assert hass.states.get(light["entity_id"]) is not None
    assert await send("save", light={"name": "Tresen"}) == "combined_save_failed"
    assert (await send("delete", light_id=light["id"]))["state"]["combined_lights"] == []
    assert await send("delete", light_id=light["id"]) == "combined_delete_failed"
    adopted = await send("adopt_all", candidates=[{"name": "Theke", **channels}])
    assert [light["name"] for light in adopted["created"]] == ["Theke"]


async def test_daylight_settings_and_log(hass: HomeAssistant, page) -> None:
    room = (await page("room/save", room={"name": "Flur", "lights": ["light.a"]}))["room"]["id"]
    plan = (await page("get"))["daylight"]
    phase = plan["phases"][0]
    saved = await page("daylight/save", plan={**plan, "follow_minutes": 7})
    assert saved["daylight"]["follow_minutes"] == 7
    await page("daylight/preview", room_id=room, phase_id=phase["id"])
    assert _on(hass, "a")
    await page("daylight/preview", room_id=room, phase_id="x", error="daylight_preview_failed")

    settings = (await page("get"))["settings"]
    await page("settings/save", settings={**settings, "default_transition": 3})
    assert (await page("get"))["settings"]["default_transition"] == 3

    log = await page("log/get", room_id=room, text="flur")
    assert log["entries"]
    assert await page("log/get", revision=log["revision"]) == {"unchanged": True}
    catalog = await page("catalog")
    assert "light.a" in str(catalog["lights"])


async def test_unloaded_iqlight_says_so(hass: HomeAssistant, page) -> None:
    (entry,) = hass.config_entries.async_entries("iqlight")
    assert await hass.config_entries.async_unload(entry.entry_id)
    for command in ("get", "subscribe", "log/get"):
        await page(command, error="not_loaded")
    await page("catalog")
    await page("preview_capture")
    await page("set_enabled", enabled=True, error="set_enabled_failed")


async def test_diagnostics(hass: HomeAssistant, page, hass_client) -> None:
    hass.states.async_set("person.x", "home", {"latitude": 50.1, "friendly_name": "X"})
    await page("room/save", room={"name": "Flur", "lights": ["light.a"]})
    (entry,) = hass.config_entries.async_entries("iqlight")
    data = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert data["snapshot"]["rooms"][0]["name"] == "Flur"
    assert data["states"]["light.a"]["state"] == "off"
    assert "friendly_name" not in data["states"]["light.a"]
    assert data["buttons_connected"] == {}
    assert data["snapshot"]["daylight_status"]["sunrise"] == "**REDACTED**"
