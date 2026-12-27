"""Who may use IQLight: the rights are those of its switches and of its mode selection."""

from __future__ import annotations

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

MODE = ("select", "profile_select")
MASTER = ("switch", "master_enabled")


def room_switch(room_id: str) -> tuple[str, str]:
    return ("switch", f"room_enabled_{room_id}")


def check_user(
    hass: HomeAssistant, user: User, entity: tuple[str, str], *, read: bool = False
) -> None:
    """Raise Unauthorized if `user` may not control (or read) this entity of IQLight."""
    platform, key = entity
    policy = POLICY_READ if read else POLICY_CONTROL
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{DOMAIN}_{key}")
    if entity_id is None:
        allowed = user.permissions.access_all_entities(policy)
    else:
        allowed = user.permissions.check_entity(entity_id, policy)
    if not allowed:
        raise Unauthorized(user_id=user.id, entity_id=entity_id, permission=policy)


async def async_check_call(hass: HomeAssistant, call: ServiceCall, entity: tuple[str, str]) -> None:
    """The same for a service call. Automations have no user and may do everything."""
    if call.context.user_id is None:
        return
    user = await hass.auth.async_get_user(call.context.user_id)
    if user is not None:
        check_user(hass, user, entity)
