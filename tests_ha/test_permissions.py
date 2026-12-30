"""Who may use IQLight, and what it tells people it refuses."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError, Unauthorized

ROOM = {"id": "flur", "name": "Flur", "lights": ["light.a"]}


@pytest.fixture
async def rt(hass: HomeAssistant, add_lights, add_iqlight) -> Any:
    await add_lights("a")
    runtime = (await add_iqlight({"rooms": {"flur": ROOM}})).runtime_data
    await runtime.save_profile({"id": "party", "name": "Party"})
    return runtime


@pytest.mark.parametrize(
    "command",
    [
        {"type": "iqlight/profile/activate", "profile_id": "party"},
        {"type": "iqlight/undo"},
        {"type": "iqlight/set_enabled", "enabled": False},
        {"type": "iqlight/lights/switch_all", "on": True},
        {"type": "iqlight/room/set_enabled", "room_id": "flur", "enabled": True},
        {"type": "iqlight/room/pause", "room_id": "flur"},
        {"type": "iqlight/room/resume", "room_id": "flur"},
        {"type": "iqlight/room/shorten_off", "room_id": "flur", "light": "light.a"},
    ],
)
async def test_read_only_user_cannot_switch(
    hass: HomeAssistant, rt, hass_ws_client, hass_read_only_access_token, command
) -> None:
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id(command)
    assert (await client.receive_json())["error"]["code"] == "unauthorized"
    assert rt.enabled
    assert rt.active_profile_id == "normal"
    assert hass.states.get("light.a").state == "off"
    await client.send_json_auto_id({"type": "iqlight/get"})
    assert (await client.receive_json())["success"]


async def test_testing_a_device_light_is_for_admins(
    hass: HomeAssistant, rt, hass_ws_client, hass_read_only_access_token
) -> None:
    client = await hass_ws_client(hass, hass_read_only_access_token)
    rule = {"id": "ofen", "lights": ["light.a"]}
    await client.send_json_auto_id(
        {"type": "iqlight/device_light/test", "room_id": "flur", "rule": rule}
    )
    assert (await client.receive_json())["error"]["code"] == "unauthorized"
    assert hass.states.get("light.a").state == "off"


async def test_user_without_any_rights_sees_nothing(
    hass: HomeAssistant, rt, hass_ws_client, hass_read_only_user, hass_read_only_access_token
) -> None:
    hass_read_only_user.mock_policy({})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    for command in ("iqlight/get", "iqlight/subscribe"):
        await client.send_json_auto_id({"type": command})
        assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_rights_for_one_room(
    hass: HomeAssistant, rt, hass_ws_client, hass_read_only_user, hass_read_only_access_token
) -> None:
    room_switch = "switch.iqlight_raumschalter_flur"
    assert hass.states.get(room_switch) is not None
    hass_read_only_user.mock_policy(
        {"entities": {"entity_ids": {room_switch: {"read": True, "control": True}}}}
    )
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id({"type": "iqlight/room/pause", "room_id": "flur"})
    assert (await client.receive_json())["success"]
    await client.send_json_auto_id({"type": "iqlight/profile/activate", "profile_id": "party"})
    assert not (await client.receive_json())["success"]


@pytest.mark.parametrize(
    ("service", "data"),
    [
        ("activate_profile", {"profile_id": "Party"}),
        ("reset_normal", {}),
        ("restore_previous", {}),
        ("pause_room", {"room_id": "Flur"}),
        ("resume_room", {"room_id": "Flur"}),
    ],
)
async def test_services_check_the_user(
    hass: HomeAssistant, rt, hass_read_only_user, service, data
) -> None:
    async def call(context: Context | None) -> None:
        await hass.services.async_call("iqlight", service, data, blocking=True, context=context)

    with pytest.raises(Unauthorized):
        await call(Context(user_id=hass_read_only_user.id))
    if service != "restore_previous":
        await call(None)  # an automation


async def test_refused_actions_say_why(hass: HomeAssistant, rt) -> None:
    await rt.set_enabled(False)
    with pytest.raises(ServiceValidationError, match="ausgeschaltet"):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": "select.iqlight_profil", "option": "Party"},
            blocking=True,
        )
    with pytest.raises(ServiceValidationError, match="ausgeschaltet"):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": "switch.iqlight_freies_design"}, blocking=True
        )


async def test_modes_stored_with_the_same_name(hass: HomeAssistant, add_iqlight) -> None:
    modes = {key: {"id": key, "name": "Party"} for key in ("party", "party_2")}
    rt = (await add_iqlight({"profiles": modes})).runtime_data
    select = "select.iqlight_profil"
    assert hass.states.get(select).attributes["options"][-2:] == ["Party", "Party (2)"]
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "Party (2)"}, blocking=True
    )
    assert rt.active_profile_id == "party_2"
    assert hass.states.get(select).state == "Party (2)"


async def test_removing_iqlight_keeps_only_the_configuration(
    hass: HomeAssistant, rt, hass_storage
) -> None:
    await rt.activate_profile("party")
    await rt.log.async_flush()
    assert any(key.startswith("iqlight.log_") for key in hass_storage)
    await hass.config_entries.async_remove(rt.entry.entry_id)
    assert [key for key in hass_storage if key.startswith("iqlight.")] == [
        "iqlight.configuration"
    ]
