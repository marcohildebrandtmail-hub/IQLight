"""Tests in a real Home Assistant. The fast tests with a stubbed one are in `tests`.

    pip install -r tests_ha/requirements-2026.12.txt
    pytest -c tests_ha/pytest.ini tests_ha
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

# Before the test package adds its own `custom_components` folder to the path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import custom_components.iqlight  # noqa: E402, F401, I001
from homeassistant.components.light import (  # noqa: E402
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.setup import async_setup_component  # noqa: E402

try:
    from pytest_homeassistant.common import (  # noqa: E402
        MockConfigEntry,
        setup_test_component_platform,
    )
except ImportError:  # Home Assistant before 2026.12
    from pytest_homeassistant_custom_component.common import (  # noqa: E402
        MockConfigEntry,
        setup_test_component_platform,
    )


COLOURS = {
    "color_temp_kelvin",
    "hs_color",
    "rgb_color",
    "rgbw_color",
    "rgbww_color",
    "xy_color",
}


class SimLight(LightEntity):
    """A lamp that can be slow, offline or broken."""

    _attr_should_poll = False
    _attr_supported_features = LightEntityFeature.TRANSITION

    def __init__(self, name: str, mode: ColorMode = ColorMode.COLOR_TEMP) -> None:
        self._attr_name = name
        self._attr_unique_id = name
        self._attr_supported_color_modes = {mode}
        self._attr_color_mode = mode
        self._attr_brightness = 255
        if mode is ColorMode.COLOR_TEMP:
            self._attr_min_color_temp_kelvin = 2000
            self._attr_max_color_temp_kelvin = 6500
            self._attr_color_temp_kelvin = 3000
        self._attr_is_on = False
        self.delay = 0.0
        self.gate: asyncio.Event | None = None
        self.fail: Exception | None = None
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def go(self, *, online: bool) -> None:
        self._attr_available = online
        self.async_write_ha_state()

    async def _switch(self, on: bool, kwargs: dict[str, Any]) -> None:
        self.calls.append(("on" if on else "off", kwargs))
        if self.gate is not None:
            await self.gate.wait()
        await asyncio.sleep(self.delay)
        if self.fail is not None:
            raise self.fail
        self._attr_is_on = on
        self._attr_brightness = kwargs.get("brightness", self._attr_brightness)
        for key in COLOURS & kwargs.keys():
            setattr(self, f"_attr_{key}", kwargs[key])
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._switch(True, kwargs)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._switch(False, kwargs)


type Lights = dict[str, SimLight]


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Load integrations from this repository."""


@pytest.fixture
async def add_lights(hass: HomeAssistant) -> Callable[..., Awaitable[Lights]]:
    async def add(*names: str, mode: ColorMode = ColorMode.COLOR_TEMP) -> Lights:
        lamps = {name: SimLight(name, mode) for name in names}
        setup_test_component_platform(hass, "light", list(lamps.values()))
        assert await async_setup_component(hass, "light", {"light": {"platform": "test"}})
        await hass.async_block_till_done()
        return lamps

    return add


@pytest.fixture
async def add_iqlight(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> Callable[..., Awaitable[MockConfigEntry]]:
    """Set up IQLight, optionally with a stored configuration."""

    async def add(config: dict[str, Any] | None = None) -> MockConfigEntry:
        assert await async_setup_component(hass, "homeassistant", {})
        if config is not None:
            hass_storage["iqlight.configuration"] = {
                "version": 1,
                "minor_version": 1,
                "key": "iqlight.configuration",
                "data": {"config": config, "state": {}},
            }
        entry = MockConfigEntry(domain="iqlight", title="IQLight")
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    return add
