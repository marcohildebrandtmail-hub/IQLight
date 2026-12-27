"""Switches, scenes and actions of IQLight, the way an automation uses them."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components.light import ColorMode
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError


@pytest.fixture
async def rt(add_lights, add_iqlight) -> Any:
    await add_lights("a", "b")
    runtime = (await add_iqlight()).runtime_data
    await runtime.save_room({"id": "flur", "name": "Flur", "lights": ["light.a"]})
    await runtime.save_room({"id": "bad", "name": "Bad", "lights": ["light.b"]})
    return runtime


async def _call(hass: HomeAssistant, service: str, eid: str, **data: Any) -> None:
    domain = eid.split(".")[0]
    await hass.services.async_call(domain, service, {"entity_id": eid, **data}, blocking=True)
    await hass.async_block_till_done()


def _state(hass: HomeAssistant, eid: str) -> str:
    return hass.states.get(eid).state


async def test_master_and_room_switches(hass: HomeAssistant, rt) -> None:
    master, room = "switch.iqlight_hauptschalter", "switch.iqlight_raumschalter_flur"
    assert _state(hass, master) == "on"
    assert _state(hass, room) == "unavailable"  # every room is controlled anyway
    await _call(hass, "turn_off", master)
    assert _state(hass, master) == "off"
    assert _state(hass, room) == "off"
    await _call(hass, "turn_on", room)
    assert _state(hass, room) == "on"
    assert rt.rooms.is_enabled("flur")
    assert not rt.rooms.is_enabled("bad")
    await _call(hass, "turn_off", room)
    assert not rt.rooms.is_enabled("flur")
    await _call(hass, "turn_on", master)
    assert rt.rooms.is_enabled("flur")


async def test_free_design_switch(hass: HomeAssistant, rt) -> None:
    switch = "switch.iqlight_freies_design"
    await _call(hass, "turn_on", switch)
    assert _state(hass, switch) == "on"
    assert rt.active_profile_id == "free_design"
    await _call(hass, "turn_off", switch)
    assert rt.active_profile_id == "normal"
    await rt.capture_profile(name="Party")
    await rt.activate_profile("party")
    await _call(hass, "turn_off", switch)  # it is off already: the mode stays
    assert rt.active_profile_id == "party"


async def test_natural_light_scene(hass: HomeAssistant, rt) -> None:
    scene = "scene.iqlight_naturliches_licht_flur"
    await _call(hass, "turn_on", scene, transition=0)
    assert _state(hass, "light.a") == "on"
    assert _state(hass, "light.b") == "off"

    context = Context()
    hass.states.async_set("automation.wecker", "on", context=context)
    await hass.services.async_call(
        "scene", "turn_on", {"entity_id": scene}, blocking=True, context=context
    )
    await hass.async_block_till_done()
    triggers = [entry.get("trigger") or {} for entry in rt.log.query()["entries"]]
    assert "automation.wecker" in str(triggers)


async def test_actions(hass: HomeAssistant, rt) -> None:
    async def action(service: str, **data: Any) -> None:
        await hass.services.async_call("iqlight", service, data, blocking=True)
        await hass.async_block_till_done()

    await _call(hass, "turn_on", "light.a")
    await action("capture_profile", name="Party", include_off=True)
    assert [i.entity_id for i in rt.config.profiles["party"].items] == ["light.a", "light.b"]
    await _call(hass, "turn_off", "light.a")
    await action("activate_profile", profile_id="Party")
    assert _state(hass, "light.a") == "on"
    await action("restore_previous")
    assert _state(hass, "light.a") == "off"
    await action("reset_normal")
    assert rt.active_profile_id == "normal"
    await action("pause_room", room_id="Flur", minutes=5)
    assert rt.rooms.is_paused("flur")
    await action("resume_room", room_id="Flur")
    assert not rt.rooms.is_paused("flur")
    with pytest.raises(ServiceValidationError, match="Profilname"):
        await action("capture_profile", name=" ")


@pytest.mark.parametrize(
    ("mode", "colour"),
    [
        (ColorMode.RGB, {"rgb_color": (255, 80, 10)}),
        (ColorMode.RGBW, {"rgbw_color": (255, 0, 0, 90)}),
        (ColorMode.RGBWW, {"rgbww_color": (255, 0, 0, 90, 30)}),
        (ColorMode.HS, {"hs_color": (120.0, 80.0)}),
        (ColorMode.XY, {"xy_color": (0.5, 0.3)}),
        (ColorMode.COLOR_TEMP, {"color_temp_kelvin": 2700}),
    ],
)
async def test_a_mode_remembers_the_colour(
    hass: HomeAssistant, add_lights, add_iqlight, mode: ColorMode, colour: dict[str, Any]
) -> None:
    lamp = (await add_lights("a", mode=mode))["a"]
    rt = (await add_iqlight()).runtime_data
    await _call(hass, "turn_on", "light.a", brightness=99, **colour)
    await rt.capture_profile(name="Party")
    await _call(hass, "turn_off", "light.a")
    lamp.calls.clear()
    await rt.activate_profile("party")
    await hass.async_block_till_done()
    service, sent = lamp.calls[0]
    assert service == "on"
    assert sent["brightness"] == 99
    assert {key: sent[key] for key in colour} == colour
