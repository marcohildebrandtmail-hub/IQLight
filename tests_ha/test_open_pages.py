"""Live updates of open pages and cards."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant

ROOMS = {
    name: {
        "id": name,
        "name": name.title(),
        "lights": [f"light.{name}"],
        "motion_sensors": [f"binary_sensor.{name}"],
    }
    for name in ("flur", "bad")
}


class Page:
    """An open page: subscribes and applies the messages like `nextState` in the browser."""

    def __init__(self, client: Any, **options: Any) -> None:
        self.client, self.options = client, options
        self.messages: list[dict[str, Any]] = []

    async def open(self) -> None:
        await self.client.send_json_auto_id({"type": "iqlight/subscribe", **self.options})
        self.id = (await self.client.receive_json())["id"]

    async def receive(self) -> dict[str, Any]:
        message = (await self.client.receive_json(timeout=2))["event"]
        self.messages.append(message)
        return message

    async def is_quiet(self) -> bool:
        try:
            await self.client.receive_json(timeout=0.3)
        except TimeoutError:
            return True
        return False


@pytest.fixture
async def rt(hass: HomeAssistant, add_lights, add_iqlight, monkeypatch) -> Any:
    await add_lights(*ROOMS)
    for name in ROOMS:
        hass.states.async_set(f"binary_sensor.{name}", "off")
    runtime = (await add_iqlight({"rooms": ROOMS})).runtime_data
    # The Tagesverlauf moves on every few seconds, that would be one more message now and then.
    moment = runtime._moment()
    monkeypatch.setattr(runtime, "_moment", lambda: moment)
    return runtime


async def test_motion_sends_one_message_with_only_that_room(
    hass: HomeAssistant, rt, hass_ws_client
) -> None:
    page = Page(await hass_ws_client(hass), changes=True)
    await page.open()
    whole = (await page.receive())["state"]
    assert {room["id"] for room in whole["rooms"]} == set(ROOMS)

    hass.states.async_set("binary_sensor.flur", "on")
    await hass.async_block_till_done()
    message = await page.receive()
    assert set(message["room_status"]) == {"flur"}
    assert "Bewegung" in message["room_status"]["flur"]["last_event"]
    assert not {"rooms", "profiles", "room_status"} & message["changes"].keys()
    assert await page.is_quiet()

    state = {**whole, **message["changes"]}
    state["room_status"] = {**state["room_status"], **message["room_status"]}
    await page.client.send_json_auto_id({"type": "iqlight/get"})
    now = (await page.client.receive_json())["result"]
    assert {k for k in now if now[k] != state[k]} == set()


async def test_changes_of_the_configuration(hass: HomeAssistant, rt, hass_ws_client) -> None:
    page = Page(await hass_ws_client(hass), changes=True)
    await page.open()
    await page.receive()
    await rt.delete_room("bad")
    message = await page.receive()
    assert [room["id"] for room in message["changes"]["rooms"]] == ["flur"]
    assert set(message["changes"]["room_status"]) == {"flur"}  # the other one is gone


async def test_page_opened_meanwhile_misses_nothing(
    hass: HomeAssistant, rt, hass_ws_client
) -> None:
    first = Page(await hass_ws_client(hass), changes=True)
    await first.open()
    assert (await first.receive())["state"]["enabled"]
    await rt.set_enabled(False)
    second = Page(await hass_ws_client(hass), changes=True)
    await second.open()
    assert not (await second.receive())["state"]["enabled"]
    await rt.set_enabled(True)  # nothing new for the first page, but for the second
    assert (await second.receive())["changes"]["enabled"]


async def test_page_of_an_older_version_gets_the_whole_state(
    hass: HomeAssistant, rt, hass_ws_client
) -> None:
    page = Page(await hass_ws_client(hass))
    await page.open()
    assert (await page.receive())["enabled"]
    await rt.set_enabled(False)
    state = await page.receive()
    assert not state["enabled"]
    assert len(state["rooms"]) == 2


async def test_closed_page_and_unloaded_iqlight(hass: HomeAssistant, rt, hass_ws_client) -> None:
    page = Page(await hass_ws_client(hass), changes=True)
    await page.open()
    await page.receive()
    await rt.set_enabled(False)
    assert await hass.config_entries.async_unload(rt.entry.entry_id)
    assert await page.is_quiet()  # nobody asks an unloaded IQLight
    assert await hass.config_entries.async_setup(rt.entry.entry_id)
    assert not (await page.receive())["changes"]["enabled"]

    await page.client.send_json_auto_id({"type": "unsubscribe_events", "subscription": page.id})
    assert (await page.client.receive_json())["success"]
    await hass.config_entries.async_entries("iqlight")[0].runtime_data.set_enabled(True)
    assert await page.is_quiet()


async def test_details_of_a_room_stay_out_of_the_database(hass: HomeAssistant, rt) -> None:
    sensor = hass.states.get("sensor.iqlight_raum_flur")
    assert "last_event" in sensor.attributes
    assert MATCH_ALL in sensor.state_info["unrecorded_attributes"]
