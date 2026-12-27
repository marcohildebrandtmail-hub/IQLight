"""Buttons that Home Assistant only knows as device events (Z-Wave, Tasmota, MQTT, …)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
import voluptuous as vol
from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.config_entries import ConfigEntryState, ConfigFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

try:
    from pytest_homeassistant.common import (
        MockConfigEntry,
        MockModule,
        mock_integration,
        mock_platform,
    )
except ImportError:  # Home Assistant before 2026.12
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        MockModule,
        mock_integration,
        mock_platform,
    )


class RemoteFlow(ConfigFlow, domain="remote_control_test"):
    """Config entries need a flow to exist."""


class Remote:
    """An integration like Z-Wave: its buttons need an additional field, `endpoint`."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.online = True
        self.listeners: list[tuple[dict[str, Any], Any]] = []
        self.entry = MockConfigEntry(domain="remote_control_test")
        self.entry.add_to_hass(hass)
        self.device = self.pair()
        self.button = f"device_trigger.remote_control_test:{self.device.id}:press:Button%201"

        async def setup_entry(_hass: HomeAssistant, _entry: Any) -> bool:
            return self.online

        async def unload_entry(_hass: HomeAssistant, _entry: Any) -> bool:
            self.listeners.clear()
            return True

        mock_integration(
            hass,
            MockModule(
                "remote_control_test",
                async_setup_entry=setup_entry,
                async_unload_entry=unload_entry,
            ),
            built_in=False,
        )
        mock_platform(hass, "remote_control_test.config_flow", None, built_in=False)
        mock_platform(
            hass,
            "remote_control_test.device_trigger",
            SimpleNamespace(
                TRIGGER_SCHEMA=DEVICE_TRIGGER_BASE_SCHEMA.extend(
                    {
                        vol.Required("type"): str,
                        vol.Required("subtype"): str,
                        vol.Required("endpoint"): int,
                    }
                ),
                async_get_triggers=self._triggers,
                async_attach_trigger=self._attach,
            ),
            built_in=False,
        )

    async def _triggers(self, _hass: HomeAssistant, device_id: str) -> list[dict[str, Any]]:
        base = {"platform": "device", "domain": "remote_control_test", "device_id": device_id}
        return [
            {**base, "type": "press", "subtype": f"Button {n}", "endpoint": n} for n in (0, 1)
        ]

    async def _attach(self, _hass: HomeAssistant, config: Any, action: Any, _info: Any) -> Any:
        if self.entry.state is not ConfigEntryState.LOADED:
            raise HomeAssistantError("not loaded")
        listener = (config, action)
        self.listeners.append(listener)

        @callback
        def remove() -> None:
            self.listeners.remove(listener)

        return remove

    def pair(self) -> dr.DeviceEntry:
        return dr.async_get(self.hass).async_get_or_create(
            config_entry_id=self.entry.entry_id,
            identifiers={("remote_control_test", "1")},
            name="Remote",
        )

    async def start(self) -> None:
        await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done()

    async def press(self, endpoint: int = 1) -> None:
        for config, action in list(self.listeners):
            if config["endpoint"] == endpoint:
                await action({"trigger": {}}, None)
        await self.hass.async_block_till_done()


@pytest.fixture
def remote(hass: HomeAssistant) -> Remote:
    return Remote(hass)


@pytest.fixture
async def start_iqlight(hass: HomeAssistant, add_lights, add_iqlight, remote: Remote) -> Any:
    await add_lights("a")
    assert await async_setup_component(hass, "device_automation", {})

    async def start() -> Any:
        room = {
            "id": "flur",
            "name": "Flur",
            "lights": ["light.a"],
            "switches": [remote.button],
        }
        return (await add_iqlight({"rooms": {"flur": room}})).runtime_data

    return start


def _is_on(hass: HomeAssistant) -> bool:
    return hass.states.get("light.a").state == "on"


async def test_button_with_additional_fields(hass, remote, start_iqlight) -> None:
    await remote.start()
    await start_iqlight()
    await remote.press(endpoint=0)
    assert not _is_on(hass)
    await remote.press()
    assert _is_on(hass)


async def test_integration_starts_after_iqlight(hass, remote, start_iqlight) -> None:
    remote.online = False
    await remote.start()
    await start_iqlight()
    assert not remote.listeners
    remote.online = True
    await hass.config_entries.async_reload(remote.entry.entry_id)
    await hass.async_block_till_done()
    await remote.press()
    assert _is_on(hass)


async def test_reloaded_integration_and_saved_room(hass, remote, start_iqlight) -> None:
    await remote.start()
    rt = await start_iqlight()
    await hass.config_entries.async_reload(remote.entry.entry_id)
    await hass.async_block_till_done()
    assert len(remote.listeners) == 1

    await rt.save_room({**rt.config.rooms["flur"].to_dict(), "name": "Diele"})
    await hass.async_block_till_done()
    assert len(remote.listeners) == 1
    await rt.save_room({**rt.config.rooms["flur"].to_dict(), "switches": []})
    assert not remote.listeners


async def test_button_that_answers_later_is_tried_again(
    hass, remote, start_iqlight, monkeypatch
) -> None:
    from custom_components.iqlight import button_events

    monkeypatch.setattr(button_events, "RETRY_SECONDS", (0.01,))
    await remote.start()
    original, tries = remote._attach, []

    async def busy(*args: Any) -> Any:
        tries.append(1)
        if len(tries) < 3:
            raise HomeAssistantError("device is asleep")
        return await original(*args)

    platform = hass.data["integrations"]["remote_control_test"]
    module = await platform.async_get_platform("device_trigger")
    monkeypatch.setattr(module, "async_attach_trigger", busy)
    await start_iqlight()
    for _ in range(20):
        if remote.listeners:
            break
        await asyncio.sleep(0.01)
    assert len(tries) == 3
    await remote.press()
    assert _is_on(hass)


async def test_deleted_device_is_reported(hass, remote, start_iqlight) -> None:
    await remote.start()
    await start_iqlight()
    dr.async_get(hass).async_remove_device(remote.device.id)
    await hass.async_block_till_done()
    assert not remote.listeners
    issue = ir.async_get(hass).async_get_issue("iqlight", "missing_entities")
    assert issue.translation_placeholders["entities"] == (
        "- Taster „Button 1“ (remote_control_test): Raum „Flur“"
    )

    remote.pair()
    await hass.async_block_till_done()
    assert len(remote.listeners) == 1
    assert ir.async_get(hass).async_get_issue("iqlight", "missing_entities") is None


async def test_unloading_iqlight_detaches_everything(hass, remote, start_iqlight) -> None:
    await remote.start()
    rt = await start_iqlight()
    assert await hass.config_entries.async_unload(rt.entry.entry_id)
    assert not remote.listeners


async def test_page_offers_the_buttons(hass, remote, start_iqlight, hass_ws_client) -> None:
    async def buttons() -> dict[str, dict[str, Any]]:
        await client.send_json_auto_id({"type": "iqlight/catalog"})
        found = (await client.receive_json())["result"]["buttons"]
        return {b["name"]: b for b in found if b["entity_id"].startswith("device_trigger.")}

    await start_iqlight()
    client = await hass_ws_client(hass)
    offline = await buttons()  # the integration does not run yet: only what a room uses
    assert "Remote · Button 1" in offline
    await remote.start()
    online = await buttons()
    assert set(online) == {"Remote · Button 0", "Remote · Button 1"}
    assert online["Remote · Button 1"]["entity_id"] == remote.button
    assert online["Remote · Button 1"]["device_id"] == remote.device.id
