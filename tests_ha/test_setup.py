"""Setting up, reloading and unloading IQLight."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.components import frontend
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


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (OSError("disk"), ConfigEntryState.SETUP_RETRY),
        (ValueError("damaged"), ConfigEntryState.SETUP_ERROR),
    ],
)
async def test_storage_problems(
    hass: HomeAssistant, add_iqlight, error: Exception, state: ConfigEntryState
) -> None:
    with patch("custom_components.iqlight.store.IQLightStore.async_load", side_effect=error):
        entry = await add_iqlight()
    assert entry.state is state
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED


async def test_failed_setup_leaves_nothing_behind(hass: HomeAssistant, add_iqlight) -> None:
    with patch.object(
        hass.config_entries, "async_forward_entry_setups", side_effect=RuntimeError
    ):
        entry = await add_iqlight()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "iqlight" not in hass.data[frontend.DATA_PANELS]
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED
    assert "iqlight" in hass.data[frontend.DATA_PANELS]


async def test_a_foreign_page_is_not_replaced(hass: HomeAssistant, add_iqlight) -> None:
    frontend.async_register_built_in_panel(hass, "iframe", frontend_url_path="iqlight")
    entry = await add_iqlight()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert hass.data[frontend.DATA_PANELS]["iqlight"].component_name == "iframe"


async def test_sidebar_entry_is_hidden_when_iqhome_is_configured(
    hass: HomeAssistant, add_iqlight
) -> None:
    try:
        from pytest_homeassistant.common import MockConfigEntry
    except ImportError:  # Home Assistant before 2026.12
        from pytest_homeassistant_custom_component.common import MockConfigEntry

    MockConfigEntry(domain="iqhome", title="IQHome").add_to_hass(hass)
    entry = await add_iqlight()
    assert entry.state is ConfigEntryState.LOADED
    panel = hass.data[frontend.DATA_PANELS]["iqlight"]
    assert panel.sidebar_title is None

