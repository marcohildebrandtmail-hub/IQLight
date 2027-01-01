"""WebSocket API for the IQLight sidebar panel and Lovelace card."""

from __future__ import annotations

from functools import partial
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .activity_log import SOURCES
from .combined_lights import BRIGHTNESS_MODES, LightCalibration
from .const import DOMAIN
from .merge import ConflictError
from .models import COPY_PARTS
from .open_pages import PAGES
from .permissions import MASTER, MODE, check_user, room_switch
from .runtime import IQLightRuntime
from .snapshot import async_build_catalog, capture_live_items

# Without these fields (an older page) the factor `brightness_scale` applies.
_LAMP_CORRECTION = {
    vol.Optional("brightness_mode"): vol.In(BRIGHTNESS_MODES),
    vol.Optional("brightness_low"): vol.Coerce(int),
    vol.Optional("brightness_high"): vol.Coerce(int),
    vol.Optional("rgb_only"): bool,
}

# `base` is what the page had opened. With it, changes from another window survive.
_MERGE = {
    vol.Optional("base"): dict,
    vol.Optional("overwrite", default=False): bool,
}


def _merge_args(msg: dict) -> dict[str, Any]:
    return {"base": msg.get("base"), "overwrite": msg["overwrite"]}


def loaded_runtime(hass: HomeAssistant) -> IQLightRuntime | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0].runtime_data if entries else None


def get_runtime(hass: HomeAssistant) -> IQLightRuntime:
    if (instance := loaded_runtime(hass)) is None:
        raise ServiceValidationError("IQLight ist nicht geladen")
    return instance


def register(hass: HomeAssistant) -> None:
    for handler in (
        ws_get,
        ws_subscribe,
        ws_set_enabled,
        ws_set_room_enabled,
        ws_switch_all_lights,
        ws_catalog,
        ws_preview_capture,
        ws_activate,
        ws_capture,
        ws_save_profile,
        ws_duplicate_profile,
        ws_copy_mode_rules,
        ws_reorder_profiles,
        ws_delete_profile,
        ws_save_settings,
        ws_undo,
        ws_save_room,
        ws_set_display_room,
        ws_reorder_rooms,
        ws_delete_room,
        ws_pause_room,
        ws_resume_room,
        ws_shorten_off,
        ws_preview_room,
        ws_test_device_light,
        ws_save_combined_light,
        ws_adopt_combined_lights,
        ws_delete_combined_light,
        ws_save_calibration,
        ws_preview_calibration,
        ws_test_room_kelvin,
        ws_save_daylight,
        ws_preview_daylight,
        ws_get_log,
    ):
        websocket_api.async_register_command(hass, handler)


@websocket_api.websocket_command({"type": "iqlight/get"})
@callback
def ws_get(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    check_user(hass, connection.user, MODE, read=True)
    try:
        connection.send_result(msg["id"], get_runtime(hass).snapshot())
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "not_loaded", str(err))


