"""A light group of a room: one of its lamps gets another light than the rest."""

from __future__ import annotations

import copy
from typing import Any

from homeassistant.core import HomeAssistant

try:
    from pytest_homeassistant.common import MockConfigEntry
except ImportError:  # Home Assistant before 2026.12
    from pytest_homeassistant_custom_component.common import MockConfigEntry

SENSOR = "binary_sensor.motion"
GROUP = "light.ankleide"


async def test_one_lamp_of_a_light_group(
    hass: HomeAssistant, add_lights, add_iqlight, hass_ws_client
) -> None:
    lamps = await add_lights("a", "b", "c")
    options = {
        "group_type": "light", "name": "Ankleide", "entities": [f"light.{n}" for n in lamps],
        "hide_members": False, "all": False,
    }
    group = MockConfigEntry(domain="group", title="Ankleide", options=options)
    group.add_to_hass(hass)
    assert await hass.config_entries.async_setup(group.entry_id)
    hass.states.async_set(SENSOR, "off")
    rt = (await add_iqlight()).runtime_data
    room = await rt.save_room({"name": "Ankleide", "lights": [GROUP], "motion_sensors": [SENSOR]})
    client = await hass_ws_client(hass)

    async def ask(**message: Any) -> Any:
        await client.send_json_auto_id(message)
        answer = await client.receive_json()
        assert answer["success"], answer
        await hass.async_block_till_done()
        return answer["result"]

    async def save(motion: dict[str, Any], at_rest: dict[str, Any]) -> None:
        """Exceptions of the room for motion (80 %) and for the Grundlicht (10 %)."""
        opened = rt.config.profiles["normal"].to_dict()
        edited = copy.deepcopy(opened)
        edited["rooms"][room.id] = {
            "use_global_base_light": False,
            "base_light": {
                "enabled": True,
                "always": True,
                "light": {"brightness_pct": 10},
                "motion": {"mode": "light", "brightness_pct": 80},
                "own": at_rest,
            },
            "motion_light_overrides": motion,
        }
        await ask(type="iqlight/profile/save", profile=edited, base=opened)

    def levels() -> list[int]:
        states = [hass.states.get(f"light.{n}") for n in lamps]
        return [round(s.attributes["brightness"] / 2.55) if s.state == "on" else 0 for s in states]

    catalog = await ask(type="iqlight/catalog")
    members = next(x["members"] for x in catalog["lights"] if x["entity_id"] == GROUP)
    assert sorted(members) == ["light.a", "light.b", "light.c"]

    dark = {"light.b": {"mode": "off"}}
    await save(dark, dark)
    assert levels() == [10, 0, 10]
    hass.states.async_set(SENSOR, "on")
    await hass.async_block_till_done()
    assert levels() == [80, 0, 80]
    await save({"light.b": {"brightness_pct": 20}}, dark)
    assert levels() == [80, 20, 80]
    await save({}, {})
    assert levels() == [80, 80, 80]
    status = rt.snapshot()["room_status"][room.id]["groups"][0]
    assert status["lights_on"] == [GROUP]
    assert "inside" not in status
