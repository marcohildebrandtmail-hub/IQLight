"""Setting up, reloading and unloading IQLight."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType


async def test_config_flow_allows_one_instance(hass: HomeAssistant, add_iqlight) -> None:
    result = await hass.config_entries.flow.async_init("iqlight", context={"source": SOURCE_USER})
    if result["type"] is FlowResultType.FORM:
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    again = await hass.config_entries.flow.async_init("iqlight", context={"source": SOURCE_USER})
    assert again["type"] is FlowResultType.ABORT
    assert again["reason"] == "single_instance_allowed"


async def test_setup_reload_and_unload(hass: HomeAssistant, add_iqlight) -> None:
    entry = await add_iqlight()
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("select.iqlight_profil").state == "Natürliches Licht"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass.states.get("select.iqlight_profil").state == "unavailable"


async def test_motion_switches_the_light_of_a_room(
    hass: HomeAssistant, add_lights, add_iqlight
) -> None:
    await add_lights("a")
    hass.states.async_set("binary_sensor.motion", "off")
    entry = await add_iqlight()
    await entry.runtime_data.save_room(
        {"name": "Flur", "lights": ["light.a"], "motion_sensors": ["binary_sensor.motion"]}
    )
    hass.states.async_set("binary_sensor.motion", "on")
    await hass.async_block_till_done()
    assert hass.states.get("light.a").state == "on"
