"""„Grundlicht testen“ in the panel: the light of motion comes back by itself."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.iqlight import light_test

SENSOR = "binary_sensor.motion"


async def test_light_of_motion_returns(
    hass: HomeAssistant, add_lights, add_iqlight, hass_ws_client, monkeypatch
) -> None:
    monkeypatch.setattr(light_test, "TEST_SECONDS", 0.2)
    await add_lights("a", "b")
    hass.states.async_set(SENSOR, "off")
    rt = (await add_iqlight()).runtime_data
    hall = await rt.save_room(
        {"name": "Flur", "lights": ["light.a", "light.b"], "motion_sensors": [SENSOR]}
    )
    client = await hass_ws_client(hass)

    def levels() -> list[Any]:
        states = (hass.states.get(lamp) for lamp in ("light.a", "light.b"))
        return [s.attributes["brightness"] if s.state == "on" else 0 for s in states]

    async def preview() -> None:
        base = {"enabled": True, "always": True, "light": {"brightness_pct": 1}}
        await client.send_json_auto_id(
            {
                "type": "iqlight/room/preview",
                "room_id": hall.id,
                "settings": {"use_global_base_light": False, "base_light": base},
                "base_part": "light",
            }
        )
        assert (await client.receive_json())["success"]
        assert levels() == [3, 3]

    async def after_the_test() -> list[Any]:
        await asyncio.sleep(0.4)
        await hass.async_block_till_done()
        return levels()

    await preview()
    assert await after_the_test() == [0, 0]

    hass.states.async_set(SENSOR, "on")
    await hass.async_block_till_done()
    bright = levels()
    assert min(bright) > 3
    await preview()
    assert await after_the_test() == bright
    assert rt.rooms.motion_owned(hall.id)
