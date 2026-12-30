"""„Automatisch“ learns from the history that Home Assistant itself recorded."""

from __future__ import annotations

import time
from typing import Any

import pytest
from homeassistant.components.recorder import Recorder, get_instance
from homeassistant.core import HomeAssistant

ONE, TWO = "binary_sensor.flur_unten", "binary_sensor.flur_oben"


@pytest.fixture(autouse=True)
def _custom_integrations(recorder_mock: Recorder, enable_custom_integrations: None) -> None:
    """The recorder has to be there before Home Assistant."""


async def _recorded(hass: HomeAssistant) -> None:
    await hass.async_block_till_done()
    await get_instance(hass).async_block_till_done()


async def _settle(hass: HomeAssistant) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_learns_from_the_recorder_and_keeps_it(
    hass: HomeAssistant, add_lights, add_iqlight, hass_storage: dict[str, Any]
) -> None:
    await add_lights("flur")
    # Somebody walks through 30 times and comes back after three and a half minutes.
    start = time.time() - 2 * 86400
    for visit in range(60):
        at = start + visit // 2 * 3600 + visit % 2 * 230
        for sensor, state, offset in (
            (ONE, "on", 0), (TWO, "on", 4), (ONE, "off", 15), (TWO, "off", 20)
        ):
            hass.states.async_set(sensor, state, timestamp=at + offset)
    await _recorded(hass)

    entry = await add_iqlight()
    runtime = entry.runtime_data
    room = await runtime.save_room(
        {"name": "Flur", "lights": ["light.flur"], "motion_sensors": [ONE, TWO]}
    )
    await _settle(hass)
    assert runtime.snapshot()["room_status"][room.id]["learned"] == []

    raw = runtime.active_profile.to_dict()
    raw["room_defaults"]["motion_off_auto"] = True
    await runtime.save_profile(raw)
    await _settle(hass)
    [learned] = runtime.snapshot()["room_status"][room.id]["learned"]
    assert learned["seen"] == 59
    assert learned["minutes"][0] == 4

    hass.states.async_set(ONE, "on")
    await _settle(hass)
    assert hass.states.get("light.flur").state == "on"
    hass.states.async_set(ONE, "off")
    await _settle(hass)
    [group] = runtime.snapshot()["room_status"][room.id]["groups"]
    assert (group["off_minutes"], group["off_auto"]) == (4, True)

    # After a restart it still knows, without asking the recorder again.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await _settle(hass)
    [again] = entry.runtime_data.snapshot()["room_status"][room.id]["learned"]
    assert again == learned
    assert await hass.config_entries.async_remove(entry.entry_id)
    assert "iqlight.learned_motion" not in hass_storage


async def test_sensors_the_recorder_does_not_know(
    hass: HomeAssistant, add_lights, add_iqlight
) -> None:
    await add_lights("flur")
    entry = await add_iqlight()
    runtime = entry.runtime_data
    raw = runtime.active_profile.to_dict()
    raw["room_defaults"]["motion_off_auto"] = True
    await runtime.save_profile(raw)
    room = await runtime.save_room(
        {"name": "Flur", "lights": ["light.flur"], "motion_sensors": [ONE]}
    )
    await _settle(hass)
    [learned] = runtime.snapshot()["room_status"][room.id]["learned"]
    assert learned == {"sensors": [ONE], "minutes": [1, 2, 4, 6], "seen": 0}
    assert not runtime.rooms.follow_auto_off()
