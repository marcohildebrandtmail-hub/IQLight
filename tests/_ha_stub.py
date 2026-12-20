"""Minimal Home Assistant stubs for running pure unit tests without full HA."""

from __future__ import annotations

import importlib.util
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PKG_ROOT = Path(__file__).resolve().parent.parent / "custom_components" / "iqlight"


def install_ha_stubs() -> None:
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    core = types.ModuleType("homeassistant.core")
    helpers = types.ModuleType("homeassistant.helpers")
    ar = types.ModuleType("homeassistant.helpers.area_registry")
    dr = types.ModuleType("homeassistant.helpers.device_registry")
    er = types.ModuleType("homeassistant.helpers.entity_registry")

    @dataclass
    class FakeState:
        entity_id: str
        state: str
        attributes: dict[str, Any] = field(default_factory=dict)

    core.HomeAssistant = object
    core.State = FakeState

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
    er.EntityRegistry = _FakeRegistry
    er.async_get = lambda hass: hass._ent_reg

    helpers.area_registry = ar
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
