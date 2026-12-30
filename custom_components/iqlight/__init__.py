"""IQLight: local Home Assistant lighting profile, snapshot & automation lock manager."""

from __future__ import annotations

import logging
from functools import partial
from pathlib import Path

import voluptuous as vol
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import (
    ConfigEntryError,
    ConfigEntryNotReady,
    HomeAssistantError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType

from .activity_log import SLOT_COUNT
from .const import DOMAIN, NAME, PANEL_WEBCOMPONENT, PLATFORMS, SIGNAL_UPDATE, VERSION
from .entity import user_errors
from .open_pages import PAGES, OpenPages
from .permissions import MODE, async_check_call, room_switch
from .runtime import IQLightConfigEntry, IQLightRuntime
from .service_fields import async_setup_service_fields, id_from_input
from .store import (
    BACKUP_KEY,
    make_base_store,
    make_device_store,
    make_learned_store,
    make_log_store,
)
from .websocket_api import get_runtime, register

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
CARD_URL = f"/iqlight_static/iqlight-card.js?v={VERSION}"
ROOM_SCHEMA = {vol.Required("room_id"): str}


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register what exists once, whether IQLight is loaded or not."""
    hass.data[PAGES] = OpenPages(hass)
    frontend_files = StaticPathConfig(
        "/iqlight_static", str(Path(__file__).parent / "frontend"), False
    )
    await hass.http.async_register_static_paths([frontend_files])
    register(hass)
    _register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: IQLightConfigEntry) -> bool:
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

    panel_registered = False
    sidebar_hidden = _iqhome_active(hass)
    try:
        entry.async_on_unload(
            await async_setup_service_fields(hass, lambda: instance.config, instance.subscribe)
        )

        if DOMAIN in hass.data.get(frontend.DATA_PANELS, {}):
            raise HomeAssistantError("Der Seitenpanel-Pfad /iqlight ist bereits belegt")

        await _async_register_panel(hass, hide_sidebar=sidebar_hidden)
        panel_registered = True

        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        frontend.add_extra_js_url(hass, CARD_URL)
    except Exception:
        if panel_registered:
            frontend.async_remove_panel(hass, DOMAIN)
        await instance.stop()
        raise

    async def _sync_sidebar(hide: bool) -> None:
        if instance.stopped:
            return
        frontend.async_remove_panel(hass, DOMAIN)
        await _async_register_panel(hass, hide_sidebar=hide)
        instance.publish()

    @callback
    def _on_entry_changed(_change: object, changed_entry: object) -> None:
        nonlocal sidebar_hidden
        if instance.stopped or getattr(changed_entry, "domain", None) not in ("iqhome", "iqalarm"):
            return
        now_hidden = _iqhome_active(hass)
        if now_hidden != sidebar_hidden:
            sidebar_hidden = now_hidden
            instance.create_task(_sync_sidebar(now_hidden))
        else:
            instance.publish()

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, _on_entry_changed)
    )

    pages = hass.data[PAGES]
    entry.async_on_unload(instance.subscribe(partial(pages.changed, instance)))
    entry.async_on_unload(pages.stop)
    instance.publish()
    return True


def _iqhome_active(hass: HomeAssistant) -> bool:
    """Hide IQLight's own sidebar link when IQHome acts as the umbrella sidebar entry."""
    return any(
        getattr(entry, "disabled_by", None) is None
        for entry in hass.config_entries.async_entries("iqhome")
    )


async def _async_register_panel(hass: HomeAssistant, *, hide_sidebar: bool) -> None:
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=DOMAIN,
        webcomponent_name=PANEL_WEBCOMPONENT,
        sidebar_title=None if hide_sidebar else NAME,
        sidebar_icon=None if hide_sidebar else "mdi:lightbulb-group",
        module_url=f"/iqlight_static/iqlight-panel.js?v={VERSION}",
        require_admin=True,
        config_panel_domain=DOMAIN,
    )


async def async_unload_entry(hass: HomeAssistant, entry: IQLightConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.stop()
    async_dispatcher_send(hass, SIGNAL_UPDATE)
    frontend.remove_extra_js_url(hass, CARD_URL)
    frontend.async_remove_panel(hass, DOMAIN)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: IQLightConfigEntry) -> None:
    """Clean up. Rooms and modes stay stored: adding IQLight again brings them back."""
    stores = [make_base_store(hass), make_learned_store(hass), make_device_store(hass)]
    for store in (*stores, *(make_log_store(hass, i) for i in range(SLOT_COUNT))):
        await store.async_remove()
    for issue_id in ("missing_entities", "unreadable_entries"):
        ir.async_delete_issue(hass, DOMAIN, issue_id)


def _register_services(hass: HomeAssistant) -> None:
    for name, handler, schema in (
        (
            "activate_profile",
            _svc_activate_profile,
            {vol.Required("profile_id"): str, vol.Optional("transition"): vol.Coerce(float)},
        ),
        (
            "reset_normal",
            _svc_reset_normal,
            {vol.Optional("restore_previous", default=False): bool},
        ),
        ("restore_previous", _svc_restore_previous, {}),
        (
            "pause_room",
            _svc_pause_room,
            {**ROOM_SCHEMA, vol.Optional("minutes", default=30.0): vol.Coerce(float)},
        ),
        ("resume_room", _svc_resume_room, ROOM_SCHEMA),
    ):
        hass.services.async_register(
            DOMAIN, name, partial(handler, hass), schema=vol.Schema(schema)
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
