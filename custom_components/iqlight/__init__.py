"""IQLight: local Home Assistant lighting profile, snapshot & automation lock manager."""

from __future__ import annotations

import logging
from functools import partial
from pathlib import Path

import voluptuous as vol
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import (
    ConfigEntryError,
    ConfigEntryNotReady,
    HomeAssistantError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.service import async_register_admin_service

from .activity_log import SLOT_COUNT
from .const import DOMAIN, NAME, PANEL_WEBCOMPONENT, PLATFORMS, VERSION
from .entity import user_errors
from .permissions import MODE, async_check_call, room_switch
from .runtime import IQLightRuntime
from .service_fields import async_setup_service_fields, id_from_input
from .store import BACKUP_KEY, make_base_store, make_log_store
from .websocket_api import get_runtime, push_state, register

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = hass.data.setdefault(DOMAIN, {})
    instance = IQLightRuntime(hass, entry)
    entry.runtime_data = instance

    try:
        await instance.start()
    except (KeyError, TypeError, ValueError) as err:
        # Trying again cannot help: the stored settings themselves are damaged.
        await instance.stop()
        raise ConfigEntryError(f"Die gespeicherten Einstellungen sind beschädigt: {err}") from err
    except (OSError, HomeAssistantError) as err:
        await instance.stop()
        raise ConfigEntryNotReady(
            f"IQLight-Speicher konnte nicht geladen werden: {err}"
        ) from err
    if instance.config.unreadable:
        ir.async_create_issue(
            hass,
            DOMAIN,
            "unreadable_entries",
            is_fixable=True,
            is_persistent=True,
            severity=ir.IssueSeverity.ERROR,
            translation_key="unreadable_entries",
            translation_placeholders={
                "entries": ", ".join(instance.config.unreadable),
                "file": f".storage/{BACKUP_KEY}",
            },
        )

    data["runtime"] = instance
    panel_registered = False
    try:
        if not data.get("api_registered"):
            await hass.http.async_register_static_paths(
                [
                    StaticPathConfig(
                        "/iqlight_static",
                        str(Path(__file__).parent / "frontend"),
                        False,
                    )
                ]
            )
            register(hass)
            data["api_registered"] = True

        if not data.get("services_registered"):
            hass.services.async_register(
                DOMAIN,
                "activate_profile",
                partial(_svc_activate_profile, hass),
                schema=vol.Schema(
                    {
                        vol.Required("profile_id"): str,
                        vol.Optional("transition"): vol.Coerce(float),
                    }
                ),
            )
            async_register_admin_service(
                hass,
                DOMAIN,
                "capture_profile",
                partial(_svc_capture_profile, hass),
                schema=vol.Schema(
                    {
                        vol.Required("name"): str,
                        vol.Optional("profile_id"): str,
                        vol.Optional("areas", default=[]): cv.ensure_list,
                        vol.Optional("include_off", default=False): bool,
                        vol.Optional("include_presets", default=True): bool,
                        vol.Optional("lock_automations"): bool,
                    }
                ),
            )
            hass.services.async_register(
                DOMAIN,
                "reset_normal",
                partial(_svc_reset_normal, hass),
                schema=vol.Schema(
                    {
                        vol.Optional("restore_previous", default=False): bool,
                    }
                ),
            )
            hass.services.async_register(
                DOMAIN,
                "restore_previous",
                partial(_svc_restore_previous, hass),
                schema=vol.Schema({}),
            )
            hass.services.async_register(
                DOMAIN,
                "pause_room",
                partial(_svc_pause_room, hass),
                schema=vol.Schema(
                    {
                        vol.Required("room_id"): str,
                        vol.Optional("minutes", default=30.0): vol.Coerce(float),
                    }
                ),
            )
            hass.services.async_register(
                DOMAIN,
                "resume_room",
                partial(_svc_resume_room, hass),
                schema=vol.Schema({vol.Required("room_id"): str}),
            )
            data["services_registered"] = True

        entry.async_on_unload(
            await async_setup_service_fields(hass, lambda: instance.config, instance.subscribe)
        )

        if DOMAIN in hass.data.get(frontend.DATA_PANELS, {}):
            raise HomeAssistantError("Der Seitenpanel-Pfad /iqlight ist bereits belegt")

        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=DOMAIN,
            webcomponent_name=PANEL_WEBCOMPONENT,
            sidebar_title=NAME,
            sidebar_icon="mdi:lightbulb-group",
            module_url=f"/iqlight_static/iqlight-panel.js?v={VERSION}",
            require_admin=True,
            config_panel_domain=DOMAIN,
        )
        panel_registered = True

        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

        card_url = f"/iqlight_static/iqlight-card.js?v={VERSION}"
        frontend.add_extra_js_url(hass, card_url)
        data["card_module_url"] = card_url
    except Exception:
        if panel_registered:
            frontend.async_remove_panel(hass, DOMAIN)
        await instance.stop()
        data.pop("runtime", None)
        raise

    entry.async_on_unload(instance.subscribe(partial(push_state, hass, instance)))
    instance.publish()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.stop()
    if card_url := hass.data[DOMAIN].pop("card_module_url", None):
        frontend.remove_extra_js_url(hass, card_url)
    frontend.async_remove_panel(hass, DOMAIN)
    hass.data[DOMAIN].pop("runtime", None)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Clean up. Rooms and modes stay stored: adding IQLight again brings them back."""
    for store in (make_base_store(hass), *(make_log_store(hass, i) for i in range(SLOT_COUNT))):
        await store.async_remove()
    for issue_id in ("missing_entities", "unreadable_entries"):
        ir.async_delete_issue(hass, DOMAIN, issue_id)


async def _svc_activate_profile(hass: HomeAssistant, call: ServiceCall) -> None:
    await async_check_call(hass, call, MODE)
    runtime = get_runtime(hass)
    with user_errors():
        await runtime.activate_profile(
            id_from_input(runtime.config.profiles, call.data["profile_id"]),
            transition=call.data.get("transition"),
        )


async def _svc_capture_profile(hass: HomeAssistant, call: ServiceCall) -> None:
    with user_errors():
        await get_runtime(hass).capture_profile(
            name=call.data["name"],
            profile_id=call.data.get("profile_id"),
            areas=call.data.get("areas") or None,
            include_off=bool(call.data.get("include_off", False)),
            include_presets=bool(call.data.get("include_presets", True)),
            lock_automations=call.data.get("lock_automations"),
        )


async def _svc_reset_normal(hass: HomeAssistant, call: ServiceCall) -> None:
    await async_check_call(hass, call, MODE)
    with user_errors():
        await get_runtime(hass).reset_normal(
            restore_previous=bool(call.data.get("restore_previous", False))
        )


async def _svc_restore_previous(hass: HomeAssistant, call: ServiceCall) -> None:
    await async_check_call(hass, call, MODE)
    with user_errors():
        await get_runtime(hass).restore_previous()


async def _svc_pause_room(hass: HomeAssistant, call: ServiceCall) -> None:
    runtime = get_runtime(hass)
    with user_errors():
        room_id = id_from_input(runtime.config.rooms, call.data["room_id"])
        await async_check_call(hass, call, room_switch(room_id))
        await runtime.pause_room(room_id, call.data.get("minutes", 30.0))


async def _svc_resume_room(hass: HomeAssistant, call: ServiceCall) -> None:
    runtime = get_runtime(hass)
    with user_errors():
        room_id = id_from_input(runtime.config.rooms, call.data["room_id"])
        await async_check_call(hass, call, room_switch(room_id))
        await runtime.resume_room(room_id)
