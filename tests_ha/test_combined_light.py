"""Kombi-Leuchten: one light made of a warm and a cold channel."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components.light import ColorMode
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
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


async def test_light_of_an_older_version_keeps_its_id_and_loses_the_prefix(
    hass: HomeAssistant, lamps, add_iqlight
) -> None:
    """Up to v0.44 it belonged to the IQLight device and was called "IQLight Tresen"."""
    entry = await add_iqlight()
    hub = er.async_get(hass).async_get("switch.iqlight_hauptschalter").device_id
    old = er.async_get(hass).async_get_or_create(
        "light",
        "iqlight",
        "iqlight_cct_tresen",
        suggested_object_id="iqlight_iqlight_tresen",
        config_entry=entry,
        device_id=hub,
        original_name="Tresen",
    )
    await entry.runtime_data.save_combined_light({"id": "tresen", "name": "Tresen", **CHANNELS})
    await hass.async_block_till_done()
    assert hass.states.get(old.entity_id).name == "Tresen"
    assert er.async_get(hass).async_get(old.entity_id).device_id is None


async def test_light_follows_its_area_and_survives_its_deletion(
    hass: HomeAssistant, lamps, add_iqlight
) -> None:
    kitchen = ar.async_get(hass).async_create("Küche").id
    rt = (await add_iqlight()).runtime_data
    raw = {"name": "Tresen", "area_id": kitchen, **CHANNELS}
    light, eid, _ = await rt.save_combined_light(raw)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(eid).area_id == kitchen
    assert hass.states.get(eid).name == "Tresen"
    await rt.save_combined_light({**raw, "id": light.id, "name": "Theke"})
    assert hass.states.get(eid).name == "Theke"
    ar.async_get(hass).async_delete(kitchen)
    assert await hass.config_entries.async_reload(rt.entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "off"
    await rt.entry.runtime_data.save_combined_light({**raw, "id": light.id})


async def test_colour_and_brightness_survive_a_restart(
    hass: HomeAssistant, lamps, add_iqlight
) -> None:
    entry = await add_iqlight()
    _, eid, _ = await entry.runtime_data.save_combined_light({"name": "Tresen", **CHANNELS})
    await hass.async_block_till_done()
    await _switch(hass, "turn_on", eid, brightness=120, color_temp_kelvin=3500)
    before = hass.states.get(eid).attributes
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    after = hass.states.get(eid).attributes
    assert {k: after[k] for k in ("brightness", "color_temp_kelvin")} == {
        k: before[k] for k in ("brightness", "color_temp_kelvin")
    }


async def test_offline_channels(hass: HomeAssistant, lamps, add_iqlight) -> None:
    rt = (await add_iqlight()).runtime_data
    _, eid, _ = await rt.save_combined_light({"name": "Tresen", **CHANNELS})
    await hass.async_block_till_done()
    lamps["cold"].go(online=False)
    await _switch(hass, "turn_on", eid, brightness=200)
    assert lamps["warm"].is_on  # the other channel still gives light
    assert not lamps["cold"].calls
    lamps["warm"].go(online=False)
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "unavailable"


async def test_failing_off_is_reported(hass: HomeAssistant, lamps, add_iqlight) -> None:
    rt = (await add_iqlight()).runtime_data
    _, eid, _ = await rt.save_combined_light({"name": "Tresen", **CHANNELS})
    await hass.async_block_till_done()
    await _switch(hass, "turn_on", eid)
    lamps["warm"].fail = HomeAssistantError("Funkstille")
    with pytest.raises(HomeAssistantError, match="Tresen geht nicht aus: .*Funkstille"):
        await _switch(hass, "turn_off", eid)


async def test_off_without_power_is_no_failure(hass: HomeAssistant, lamps, add_iqlight) -> None:
    rt = (await add_iqlight()).runtime_data
    hass.states.async_set("switch.plug", "on")
    await rt.save_room(
        {"name": "Küche", "lights": list(CHANNELS.values()), "power_switches": ["switch.plug"]}
    )
    _, eid, _ = await rt.save_combined_light({"name": "Tresen", **CHANNELS})
    await hass.async_block_till_done()
    await rt.switch_all_lights(True)
    for lamp in lamps.values():
        lamp.fail = HomeAssistantError("Funkstille")
    hass.states.async_set("switch.plug", "off")
    result = await rt.switch_all_lights(False)
    assert not result.errors
    (item,) = rt.log.query()["entries"][0]["items"]
    assert (item["entity_id"], item.get("note"), item.get("error")) == (eid, "ohne Strom", None)
    assert hass.states.get(eid).state == "on"
    assert not rt.snapshot()["room_status"]["kueche"]["lights_on"]


async def test_update_entity_asks_both_channels(hass: HomeAssistant, lamps, add_iqlight) -> None:
    rt = (await add_iqlight()).runtime_data
    _, eid, _ = await rt.save_combined_light({"name": "Tresen", **CHANNELS})
    await hass.async_block_till_done()
    asked = []

    @callback
    def note(event: Event) -> None:
        asked.append(event.data["service_data"]["entity_id"])

    hass.bus.async_listen("call_service", note)
    await hass.services.async_call(
        "homeassistant", "update_entity", {"entity_id": eid}, blocking=True
    )
    await hass.async_block_till_done()
    assert sorted(asked) == sorted([eid, *CHANNELS.values()])
