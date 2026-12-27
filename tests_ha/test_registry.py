"""Entities, rooms and areas that are renamed or deleted."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir


def _missing(hass: HomeAssistant) -> str | None:
    issue = ir.async_get(hass).async_get_issue("iqlight", "missing_entities")
    return issue and issue.translation_placeholders["entities"]


def _name(hass: HomeAssistant, entity_id: str) -> str:
    return hass.states.get(entity_id).attributes["friendly_name"]


@pytest.fixture
async def rt(hass: HomeAssistant, add_lights, add_iqlight) -> Any:
    """Two lamps and a motion sensor in one room, lamp b also in a mode."""
    await add_lights("a", "b")
    er.async_get(hass).async_get_or_create(
        "binary_sensor", "test", "motion", suggested_object_id="motion"
    )
    hass.states.async_set("binary_sensor.motion", "off")
    runtime = (await add_iqlight()).runtime_data
    await runtime.save_room(
        {
            "id": "flur",
            "name": "Flur",
            "lights": ["light.a", "light.b"],
            "motion_sensors": ["binary_sensor.motion"],
        }
    )
    await runtime.save_profile(
        {"id": "party", "name": "Party", "items": [{"entity_id": "light.b", "state": "on"}]}
    )
    return runtime


async def test_renamed_entities_keep_working(hass: HomeAssistant, rt) -> None:
    await rt.activate_profile("party")
    registry = er.async_get(hass)
    registry.async_update_entity("light.b", new_entity_id="light.wand")
    registry.async_update_entity("binary_sensor.motion", new_entity_id="binary_sensor.melder")
    hass.states.async_remove("binary_sensor.motion")
    hass.states.async_set("binary_sensor.melder", "off")
    await hass.async_block_till_done()
    assert rt.config.rooms["flur"].lights == ["light.a", "light.wand"]
    assert rt.config.profiles["party"].items[0].entity_id == "light.wand"
    assert _missing(hass) is None

    await rt.restore_previous()
    await hass.async_block_till_done()
    assert hass.states.get("light.wand").state == "off"
    hass.states.async_set("binary_sensor.melder", "on")
    await hass.async_block_till_done()
    assert hass.states.get("light.wand").state == "on"


async def test_deleted_entity_is_reported_until_it_is_gone_from_iqlight(
    hass: HomeAssistant, rt
) -> None:
    er.async_get(hass).async_remove("light.b")
    await hass.async_block_till_done()
    assert _missing(hass) == "- `light.b`: Raum „Flur“, Modus „Party“"

    await rt.save_room({**rt.config.rooms["flur"].to_dict(), "lights": ["light.a"]})
    assert _missing(hass) == "- `light.b`: Modus „Party“"
    await rt.save_profile({**rt.config.profiles["party"].to_dict(), "items": []})
    assert _missing(hass) is None


async def test_unused_entity_is_not_reported(hass: HomeAssistant, rt, add_lights) -> None:
    er.async_get(hass).async_get_or_create("light", "test", "x", suggested_object_id="x")
    er.async_get(hass).async_remove("light.x")
    await hass.async_block_till_done()
    assert _missing(hass) is None


async def test_own_entity_works_under_its_new_id(hass: HomeAssistant, rt) -> None:
    er.async_get(hass).async_update_entity("select.iqlight_profil", new_entity_id="select.licht")
    await hass.async_block_till_done()
    assert hass.states.get("select.iqlight_profil") is None
    await rt.activate_profile("party")
    assert hass.states.get("select.licht").state == "Party"


async def test_room_entities_follow_the_room(hass: HomeAssistant, rt) -> None:
    registry = er.async_get(hass)
    ids = [
        registry.async_get_entity_id(domain, "iqlight", f"iqlight_{key}_flur")
        for domain, key in (
            ("sensor", "room"),
            ("switch", "room_enabled"),
            ("scene", "natural_light"),
        )
    ]
    await rt.save_room({**rt.config.rooms["flur"].to_dict(), "name": "Diele"})
    names = ["IQLight Raum Diele", "IQLight Raumschalter Diele", "IQLight Natürliches Licht Diele"]
    assert [_name(hass, eid) for eid in ids] == names

    await rt.delete_room("flur")
    await hass.async_block_till_done()
    assert [registry.async_get(eid) or hass.states.get(eid) for eid in ids] == [None] * 3

    await rt.save_room({"id": "flur", "name": "Flur", "lights": ["light.a"]})
    await hass.async_block_till_done()
    assert [_name(hass, eid) for eid in ids] == [n.replace("Diele", "Flur") for n in names]


async def test_leftover_entities_are_removed_at_the_start(hass: HomeAssistant, rt) -> None:
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor", "iqlight", "iqlight_room_alt", config_entry=rt.entry
    )
    other = registry.async_get_or_create("sensor", "other", "iqlight_room_alt")
    assert await hass.config_entries.async_reload(rt.entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(old.entity_id) is None
    assert registry.async_get(other.entity_id) is not None
    assert hass.states.get("sensor.iqlight_raum_flur") is not None


async def test_area_sensors_follow_the_areas(hass: HomeAssistant, rt) -> None:
    areas = ar.async_get(hass)
    area = areas.async_create("Büro")
    await hass.async_block_till_done()
    eid = er.async_get(hass).async_get_entity_id(
        "binary_sensor", "iqlight", f"iqlight_area_lock_{area.id}"
    )
    areas.async_update(area.id, name="Studio")
    await hass.async_block_till_done()
    assert _name(hass, eid) == "IQLight Automatik gesperrt Studio"
    areas.async_delete(area.id)
    await hass.async_block_till_done()
    assert hass.states.get(eid) is None


async def test_catalog_lists_devices_without_a_warning(
    hass: HomeAssistant, rt, hass_ws_client, caplog: pytest.LogCaptureFixture
) -> None:
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=rt.entry.entry_id, identifiers={("test", "1")}, name="Dimmer"
    )
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "iqlight/catalog"})
    devices = (await client.receive_json())["result"]["devices"]
    assert device.id in [d["device_id"] for d in devices]
    assert "device_registry" not in caplog.text
