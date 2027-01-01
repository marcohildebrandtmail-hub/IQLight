"""Native Home Assistant CCT light entities backed by IQLight combined channels."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_TRANSITION,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .activity_log import current_action, describe_call, log_outcome, record_failure
from .combined_lights import CombinedLight, cct_to_channels, channels_to_cct
from .entity import IQLightEntity, async_sync_entities
from .runtime import IQLightConfigEntry, IQLightRuntime

_LOGGER = logging.getLogger(__name__)
_UNAVAILABLE = ("unavailable", "unknown")
OFF_ERROR = "Aus-Fehler"
# Shelly dimmers only know whole percents and report a brightness up to 2 of 255 off.
CHANNEL_ROUNDING = 2
# The two channels follow a command one after the other. Until both are done, their mix
# says nothing about the colour to come back with.
CHANNEL_SETTLE_SECONDS = 5.0

# Everything is pushed and IQLight orders its commands itself.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IQLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime: IQLightRuntime = entry.runtime_data
    async_sync_entities(
        hass,
        entry,
        "light",
        async_add_entities,
        lambda: {
            f"cct_{cl.id}": partial(IQLightCombinedLight, runtime, cl.id, cl.name)
            for cl in runtime.config.ordered_combined_lights()
        },
    )


class IQLightCombinedLight(IQLightEntity, RestoreEntity, LightEntity):
    """Virtual CCT light exposing brightness + kelvin over a warm/cold channel pair."""

    _attr_supported_color_modes = {ColorMode.COLOR_TEMP}
    _attr_color_mode = ColorMode.COLOR_TEMP
    _attr_supported_features = LightEntityFeature.TRANSITION

    def __init__(self, runtime: IQLightRuntime, light_id: str, name: str) -> None:
        super().__init__(runtime, f"cct_{light_id}", name)
        # Like a light group it is a lamp of the house and no part of the IQLight device,
        # which would also put "IQLight" in front of the name the user has chosen.
        self._attr_device_info = None
        self._light_id = light_id
        self._last_brightness: int = 255
        self._last_kelvin: int = 3000
        self._settling_until = 0.0
        self._channel_unsub: Callable[[], None] | None = None
        self._tracked_channels: tuple[str, str] | None = None

    def _cfg(self) -> CombinedLight | None:
        return self.runtime.config.combined_lights.get(self._light_id)

    @property
    def name(self) -> str:
        cfg = self._cfg()
        return cfg.name if cfg is not None else str(self._attr_name or self._light_id)

    @property
    def min_color_temp_kelvin(self) -> int:
        cfg = self._cfg()
        return cfg.min_kelvin if cfg is not None else 2700

    @property
    def max_color_temp_kelvin(self) -> int:
        cfg = self._cfg()
        return cfg.max_kelvin if cfg is not None else 6500

    def _read_channels(self) -> tuple[bool, int | None, int | None]:
        cfg = self._cfg()
        if cfg is None or self.hass is None:
            return False, None, None
        w_st = self.hass.states.get(cfg.warm_entity_id)
        c_st = self.hass.states.get(cfg.cold_entity_id)
        w_avail = w_st is not None and str(w_st.state) not in _UNAVAILABLE
        c_avail = c_st is not None and str(c_st.state) not in _UNAVAILABLE
        w_on = w_avail and str(w_st.state) == "on"
        c_on = c_avail and str(c_st.state) == "on"
        w_bri = w_st.attributes.get("brightness") if w_on else None
        c_bri = c_st.attributes.get("brightness") if c_on else None
        w_live = max(0, int(round(w_bri)) if w_bri is not None else 255) if w_on else 0
        c_live = max(0, int(round(c_bri)) if c_bri is not None else 255) if c_on else 0
        if w_live + c_live > 0:
            exp_w, exp_c = cct_to_channels(
                self._last_brightness,
                self._last_kelvin,
                cfg.min_kelvin,
                cfg.max_kelvin,
                cal=cfg.calibration,
                mix_mode=cfg.mix_mode,
            )
            if max(abs(w_live - exp_w), abs(c_live - exp_c)) <= CHANNEL_ROUNDING:
                return True, self._last_brightness, self._last_kelvin
        is_on, bri, kelvin = channels_to_cct(
            w_on,
            w_bri,
            c_on,
            c_bri,
            cfg.min_kelvin,
            cfg.max_kelvin,
            cal=cfg.calibration,
            mix_mode=cfg.mix_mode,
        )
        if is_on and self.hass.loop.time() >= self._settling_until:
            if bri is not None:
                self._last_brightness = bri
            if kelvin is not None:
                self._last_kelvin = kelvin
        return is_on, bri, kelvin

    @property
    def available(self) -> bool:
        cfg = self._cfg()
        if cfg is None or self.hass is None:
            return False
        w_st = self.hass.states.get(cfg.warm_entity_id)
        c_st = self.hass.states.get(cfg.cold_entity_id)
        return (w_st is not None and str(w_st.state) not in _UNAVAILABLE) or (
            c_st is not None and str(c_st.state) not in _UNAVAILABLE
        )

    @property
    def is_on(self) -> bool:
        return self._read_channels()[0]

    @property
    def brightness(self) -> int | None:
        is_on, bri, _kelvin = self._read_channels()
        return bri if is_on else None

    @property
    def color_temp_kelvin(self) -> int | None:
        is_on, _bri, kelvin = self._read_channels()
        return kelvin if is_on else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        cfg = self._cfg()
        if cfg is None:
            return {"iqlight_combined_id": self._light_id}
        return {
            "iqlight_combined_id": self._light_id,
            "warm_entity_id": cfg.warm_entity_id,
            "cold_entity_id": cfg.cold_entity_id,
            **cfg.calibration.to_dict(),
        }

    def _sync_area(self) -> None:
        if (cfg := self._cfg()) is not None:
            self.runtime.sync_combined_entity_area(cfg, self.entity_id, only_empty=True)

    def _bind_channel_listener(self) -> None:
        cfg = self._cfg()
        target = (cfg.warm_entity_id, cfg.cold_entity_id) if cfg is not None else None
        if target == self._tracked_channels:
            return
        if self._channel_unsub is not None:
            self._channel_unsub()
            self._channel_unsub = None
        self._tracked_channels = target
        if target is None or self.hass is None:
            return

        @callback
        def _on_channel_change(_event: Event) -> None:
            self.async_write_ha_state()

        self._channel_unsub = async_track_state_change_event(
            self.hass, list(target), _on_channel_change
        )

    @callback
    def _on_runtime_update(self) -> None:
        self._bind_channel_listener()
        self._sync_area()
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        last_state = await self.async_get_last_state()
        if last_state is not None:
            attrs = last_state.attributes or {}
            if attrs.get("brightness") is not None:
                try:
                    self._last_brightness = max(1, min(255, int(round(float(attrs["brightness"])))))
                except (TypeError, ValueError):
                    pass
            if attrs.get("color_temp_kelvin") is not None:
                try:
                    self._last_kelvin = int(round(float(attrs["color_temp_kelvin"])))
                except (TypeError, ValueError):
                    pass
        self._sync_area()
        self._unsub = self.runtime.subscribe(self._on_runtime_update)
        self._bind_channel_listener()
        self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        if self._channel_unsub is not None:
            self._channel_unsub()
            self._channel_unsub = None
        self._tracked_channels = None
        await super().async_will_remove_from_hass()

    @callback
    def async_entity_id_changed(self, old_entity_id: str) -> None:
        """Nothing here depends on the entity ID either."""

    @contextmanager
    def _logged(self, service: str, kwargs: dict[str, Any]) -> Iterator[None]:
        """Log a switch from outside IQLight (app, voice, automation).

        If IQLight switches this light itself, the running action has it already.
        The two channels behind the light are not logged separately.
        """
        if current_action() is not None:
            yield
            return
        room = next(
            (r for r in self.runtime.config.ordered_rooms() if self.entity_id in r.lights), None
        )
        with self.runtime.log.action(
            "external",
            room_id=room.id if room else None,
            room_name=room.name if room else None,
            text=f"Kombi-Leuchte von außen {'aus' if service == 'turn_off' else 'an'}",
        ) as action:
            action.add(describe_call(service, {"entity_id": self.entity_id, **kwargs}))
            yield

    def _own_call(self) -> dict[str, Any]:
        """Tells who switches the channels: the same as this light (IQLight or someone else)."""
        context = getattr(self, "_context", None)
        return {} if context is None else {"context": context}

    def _expect_settling(self, transition: float | None) -> None:
        self._settling_until = (
            self.hass.loop.time() + max(0.0, float(transition or 0.0)) + CHANNEL_SETTLE_SECONDS
        )

    def _report_failures(
        self, cfg: CombinedLight, what: str, results: list[BaseException | None]
    ) -> list[Exception]:
        """Log every channel that did not follow and return the errors."""
        name = f"Kombi-Leuchte {cfg.name} ({what})"
        failed: list[Exception] = []
        # Without power it is off anyway. Whoever sent the command notes that.
        dark = what == OFF_ERROR and bool(self.runtime.rooms.power.cut_by(self.entity_id))
        for eid, res in zip((cfg.warm_entity_id, cfg.cold_entity_id), results, strict=True):
            if isinstance(res, Exception):
                failed.append(res)
                if dark:
                    continue
                record_failure(eid, str(res))
            log_outcome(self.hass, [eid], name, res if isinstance(res, Exception) else None)
        return failed

    async def _set_channel(
        self, entity_id: str, bri: int, transition: float | None
    ) -> None:
        st = self.hass.states.get(entity_id)
        if st is None or str(st.state) in _UNAVAILABLE:
            return
        if bri > 0:
            data: dict[str, Any] = {"entity_id": entity_id, "brightness": bri}
            if transition is not None:
                # 0 must be forwarded too: without it the dimmer uses its own
                # configured fade (e.g. Shelly), which "ohne Fade" must override.
                data["transition"] = max(0.0, float(transition))
            await self.hass.services.async_call(
                "light", "turn_on", data, blocking=True, **self._own_call()
            )
        else:
            data = {"entity_id": entity_id}
            if transition is not None:
                # 0 must be forwarded too: without it the dimmer uses its own
                # configured fade (e.g. Shelly), which "ohne Fade" must override.
                data["transition"] = max(0.0, float(transition))
            await self.hass.services.async_call(
                "light", "turn_off", data, blocking=True, **self._own_call()
            )

    async def async_turn_on(self, **kwargs: Any) -> None:
        with self._logged("turn_on", kwargs):
            await self._turn_on(**kwargs)

    async def async_turn_off(self, **kwargs: Any) -> None:
        with self._logged("turn_off", kwargs):
            await self._turn_off(**kwargs)

    async def _turn_on(self, **kwargs: Any) -> None:
        cfg = self._cfg()
        if cfg is None:
            return
        cur_on, cur_bri, cur_kelvin = self._read_channels()
        raw_bri = kwargs.get(ATTR_BRIGHTNESS)
        if raw_bri is not None:
            bri = max(1, min(255, int(round(float(raw_bri)))))
        else:
            bri = (cur_bri if cur_on else None) or self._last_brightness or 255
        raw_kelvin = kwargs.get(ATTR_COLOR_TEMP_KELVIN)
        if raw_kelvin is not None:
            kelvin = int(round(float(raw_kelvin)))
        else:
            kelvin = (
                (cur_kelvin if cur_on else None)
                or self._last_kelvin
                or min(max(3000, cfg.min_kelvin), cfg.max_kelvin)
            )
        kelvin = max(cfg.min_kelvin, min(cfg.max_kelvin, kelvin))
        self._last_brightness = bri
        self._last_kelvin = kelvin

        warm_bri, cold_bri = cct_to_channels(
            bri,
            kelvin,
            cfg.min_kelvin,
            cfg.max_kelvin,
            cal=cfg.calibration,
            mix_mode=cfg.mix_mode,
        )
        transition = kwargs.get(ATTR_TRANSITION)
        self._expect_settling(transition)
        results = await asyncio.gather(
            self._set_channel(cfg.warm_entity_id, warm_bri, transition),
            self._set_channel(cfg.cold_entity_id, cold_bri, transition),
            return_exceptions=True,
        )
        failed = self._report_failures(cfg, "Fehler", results)
        self.async_write_ha_state()
        # One channel alone still gives light, so that is only a warning.
        if failed and all(
            isinstance(res, Exception)
            for res, bri in zip(results, (warm_bri, cold_bri), strict=True)
            if bri > 0
        ):
            raise HomeAssistantError(f"{cfg.name} geht nicht an: {failed[0]}") from failed[0]

    async def _turn_off(self, **kwargs: Any) -> None:
        cfg = self._cfg()
        if cfg is None:
            return
        transition = kwargs.get(ATTR_TRANSITION)
        self._expect_settling(transition)
        results = await asyncio.gather(
            self._set_channel(cfg.warm_entity_id, 0, transition),
            self._set_channel(cfg.cold_entity_id, 0, transition),
            return_exceptions=True,
        )
        failed = self._report_failures(cfg, OFF_ERROR, results)
        self.async_write_ha_state()
        if failed:
            raise HomeAssistantError(f"{cfg.name} geht nicht aus: {failed[0]}") from failed[0]

    async def async_update(self) -> None:
        cfg = self._cfg()
        if cfg is None or self.hass is None:
            return
        for eid in (cfg.warm_entity_id, cfg.cold_entity_id):
            try:
                await self.hass.services.async_call(
                    "homeassistant", "update_entity", {"entity_id": eid}, blocking=True
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("IQLight Kombi-Leuchte update_entity fehlgeschlagen für %s", eid)