@websocket_api.websocket_command({"type": "iqlight/subscribe", vol.Optional("changes"): True})
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Live state. With `changes` first the whole state, then only what is new.

    Without it (a page opened before an update of IQLight) always the whole state.
    """
    check_user(hass, connection.user, MODE, read=True)
    try:
        state = get_runtime(hass).snapshot()
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "not_loaded", str(err))
        return

    connection.send_result(msg["id"])
    connection.subscriptions[msg["id"]] = hass.data[PAGES].open(
        partial(connection.send_event, msg["id"]), state, whole="changes" not in msg
    )


@websocket_api.websocket_command(
    {
        "type": "iqlight/set_enabled",
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def ws_set_enabled(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    check_user(hass, connection.user, MASTER)
    try:
        rt = get_runtime(hass)
        await rt.set_enabled(bool(msg["enabled"]))
        connection.send_result(msg["id"], {"enabled": rt.enabled, "state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "set_enabled_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/room/set_enabled",
        vol.Required("room_id"): str,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def ws_set_room_enabled(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    check_user(hass, connection.user, room_switch(msg["room_id"]))
    try:
        rt = get_runtime(hass)
        on = await rt.set_room_enabled(msg["room_id"], bool(msg["enabled"]))
        connection.send_result(msg["id"], {"enabled": on, "state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "set_room_enabled_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/lights/switch_all",
        vol.Required("on"): bool,
    }
)
@websocket_api.async_response
async def ws_switch_all_lights(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    check_user(hass, connection.user, MASTER)
    try:
        rt = get_runtime(hass)
        res = await rt.switch_all_lights(msg["on"])
        connection.send_result(msg["id"], {"result": res.to_dict(), "state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "switch_all_failed", str(err))


@websocket_api.websocket_command({"type": "iqlight/catalog"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_catalog(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    instance = loaded_runtime(hass)
    combined = list(instance.config.combined_lights.values()) if instance else None
    configured = instance.rooms.tracked_device_triggers() if instance else None
    cat = await async_build_catalog(
        hass, combined_lights=combined, configured_switches=configured
    )
    connection.send_result(msg["id"], cat)


@websocket_api.websocket_command(
    {
        "type": "iqlight/preview_capture",
        vol.Optional("areas", default=[]): [str],
        vol.Optional("entities", default=[]): [str],
        vol.Optional("include_off", default=False): bool,
        vol.Optional("include_presets", default=True): bool,
        vol.Optional("skip_light_groups", default=True): bool,
    }
)
@websocket_api.require_admin
@callback
def ws_preview_capture(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    instance = loaded_runtime(hass)
    exclude = (
        instance.backing_channel_entities()
        if not msg.get("entities") and instance is not None
        else None
    )
    items = capture_live_items(
        hass,
        areas=msg.get("areas") or None,
        entities=msg.get("entities") or None,
        include_off=bool(msg.get("include_off", False)),
        include_presets=bool(msg.get("include_presets", True)),
        skip_light_groups=bool(msg.get("skip_light_groups", True)),
        exclude_entities=exclude,
        calibrations=instance.config.light_calibrations if instance is not None else None,
    )
    connection.send_result(msg["id"], {"items": [item.to_dict() for item in items]})


@websocket_api.websocket_command(
    {
        "type": "iqlight/profile/activate",
        vol.Required("profile_id"): str,
        vol.Optional("transition"): vol.Coerce(float),
    }
)
@websocket_api.async_response
async def ws_activate(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    check_user(hass, connection.user, MODE)
    try:
        rt = get_runtime(hass)
        res = await rt.activate_profile(
            msg["profile_id"],
            transition=msg.get("transition"),
        )
        connection.send_result(msg["id"], {"result": res.to_dict(), "state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "activate_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/profile/capture",
        vol.Required("name"): str,
        vol.Optional("profile_id"): str,
        vol.Optional("icon"): str,
        vol.Optional("color"): str,
        vol.Optional("description", default=""): str,
        vol.Optional("areas", default=[]): [str],
        vol.Optional("entities", default=[]): [str],
        vol.Optional("include_off", default=False): bool,
        vol.Optional("include_presets", default=True): bool,
        vol.Optional("skip_light_groups", default=True): bool,
        vol.Optional("lock_automations"): bool,
        vol.Optional("locked_areas", default=[]): [str],
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_capture(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        prof = await rt.capture_profile(
            name=msg["name"],
            profile_id=msg.get("profile_id"),
            icon=msg.get("icon"),
            color=msg.get("color"),
            description=msg.get("description", ""),
            areas=msg.get("areas") or None,
            entities=msg.get("entities") or None,
            include_off=bool(msg.get("include_off", False)),
            include_presets=bool(msg.get("include_presets", True)),
            skip_light_groups=bool(msg.get("skip_light_groups", True)),
            lock_automations=msg.get("lock_automations"),
            locked_areas=msg.get("locked_areas") or [],
        )
        connection.send_result(msg["id"], {"profile": prof.to_dict(), "state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "capture_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/profile/save",
        vol.Required("profile"): dict,
        **_MERGE,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_profile(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        prof = await rt.save_profile(msg["profile"], **_merge_args(msg))
        connection.send_result(msg["id"], {"profile": prof.to_dict(), "state": rt.snapshot()})
    except ConflictError as err:
        connection.send_error(msg["id"], "conflict", str(err))
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "save_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/profile/duplicate",
        vol.Required("profile_id"): str,
        vol.Optional("name"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_duplicate_profile(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        prof = await rt.duplicate_profile(msg["profile_id"], msg.get("name"))
        connection.send_result(msg["id"], {"profile": prof.to_dict(), "state": rt.snapshot()})
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "duplicate_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/profile/copy_rules",
        vol.Required("source_id"): str,
        vol.Required("target_ids"): [str],
        vol.Optional("room_ids"): vol.Any(None, [str]),
        vol.Optional("include_defaults", default=False): bool,
        # Only the Gerätelicht of these rooms, all other rules stay as they are.
        vol.Optional("part"): vol.In(COPY_PARTS),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_copy_mode_rules(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        updated = await rt.copy_mode_rules(
            msg["source_id"],
            msg["target_ids"],
            msg.get("room_ids"),
            msg.get("include_defaults", False),
            msg.get("part"),
        )
        connection.send_result(
            msg["id"],
            {"profiles": [p.to_dict() for p in updated], "state": rt.snapshot()},
        )
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "copy_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/profile/reorder",
        vol.Required("profile_ids"): [str],
        vol.Required("expected"): [str],
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reorder_profiles(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        await rt.reorder_profiles(msg["profile_ids"], msg["expected"])
        connection.send_result(msg["id"], {"state": rt.snapshot()})
    except (ValueError, TypeError, OSError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "profile_reorder_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/profile/delete",
        vol.Required("profile_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_delete_profile(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        await rt.delete_profile(msg["profile_id"])
        connection.send_result(msg["id"], {"state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "delete_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/settings/save",
        vol.Required("settings"): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_settings(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        settings = await rt.save_settings(msg["settings"])
        connection.send_result(
            msg["id"], {"settings": settings.to_dict(), "state": rt.snapshot()}
        )
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "settings_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/undo",
        vol.Optional("switch_to_normal", default=False): bool,
    }
)
@websocket_api.async_response
async def ws_undo(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    check_user(hass, connection.user, MODE)
    try:
        rt = get_runtime(hass)
        res = await rt.restore_previous(
            switch_to_normal=bool(msg.get("switch_to_normal", False))
        )
        connection.send_result(msg["id"], {"result": res.to_dict(), "state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "undo_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/room/save",
        vol.Required("room"): dict,
        vol.Optional("mode_targets"): {
            str: {vol.Required("base"): dict, vol.Required("targets"): dict}
        },
        **_MERGE,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_room(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        room = await rt.save_room(
            msg["room"], mode_targets=msg.get("mode_targets"), **_merge_args(msg)
        )
        connection.send_result(msg["id"], {"room": room.to_dict(), "state": rt.snapshot()})
    except ConflictError as err:
        connection.send_error(msg["id"], "conflict", str(err))
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "room_save_failed", str(err))


@websocket_api.websocket_command({
    "type": "iqlight/display_room/set",
    vol.Required("light"): str,
    vol.Required("room_id"): str,
    vol.Required("expected"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set_display_room(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    try:
        rt = get_runtime(hass)
        await rt.set_display_room(msg["light"], msg["room_id"], msg["expected"])
        connection.send_result(msg["id"], {"state": rt.snapshot()})
    except (ValueError, OSError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "display_room_failed", str(err))


@websocket_api.websocket_command({
    "type": "iqlight/room/reorder",
    vol.Required("room_ids"): [str],
    vol.Required("expected"): [str],
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reorder_rooms(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    try:
        rt = get_runtime(hass)
        await rt.reorder_rooms(msg["room_ids"], msg["expected"])
        connection.send_result(msg["id"], {"state": rt.snapshot()})
    except (ValueError, TypeError, OSError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "room_reorder_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/room/delete",
        vol.Required("room_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_delete_room(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        await rt.delete_room(msg["room_id"])
        connection.send_result(msg["id"], {"state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "room_delete_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/room/pause",
        vol.Required("room_id"): str,
        vol.Optional("minutes", default=30.0): vol.Coerce(float),
    }
)
@websocket_api.async_response
async def ws_pause_room(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    check_user(hass, connection.user, room_switch(msg["room_id"]))
    try:
        rt = get_runtime(hass)
        await rt.pause_room(msg["room_id"], msg.get("minutes", 30.0))
        connection.send_result(msg["id"], {"state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "room_pause_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/room/resume",
        vol.Required("room_id"): str,
    }
)
@websocket_api.async_response
async def ws_resume_room(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    check_user(hass, connection.user, room_switch(msg["room_id"]))
    try:
        rt = get_runtime(hass)
        await rt.resume_room(msg["room_id"])
        connection.send_result(msg["id"], {"state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "room_resume_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/room/shorten_off",
        vol.Required("room_id"): str,
        # Any lamp of the light group, a room can have several with own timers.
        vol.Required("light"): str,
    }
)
@callback
def ws_shorten_off(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    check_user(hass, connection.user, room_switch(msg["room_id"]))
    try:
        rt = get_runtime(hass)
        rt.shorten_off_timer(msg["room_id"], msg["light"])
        connection.send_result(msg["id"])
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "shorten_off_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/room/preview",
        vol.Required("room_id"): str,
        vol.Required("settings"): dict,
        vol.Optional("transition", default=1.0): vol.Coerce(float),
        # Test the Grundlicht or the light on motion instead of the light at mode start.
        vol.Optional("base_part"): vol.In(("light", "motion")),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview_room(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        res = await rt.preview_room_mode(
            msg["room_id"],
            msg["settings"],
            transition=float(msg.get("transition", 1.0)),
            base_part=msg.get("base_part"),
        )
        connection.send_result(msg["id"], {"result": res.to_dict(), "state": rt.snapshot()})
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "room_preview_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/device_light/test",
        vol.Required("room_id"): str,
        vol.Required("rule"): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_test_device_light(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        lamps = await rt.test_device_light(msg["room_id"], msg["rule"])
        connection.send_result(msg["id"], {"lamps": lamps, "state": rt.snapshot()})
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "device_light_test_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/combined_light/save",
        vol.Required("light"): dict,
        vol.Optional("replace_in_rooms", default=True): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_combined_light(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        cl, eid, rooms_updated = await rt.save_combined_light(
            msg["light"],
            replace_in_rooms=bool(msg.get("replace_in_rooms", True)),
        )
        connection.send_result(
            msg["id"],
            {
                "light": {**cl.to_dict(), "entity_id": eid},
                "rooms_updated": rooms_updated,
                "state": rt.snapshot(),
            },
        )
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "combined_save_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/combined_light/adopt_all",
        vol.Required("candidates"): [dict],
        vol.Optional("replace_in_rooms", default=True): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_adopt_combined_lights(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        created, rooms_updated = await rt.adopt_combined_candidates(
            msg["candidates"],
            replace_in_rooms=bool(msg.get("replace_in_rooms", True)),
        )
        connection.send_result(
            msg["id"],
            {
                "created": created,
                "rooms_updated": rooms_updated,
                "state": rt.snapshot(),
            },
        )
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "combined_adopt_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/combined_light/delete",
        vol.Required("light_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_delete_combined_light(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        await rt.delete_combined_light(msg["light_id"])
        connection.send_result(msg["id"], {"state": rt.snapshot()})
    except (ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "combined_delete_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/calibration/save",
        vol.Required("entity_id"): str,
        vol.Required("kelvin_offset"): vol.Coerce(int),
        vol.Required("brightness_scale"): vol.Coerce(int),
        **_LAMP_CORRECTION,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_calibration(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        cal = await rt.save_light_calibration(
            msg["entity_id"], LightCalibration.from_dict(msg)
        )
        connection.send_result(
            msg["id"],
            {
                "entity_id": msg["entity_id"],
                "calibration": cal,
                "state": rt.snapshot(),
            },
        )
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "calibration_save_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/calibration/preview",
        vol.Required("entity_id"): str,
        vol.Required("test_kelvin"): vol.Coerce(int),
        vol.Optional("test_brightness_pct", default=80): vol.Coerce(int),
        vol.Optional("kelvin_offset", default=0): vol.Coerce(int),
        vol.Optional("brightness_scale", default=100): vol.Coerce(int),
        **_LAMP_CORRECTION,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview_calibration(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        res = await rt.preview_calibration(
            msg["entity_id"],
            test_kelvin=msg["test_kelvin"],
            test_brightness_pct=msg.get("test_brightness_pct", 80),
            cal=LightCalibration.from_dict(msg),
        )
        connection.send_result(msg["id"], res)
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "calibration_preview_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/room/test_kelvin",
        vol.Required("room_id"): str,
        vol.Required("kelvin"): vol.Coerce(int),
        vol.Optional("brightness_pct", default=80): vol.Coerce(int),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_test_room_kelvin(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        res = await rt.preview_room_kelvin(
            msg["room_id"],
            kelvin=msg["kelvin"],
            brightness_pct=msg.get("brightness_pct", 80),
        )
        connection.send_result(msg["id"], res)
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "room_test_kelvin_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/daylight/save",
        vol.Required("plan"): dict,
        **_MERGE,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_daylight(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        plan = await rt.save_daylight(msg["plan"], **_merge_args(msg))
        connection.send_result(msg["id"], {"daylight": plan.to_dict(), "state": rt.snapshot()})
    except ConflictError as err:
        connection.send_error(msg["id"], "conflict", str(err))
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "daylight_save_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/daylight/preview",
        vol.Required("room_id"): str,
        vol.Required("phase_id"): str,
        vol.Optional("settings"): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview_daylight(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
        res = await rt.preview_daylight(msg["room_id"], msg["phase_id"], msg.get("settings"))
        connection.send_result(msg["id"], {"result": res.to_dict(), "state": rt.snapshot()})
    except (ValueError, TypeError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "daylight_preview_failed", str(err))


@websocket_api.websocket_command(
    {
        "type": "iqlight/log/get",
        vol.Optional("room_id"): vol.Any(str, None),
        vol.Optional("source"): vol.Any(None, vol.In(SOURCES)),
        vol.Optional("since"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("until"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("text", default=""): str,
        vol.Optional("limit", default=100): vol.All(int, vol.Range(min=1, max=5000)),
        # Set while polling: nothing is sent back if the log has not changed since.
        vol.Optional("revision"): int,
    }
)
@websocket_api.require_admin
@callback
def ws_get_log(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    try:
        rt = get_runtime(hass)
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "not_loaded", str(err))
        return
    if msg.get("revision") == rt.log.revision:
        connection.send_result(msg["id"], {"unchanged": True})
        return
    filters = {key: msg.get(key) for key in ("room_id", "source", "since", "until")}
    connection.send_result(
        msg["id"], rt.query_log(**filters, text=msg["text"], limit=msg["limit"])
    )
