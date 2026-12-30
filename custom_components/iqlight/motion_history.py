"""What motion sensors saw in the last days, from the history of Home Assistant.

So „Automatisch“ knows the habits of a room from the first minute on.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

HISTORY_DAYS = 14  # Home Assistant keeps 10 unless told otherwise


async def async_read_motion(
    hass: HomeAssistant, sensors: Iterable[str], until: float
) -> list[tuple[float, str, str]]:
    """Every state (time, sensor, state) before `until`, empty without a history."""
    if "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415

    end = dt_util.utc_from_timestamp(until)
    start = end - timedelta(days=HISTORY_DAYS)

    def _read() -> list[tuple[float, str, str]]:
        return [
            (state.last_changed.timestamp(), sensor, state.state)
            for sensor in sensors
            for state in history.state_changes_during_period(
                hass, start, end, sensor, no_attributes=True
            ).get(sensor, [])
        ]

    return await get_instance(hass).async_add_executor_job(_read)
