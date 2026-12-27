"""Two open windows, and a page that stays open while IQLight is reloaded."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from homeassistant.core import HomeAssistant


@pytest.fixture
async def client(hass: HomeAssistant, hass_ws_client, add_iqlight):
    await add_iqlight(
        {
            "rooms": {"bad": {"name": "Bad"}, "flur": {"name": "Flur"}},
            "profiles": {"abend": {"name": "Abend"}},
        }
    )
    ws = await hass_ws_client(hass)

    async def call(kind: str, **data: Any) -> dict[str, Any]:
        await ws.send_json_auto_id({"type": f"iqlight/{kind}", **data})
        return await ws.receive_json()

    ws.call = call
    return ws


async def _mode(client) -> dict[str, Any]:
    state = (await client.call("get"))["result"]
    return next(p for p in state["profiles"] if p["id"] == "abend")


async def test_second_window_keeps_the_rules_of_the_first(client) -> None:
    opened = await _mode(client)
    rules = deepcopy(opened)
    rules["rooms"]["bad"] = {"use_defaults": False}
    assert (await client.call("profile/save", profile=rules, base=opened))["success"]

    answer = await client.call("profile/save", profile={**opened, "name": "Besuch"}, base=opened)
    assert answer["success"], answer
    now = await _mode(client)
    assert now["name"] == "Besuch"
    assert now["rooms"]["bad"]["use_defaults"] is False


async def test_same_setting_asks_before_it_is_replaced(client) -> None:
    opened = await _mode(client)
    await client.call("profile/save", profile={**opened, "name": "Dort"}, base=opened)
    save = {"profile": {**opened, "name": "Hier"}, "base": opened}

    answer = await client.call("profile/save", **save)
    assert answer["error"]["code"] == "conflict"
    assert "Name" in answer["error"]["message"]
    assert (await _mode(client))["name"] == "Dort"

    assert (await client.call("profile/save", **save, overwrite=True))["success"]
    assert (await _mode(client))["name"] == "Hier"


async def test_mode_deleted_in_the_other_window(client) -> None:
    opened = await _mode(client)
    await client.call("profile/delete", profile_id="abend")
    answer = await client.call("profile/save", profile=opened, base=opened)
    assert answer["error"]["code"] == "conflict"
    assert "gelöscht" in answer["error"]["message"]


async def test_room_and_day_plan(client) -> None:
    state = (await client.call("get"))["result"]
    room = next(r for r in state["rooms"] if r["id"] == "bad")
    await client.call("room/save", room={**room, "lights": ["light.a"]}, base=room)
    answer = await client.call("room/save", room={**room, "name": "Elternbad"}, base=room)
    assert answer["result"]["room"]["name"] == "Elternbad"
    assert answer["result"]["room"]["lights"] == ["light.a"]

    plan = state["daylight"]
    for seconds, code in ((3, None), (5, "conflict")):
        edited = {**plan, "transition_seconds": seconds}
        answer = await client.call("daylight/save", plan=edited, base=plan)
        assert answer.get("error", {}).get("code") == code


async def test_without_base_everything_is_saved_as_sent(client) -> None:
    opened = await _mode(client)
    await client.call("profile/save", profile={**opened, "name": "Dort"})
    assert (await client.call("profile/save", profile={**opened, "name": "Hier"}))["success"]


async def test_open_page_is_updated_after_a_reload(hass: HomeAssistant, client) -> None:
    assert (await client.call("subscribe"))["success"]
    entry = hass.config_entries.async_entries("iqlight")[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await client.receive_json())["type"] == "event"

    await entry.runtime_data.save_room({"id": "flur", "name": "Diele"})
    names = [r["name"] for r in (await client.receive_json())["event"]["rooms"]]
    assert "Diele" in names
