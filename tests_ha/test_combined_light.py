"""Kombi-Leuchten: one light made of a warm and a cold channel."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components.light import ColorMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

CHANNELS = {"warm_entity_id": "light.warm", "cold_entity_id": "light.cold"}


async def _switch(hass: HomeAssistant, service: str, eid: str, **data: Any) -> None:
    await hass.services.async_call("light", service, {"entity_id": eid, **data}, blocking=True)
    await hass.async_block_till_done()


@pytest.fixture
async def lamps(add_lights):
    return await add_lights("warm", "cold", mode=ColorMode.BRIGHTNESS)


async def test_room_gets_the_real_entity_id(hass: HomeAssistant, lamps, add_iqlight) -> None:
    rt = (await add_iqlight()).runtime_data
    room = await rt.save_room({"name": "Küche", "lights": list(CHANNELS.values())})
    _, eid, updated = await rt.save_combined_light({"name": "Tresen", **CHANNELS})
    await hass.async_block_till_done()
    assert updated == [room.id]
    assert rt.config.rooms[room.id].lights == [eid]
    assert hass.states.get(eid) is not None
    result = await rt.switch_all_lights(True)
    assert not result.errors
    assert hass.states.get(eid).state == "on"


async def test_adopted_candidates_get_the_real_entity_id(
    hass: HomeAssistant, lamps, add_iqlight
) -> None:
    rt = (await add_iqlight()).runtime_data
    room = await rt.save_room({"name": "Küche", "lights": list(CHANNELS.values())})
    created, _ = await rt.adopt_combined_candidates([{"name": "Tresen", **CHANNELS}])
    await hass.async_block_till_done()
    assert rt.config.rooms[room.id].lights == [created[0]["entity_id"]]
    assert hass.states.get(created[0]["entity_id"]) is not None


async def test_a_taken_entity_id_does_not_end_up_in_the_room(
    hass: HomeAssistant, lamps, add_iqlight
) -> None:
    er.async_get(hass).async_get_or_create(
        "light", "other", "1", suggested_object_id="iqlight_tresen"
    )
    rt = (await add_iqlight()).runtime_data
    room = await rt.save_room({"name": "Küche", "lights": list(CHANNELS.values())})
    await rt.save_combined_light({"name": "Tresen", **CHANNELS})
    await hass.async_block_till_done()
    (eid,) = rt.config.rooms[room.id].lights
    assert eid != "light.iqlight_tresen"
    assert hass.states.get(eid) is not None


async def test_wrong_ids_of_older_versions_are_repaired(
    hass: HomeAssistant, lamps, add_iqlight, hass_storage
) -> None:
    """v0.43.0 stored light.iqlight_x, Home Assistant had created light.iqlight_iqlight_x."""
    er.async_get(hass).async_get_or_create(
        "light", "iqlight", "iqlight_cct_tresen", suggested_object_id="iqlight_iqlight_tresen"
    )
    wrong, real = "light.iqlight_tresen", "light.iqlight_iqlight_tresen"
    entry = await add_iqlight(
        {
            "combined_lights": {"tresen": {"name": "Tresen", **CHANNELS}},
            "rooms": {"kueche": {"name": "Küche", "lights": [wrong]}},
            "profiles": {
                "party": {"name": "Party", "items": [{"entity_id": wrong, "state": "on"}]}
            },
        }
    )
    config = entry.runtime_data.config
    assert config.rooms["kueche"].lights == [real]
    assert [item.entity_id for item in config.profiles["party"].items] == [real]
    assert hass.states.get(real) is not None
    assert wrong not in str(hass_storage["iqlight.configuration"]["data"])


async def test_colour_survives_off_and_on(hass: HomeAssistant, lamps, add_iqlight) -> None:
    lamps["cold"].delay = 0.02
    rt = (await add_iqlight()).runtime_data
    _, eid, _ = await rt.save_combined_light({"name": "Tresen", **CHANNELS})
    await hass.async_block_till_done()
    await _switch(hass, "turn_on", eid, brightness=128, color_temp_kelvin=3400)
    await _switch(hass, "turn_off", eid)
    assert hass.states.get(eid).state == "off"
    await _switch(hass, "turn_on", eid)
    attrs = hass.states.get(eid).attributes
    assert (attrs["brightness"], attrs["color_temp_kelvin"]) == (128, 3400)


async def test_failing_channels_are_reported(hass: HomeAssistant, lamps, add_iqlight) -> None:
    rt = (await add_iqlight()).runtime_data
    _, eid, _ = await rt.save_combined_light({"name": "Tresen", **CHANNELS})
    await hass.async_block_till_done()
    lamps["warm"].fail = HomeAssistantError("antwortet nicht")
    await _switch(hass, "turn_on", eid, color_temp_kelvin=4500)
    assert hass.states.get("light.cold").state == "on"
    lamps["cold"].fail = HomeAssistantError("antwortet nicht")
    with pytest.raises(HomeAssistantError, match="Tresen geht nicht an"):
        await _switch(hass, "turn_on", eid)
    with pytest.raises(HomeAssistantError, match="Tresen geht nicht aus"):
        await _switch(hass, "turn_off", eid)


async def test_deleting_a_light_with_its_own_base_light(
    hass: HomeAssistant, lamps, add_iqlight
) -> None:
    rt = (await add_iqlight()).runtime_data
    light, eid, _ = await rt.save_combined_light({"name": "Tresen", **CHANNELS})
    room = await rt.save_room({"name": "Küche", "lights": [eid]})
    base = {"enabled": True, "lights": [eid], "own": {eid: {"brightness_pct": 10}}}
    rules = {room.id: {"use_global_base_light": False, "base_light": base}}
    await rt.save_profile({**rt.config.profiles["normal"].to_dict(), "rooms": rules})
    await rt.delete_combined_light(light.id)
    assert not rt.config.profiles["normal"].rooms[room.id].base_light.own
    copy = await rt.duplicate_profile("normal", "Kopie")
    assert copy.name == "Kopie"
