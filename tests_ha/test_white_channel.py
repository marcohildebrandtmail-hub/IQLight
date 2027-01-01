"""Lamps with a white channel: what Home Assistant makes of a colour, and „RGB“ against it."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ColorMode
from homeassistant.core import HomeAssistant

from custom_components.iqlight.models import ProfileItem
from custom_components.iqlight.target_check import differences, look_of, wanted_look

STRIP = "light.strip"
COLOUR = (255, 91, 20)


async def test_rgb_keeps_the_white_channel_off(
    hass: HomeAssistant, add_lights, add_iqlight, hass_ws_client
) -> None:
    lamp = (await add_lights("strip", mode=ColorMode.RGBW))["strip"]
    rt = (await add_iqlight()).runtime_data
    room = await rt.save_room({"name": "Terrasse", "lights": [STRIP]})
    client = await hass_ws_client(hass)

    async def got(**values: Any) -> tuple[int, ...]:
        """Send this with IQLight. Returns what the lamp was told."""
        lamp.calls.clear()
        item = ProfileItem(entity_id=STRIP, state="on", brightness=100, **values)
        await rt.delivery.deliver_items(room.id, [item], transition=0.0)
        await hass.async_block_till_done()
        ((_on, data),) = lamp.calls
        return tuple(data["rgbw_color"])

    async def choose(rgb_only: bool) -> None:
        await client.send_json_auto_id(
            {
                "type": "iqlight/calibration/save",
                "entity_id": STRIP,
                "kelvin_offset": 0,
                "brightness_scale": 100,
                "rgb_only": rgb_only,
            }
        )
        assert (await client.receive_json())["success"]
        await hass.async_block_till_done()

    # Home Assistant moves the white part to the white channel.
    assert await got(rgb_color=list(COLOUR)) == (255, 77, 0, 22)

    # The lamp changes with the choice, in the colour it has.
    lamp.calls.clear()
    await choose(True)
    assert [tuple(data["rgbw_color"]) for _on, data in lamp.calls] == [(*COLOUR, 0)]
    state = hass.states.get(STRIP)
    assert tuple(state.attributes["rgb_color"]) == COLOUR
    assert state.attributes["brightness"] == 100
    want = wanted_look("turn_on", {"rgbw_color": [*COLOUR, 0], "brightness": 100})
    assert differences(want, look_of(state)) == set()

    assert await got(rgb_color=list(COLOUR)) == (*COLOUR, 0)
    assert await got(rgb_color=[255, 255, 255]) == (255, 255, 255, 0)
    warm = await got(color_temp_kelvin=2700)
    assert warm[0] == 255 > warm[1] > warm[2] > warm[3] == 0
    lamp.calls.clear()
    await rt.preview_room_kelvin(room.id, kelvin=2700, brightness_pct=40)
    assert tuple(lamp.calls[-1][1]["rgbw_color"]) == warm

    lamp.calls.clear()
    await choose(False)
    assert [data["rgbw_color"][3] > 0 for _on, data in lamp.calls] == [True]
    assert await got(rgb_color=[255, 255, 255]) == (0, 0, 0, 255)
    assert (await got(color_temp_kelvin=2700))[3] > 0
