"""Atomic persistent storage for IQLight."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, NORMAL_PROFILE_ID, STORAGE_VERSION
from .models import Configuration, UndoSnapshot

LOG_STORAGE_VERSION = 1
BASE_STORAGE_VERSION = 1
LEARNED_STORAGE_VERSION = 1
DEVICE_STORAGE_VERSION = 1
BACKUP_KEY = f"{DOMAIN}.configuration_backup"


def make_log_store(hass: HomeAssistant, slot: int) -> Store[dict[str, Any]]:
    """One of the rotating day files of the activity log."""
    return Store(hass, LOG_STORAGE_VERSION, f"{DOMAIN}.log_{slot}", private=True)


def make_base_store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    """Which rooms already had their Grundlicht switched on tonight.

    Kept apart from the configuration: it changes in the middle of a mode switch.
    """
    return Store(hass, BASE_STORAGE_VERSION, f"{DOMAIN}.base_light", private=True)


def make_learned_store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    """What „Automatisch“ learned: how long it was quiet between motion, no times of day."""
    return Store(hass, LEARNED_STORAGE_VERSION, f"{DOMAIN}.learned_motion", private=True)


def make_device_store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    """Devices that had their Gerätelicht on, and what their lamps showed before."""
    return Store(hass, DEVICE_STORAGE_VERSION, f"{DOMAIN}.device_light", private=True)


class IQLightStore:
    """Manages versioned atomic HA storage for profiles, settings, and state."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.configuration", private=True
        )
        self._backup: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, BACKUP_KEY, private=True)
        self.config: Configuration = Configuration()
        self.active_profile_id: str = NORMAL_PROFILE_ID
        self.last_applied_at: float | None = None
        self.last_undo: UndoSnapshot | None = None

    async def async_load(self) -> None:
        data = await self._store.async_load()
        if data is None:
            self.config = Configuration.from_dict(None)
            self.active_profile_id = NORMAL_PROFILE_ID
            self.last_applied_at = None
            self.last_undo = None
            return

        self.config = Configuration.from_dict(data.get("config"))
        if self.config.unreadable:
            # The next save leaves the damaged entries out: keep the file as it is now.
            await self._backup.async_save(data)
        state = data.get("state", {})
        active_id = str(state.get("active_profile_id", NORMAL_PROFILE_ID))
        if active_id not in self.config.profiles:
            active_id = NORMAL_PROFILE_ID
        self.active_profile_id = active_id
        self.last_applied_at = state.get("last_applied_at")
        self.last_undo = UndoSnapshot.from_dict(state.get("last_undo"))

    async def async_save(
        self,
        config: Configuration | None = None,
        active_profile_id: str | None = None,
        last_applied_at: float | None = None,
        last_undo: UndoSnapshot | None = None,
        update_undo: bool = False,
    ) -> None:
        new_config = config if config is not None else self.config
        new_config.ensure_builtins()
        new_active = active_profile_id if active_profile_id is not None else self.active_profile_id
        if new_active not in new_config.profiles:
            new_active = NORMAL_PROFILE_ID
        new_applied_at = last_applied_at if last_applied_at is not None else self.last_applied_at
        new_undo = last_undo if update_undo else self.last_undo

        payload = {
            "config": new_config.to_dict(),
            "state": {
                "active_profile_id": new_active,
                "last_applied_at": new_applied_at,
                "last_undo": new_undo.to_dict() if new_undo is not None else None,
            },
        }
        # Before writing: a second save that starts meanwhile must build on this one.
        self.config = new_config
        self.active_profile_id = new_active
        self.last_applied_at = new_applied_at
        self.last_undo = new_undo
        await self._store.async_save(payload)
