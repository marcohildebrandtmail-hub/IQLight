"""Minimal Home Assistant stubs for running pure unit tests without full HA."""

from __future__ import annotations

import importlib.util
import math
import sys
import types
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

PKG_ROOT = Path(__file__).resolve().parent.parent / "custom_components" / "iqlight"


class _MemoryStore:
    """Home Assistant's Store without files."""

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.data: Any = None

    async def async_load(self) -> Any:
        return self.data

    async def async_save(self, data: Any) -> None:
        self.data = data

    def async_delay_save(self, data_func: Any, _delay: float = 0) -> None:
        self.data = data_func()

    async def async_remove(self) -> None:
        self.data = None


class FakeContext:
    """Tells which service call caused what."""

    _count = 0

    def __init__(self) -> None:
        FakeContext._count += 1
        self.id = f"context-{FakeContext._count}"


class FakeEntry:
    """The config entry of IQLight."""

    entry_id = "x"

    def async_create_task(self, hass: Any, work: Any) -> Any:
        return hass.async_create_task(work)

    def async_create_background_task(self, hass: Any, work: Any, _name: str) -> Any:
        return hass.async_create_task(work)


class FakeBus:
    """Home Assistant's event bus: calls the listeners at once."""

    def __init__(self) -> None:
        self._listeners: list[tuple[str, Any, Any]] = []

    def async_listen(self, event_type: str, cb: Any, event_filter: Any = None) -> Any:
        entry = (event_type, cb, event_filter)
        self._listeners.append(entry)
        return lambda: self._listeners.remove(entry)

    def fire(self, event_type: str, data: dict[str, Any], context: Any = None) -> None:
        event = types.SimpleNamespace(data=data, context=context)
        for listen_to, cb, event_filter in list(self._listeners):
            if listen_to == event_type and (event_filter is None or event_filter(data)):
                cb(event)


def _color_temperature_to_rgb(kelvin: float) -> tuple[float, float, float]:
    """Home Assistant's formula for the warm range (up to 6600 K)."""
    t = min(kelvin, 6600) / 100
    green = 99.4708025861 * math.log(t) - 161.1195681661
    blue = 138.5177312231 * math.log(t - 10) - 305.0447927307 if t > 19 else 0.0
    return 255.0, max(0.0, min(255.0, green)), max(0.0, min(255.0, blue))


def _color_rgbw_to_rgb(r: int, g: int, b: int, w: int) -> tuple[int, ...]:
    """Home Assistant's mix of a colour and its white channel."""
    rgb = (r + w, g + w, b + w)
    factor = max(r, g, b, w) / (max(rgb) or 1)
    return tuple(round(value * factor) for value in rgb)


