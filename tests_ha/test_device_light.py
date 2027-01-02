"""Gerätelicht in a real Home Assistant: events, restart, other automations, the page."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.iqlight import device_light

try:
    from pytest_homeassistant.common import MockConfigEntry
except ImportError:  # Home Assistant before 2026.12
    from pytest_homeassistant_custom_component.common import MockConfigEntry

DOOR, POWER = "binary_sensor.backofen_tuer", "sensor.kochfeld_leistung"
OVEN = {
    "id": "backofen",
    "name": "Backofen",
    "triggers": [{"kind": "contact", "entity_id": DOOR}],
    "lights": ["light.a"],
    "follow_seconds": 0,
}
STOVE = {
    "id": "herd",
    "name": "Herd",
    "triggers": [{"kind": "power", "entity_id": POWER, "on_watt": 15, "off_watt": 10}],
    "lights": ["light.a"],
    "follow_seconds": 0,
}


def config(*devices: dict[str, Any], **more: Any) -> dict[str, Any]:
    room = {"id": "kueche", "name": "Küche", "lights": ["light.a", "light.b"]}
    rules = {"kueche": {"device_lights": list(devices), **more}}
    normal = {"id": "normal", "name": "Natürliches Licht", "rooms": rules}
    return {"rooms": {"kueche": room}, "profiles": {"normal": normal}}


@pytest.fixture
async def home(hass: HomeAssistant, add_lights, add_iqlight, monkeypatch) -> Any:
    """Start IQLight with these devices; a report of a device is `await home(DOOR, "on")`."""
    monkeypatch.setattr(device_light, "RECHECK_SECONDS", 0.05)
    hass.states.async_set(DOOR, "off", {"device_class": "door"})
    hass.states.async_set(POWER, "0", {"unit_of_measurement": "W", "device_class": "power"})

    class Home:
        async def start(self, *devices: dict[str, Any], **more: Any) -> None:
            self.lamps = await add_lights("a", "b")
            self.entry = await add_iqlight(config(*devices, **more))
            self.rt = self.entry.runtime_data

        async def __call__(self, entity_id: str, state: str) -> None:
            hass.states.async_set(entity_id, state, hass.states.get(entity_id).attributes)
            await self.settle()

        async def settle(self) -> None:
            await hass.async_block_till_done()
            await asyncio.sleep(0.02)
            await hass.async_block_till_done()

        def light(self, name: str) -> tuple[int, int] | None:
            state = hass.states.get(f"light.{name}")
            if state.state != "on":
                return None
            return state.attributes["brightness"], state.attributes["color_temp_kelvin"]

    return Home()


async def test_door_and_wall_switch(hass: HomeAssistant, home) -> None:
    await home.start(OVEN)
    await home(DOOR, "on")
    assert home.light("a") == (255, 6500)
    assert home.light("b") is None
    await home.rt.rooms.async_switch_all(True)
    assert home.light("a") == (255, 6500)
    assert home.light("b") is not None
    await home(DOOR, "off")
    assert home.light("a") == home.light("b")  # what „Alle Leuchten“ an means for this lamp
    await home(DOOR, "on")
    await home.rt.rooms.async_switch_all(False)
    assert home.light("a") is home.light("b") is None
    assert home.rt.snapshot()["room_status"]["kueche"]["devices"][0]["state"] == "blocked"


async def test_room_assignment_and_separate_mode_rule(hass: HomeAssistant, home, hass_ws_client):
    """A room edit alone never enables a device. Modes only define what the door does."""
    await home.start()
    client = await hass_ws_client(hass)

    async def send(command: str, **fields: Any) -> Any:
        await client.send_json_auto_id({"type": f"iqlight/{command}", **fields})
        reply = await client.receive_json()
        await home.settle()
        assert reply["success"], reply
        return reply["result"]

    room = home.rt.config.rooms["kueche"].to_dict()
    oven = {key: OVEN[key] for key in ("id", "name", "triggers")}
    saved = await send(
        "room/save",
        base=room,
        room={**room, "light_devices": [oven], "device_targets": {"backofen": ["light.a"]}},
        mode_targets={
            "normal": {"base": {}, "targets": {"device_targets": {"backofen": ["light.b"]}}}
        },
    )
    assert saved["room"]["light_devices"] == [oven]
    assert saved["room"]["device_targets"] == {"backofen": ["light.a"]}
    await home(DOOR, "on")
    assert home.light("a") is home.light("b") is None

    normal = next(p for p in saved["state"]["profiles"] if p["id"] == "normal")
    rs = normal["rooms"]["kueche"]
    assert rs["device_targets"] == {"backofen": ["light.b"]}
    assert rs["device_lights"] == []
    rs["device_lights"] = [{"id": "backofen", "room_device": True, "follow_seconds": 0}]
    response = await send("profile/save", profile=normal)
    rule = response["profile"]["rooms"]["kueche"]["device_lights"][0]
    assert "lights" not in rule and rule["name"] == "Backofen"
    assert home.light("a") is None
    assert home.light("b") == (255, 6500)

    # Inherit the base again, even while the door is open.
    await send(
        "room/save",
        room=saved["room"],
        mode_targets={"normal": {"base": {"device_targets": rs["device_targets"]}, "targets": {}}},
    )
    assert home.light("a") == (255, 6500)
    assert home.light("b") is None
    await home(DOOR, "off")
    assert home.light("a") is home.light("b") is None

    await home(DOOR, "on")
    await send("room/save", room={**saved["room"], "device_targets": {"backofen": []}})
    assert home.light("a") is home.light("b") is None
    assert DOOR not in home.rt.rooms.tracked_entities()
    deleted = await send("room/save", room={**saved["room"], "light_devices": []})
    assert deleted["room"]["device_targets"] == {}
    assert home.rt.config.profiles["normal"].rooms["kueche"].device_lights == []
    await home(DOOR, "off")
    await home(DOOR, "on")
    assert home.light("a") is home.light("b") is None


async def test_shared_spot_after_migration_and_restart(hass: HomeAssistant, home):
    await home.start(OVEN, {**STOVE, "brightness_pct": 60})
    room = home.rt.config.rooms["kueche"]
    assert {d.id for d in room.light_devices} == {"herd", "backofen"}
    assert room.device_targets == {"herd": ["light.a"], "backofen": ["light.a"]}
    await home(DOOR, "on")
    await home(POWER, "55")
    assert home.light("a") == (153, 6500)
    assert await hass.config_entries.async_unload(home.entry.entry_id)
    assert await hass.config_entries.async_setup(home.entry.entry_id)
    await home.settle()
    home.rt = home.entry.runtime_data
    assert len(home.rt.config.rooms["kueche"].light_devices) == 2
    assert home.light("a") == (153, 6500)
    await home(POWER, "0")
    assert home.light("a") == (255, 6500)
    await home(DOOR, "off")
    assert home.light("a") is home.light("b") is None


async def test_restart_while_the_stove_is_on(hass: HomeAssistant, home) -> None:
    base = {"enabled": True, "always": True, "light": {"brightness_pct": 1, "kelvin": 2200}}
    await home.start(STOVE, use_global_base_light=False, base_light=base)
    await home.settle()
    assert home.light("a") == home.light("b") == (3, 2200)
    await home(POWER, "1700")
    assert home.light("a") == (255, 6500)

    assert await hass.config_entries.async_unload(home.entry.entry_id)
    await home(POWER, "unavailable")  # its integration starts later than IQLight
    assert await hass.config_entries.async_setup(home.entry.entry_id)
    await home.settle()
    home.rt = home.entry.runtime_data
    assert home.light("a") == (255, 6500)
    await home(POWER, "1650")
    await home.rt.rooms.base.async_tick()
    assert home.light("a") == (255, 6500)
    await home(POWER, "0")
    assert home.light("a") == (3, 2200)


async def test_other_automation_is_left_alone(
    hass: HomeAssistant, home, monkeypatch, tmp_path
) -> None:
    automation = {
        "alias": "Nachts aus",
        "trigger": {"platform": "event", "event_type": "nachts"},
        "action": {
            "service": "light.turn_off",
            "target": {"entity_id": ["light.a", "light.b"]},
        },
    }
    with monkeypatch.context() as patch:
        # Home Assistant writes its example blueprints there.
        patch.setattr(hass.config, "config_dir", str(tmp_path))
        assert await async_setup_component(hass, "automation", {"automation": automation})
    await home.start(OVEN)
    await home(DOOR, "on")
    home.rt.rooms.devices.holds["light.a"].sent_at -= 60
    hass.bus.async_fire("nachts")
    await home.settle()
    await asyncio.sleep(0.1)
    await home.rt.rooms.devices.async_tick()
    await home.settle()
    assert home.light("a") is home.light("b") is None
    await home(DOOR, "off")
    await home(DOOR, "on")
    assert home.light("a") == (255, 6500)


async def test_switched_off_by_a_person(hass: HomeAssistant, home, hass_admin_user) -> None:
    await home.start(OVEN)
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.b"}, blocking=True)
    await home(DOOR, "on")
    home.rt.rooms.devices.holds["light.a"].sent_at -= 60
    await hass.services.async_call(
        "light",
        "turn_off",
        {"entity_id": "light.a"},
        blocking=True,
        context=Context(user_id=hass_admin_user.id),
    )
    await asyncio.sleep(0.1)
    await home.settle()
    await home.rt.rooms.devices.async_tick()
    assert home.light("a") is None
    assert home.light("b") is not None
    await home(DOOR, "off")
    await home(DOOR, "on")
    assert home.light("a") == (255, 6500)


async def test_wled_preset_and_progress_bar(hass: HomeAssistant, add_iqlight) -> None:
    """Loaded once. An automation turns the strip into something else, which also survives a
    restart of IQLight. It goes off with the TV, although the room has Grundlicht."""
    wled = MockConfigEntry(domain="wled", title="Streifen")
    wled.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=wled.entry_id, identifiers={("wled", "mac")}, name="Streifen"
    )
    strip, preset = (
        er.async_get(hass).async_get_or_create(
            domain, "wled", unique_id, config_entry=wled, device_id=device.id,
            suggested_object_id="streifen",
        ).entity_id
        for domain, unique_id in (("light", "mac_0"), ("select", "mac_preset"))
    )
    colours = {"supported_color_modes": ["rgb"]}
    lit = {**colours, "color_mode": "rgb", "rgb_color": (255, 120, 0)}
    tv = "media_player.fernseher"
    hass.states.async_set(strip, "off", colours)
    hass.states.async_set(preset, "unknown", {"options": ["TV an", "Balken"]})
    hass.states.async_set(tv, "off")
    rule = {
        "id": "tv", "name": "TV", "lights": [strip], "preset": "TV an", "after": "off",
        "triggers": [{"kind": "state", "entity_id": tv, "state": "on"}], "follow_seconds": 0,
    }
    base = {"enabled": True, "always": True, "light": {"brightness_pct": 1, "kelvin": 2200}}
    room = {"id": "stube", "name": "Stube", "lights": [strip]}
    rules = {"stube": {
        "device_lights": [rule], "use_global_base_light": False, "base_light": base,
    }}
    entry = await add_iqlight({
        "rooms": {"stube": room},
        "profiles": {"normal": {"id": "normal", "name": "Natürliches Licht", "rooms": rules}},
    })
    sent: list[str] = []

    async def switch(call: ServiceCall) -> None:
        sent.append(call.data.get("option") or call.service)
        if call.service == "turn_off":
            hass.states.async_set(strip, "off", colours)
            return
        if call.service == "select_option":
            hass.states.async_set(preset, call.data["option"], {"options": ["TV an", "Balken"]})
        brightness = call.data.get("brightness", 200)
        hass.states.async_set(strip, "on", {**lit, "brightness": brightness})

    for domain, service in (
        ("light", "turn_on"), ("light", "turn_off"), ("select", "select_option"),
    ):
        hass.services.async_register(domain, service, switch)

    async def settle() -> None:
        await hass.async_block_till_done()
        await entry.runtime_data.rooms.devices.async_tick()
        await entry.runtime_data.rooms.base.async_tick()
        await asyncio.sleep(0.02)
        await hass.async_block_till_done()

    hass.states.async_set(tv, "on")
    await settle()
    assert hass.states.get(preset).state == "TV an"
    await hass.services.async_call(
        "select", "select_option", {"entity_id": preset, "option": "Balken"}, blocking=True
    )
    sent.clear()
    await settle()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle()
    assert hass.states.get(preset).state == "Balken"
    assert sent == []
    assert entry.runtime_data.rooms.devices.holds
    hass.states.async_set(tv, "off")
    await settle()
    await settle()
    assert hass.states.get(strip).state == "off"
    assert sent == ["turn_off"]


async def test_page(hass: HomeAssistant, home, hass_ws_client, monkeypatch) -> None:
    monkeypatch.setattr(device_light, "TEST_SECONDS", 0.1)
    options = {"device_class": "enum", "options": ["ready", "run"]}
    hass.states.async_set("sensor.kaffeemaschine", "ready", options)
    hass.states.async_set("sensor.temperatur", "21", {"unit_of_measurement": "°C"})
    await home.start()
    client = await hass_ws_client(hass)

    async def send(command: str, **data: Any) -> Any:
        await client.send_json_auto_id({"type": f"iqlight/{command}", **data})
        answer = await client.receive_json()
        await hass.async_block_till_done()
        return answer["result"] if answer["success"] else answer["error"]["code"]

    catalog = await send("catalog")
    assert [e["entity_id"] for e in catalog["power_sensors"]] == [POWER]
    assert catalog["device_states"] == [
        {
            "entity_id": "sensor.kaffeemaschine",
            "name": "sensor.kaffeemaschine",
            "state": "ready",
            "options": ["ready", "run"],
        }
    ]
    assert (await send("device_light/test", room_id="kueche", rule=OVEN))["lamps"] == 1
    assert home.light("a") == (255, 6500)
    await asyncio.sleep(0.15)
    await home.settle()
    assert home.light("a") is None
    empty = {**OVEN, "lights": []}
    code = "device_light_test_failed"
    assert await send("device_light/test", room_id="kueche", rule=empty) == code
    assert await send("device_light/test", room_id="gibt_es_nicht", rule=OVEN) == code

    normal = next(p for p in (await send("get"))["profiles"] if p["id"] == "normal")
    normal["rooms"]["kueche"]["device_lights"] = [OVEN]
    assert "profile" in await send("profile/save", profile=normal)
    await home(DOOR, "on")
    assert home.light("a") == (255, 6500)
    copied = await send(
        "profile/copy_rules",
        source_id="normal",
        target_ids=["besuch_abends"],
        room_ids=["kueche"],
        part="device_lights",
    )
    rules = copied["profiles"][0]["rooms"]["kueche"]
    assert [d["name"] for d in rules["device_lights"]] == ["Backofen"]
    entries = (await send("log/get", source="device"))["entries"]
    assert entries[0]["text"] == "Backofen → Gerätelicht an"
