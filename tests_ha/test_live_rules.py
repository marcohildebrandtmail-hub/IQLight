"""Saving new light values in the panel changes the light that is on because of motion."""

from __future__ import annotations

import copy
from typing import Any

from homeassistant.core import HomeAssistant

SENSOR = "binary_sensor.motion"


async def test_saving_in_the_panel(
    hass: HomeAssistant, add_lights, add_iqlight, hass_ws_client
) -> None:
    lamps = await add_lights("a", "b", "c")
    hass.states.async_set(SENSOR, "off")
    rt = (await add_iqlight()).runtime_data
    hall = await rt.save_room(
        {"name": "Flur", "lights": ["light.a", "light.b"], "motion_sensors": [SENSOR]}
    )
    await rt.save_room({"name": "Bad", "lights": ["light.c"]})
    client = await hass_ws_client(hass)

    async def save(own: dict[str, Any], **behavior: Any) -> list[tuple[str, int | None]]:
        """Edit the rules of the room like the panel. Returns what the lamps were told."""
        for lamp in lamps.values():
            lamp.calls.clear()
        opened = rt.config.profiles["normal"].to_dict()
        edited = copy.deepcopy(opened)
        edited["rooms"][hall.id] = {
            "use_global_motion": False,
            "behavior": {"motion_daylight": False, **behavior},
            "motion_light_overrides": own,
        }
        await client.send_json_auto_id(
            {"type": "iqlight/profile/save", "profile": edited, "base": opened}
        )
        assert (await client.receive_json())["success"]
        await hass.async_block_till_done()
        return [(n, kw.get("brightness")) for n, lamp in lamps.items() for _, kw in lamp.calls]

    assert await save({"light.a": {"brightness_pct": 40}}) == []
    hass.states.async_set(SENSOR, "on")
    await hass.async_block_till_done()
    assert hass.states.get("light.a").attributes["brightness"] == 102

    assert await save({"light.a": {"brightness_pct": 20, "kelvin": 2700}}) == [("a", 51)]
    assert hass.states.get("light.a").attributes["color_temp_kelvin"] in (2700, 2702, 2703)
    # Another off time is no reason to touch the light.
    same = {"light.a": {"brightness_pct": 20, "kelvin": 2700}}
    assert await save(same, motion_off_minutes=2) == []

    # Someone switches the lamps: nothing changes by itself any more.
    await hass.services.async_call("light", "turn_off", {"entity_id": "light.a"}, blocking=True)
    assert await save({"light.a": {"brightness_pct": 80}}) == []
    assert hass.states.get("light.a").state == "off"