def install_ha_stubs() -> None:
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    core = types.ModuleType("homeassistant.core")
    helpers = types.ModuleType("homeassistant.helpers")
    ar = types.ModuleType("homeassistant.helpers.area_registry")
    dr = types.ModuleType("homeassistant.helpers.device_registry")
    er = types.ModuleType("homeassistant.helpers.entity_registry")
    ir = types.ModuleType("homeassistant.helpers.issue_registry")

    @dataclass
    class FakeState:
        entity_id: str
        state: str
        attributes: dict[str, Any] = field(default_factory=dict)

    core.HomeAssistant = object
    core.State = FakeState
    core.CALLBACK_TYPE = Any
    core.Context = FakeContext
    core.Event = Any
    core.callback = lambda func: func

    exceptions = types.ModuleType("homeassistant.exceptions")
    exceptions.HomeAssistantError = type("HomeAssistantError", (Exception,), {})
    config_entries = types.ModuleType("homeassistant.config_entries")
    config_entries.ConfigEntry = object
    config_entries.ConfigEntryChange = config_entries.ConfigEntryState = object
    config_entries.SIGNAL_CONFIG_ENTRY_CHANGED = "config_entry_changed"
    dispatcher = types.ModuleType("homeassistant.helpers.dispatcher")
    dispatcher.async_dispatcher_connect = lambda hass, signal, target: lambda: None
    dispatcher.async_dispatcher_send = lambda hass, signal, *args: (
        getattr(hass, "_signals", []).append(signal)
        if hasattr(hass, "_signals")
        else None
    )
    event = types.ModuleType("homeassistant.helpers.event")
    event.async_track_state_change_event = lambda hass, entity_ids, cb: hass.track(entity_ids, cb)
    event.async_track_time_change = lambda hass, cb, **kwargs: lambda: None
    start = types.ModuleType("homeassistant.helpers.start")
    start.async_at_started = lambda hass, cb: (cb(hass), lambda: None)[1]
    storage = types.ModuleType("homeassistant.helpers.storage")
    storage.Store = _MemoryStore
    util = types.ModuleType("homeassistant.util")
    util.dt = types.ModuleType("homeassistant.util.dt")
    util.dt.now = datetime.now
    util.color = types.ModuleType("homeassistant.util.color")
    util.color.color_temperature_to_rgb = _color_temperature_to_rgb
    util.color.color_rgbw_to_rgb = _color_rgbw_to_rgb
    util.yaml = types.ModuleType("homeassistant.util.yaml")
    util.yaml.load_yaml_dict = lambda path: yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    const = types.ModuleType("homeassistant.const")
    const.EVENT_SERVICE_REGISTERED = "service_registered"
    const.EVENT_CALL_SERVICE = "call_service"
    const.EVENT_STATE_CHANGED = "state_changed"
    service = types.ModuleType("homeassistant.helpers.service")
    service.async_set_service_schema = lambda hass, domain, name, schema: (
        hass.service_schemas.__setitem__((domain, name), schema)
    )

    class _FakeRegistry:
        def __init__(self, items: dict[str, Any] | None = None) -> None:
            self._items = items or {}
            self.entities = self._items

        def async_get(self, key: str) -> Any:
            return self._items.get(key)

        def async_list_areas(self) -> list[Any]:
            return list(self._items.values())

    ar.AreaRegistry = _FakeRegistry
    ar.async_get = lambda hass: hass._area_reg
    dr.DeviceRegistry = _FakeRegistry
    dr.async_get = lambda hass: hass._dev_reg
    dr.EVENT_DEVICE_REGISTRY_UPDATED = "device_registry_updated"
    er.EVENT_ENTITY_REGISTRY_UPDATED = "entity_registry_updated"
    er.EntityRegistry = _FakeRegistry
    er.async_get = lambda hass: hass._ent_reg

    ir.async_get = lambda hass: types.SimpleNamespace(async_get_issue=lambda domain, key: None)

    helpers.area_registry = ar
    helpers.issue_registry = ir
    helpers.device_registry = dr
    helpers.entity_registry = er
    ha.core = core
    ha.helpers = helpers

    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.core"] = core
    sys.modules["homeassistant.helpers"] = helpers
    sys.modules["homeassistant.helpers.area_registry"] = ar
    sys.modules["homeassistant.helpers.device_registry"] = dr
    sys.modules["homeassistant.helpers.entity_registry"] = er
    sys.modules["homeassistant.exceptions"] = exceptions
    sys.modules["homeassistant.helpers.issue_registry"] = ir
    sys.modules["homeassistant.config_entries"] = config_entries
    sys.modules["homeassistant.helpers.dispatcher"] = dispatcher
    sys.modules["homeassistant.helpers.event"] = event
    sys.modules["homeassistant.helpers.start"] = start
    sys.modules["homeassistant.helpers.storage"] = storage
    sys.modules["homeassistant.util"] = util
    sys.modules["homeassistant.util.dt"] = util.dt
    sys.modules["homeassistant.util.color"] = util.color
    sys.modules["homeassistant.util.yaml"] = util.yaml
    sys.modules["homeassistant.const"] = const
    sys.modules["homeassistant.helpers.service"] = service


def load_submodule(name: str) -> types.ModuleType:
    install_ha_stubs()
    fqn = f"custom_components.iqlight.{name}"
    if fqn in sys.modules:
        return sys.modules[fqn]
    if "custom_components" not in sys.modules:
        pkg1 = types.ModuleType("custom_components")
        pkg1.__path__ = [str(PKG_ROOT.parent)]
        sys.modules["custom_components"] = pkg1
    if "custom_components.iqlight" not in sys.modules:
        pkg2 = types.ModuleType("custom_components.iqlight")
        pkg2.__path__ = [str(PKG_ROOT)]
        sys.modules["custom_components.iqlight"] = pkg2
    spec = importlib.util.spec_from_file_location(fqn, PKG_ROOT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[fqn] = mod
    spec.loader.exec_module(mod)
    return mod
