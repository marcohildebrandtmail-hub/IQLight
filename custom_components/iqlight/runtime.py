"""Central runtime coordinator for IQLight."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine, Iterable
from dataclasses import replace
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_STATE_CHANGED
from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .activity_log import ActivityLog, async_switch
from .auto_off import replay
from .base_light import DayClock
from .button_events import ButtonEvents
from .combined_lights import (
    CombinedLight,
    LightCalibration,
    cct_to_channels,
    new_combined_light_id,
)
from .const import (
    DEFAULT_TRANSITION,
    DOMAIN,
    FREE_DESIGN_PROFILE_ID,
    NORMAL_PROFILE_ID,
    SIGNAL_UPDATE,
    VERSION,
)
from .daylight import (
    DaylightPlan,
    DayMoment,
    format_hm,
    max_solar_elevation,
    moment_light_values,
    solar_elevation,
    sun_factor,
)
from .delivery import PROFILE_SCOPE, AsyncStateCallback, SmartDelivery, is_available
from .device_triggers import device_exists, parse_device_trigger
from .engine import sync_external_blockers
from .entity_refs import places_of, replace_entity_id
from .merge import ConflictError, merge_edited
from .models import (
    Configuration,
    ExecutionResult,
    GlobalSettings,
    LightProfile,
    ProfileItem,
    UndoSnapshot,
    copy_mode_rules,
    entity_domain,
    slugify_id,
)
from .motion_history import async_read_motion
from .room_engine import OFF_SOON_SECONDS, RoomEngine
from .room_models import DeviceLight, ModeRoomSettings, Room, new_room_id, replace_targets
from .snapshot import _resolve_area_id, affected_entities, capture_live_items
from .store import (
    IQLightStore,
    make_base_store,
    make_device_store,
    make_learned_store,
    make_log_store,
)
from .target_check import TargetCheck
from .wled_devices import expand_targets

_LOGGER = logging.getLogger(__name__)

# Several lights usually change at once: send the new picture only once.
LIGHT_PUBLISH_DELAY = 0.3
# Shown when the same setting was changed in two windows.
_FIELD_NAMES = {
    "name": "Name",
    "items": "Lichtstimmung",
    "room_defaults": "Globale Vorgaben",
    "base_light": "Grundlicht",
    "device_lights": "Gerätelicht",
    "light_devices": "Geräte im Raum",
    "device_targets": "Leuchtenzuordnung der Geräte",
    "motion_targets": "Leuchtenzuordnung der Bewegungsmelder",
    "switch_targets": "Leuchtenzuordnung der Taster",
    "lights": "Lichter",
    "switches": "Schalter",
    "motion_sensors": "Bewegungsmelder",
    "windows": "Fenster",
    "power_switches": "Vorschalt-Schalter",
    "phases": "Tagesphasen",
}
BASE_SAVE_DELAY = 1.0
LEARNED_SAVE_DELAY = 600.0  # it changes all day long, and losing a little does no harm
MISSING_ISSUE = "missing_entities"


type IQLightConfigEntry = ConfigEntry[IQLightRuntime]


def _display_groups(status: dict[str, dict[str, Any]], overrides: dict[str, str]) -> None:
    """Project individual lights onto display rooms in a fresh snapshot.

    Preserve control groups and timers. An empty display_groups list explicitly
    means that every light was moved out. A missing list means use groups as-is.
    """
    shown: dict[str, list[dict[str, Any]]] = {}
    assigned: set[str] = set()
    affected = set(overrides.values())
    for rid, data in status.items():
        for group in data["groups"]:
            if not any(light in overrides for light in group["lights"]):
                shown.setdefault(rid, []).append(group)
                continue
            affected.add(rid)
            by_room: dict[str, list[str]] = {}
            for light in group["lights"]:
                if light in assigned:
                    continue
                if light in overrides:
                    assigned.add(light)
                by_room.setdefault(overrides.get(light, rid), []).append(light)
            for dest, lights in by_room.items():
                shown.setdefault(dest, []).append({
                    **group,
                    "lights": lights,
                    "lights_on": [eid for eid in group["lights_on"] if eid in lights],
                    "base_lights": [eid for eid in group["base_lights"] if eid in lights],
                    "device_lights": [t for t in group.get("device_lights", []) if t in lights],
                    "control_room_id": rid,
                    # A shortcut for a split group could also affect another room.
                    "can_shorten": group["can_shorten"] and len(lights) == len(group["lights"]),
                })
    for rid, data in status.items():
        groups = shown.get(rid, [])
        if rid in affected:
            data["display_groups"] = groups
        data["display_lights_on"] = [
            light
            for group in groups
            for light in group["lights_on"]
            if light not in group["base_lights"]
        ]


class IQLightRuntime:
    """Manages IQLight state, profile execution, snapshots, and subscribers."""

    def __init__(self, hass: HomeAssistant, entry: IQLightConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.store = IQLightStore(hass)
        self._display_lock = asyncio.Lock()
        self.stopped = False
        self._listeners: list[Callable[[], None]] = []
        self._repeat_task: asyncio.Task[None] | None = None
        self._auto_reset_unsub: CALLBACK_TYPE | None = None
        self.last_result: ExecutionResult | None = None
        # Serialises profile switches so two quick clicks cannot interleave and leave
        # lights and the stored active profile out of sync.
        self._apply_lock = asyncio.Lock()
        self.log = ActivityLog(
            make_store=lambda slot: make_log_store(hass, slot),
            get_mode_name=lambda: self.active_profile.name,
        )
        self.delivery = SmartDelivery(
            hass,
            call_later=self._call_later,
            track_state=self._track_delivery_states,
            on_change=self.publish,
            get_calibrations=lambda: self.config.light_calibrations,
        )
        self.rooms = RoomEngine(
            hass,
            lambda: self.config,
            lambda: self.active_profile,
            # Motion time windows follow the HA time zone, not the container's (often UTC).
            now_hm=lambda: dt_util.now().strftime("%H:%M"),
            call_later=self._call_later,
            delivery=self.delivery,
            on_change=self.publish,
            get_phase=self.current_phase,
            get_day=self._day_clock,
            log=self.log,
        )
        # Compares after every command whether the lamps really followed.
        self.target_check = TargetCheck(
            hass,
            new_context=Context,
            call_later=self._call_later,
            on_note=self.rooms.record_delivery_note,
            area_of=lambda eid: _resolve_area_id(eid, er.async_get(hass), dr.async_get(hass)),
        )
        self._check_unsubs: list[CALLBACK_TYPE] = []
        self._base_store = make_base_store(hass)
        self.rooms.base.on_handled = lambda: self._base_store.async_delay_save(
            lambda: dict(self.rooms.base.handled), BASE_SAVE_DELAY
        )
        self._device_store = make_device_store(hass)
        self.rooms.devices.on_changed = lambda: self._device_store.async_delay_save(
            self.rooms.devices.dump, BASE_SAVE_DELAY
        )
        self._learned_store = make_learned_store(hass)
        self.rooms.auto.on_learned = lambda: self._learned_store.async_delay_save(
            self._learned_data, LEARNED_SAVE_DELAY
        )
        self._history_lock = asyncio.Lock()
        self._started_unsub: CALLBACK_TYPE | None = None
        self._ha_started = False
        self._room_unsub: CALLBACK_TYPE | None = None
        self._light_unsub: CALLBACK_TYPE | None = None
        self._light_publish: asyncio.TimerHandle | None = None
        self.buttons = ButtonEvents(
            hass,
            on_pressed=self.rooms.async_device_trigger_fired,
            on_deleted=self._report_missing,
            create_task=self.create_task,
            call_later=self._call_later,
        )
        self._phase_unsub: CALLBACK_TYPE | None = None
        self._registry_unsub: CALLBACK_TYPE | None = None
        self._last_phase_id: str | None = None
        self._max_elevation: tuple[Any, float] | None = None
        self._sun_times: tuple[Any, tuple[int | None, int | None]] | None = None

    def create_task(self, work: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        """Run `work` as part of IQLight: unloading waits for it."""
        return self.entry.async_create_task(self.hass, work)

    def _call_later(
        self, delay: float, factory: Callable[[], Coroutine[Any, Any, None]]
    ) -> CALLBACK_TYPE:
        return self.hass.loop.call_later(delay, lambda: self.create_task(factory())).cancel

    def _track_delivery_states(
        self, entity_ids: list[str], async_cb: AsyncStateCallback
    ) -> CALLBACK_TYPE:
        @callback
        def _on_event(event: Event) -> None:
            if self.stopped:
                return
            self.create_task(
                async_cb(
                    event.data.get("entity_id", ""),
                    event.data.get("old_state"),
                    event.data.get("new_state"),
                )
            )

        return async_track_state_change_event(self.hass, entity_ids, _on_event)

    @property
    def config(self) -> Configuration:
        return self.store.config

    @property
    def active_profile_id(self) -> str:
        return self.store.active_profile_id

    @property
    def active_profile(self) -> LightProfile:
        return self.config.profiles.get(
            self.active_profile_id, self.config.profiles[NORMAL_PROFILE_ID]
        )

    @property
    def enabled(self) -> bool:
        return bool(self.config.settings.enabled)

    @property
    def automations_locked(self) -> bool:
        return self.enabled and bool(self.active_profile.lock_automations)

    def is_area_locked(self, area_id: str) -> bool:
        """True if the active profile pauses automatic lighting in this area.

        A locking profile without `locked_areas` locks the whole house.
        """
        if not self.enabled:
            return False
        profile = self.active_profile
        if not profile.lock_automations:
            return False
        return not profile.locked_areas or area_id in profile.locked_areas

    @property
    def partial_mode(self) -> bool:
        """Master off but at least one room switch on: modes act only in those rooms."""
        return not self.enabled and self.rooms.any_enabled()

    @property
    def can_activate(self) -> bool:
        return self.enabled or self.partial_mode

    def _enabled_room_filter(self, items: list[ProfileItem]) -> list[ProfileItem]:
        """In partial mode keep only items that belong to a room with its switch on."""
        if self.enabled:
            return items
        rooms = [r for r in self.config.ordered_rooms() if self.rooms.is_enabled(r.id)]
        if not rooms:
            return []
        entities: set[str] = set()
        areas: set[str] = set()
        for room in rooms:
            entities.update(expand_targets(self.hass, room.lights))
            entities.update(room.power_switches)
            if room.area_id:
                areas.add(room.area_id)
        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        out = []
        for item in items:
            if item.entity_id in entities or (
                areas and _resolve_area_id(item.entity_id, ent_reg, dev_reg) in areas
            ):
                out.append(item)
        return out

    def _apply_enabled_state(self, room_id: str | None = None) -> None:
        if not self.enabled:
            if not self.partial_mode:
                self._cancel_repeat()
            self.rooms.reset_disabled(room_id)
            # What IQLight no longer controls, it does not correct any more either.
            self.target_check.release(
                [
                    eid
                    for room in self.config.ordered_rooms()
                    if not self.rooms.is_enabled(room.id)
                    for eid in expand_targets(self.hass, room.lights)
                ]
                if self.partial_mode
                else None
            )
            self._refresh_auto_reset_listener()
        else:
            self._refresh_auto_reset_listener()
        self._refresh_room_listener()

    async def set_enabled(self, enabled: bool) -> bool:
        """Turn IQLight on or off persistently without losing configuration."""
        text = f"Hauptschalter {'an' if enabled else 'aus'}"
        with self.log.action("system", text=text, keep=True):
            self.config.settings.enabled = bool(enabled)
            self._apply_enabled_state()
            if self.enabled:
                await self.rooms.async_sync_automations(self.active_profile)
        await self._save_config()
        self.publish()
        return self.enabled

    def room_switch_on(self, room_id: str) -> bool:
        return self.rooms.room_switch_on(room_id)

    async def set_room_enabled(self, room_id: str, enabled: bool) -> bool:
        """Room switch: hand a single room to IQLight while the master switch is off."""
        room = self.get_room(room_id)
        was_enabled = self.rooms.is_enabled(room_id)
        rooms = [r for r in self.config.settings.enabled_rooms if r != room_id]
        if enabled:
            rooms.append(room_id)
        self.config.settings.enabled_rooms = rooms
        self._log_room(room, "system", f"Raumschalter {'an' if enabled else 'aus'}")
        self._apply_enabled_state(room_id)
        if not was_enabled and self.rooms.is_enabled(room_id):
            # Lights already on are handed to motion control so they time out normally.
            self.rooms.adopt_leftover_light(room, self.active_profile)
            await self.rooms.async_sync_automations(self.active_profile, [room])
        await self._save_config()
        self.publish()
        return self.room_switch_on(room_id)

    async def switch_all_lights(self, on: bool) -> ExecutionResult:
        """Licht-Hauptschalter: switch the lights of all rooms, whatever the mode says."""
        async with self._apply_lock:
            # A repeat pass of the last mode change would switch its lights again.
            self._cancel_repeat()
            result = await self.rooms.async_switch_all(on)
        self.publish()
        return result

    def _log_room(self, room: Room, source: str, text: str) -> None:
        """Log something that switches no light itself but explains later behaviour."""
        with self.log.action(
            source, room_id=room.id, room_name=room.name, text=text, keep=True
        ):
            pass

    async def start(self) -> None:
        await self.store.async_load()
        await self._register_combined_lights()
        await self.log.async_load()
        self.rooms.base.load(await self._base_store.async_load())
        self.rooms.auto.load(await self._learned_store.async_load())
        self.rooms.devices.load(await self._device_store.async_load())
        self._start_target_check()
        self._registry_unsub = self.hass.bus.async_listen(
            er.EVENT_ENTITY_REGISTRY_UPDATED, self._on_registry_updated
        )
        self._refresh_auto_reset_listener()
        self._refresh_room_listener()
        self._last_phase_id = (phase := self.current_phase()) and phase.id
        self._phase_unsub = async_track_time_change(self.hass, self._on_minute, second=5)
        self._started_unsub = async_at_started(self.hass, self._on_ha_started)

    async def _save_config(self) -> None:
        self.config.display_rooms = self.config.valid_display_rooms(self.config.display_rooms)
        await self.store.async_save(config=self.config)
        self._report_missing()

    # ------------------------------------------- renamed and deleted entities
    @callback
    def _on_registry_updated(self, event: Event) -> None:
        data = event.data
        if data["action"] == "update":
            if old := data.get("old_entity_id"):
                self.create_task(self._rename_entity(old, data["entity_id"]))
        elif data["action"] == "remove":
            self._report_missing({data["entity_id"]})
        else:
            self._report_missing()

    async def _rename_entity(self, old: str, new: str) -> None:
        """An entity got a new ID in Home Assistant: use it in all rooms and modes."""
        raw = self.config.to_dict()
        renamed = replace_entity_id(raw, old, new)
        if renamed == raw:
            return
        undo = self.store.last_undo
        if undo is not None:
            undo = UndoSnapshot.from_dict(replace_entity_id(undo.to_dict(), old, new))
        await self.store.async_save(
            config=Configuration.from_dict(renamed), last_undo=undo, update_undo=True
        )
        self.rooms.auto.rename(old, new)
        self.rooms.devices.rename(old, new)
        _LOGGER.info("IQLight verwendet jetzt %s statt %s", new, old)
        self._refresh_auto_reset_listener()
        self._refresh_room_listener()
        self.publish()

    @callback
    def _report_missing(self, removed: Iterable[str] = ()) -> None:
        """Keep the notice about deleted entities and buttons that rooms or modes still use."""
        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, MISSING_ISSUE)
        missing = {*issue.data["entities"]} if issue is not None and issue.data else set()
        missing.update(removed)
        if not missing:
            return
        registry = er.async_get(self.hass)

        def _exists(eid: str) -> bool:
            if button := parse_device_trigger(eid):
                return device_exists(self.hass, button["device_id"])
            return registry.async_get(eid) is not None

        def _label(eid: str) -> str:
            if button := parse_device_trigger(eid):
                return f"Taster „{button.get('subtype') or button['type']}“ ({button['domain']})"
            return f"`{eid}`"

        places = {
            eid: found
            for eid in sorted(missing)
            if not _exists(eid) and (found := places_of(self.config, eid))
        }
        if not places:
            ir.async_delete_issue(self.hass, DOMAIN, MISSING_ISSUE)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            MISSING_ISSUE,
            data={"entities": list(places)},
            is_fixable=False,
            is_persistent=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key=MISSING_ISSUE,
            translation_placeholders={
                "entities": "\n".join(f"- {_label(e)}: {', '.join(p)}" for e, p in places.items())
            },
        )

    # ------------------------------------------------------------- Tagesverlauf
    def _sun_minutes(self, day: Any) -> tuple[int | None, int | None]:
        """Local sunrise/sunset of `day` in minutes after midnight (None if unknown)."""
        where = self.hass.config
        key = (day, getattr(where, "latitude", None), getattr(where, "longitude", None))
        if self._sun_times is None or self._sun_times[0] != key:
            self._sun_times = (key, self._calc_sun_minutes(day))
        return self._sun_times[1]

    def _day_clock(self) -> DayClock:
        now = dt_util.now()
        return DayClock(now, *self._sun_minutes(now.date()))

    def _calc_sun_minutes(self, day: Any) -> tuple[int | None, int | None]:
        try:
            from homeassistant.helpers.sun import get_astral_event_date

            out: list[int | None] = []
            for event in ("sunrise", "sunset"):
                when = get_astral_event_date(self.hass, event, day)
                if when is None:
                    out.append(None)
                    continue
                local = dt_util.as_local(when)
                out.append(local.hour * 60 + local.minute)
            return out[0], out[1]
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("IQLight Sonnenzeiten nicht verfügbar: %s", err)
            return None, None

    def _phase_entity_values(self, plan: DaylightPlan) -> dict[str, str]:
        values: dict[str, str] = {}
        for phase in plan.phases:
            if phase.entity_id and (st := self.hass.states.get(phase.entity_id)) is not None:
                values[phase.entity_id] = str(st.state)
        return values

    def _sun_now(self, now: Any) -> tuple[float | None, float | None]:
        """(elevation now, factor 0..1 against today's highest sun) or (None, None)."""
        try:
            lat = float(self.hass.config.latitude)
            lon = float(self.hass.config.longitude)
        except (AttributeError, TypeError, ValueError):
            return None, None
        day = now.date()
        if self._max_elevation is None or self._max_elevation[0] != day:
            start = dt_util.as_utc(now.replace(hour=0, minute=0, second=0, microsecond=0))
            self._max_elevation = (day, max_solar_elevation(lat, lon, start))
        elevation = solar_elevation(lat, lon, dt_util.as_utc(now))
        return elevation, sun_factor(elevation, self._max_elevation[1])

    def _moment(self) -> tuple[DayMoment | None, dict[str, Any]]:
        plan = self.config.daylight
        now = dt_util.now()
        sunrise, sunset = self._sun_minutes(now.date())
        entities = self._phase_entity_values(plan)
        elevation, factor = self._sun_now(now)
        moment = plan.moment(
            now.hour * 60 + now.minute + now.second / 60.0,
            sunrise,
            sunset,
            entities,
            sun_factor=factor,
        )
        info = {
            "sunrise": format_hm(sunrise) if sunrise is not None else None,
            "sunset": format_hm(sunset) if sunset is not None else None,
            "sun_elevation": round(elevation, 1) if elevation is not None else None,
            "sun_factor": round(factor, 3) if factor is not None else None,
            "schedule": [
                {"phase_id": p.id, "start": format_hm(m)}
                for m, p in plan.schedule(sunrise, sunset, entities)
            ],
        }
        return moment, info

    def daylight_status(self) -> dict[str, Any] | None:
        """Today's schedule, the active phase and the exact values right now."""
        moment, info = self._moment()
        if moment is None:
            return None
        bri, kelvin = moment_light_values(moment)
        return {
            **info,
            "phase_id": moment.phase.id,
            "phase_name": moment.phase.name,
            "next_phase_id": moment.next_phase.id,
            "next_phase_name": moment.next_phase.name,
            "next_start": format_hm(moment.next_start),
            "fraction": round(moment.fraction, 3),
            "brightness_pct": bri,
            "kelvin": kelvin,
        }

    def current_phase(self) -> DayMoment | None:
        return self._moment()[0]

    @callback
    def _on_minute(self, now: Any) -> None:
        """Every minute: a new phase follows at once, the curve every few minutes."""
        if self.stopped:
            return
        self._tick_room_lights()
        moment = self.current_phase()
        phase_id = moment.phase.id if moment else None
        step = max(1, int(self.config.daylight.follow_minutes))
        minute = getattr(now, "minute", 0) if now is not None else 0
        if phase_id == self._last_phase_id and minute % step != 0:
            return
        self._last_phase_id = phase_id
        self.publish()
        # Also with every switch off: a room may follow its scene „Natürliches Licht“.
        self.create_task(self.rooms.async_phase_changed())

    @callback
    def _tick_room_lights(self) -> None:
        self.create_task(self._async_tick_room_lights())

    async def _async_tick_room_lights(self) -> None:
        """First the devices: the Grundlicht must not take the lamps they need."""
        try:
            await self.rooms.devices.async_tick()
        except Exception:
            _LOGGER.exception("IQLight Gerätelicht konnte nicht geprüft werden")
        await self.rooms.base.async_tick()

    async def save_daylight(
        self,
        raw_plan: dict[str, Any],
        *,
        base: dict[str, Any] | None = None,
        overwrite: bool = False,
    ) -> DaylightPlan:
        """Store the global day plan; lights that are on by motion take it over at once."""
        plan = DaylightPlan.from_dict(
            self._merge_saved(
                "Der Tagesplan", raw_plan, base, self.config.daylight.to_dict(), overwrite
            )
        )
        looks = self.rooms.live.looks()
        self.config.daylight = plan
        changed = self.rooms.live.changed(looks)
        await self._save_config()
        self._show_new_rules(changed)
        self._last_phase_id = None
        self._on_minute(None)
        self.publish()
        return self.config.daylight

    def _show_new_rules(self, changed: dict[str, set[str]]) -> None:
        """Not awaited: saving must not wait for slow lamps."""
        if changed:
            self.create_task(self.rooms.live.async_show(changed))

    async def preview_daylight(
        self, room_id: str, phase_id: str, raw_settings: dict[str, Any] | None = None
    ) -> ExecutionResult:
        """Test a phase in one room (with unsaved room settings if given)."""
        room = self.get_room(room_id)
        phase = self.config.daylight.phase(phase_id)
        if phase is None:
            raise ValueError(f"Tagesphase nicht gefunden: {phase_id}")
        now_moment = self.current_phase()
        moment = DayMoment(
            phase, phase, 0.0, sun_factor=now_moment.sun_factor if now_moment else None
        )
        settings = (
            ModeRoomSettings.from_dict(raw_settings)
            if isinstance(raw_settings, dict)
            else self.active_profile.room_settings(room_id)
        )
        return await self.rooms.async_preview_daylight(room, settings, moment)

    async def natural_light(
        self, room_id: str, *, transition: float | None = None, trigger: str | None = None
    ) -> ExecutionResult:
        """Scene „Natürliches Licht“: put one room on the Tagesverlauf (e.g. from an
        automation). No `_apply_lock`: a mode may call the scene while it is activated."""
        result = await self.rooms.async_natural_light(
            self.get_room(room_id),
            transition=DEFAULT_TRANSITION if transition is None else transition,
            trigger=trigger,
        )
        self.publish()
        return result

    async def stop(self) -> None:
        self.stopped = True
        self._cancel_repeat()
        self._clear_auto_reset_listener()
        self.buttons.stop()
        self._clear_light_listener()
        if self._room_unsub is not None:
            self._room_unsub()
            self._room_unsub = None
        if self._phase_unsub is not None:
            self._phase_unsub()
            self._phase_unsub = None
        if self._registry_unsub is not None:
            self._registry_unsub()
            self._registry_unsub = None
        if self._started_unsub is not None:
            self._started_unsub()
            self._started_unsub = None
        self.delivery.stop()
        self.rooms.stop()
        self._stop_target_check()
        self._listeners.clear()
        await self.log.async_flush()
        await self._base_store.async_save(dict(self.rooms.base.handled))
        await self._device_store.async_save(self.rooms.devices.dump())
        if learned := self._learned_data():
            await self._learned_store.async_save(learned)

    def _start_target_check(self) -> None:
        """Hear about lamps and what others do with them."""
        check, devices = self.target_check, self.rooms.devices

        @callback
        def _relevant(data: dict[str, Any]) -> bool:
            return check.wants_state(
                data.get("entity_id", ""), data.get("old_state"), data.get("new_state")
            )

        @callback
        def _on_state(event: Event) -> None:
            check.state_changed(
                event.data.get("entity_id", ""),
                event.data.get("old_state"),
                event.data.get("new_state"),
            )

        @callback
        def _on_service(event: Event) -> None:
            call = (
                event.data.get("domain", ""),
                event.data.get("service", ""),
                event.data.get("service_data") or {},
                event.context,
            )
            check.service_called(*call)
            devices.service_called(*call)

        @callback
        def _device_lamp(data: dict[str, Any]) -> bool:
            return devices.follows_lamp(data.get("entity_id", ""))

        @callback
        def _on_device_lamp(event: Event) -> None:
            if self.stopped:
                return
            self.create_task(
                devices.async_lamp_changed(
                    event.data.get("entity_id", ""),
                    event.data.get("old_state"),
                    event.data.get("new_state"),
                )
            )

        self._check_unsubs = [
            self.hass.bus.async_listen(EVENT_STATE_CHANGED, _on_state, event_filter=_relevant),
            self.hass.bus.async_listen(
                EVENT_STATE_CHANGED, _on_device_lamp, event_filter=_device_lamp
            ),
            self.hass.bus.async_listen(EVENT_CALL_SERVICE, _on_service),
        ]
        self.hass.data.setdefault(DOMAIN, {})["target_check"] = check

    def _stop_target_check(self) -> None:
        for unsub in self._check_unsubs:
            unsub()
        self._check_unsubs.clear()
        self.target_check.release()
        data = self.hass.data.get(DOMAIN, {})
        if data.get("target_check") is self.target_check:
            del data["target_check"]

    def _refresh_room_listener(self) -> None:
        """(Re)subscribe to all motion sensors, wall switches and windows of all rooms."""
        if self._room_unsub is not None:
            self._room_unsub()
            self._room_unsub = None
        self._refresh_light_listener()
        self.rooms.update_power()
        active = self.rooms.any_enabled()
        self.buttons.track(self.rooms.tracked_device_triggers() if active else [])
        # Whatever led here (start, room switch, new rules) may start or end a Grundlicht or
        # Gerätelicht, also in a room that has just been switched off.
        self._tick_room_lights()
        if not active:
            return
        tracked = self.rooms.tracked_entities()
        if tracked:

            @callback
            def _on_state_change(event: Event) -> None:
                if self.stopped:
                    return
                self.create_task(
                    self.rooms.async_handle_state_change(
                        event.data.get("entity_id", ""),
                        event.data.get("old_state"),
                        event.data.get("new_state"),
                    )
                )

            self._room_unsub = async_track_state_change_event(self.hass, tracked, _on_state_change)
        self._follow_auto_off()

    # ------------------------------------------------- „Automatisch“ after motion
    def _learned_data(self) -> dict[str, Any]:
        rooms = self.config.rooms.values()
        return self.rooms.auto.dump({eid for room in rooms for eid in room.motion_sensors})

    @callback
    def _on_ha_started(self, _hass: HomeAssistant) -> None:
        self._ha_started = True
        self._follow_auto_off()

    def _follow_auto_off(self) -> None:
        """Rooms with „Automatisch“ learn from now on, and once from the last days."""
        if self.rooms.follow_auto_off() and self._ha_started and not self.stopped:
            self.entry.async_create_background_task(
                self.hass, self._learn_from_history(), "iqlight learn from history"
            )

    async def _learn_from_history(self) -> None:
        async with self._history_lock:
            # Asked again: the task before this one may have done it already.
            for key, until in self.rooms.follow_auto_off().items():
                try:
                    events = await async_read_motion(self.hass, key.split(","), until)
                except Exception:
                    _LOGGER.exception("IQLight konnte die Historie von %s nicht lesen", key)
                    continue
                self.rooms.auto.learn(key, await self.hass.async_add_executor_job(replay, events))
        self.publish()

    def _clear_light_listener(self) -> None:
        if self._light_unsub is not None:
            self._light_unsub()
            self._light_unsub = None
        if self._light_publish is not None:
            self._light_publish.cancel()
            self._light_publish = None

    def _refresh_light_listener(self) -> None:
        """Notice every light and Vorschalt-Schalter going on or off, also without IQLight
        (app, voice): for the live view and to cut the power of dark rooms."""
        self._clear_light_listener()
        tracked = sorted({*self.rooms.tracked_lights(), *self.rooms.tracked_power_switches()})
        if not tracked:
            return

        @callback
        def _publish() -> None:
            self._light_publish = None
            self.publish()

        @callback
        def _on_light_change(event: Event) -> None:
            old, new = event.data.get("old_state"), event.data.get("new_state")
            if getattr(old, "state", None) == getattr(new, "state", None):
                return  # only brightness or colour changed
            if self.stopped:
                return
            entity_id = event.data.get("entity_id", "")
            self.rooms.power_state_changed(entity_id, old, new)
            if getattr(old, "state", None) == "on" and getattr(new, "state", None) == "off":
                self.rooms.light_switched_off(entity_id)
            if self._light_publish is None:
                self._light_publish = self.hass.loop.call_later(LIGHT_PUBLISH_DELAY, _publish)

        self._light_unsub = async_track_state_change_event(self.hass, tracked, _on_light_change)

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        def _unsub() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return _unsub

    def publish(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:  # one broken page or entity must not stop the others
                _LOGGER.exception("IQLight konnte den neuen Stand nicht weitergeben")
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    def _cancel_repeat(self) -> None:
        if self._repeat_task is not None and not self._repeat_task.done():
            self._repeat_task.cancel()
        self._repeat_task = None

    def _clear_auto_reset_listener(self) -> None:
        if self._auto_reset_unsub is not None:
            self._auto_reset_unsub()
            self._auto_reset_unsub = None

    def _refresh_auto_reset_listener(self) -> None:
        self._clear_auto_reset_listener()
        if not self.can_activate:
            return
        profile = self.active_profile
        if profile.id == NORMAL_PROFILE_ID:
            return
        reset_entity = profile.auto_reset_entity or self.config.settings.default_auto_reset_entity
        if not reset_entity:
            return
        target_state = profile.auto_reset_state or "on"

        async def _reset() -> None:
            with self.log.action("mode", trigger=reset_entity):
                await self.reset_normal(restore_previous=False)

        @callback
        def _on_state_change(event: Event) -> None:
            old_state, new_state = event.data.get("old_state"), event.data.get("new_state")
            # Only a real change counts: not a mere attribute update, and not an entity
            # that comes back with its old value after a restart.
            if (
                old_state is None
                or new_state is None
                or str(old_state.state) in ("unavailable", "unknown", target_state)
            ):
                return
            if str(new_state.state) == target_state:
                self.create_task(_reset())

        self._auto_reset_unsub = async_track_state_change_event(
            self.hass, [reset_entity], _on_state_change
        )

    def snapshot(self) -> dict[str, Any]:
        """Return full JSON-serializable state for frontend and entities."""
        active = self.active_profile
        undo = self.store.last_undo
        rooms = self.config.ordered_rooms()
        status = {r.id: self.rooms.room_status(r) for r in rooms}
        _display_groups(status, self.config.display_rooms)
        return {
            "version": VERSION,
            "enabled": self.enabled,
            "can_activate": self.can_activate,
            "active_profile_id": active.id,
            "active_profile_name": active.name,
            "active_profile_icon": active.icon,
            "active_profile_color": active.color,
            "automations_locked": self.automations_locked,
            "locked_areas": list(active.locked_areas),
            "last_applied_at": self.store.last_applied_at,
            "last_result": self.last_result.to_dict() if self.last_result else None,
            "undo_available": undo is not None and len(undo.items) > 0,
            "undo_meta": (
                {
                    "captured_at": undo.captured_at,
                    "previous_profile_id": undo.previous_profile_id,
                    "target_profile_id": undo.target_profile_id,
                    "item_count": len(undo.items),
                }
                if undo is not None
                else None
            ),
            "profiles": [p.to_dict() for p in self.config.ordered_profiles()],
            "settings": self.config.settings.to_dict(),
            "rooms": [r.to_dict() for r in rooms],
            "display_rooms": dict(self.config.display_rooms),
            "combined_lights": [
                {**cl.to_dict(), "entity_id": self.combined_light_entity_id(cl.id)}
                for cl in self.config.ordered_combined_lights()
            ],
            "light_calibrations": {
                eid: cal.to_dict() for eid, cal in self.config.light_calibrations.items()
            },
            "room_status": status,
            "daylight": self.config.daylight.to_dict(),
            "daylight_status": self.daylight_status(),
            "companion_paths": self._companion_paths(),
        }

    def _companion_paths(self) -> dict[str, str]:
        data = getattr(self.hass, "data", None)
        panels = data.get("frontend_panels", {}) if isinstance(data, dict) else {}
        return {dom: f"/{dom}" for dom in ("iqhome", "iqalarm") if dom in panels}

    async def activate_profile(
        self,
        profile_id: str,
        *,
        transition: float | None = None,
    ) -> ExecutionResult:
        """Activate a profile by ID, optionally backing up affected entities first."""
        if not self.can_activate:
            raise ValueError(
                "IQLight ist ausgeschaltet. Bitte den Hauptschalter oder einen Raumschalter "
                "einschalten."
            )
        if profile_id not in self.config.profiles:
            raise ValueError(f"Unbekanntes Profil: {profile_id}")
        async with self._apply_lock:
            name = self.config.profiles[profile_id].name
            with self.log.action(
                "mode", mode=name, text=f"Modus „{name}“ aktiviert", keep=True
            ):
                return await self._activate_locked(profile_id, transition)

    def _room_affected_entities(self, profile: LightProfile) -> list[str]:
        """Collect entities changed by per-room 'on_activate' rules (for Undo backup)."""
        out: list[str] = []
        seen: set[str] = set()

        def _add_many(eids: list[str]) -> None:
            for eid in eids:
                if eid not in seen:
                    seen.add(eid)
                    out.append(eid)

        for room in self.config.ordered_rooms():
            if not self.rooms.is_enabled(room.id):
                continue
            rs = profile.room_settings(room.id)
            if self.rooms.base.due(room.id, profile) or self.rooms.base.marked(room.id):
                _add_many(
                    [
                        e
                        for e in expand_targets(self.hass, room.lights)
                        if entity_domain(e) in ("light", "switch")
                    ]
                )
            if rs.on_activate == "items" and rs.items:
                items = [ProfileItem.from_dict(i) for i in rs.items]
                _add_many(affected_entities(self.hass, items))
            elif rs.on_activate == "scene" and rs.activate_scene:
                _add_many(
                    affected_entities(
                        self.hass, [ProfileItem(entity_id=rs.activate_scene, state="activate")]
                    )
                )
                # Hue scenes do not expose member entities, so back up the room's lights too.
                _add_many(
                    [
                        e
                        for e in expand_targets(self.hass, room.lights)
                        if entity_domain(e) in ("light", "switch", "select", "input_select")
                    ]
                )
            elif rs.on_activate in ("off", "light"):
                _add_many(
                    [
                        e
                        for e in expand_targets(self.hass, room.lights)
                        if entity_domain(e) in ("light", "switch")
                    ]
                )
        return out

    async def _activate_locked(
        self, profile_id: str, transition: float | None
    ) -> ExecutionResult:
        if profile_id not in self.config.profiles:
            raise ValueError(f"Unbekanntes Profil: {profile_id}")

        self._cancel_repeat()
        profile = self.config.profiles[profile_id]
        previous_id = self.active_profile_id
        # Partial mode (master off, some room switches on): only those rooms change.
        profile_items = self._enabled_room_filter(profile.items)

        combined_affected = list(
            dict.fromkeys(
                [
                    *affected_entities(self.hass, profile_items),
                    *self._room_affected_entities(profile),
                ]
            )
        )

        # Capture undo backup of affected entities before applying items.
        # Re-applying the already active profile keeps the existing backup, otherwise
        # the backup would only contain the profile's own state and undo would do nothing.
        undo_snapshot: UndoSnapshot | None = None
        update_undo = False
        if (
            self.config.settings.auto_backup_before_activate
            and combined_affected
            and not (
                previous_id == profile.id
                and self.store.last_undo is not None
                and self.store.last_undo.target_profile_id == profile.id
            )
        ):
            prev_items = capture_live_items(
                self.rooms.hass,  # without the light a device needs right now
                entities=combined_affected,
                include_off=True,
                include_presets=True,
                skip_light_groups=False,
                calibrations=self.config.light_calibrations,
            )
            undo_snapshot = UndoSnapshot(
                captured_at=time.time(),
                previous_profile_id=previous_id,
                target_profile_id=profile.id,
                items=prev_items,
            )
            update_undo = True

        # Sync external blockers ONLY if explicitly enabled by user (never in partial mode:
        # the helpers are house-wide and would block the old automations everywhere).
        blocker_errors = (
            await sync_external_blockers(self.hass, profile, self.config.settings)
            if self.enabled
            else []
        )

        use_transition = (
            transition if transition is not None else profile.transition
        )
        self.delivery.cancel_all()
        # First of all remember the mode: a slow lamp must not hold it up.
        await self.store.async_save(
            active_profile_id=profile.id,
            last_applied_at=time.time(),
            last_undo=undo_snapshot,
            update_undo=update_undo,
        )
        self.publish()
        result = await self.delivery.deliver_items(
            PROFILE_SCOPE,
            profile_items,
            power_switches=self.rooms.power_switches_for(profile_items),
            transition=use_transition,
        )
        result.errors.extend(blocker_errors)
        # Rooms: reset motion timers/pauses and apply each room's light for this mode.
        room_result = await self.rooms.async_mode_activated(profile, use_transition)
        result.applied += room_result.applied
        result.skipped += room_result.skipped
        result.errors.extend(room_result.errors)
        self.last_result = result
        self._refresh_auto_reset_listener()
        self._refresh_room_listener()
        self.publish()

        # Schedule optional repeat passes (e.g. for power-up devices like Pergola/WLED)
        if profile.repeat_count > 1 and (profile_items or combined_affected):
            self._repeat_task = self.create_task(
                self._run_repeats(profile, use_transition)
            )

        return result

    async def _run_repeats(self, profile: LightProfile, transition: float) -> None:
        try:
            for _ in range(profile.repeat_count - 1):
                await asyncio.sleep(profile.repeat_delay_seconds)
                if self.stopped or self.active_profile_id != profile.id:
                    return
                items = self._enabled_room_filter(profile.items)
                with self.log.action(
                    "mode", mode=profile.name, text=f"Modus „{profile.name}“ → Wiederholung"
                ):
                    if items:
                        await self.delivery.deliver_items(
                            PROFILE_SCOPE,
                            items,
                            power_switches=self.rooms.power_switches_for(items),
                            transition=transition,
                        )
                    await self.rooms.async_apply_mode_lights(profile, transition)
        except asyncio.CancelledError:
            return

    async def reset_normal(self, *, restore_previous: bool = False) -> ExecutionResult:
        """Switch back to Normal / Automatik profile."""
        undo = self.store.last_undo
        if restore_previous and undo is not None and undo.items:
            await self.restore_previous(switch_to_normal=True)
            return self.last_result or ExecutionResult(profile_id=NORMAL_PROFILE_ID)
        return await self.activate_profile(NORMAL_PROFILE_ID)

    async def restore_previous(self, *, switch_to_normal: bool = False) -> ExecutionResult:
        """Restore the automatically captured UndoSnapshot."""
        if not self.can_activate:
            raise ValueError(
                "IQLight ist ausgeschaltet. Bitte den Hauptschalter oder einen Raumschalter "
                "einschalten."
            )
        async with self._apply_lock:
            with self.log.action("mode", text="Rückgängig → vorheriger Zustand") as action:
                result = await self._restore_locked(switch_to_normal)
                action.keep()
                return result

    async def _restore_locked(self, switch_to_normal: bool) -> ExecutionResult:
        undo = self.store.last_undo
        if undo is None or not undo.items:
            raise ValueError("Kein vorheriger Zustand zum Wiederherstellen vorhanden")

        self._cancel_repeat()
        target_id = (
            NORMAL_PROFILE_ID
            if switch_to_normal
            else (
                undo.previous_profile_id
                if undo.previous_profile_id in self.config.profiles
                else NORMAL_PROFILE_ID
            )
        )
        target_profile = self.config.profiles[target_id]
        blocker_errors = (
            await sync_external_blockers(self.hass, target_profile, self.config.settings)
            if self.enabled
            else []
        )
        self.delivery.cancel_all()
        result = await self.delivery.deliver_items(
            PROFILE_SCOPE,
            undo.items,
            power_switches=self.rooms.power_switches_for(undo.items),
            transition=self.config.settings.default_transition,
        )
        result.errors.extend(blocker_errors)
        self.last_result = result
        await self.store.async_save(
            active_profile_id=target_id,
            last_applied_at=result.timestamp,
        )
        # The undo backup already restored the lights; only reset room timers.
        await self.rooms.async_mode_activated(target_profile, apply_lights=False)
        self._refresh_auto_reset_listener()
        self._refresh_room_listener()
        self.publish()
        return result

    def _new_profile_id(self, base_id: str) -> str:
        """Unused ID for a new profile.

        The ID of "Freies Design" stays reserved after its deletion: a profile with
        this ID never keeps lights.
        """
        taken = {*self.config.profiles, FREE_DESIGN_PROFILE_ID}
        pid = base_id
        suffix = 2
        while pid in taken:
            pid = f"{base_id}_{suffix}"
            suffix += 1
        return pid

    def _next_profile_order(self) -> int:
        """Sort position behind all existing modes."""
        return max((p.sort_order for p in self.config.profiles.values()), default=0) + 10

    async def capture_profile(
        self,
        *,
        name: str,
        profile_id: str | None = None,
        icon: str | None = None,
        color: str | None = None,
        description: str = "",
        areas: list[str] | None = None,
        entities: list[str] | None = None,
        include_off: bool = False,
        include_presets: bool = True,
        skip_light_groups: bool = True,
        lock_automations: bool | None = None,
        locked_areas: list[str] | None = None,
    ) -> LightProfile:
        """Capture live HA lighting state and save as a new or updated profile.

        Fields left out keep their value when an existing profile is updated.
        """
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Profilname darf nicht leer sein")
        self._check_mode_name(clean_name, (profile_id or "").strip())

        items = capture_live_items(
            self.rooms.hass,
            areas=areas,
            entities=entities,
            include_off=include_off,
            include_presets=include_presets,
            skip_light_groups=skip_light_groups,
            exclude_entities=self.backing_channel_entities() if not entities else None,
            calibrations=self.config.light_calibrations,
        )

        pid = (profile_id or "").strip()
        if pid and pid in self.config.profiles:
            existing = self.config.profiles[pid]
            if pid in (NORMAL_PROFILE_ID, FREE_DESIGN_PROFILE_ID):
                raise ValueError(
                    f"Das Profil „{existing.name}“ kann nicht mit einem Snapshot "
                    "überschrieben werden"
                )
            updated = LightProfile.from_dict(
                {
                    **existing.to_dict(),
                    "name": clean_name,
                    "icon": icon or existing.icon,
                    "color": color or existing.color,
                    "description": description if description != "" else existing.description,
                    "lock_automations": (
                        existing.lock_automations if lock_automations is None else lock_automations
                    ),
                    "locked_areas": (
                        list(locked_areas) if locked_areas is not None else existing.locked_areas
                    ),
                    "items": [i.to_dict() for i in items],
                    "updated_at": time.time(),
                }
            )
            self.config.profiles[pid] = updated
            saved = updated
        else:
            unique_id = self._new_profile_id(pid or slugify_id(clean_name))
            created = LightProfile.from_dict(
                {
                    "id": unique_id,
                    "name": clean_name,
                    "icon": icon or "mdi:lightbulb-group",
                    "color": color or "#3b82f6",
                    "description": description,
                    "builtin": False,
                    "lock_automations": lock_automations is not False,
                    "locked_areas": list(locked_areas or []),
                    "items": [i.to_dict() for i in items],
                    "transition": self.config.settings.default_transition,
                    "sort_order": self._next_profile_order(),
                    "updated_at": time.time(),
                }
            )
            self.config.profiles[created.id] = created
            saved = created

        await self._save_config()
        self.publish()
        return saved

    def _merge_saved(
        self,
        what: str,
        edited: dict[str, Any],
        base: dict[str, Any] | None,
        current: dict[str, Any] | None,
        overwrite: bool,
    ) -> dict[str, Any]:
        """Keep what another window saved since this one opened `base`."""
        if base is None:
            return edited
        if current is None:
            if overwrite:
                return edited
            raise ConflictError(f"{what} wurde inzwischen gelöscht.")
        merged, conflicts = merge_edited(
            base, edited, current,
            nested=("rooms", "motion_targets", "switch_targets", "device_targets",
                    "power_rules", "automation_actions"),
        )
        if conflicts and not overwrite:
            names = dict.fromkeys(self._field_name(path) for path in conflicts)
            raise ConflictError(
                f"{what} wurde inzwischen an anderer Stelle geändert: {', '.join(names)}."
            )
        return merged

    def _field_name(self, path: tuple[str, ...]) -> str:
        if path[0] == "rooms" and len(path) > 1:
            room = self.config.rooms.get(path[1])
            return f"Regeln für „{room.name if room else path[1]}“"
        return _FIELD_NAMES.get(path[0], "Einstellungen")

    def _mode_named(self, name: str) -> LightProfile | None:
        key = name.strip().casefold()
        return next((p for p in self.config.profiles.values() if p.name.casefold() == key), None)

    def _check_mode_name(self, name: str, pid: str = "") -> None:
        """Dashboards and automations choose modes by name, so a new name must be free."""
        stored = self.config.profiles.get(pid)
        if stored is not None and stored.name == name.strip():
            return
        if (other := self._mode_named(name)) is not None and other.id != pid:
            raise ValueError(
                f"Es gibt schon einen Modus „{other.name}“. Bitte wähle einen anderen Namen."
            )

    async def save_profile(
        self,
        raw_profile: dict[str, Any],
        *,
        base: dict[str, Any] | None = None,
        overwrite: bool = False,
    ) -> LightProfile:
        """Create or update a profile directly from structured data.

        `base` is the profile as the editor opened it. With it, only the changes are saved.
        """
        pid = str(raw_profile.get("id", "")).strip()
        stored = self.config.profiles.get(pid)
        raw_profile = self._merge_saved(
            f"Modus „{raw_profile.get('name', pid)}“",
            raw_profile,
            base,
            stored.to_dict() if stored else None,
            overwrite,
        )
        self._check_mode_name(str(raw_profile.get("name", "")), pid)
        if not pid:
            pid = self._new_profile_id(slugify_id(str(raw_profile.get("name", "profil"))))
            raw_profile = {**raw_profile, "id": pid}

        if pid == NORMAL_PROFILE_ID:
            raw_profile = {**raw_profile, "builtin": True, "lock_automations": False}
        if pid in (NORMAL_PROFILE_ID, FREE_DESIGN_PROFILE_ID):
            # These two never switch lights: Normal hands over to automations,
            # Freies Design only freezes the current state.
            raw_profile = {**raw_profile, "items": []}

        # An editor opened before sorting still holds the old position.
        existing = self.config.profiles.get(pid)
        order = existing.sort_order if existing else self._next_profile_order()
        raw_profile = {**raw_profile, "sort_order": order}

        raw_profile = {**raw_profile, "updated_at": time.time()}
        profile = LightProfile.from_dict(raw_profile)
        self.config.bind_devices(profile)
        looks = self.rooms.live.looks()
        self.config.profiles[profile.id] = profile
        changed = self.rooms.live.changed(looks)
        await self._save_config()
        self._refresh_auto_reset_listener()
        if profile.id == self.active_profile_id:
            await self._refresh_active_room_rules(existing, profile)
            self.rooms.rules_changed()
            self._refresh_room_listener()
            self._show_new_rules(changed)
        self.publish()
        return profile

    async def _refresh_active_room_rules(
        self, before: LightProfile | None, after: LightProfile
    ) -> None:
        """Apply changes to targets, power timers and automations of the active mode."""
        rooms = self.config.ordered_rooms()
        changed_automations = False
        for room in rooms:
            old = before.rooms.get(room.id) if before else None
            new = after.rooms.get(room.id)
            old_targets, new_targets = room.with_mode_targets(old), room.with_mode_targets(new)
            if (old_targets.motion_targets != new_targets.motion_targets
                    or old_targets.switch_targets != new_targets.switch_targets):
                owned = self.rooms.motion_owned(room.id)
                self.rooms.reset_room(room.id)
                if owned and self.rooms.is_enabled(room.id):
                    self.rooms.adopt_leftover_light(room, after)
            if room.power_rules_for(old) != room.power_rules_for(new):
                self.rooms.restart_power(room)
            changed_automations |= (
                room.automation_states(after.id, old) != room.automation_states(after.id, new)
            )
        if changed_automations:
            await self.rooms.async_sync_automations(after)

    async def reorder_profiles(self, profile_ids: list[str], expected: list[str]) -> None:
        """Save a complete mode ordering without overwriting concurrent changes."""
        await self._save_order(self.config.ordered_profiles(), profile_ids, expected)

    async def duplicate_profile(
        self, source_id: str, new_name: str | None = None
    ) -> LightProfile:
        """Duplicate an existing profile as a new editable custom mode."""
        source = self.config.profiles.get(source_id)
        if source is None:
            raise ValueError(f"Profil nicht gefunden: {source_id}")
        clean_name, number = (new_name or "").strip(), 2
        if clean_name:
            self._check_mode_name(clean_name)
        else:
            clean_name = f"{source.name} (Kopie)"
            while self._mode_named(clean_name):
                clean_name, number = f"{source.name} (Kopie {number})", number + 1
        pid = self._new_profile_id(slugify_id(clean_name))
        data = {
            **source.to_dict(),
            "id": pid,
            "name": clean_name,
            "builtin": False,
            "sort_order": self._next_profile_order(),
            "updated_at": time.time(),
        }
        created = LightProfile.from_dict(data)
        self.config.profiles[created.id] = created
        await self._save_config()
        self.publish()
        return created

    async def copy_mode_rules(
        self,
        source_id: str,
        target_ids: list[str],
        room_ids: list[str] | None = None,
        include_defaults: bool = False,
        part: str | None = None,
    ) -> list[LightProfile]:
        """Copy room rules (and optionally global defaults) to other modes.

        `part`: only this one of them, see `COPY_PARTS`.
        """
        source = self.config.profiles.get(source_id)
        if source is None:
            raise ValueError(f"Profil nicht gefunden: {source_id}")
        targets = [t for t in dict.fromkeys(target_ids) if t != source_id]
        if not targets:
            raise ValueError("Kein Ziel-Modus gewählt")
        missing = [t for t in targets if t not in self.config.profiles]
        if missing:
            raise ValueError(f"Profil nicht gefunden: {', '.join(missing)}")
        updated = [
            copy_mode_rules(source, self.config.profiles[t], room_ids, include_defaults, part)
            for t in targets
        ]
        looks = self.rooms.live.looks()
        active_before = self.active_profile
        for prof in updated:
            self.config.profiles[prof.id] = prof
        changed = self.rooms.live.changed(looks)
        await self._save_config()
        if self.active_profile_id in targets:
            await self._refresh_active_room_rules(active_before, self.active_profile)
            self.rooms.rules_changed()
            self._refresh_room_listener()
            self._show_new_rules(changed)
        self.publish()
        return updated

    async def delete_profile(self, profile_id: str) -> None:
        """Delete a profile. Only the default mode, the fallback for all others, stays."""
        if profile_id == NORMAL_PROFILE_ID:
            raise ValueError("Der Standardmodus kann nicht gelöscht werden")
        if profile_id not in self.config.profiles:
            raise ValueError(f"Profil nicht gefunden: {profile_id}")

        if self.active_profile_id == profile_id and self.can_activate:
            # Leave the mode properly: hand its lights back to motion control and switch
            # blockers and linked automations over, before it disappears.
            await self.activate_profile(NORMAL_PROFILE_ID)
        del self.config.profiles[profile_id]
        new_active = (
            NORMAL_PROFILE_ID
            if self.active_profile_id == profile_id
            else self.active_profile_id
        )
        await self.store.async_save(config=self.config, active_profile_id=new_active)
        self._report_missing()
        self._refresh_auto_reset_listener()
        self._refresh_room_listener()
        self.publish()

    async def save_settings(self, raw_settings: dict[str, Any]) -> GlobalSettings:
        """Update global settings."""
        merged = {
            "enabled": self.config.settings.enabled,
            "enabled_rooms": list(self.config.settings.enabled_rooms),
            **raw_settings,
        }
        self.config.settings = GlobalSettings.from_dict(merged)
        await self._save_config()
        self._apply_enabled_state()
        self.publish()
        return self.config.settings

    # ------------------------------------------------------------------ rooms
    def get_room(self, room_id: str) -> Room:
        room = self.config.rooms.get(room_id)
        if room is None:
            raise ValueError(f"Raum nicht gefunden: {room_id}")
        return room

    def _mode_target_changes(
        self, rid: str, changes: dict[str, Any], overwrite: bool
    ) -> dict[str, ModeRoomSettings]:
        """Check all assignments before publishing any part of a room edit."""
        updated = {}
        keys = ("motion_targets", "switch_targets", "device_targets")
        for pid, edit in changes.items():
            if (mode := self.config.profiles.get(pid)) is None:
                raise ValueError(f"Modus nicht gefunden: {pid}")
            settings = mode.rooms.get(rid) or ModeRoomSettings.from_dict({}, mode.room_defaults)
            current = settings.to_dict()
            merged = self._merge_saved(
                f"Leuchtenzuordnung für „{mode.name}“",
                {key: edit["targets"].get(key, {}) for key in keys},
                {key: edit["base"].get(key, {}) for key in keys},
                {key: current[key] for key in keys},
                overwrite,
            )
            parsed = ModeRoomSettings.from_dict(merged)
            updated[pid] = replace(settings, **{key: getattr(parsed, key) for key in keys})
        return updated

    async def save_room(
        self,
        raw_room: dict[str, Any],
        *,
        mode_targets: dict[str, Any] | None = None,
        base: dict[str, Any] | None = None,
        overwrite: bool = False,
    ) -> Room:
        """Create or update a room. `base` works as in `save_profile`."""
        rid = str(raw_room.get("id", "")).strip()
        stored = self.config.rooms.get(rid)
        raw_room = self._merge_saved(
            f"Raum „{raw_room.get('name', rid)}“",
            raw_room,
            base,
            stored.to_dict() if stored else None,
            overwrite,
        )
        if not rid or rid not in self.config.rooms:
            name = str(raw_room.get("name", "")).strip() or "Raum"
            rid = rid or new_room_id(name, self.config.rooms)
            if "sort_order" not in raw_room:
                last_order = max(
                    (room.sort_order for room in self.config.rooms.values()), default=0
                )
                raw_room = {**raw_room, "sort_order": last_order + 10}
        previous = self.config.rooms.get(rid)
        if previous:
            # Clients predating light assignments do not send these fields.
            raw_room = {
                "motion_targets": previous.motion_targets,
                "switch_targets": previous.switch_targets,
                "light_devices": [d.to_dict() for d in previous.light_devices],
                "device_targets": previous.device_targets,
                "power_rules": {e: r.to_dict() for e, r in previous.power_rules.items()},
                "automations": previous.automations,
                "automation_room": previous.automation_room,
                **raw_room,
                # An editor opened before sorting still holds the old position.
                "sort_order": previous.sort_order,
            }
        room = Room.from_dict({**raw_room, "id": rid})
        updates = self._mode_target_changes(room.id, mode_targets or {}, overwrite)
        # A device may intentionally address an individual Hue spot or an external lamp.
        # Only drop lamps explicitly removed from this room or made power switches.
        removed = set(room.power_switches)
        if previous:
            removed.update(set(previous.lights) - set(room.lights))
        if removed:
            replace_targets(room, removed)
        active = self.active_profile.rooms.get(room.id)
        before = previous.with_mode_targets(active) if previous else None
        after = room.with_mode_targets(updates.get(self.active_profile_id, active))
        motion_owned = self.rooms.motion_owned(rid)
        if before and any(
            getattr(before, key) != getattr(after, key)
            for key in ("lights", "switches", "motion_sensors", "motion_targets", "switch_targets")
        ):
            self.rooms.reset_room(rid)
        if previous and previous.power_rules != room.power_rules:
            self.rooms.restart_power(previous)
        self.config.rooms[room.id] = room
        for profile in self.config.profiles.values():
            if profile.id in updates:
                profile.rooms[room.id] = updates[profile.id]
                profile.updated_at = time.time()
            if settings := profile.rooms.get(room.id):
                room.bind_devices(settings)
                settings.power_rules = {
                    eid: rule for eid, rule in settings.power_rules.items()
                    if eid in room.power_switches
                }
                if removed:
                    replace_targets(settings, removed)
        if self.rooms.is_enabled(room.id):
            if motion_owned and not self.rooms.motion_owned(room.id):
                # The running off timer was reset with the old light list: start it anew.
                self.rooms.adopt_leftover_light(room, self.active_profile)
            await self.rooms.async_sync_automations(self.active_profile, [room])
        await self._save_config()
        self._refresh_room_listener()
        self.publish()
        return room

    async def set_display_room(self, light: str, room_id: str, expected: str) -> None:
        """Save one display override without reconfiguring timers or applying automations."""
        async with self._display_lock:
            cfg = self.config
            if not any(light in room.lights for room in cfg.rooms.values()):
                raise ValueError("Diese Leuchte gehört zu keinem Raum.")
            if room_id and room_id not in cfg.rooms:
                raise ValueError("Diesen Anzeigeraum gibt es nicht.")
            if cfg.display_rooms.get(light, "") != expected:
                raise ValueError("Die Zuordnung hat sich geändert. Bitte erneut wählen.")
            if expected == room_id:
                return
            before = cfg.display_rooms.copy()
            if room_id:
                cfg.display_rooms[light] = room_id
            else:
                cfg.display_rooms.pop(light, None)
            try:
                await self._save_config()
            except Exception:
                cfg.display_rooms = before
                raise
            self.publish()

    async def reorder_rooms(self, room_ids: list[str], expected: list[str]) -> None:
        """Save a complete room ordering without overwriting concurrent changes."""
        await self._save_order(self.config.ordered_rooms(), room_ids, expected)

    async def _save_order(
        self, ordered: list[Any], new_ids: list[str], expected: list[str]
    ) -> None:
        """Save the new order of all rooms or all modes; `ordered` is the current one."""
        current = [entry.id for entry in ordered]
        if expected != current:
            raise ValueError("Die Liste hat sich geändert. Bitte erneut sortieren.")
        if len(new_ids) != len(current) or set(new_ids) != set(current):
            raise ValueError("Die Liste ist unvollständig oder enthält doppelte Einträge.")
        old = [(entry, entry.sort_order) for entry in ordered]
        try:
            for entry in ordered:
                entry.sort_order = (new_ids.index(entry.id) + 1) * 10
            await self._save_config()
        except Exception:
            for entry, order in old:
                entry.sort_order = order
            raise
        self.publish()

    async def delete_room(self, room_id: str) -> None:
        self.get_room(room_id)
        del self.config.rooms[room_id]
        self.rooms.forget_room(room_id)
        self.config.settings.enabled_rooms = [
            r for r in self.config.settings.enabled_rooms if r != room_id
        ]
        for profile in self.config.profiles.values():
            profile.rooms.pop(room_id, None)
        power_rules = [room.power_rules for room in self.config.rooms.values()]
        power_rules.extend(
            settings.power_rules
            for profile in self.config.profiles.values() for settings in profile.rooms.values()
        )
        for rules in power_rules:
            for rule in rules.values():
                rule.warm_rooms = [r for r in rule.warm_rooms if r != room_id]
        await self._save_config()
        self._refresh_room_listener()
        self.publish()

    async def pause_room(self, room_id: str, minutes: float) -> None:
        room = self.get_room(room_id)
        minutes = max(0.5, min(720.0, float(minutes)))
        self._log_room(room, "manual", f"Bewegungsmelder pausiert für {minutes:g} min")
        self.rooms.pause(room, minutes)

    async def resume_room(self, room_id: str) -> None:
        room = self.get_room(room_id)
        self._log_room(room, "manual", "Bewegungsmelder wieder freigegeben")
        await self.rooms.async_resume(room)

    def shorten_off_timer(self, room_id: str, light: str) -> None:
        """The light goes off in a few seconds; the rules keep their normal time."""
        room = self.get_room(room_id)
        if self.rooms.shorten_off(room, light):
            self._log_room(room, "manual", f"Timer auf {OFF_SOON_SECONDS:g} s verkürzt")

    async def preview_room_mode(
        self,
        room_id: str,
        raw_settings: dict[str, Any],
        transition: float = 1.0,
        base_part: str | None = None,
    ) -> ExecutionResult:
        """Live-test one room's configured mode lights without switching modes."""
        room = self.get_room(room_id)
        settings = ModeRoomSettings.from_dict(raw_settings)
        if base_part is not None:
            return await self.rooms.async_preview_base(room, settings, base_part)
        settings.items = [ProfileItem.from_dict(i).to_dict() for i in settings.items]
        if settings.on_activate == "scene" and not settings.activate_scene:
            settings.on_activate = "keep"
        return await self.rooms.async_preview_room(room, settings, transition)

    async def test_device_light(self, room_id: str, raw_rule: dict[str, Any]) -> int:
        """Show a Gerätelicht for a few seconds, as it is in the open editor."""
        room = self.get_room(room_id)
        if (rule := DeviceLight.from_dict(raw_rule)) is None:
            raise ValueError("Ungültiges Gerätelicht")
        if not (lamps := await self.rooms.devices.async_test(room, rule)):
            raise ValueError("Bitte zuerst eine Leuchte auswählen")
        return lamps

    # --------------------------------------------------------------- Protokoll
    def _entity_name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return str(state.attributes.get("friendly_name") or "") if state else ""

    def query_log(self, *, room_id: str | None = None, **filters: Any) -> dict[str, Any]:
        """Log entries for the panel, newest first."""
        room = self.config.rooms.get(room_id) if room_id else None
        return self.log.query(
            room_id=room_id,
            room_lights=room.lights if room else (),
            name_of=self._entity_name,
            **filters,
        )

    # --------------------------------------------------------- combined lights
    def _register_combined_light(self, cl: CombinedLight) -> str:
        """Reserve the light in the entity registry and return its real entity_id.

        Rooms refer to the light before its entity exists. Home Assistant alone decides
        which ID it gets, so ask for it instead of guessing.
        """
        return (
            er.async_get(self.hass)
            .async_get_or_create(
                "light",
                DOMAIN,
                f"{DOMAIN}_cct_{cl.id}",
                config_entry=self.entry,
                suggested_object_id=f"iqlight_{cl.id}",
                original_name=cl.name,
            )
            .entity_id
        )

    async def _register_combined_lights(self) -> None:
        """Reserve all lights and repair rooms that still name an ID that never existed.

        Up to v0.43.0 rooms got `light.iqlight_<id>`, while Home Assistant since 2026.4
        created `light.iqlight_iqlight_<id>`.
        """
        ent_reg = er.async_get(self.hass)
        raw = before = self.config.to_dict()
        for cl in self.config.ordered_combined_lights():
            eid = self._register_combined_light(cl)
            guessed = f"light.iqlight_{cl.id}"
            if eid != guessed and ent_reg.async_get(guessed) is None:
                raw = replace_entity_id(raw, guessed, eid)
        if raw != before:
            _LOGGER.info("IQLight hat falsche IDs von Kombi-Leuchten in Räumen berichtigt")
            await self.store.async_save(config=Configuration.from_dict(raw))

    def combined_light_entity_id(self, light_id: str) -> str:
        """Return the HA entity_id for a configured combined CCT light."""
        ent_reg = er.async_get(self.hass)
        if ent_reg is not None and hasattr(ent_reg, "async_get_entity_id"):
            eid = ent_reg.async_get_entity_id("light", DOMAIN, f"{DOMAIN}_cct_{light_id}")
            if eid:
                return eid
        return f"light.iqlight_{light_id}"

    def backing_channel_entities(self) -> set[str]:
        """Return all raw warm/cold channel entity_ids backing combined lights."""
        out: set[str] = set()
        for cl in self.config.combined_lights.values():
            out.add(cl.warm_entity_id)
            out.add(cl.cold_entity_id)
        return out

    def _replace_mode_target_lights(
        self, room_id: str, old: set[str], new: str | None = None
    ) -> None:
        for profile in self.config.profiles.values():
            settings = profile.rooms.get(room_id)
            if settings is not None:
                settings.replace_lights(old, new)

    def _sync_combined_in_rooms(self, cl: CombinedLight, eid: str) -> list[str]:
        updated: list[str] = []
        replaced_anywhere = False
        for room in self.config.rooms.values():
            if cl.warm_entity_id in room.lights or cl.cold_entity_id in room.lights:
                replaced_anywhere = True
                self.rooms.reset_room(room.id)
                room.replace_lights({cl.warm_entity_id, cl.cold_entity_id}, eid)
                self._replace_mode_target_lights(
                    room.id, {cl.warm_entity_id, cl.cold_entity_id}, eid
                )
                updated.append(room.id)
        if not replaced_anywhere and cl.area_id:
            matching_rooms = [
                room for room in self.config.rooms.values() if room.area_id == cl.area_id
            ]
            if len(matching_rooms) == 1 and eid not in matching_rooms[0].lights:
                self.rooms.reset_room(matching_rooms[0].id)
                matching_rooms[0].lights.append(eid)
                updated.append(matching_rooms[0].id)
        return updated

    def _prepare_combined_light(self, raw_light: dict[str, Any]) -> CombinedLight:
        cid = str(raw_light.get("id", "")).strip()
        if not cid or cid not in self.config.combined_lights:
            name = str(raw_light.get("name", "")).strip() or "Kombi-Leuchte"
            cid = cid or new_combined_light_id(name, self.config.combined_lights)
        cl = CombinedLight.from_dict({**raw_light, "id": cid})
        combined_eids = {
            self.combined_light_entity_id(other_id)
            for other_id in self.config.combined_lights
        }
        if cl.warm_entity_id in combined_eids or cl.cold_entity_id in combined_eids:
            raise ValueError("Eine Kombi-Leuchte kann nicht als Kanal verwendet werden")
        return cl

    def sync_combined_entity_area(
        self, cl: CombinedLight, eid: str, *, only_empty: bool = False
    ) -> None:
        """Put the light into its area, unless that area was deleted since."""
        ent_reg = er.async_get(self.hass)
        entry = ent_reg.async_get(eid) if cl.area_id else None
        if (
            entry is None
            or entry.area_id == cl.area_id
            or (only_empty and entry.area_id)
            or ar.async_get(self.hass).async_get_area(cl.area_id) is None
        ):
            return
        ent_reg.async_update_entity(eid, area_id=cl.area_id)

    async def save_combined_light(
        self, raw_light: dict[str, Any], *, replace_in_rooms: bool = True
    ) -> tuple[CombinedLight, str, list[str]]:
        """Create or update a combined CCT light and optionally update matching rooms."""
        cl = self._prepare_combined_light(raw_light)
        self.config.combined_lights[cl.id] = cl
        eid = self._register_combined_light(cl)
        rooms_updated = self._sync_combined_in_rooms(cl, eid) if replace_in_rooms else []
        await self._save_config()
        self.sync_combined_entity_area(cl, eid)
        self._refresh_room_listener()
        self.publish()
        return cl, eid, rooms_updated

    async def adopt_combined_candidates(
        self, candidates: list[dict[str, Any]], *, replace_in_rooms: bool = True
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Create multiple auto-detected combined CCT lights in one atomic save."""
        used = self.backing_channel_entities()
        created: list[dict[str, Any]] = []
        rooms_updated: list[str] = []
        for raw in candidates:
            if not isinstance(raw, dict):
                continue
            warm = str(raw.get("warm_entity_id", "")).strip()
            cold = str(raw.get("cold_entity_id", "")).strip()
            if not warm or not cold or warm in used or cold in used:
                continue
            cl = self._prepare_combined_light(raw)
            self.config.combined_lights[cl.id] = cl
            used.add(cl.warm_entity_id)
            used.add(cl.cold_entity_id)
            eid = self._register_combined_light(cl)
            if replace_in_rooms:
                for rid in self._sync_combined_in_rooms(cl, eid):
                    if rid not in rooms_updated:
                        rooms_updated.append(rid)
            created.append({**cl.to_dict(), "entity_id": eid})
        if created:
            await self._save_config()
            for item in created:
                cl = self.config.combined_lights[item["id"]]
                self.sync_combined_entity_area(cl, item["entity_id"])
            self._refresh_room_listener()
            self.publish()
        return created, rooms_updated

    async def delete_combined_light(self, light_id: str) -> None:
        """Delete a combined CCT light, remove it from rooms. Its entity follows on its own."""
        if light_id not in self.config.combined_lights:
            raise ValueError(f"Kombi-Leuchte nicht gefunden: {light_id}")
        eid = self.combined_light_entity_id(light_id)
        del self.config.combined_lights[light_id]
        for room in self.config.rooms.values():
            if eid in room.lights:
                self.rooms.reset_room(room.id)
                room.replace_lights({eid})
                self._replace_mode_target_lights(room.id, {eid})
        await self._save_config()
        self._refresh_room_listener()
        self.publish()

    # ------------------------------------------------------- light calibration
    def combined_light_for_entity(self, entity_id: str) -> CombinedLight | None:
        """Return the CombinedLight backing `entity_id`, if any."""
        for cl in self.config.combined_lights.values():
            if self.combined_light_entity_id(cl.id) == entity_id:
                return cl
        return None

    async def save_light_calibration(
        self, entity_id: str, cal: LightCalibration
    ) -> dict[str, Any]:
        """Persist the correction of a combined or regular light."""
        eid = str(entity_id or "").strip()
        if entity_domain(eid) != "light":
            raise ValueError(f"Ungültige Licht-Entität: {eid}")
        cl = self.combined_light_for_entity(eid)
        if cl is not None:
            cl.calibration = cal
            self.config.light_calibrations.pop(eid, None)
        elif cal == LightCalibration():
            self.config.light_calibrations.pop(eid, None)
        else:
            self.config.light_calibrations[eid] = cal
        await self._save_config()
        self.publish()
        return cal.to_dict()

    async def preview_calibration(
        self,
        entity_id: str,
        *,
        test_kelvin: int,
        test_brightness_pct: int = 80,
        cal: LightCalibration | None = None,
    ) -> dict[str, Any]:
        """Apply temporary calibration values live without modifying stored config."""
        with self.log.action("manual", text="Licht-Korrektur getestet"):
            return await self._preview_calibration(
                entity_id,
                test_kelvin=test_kelvin,
                test_brightness_pct=test_brightness_pct,
                cal=cal or LightCalibration(),
            )

    async def _preview_calibration(
        self,
        entity_id: str,
        *,
        test_kelvin: int,
        test_brightness_pct: int,
        cal: LightCalibration,
    ) -> dict[str, Any]:
        eid = str(entity_id or "").strip()
        if entity_domain(eid) != "light":
            raise ValueError(f"Ungültige Licht-Entität: {eid}")
        for room in self.config.rooms.values():
            if self.rooms.has_light(room, eid):
                self.rooms.hold_test_light(room, [eid])
        bri_pct = max(1, min(100, int(round(float(test_brightness_pct)))))
        bri_255 = max(1, min(255, int(round(bri_pct * 255 / 100.0))))
        kelvin = max(1500, min(10000, int(round(float(test_kelvin)))))
        cl = self.combined_light_for_entity(eid)
        if cl is not None:
            channels = (cl.warm_entity_id, cl.cold_entity_id)
            if not any(is_available(self.hass.states.get(ch)) for ch in channels):
                raise ValueError(f"Leuchte nicht erreichbar: {cl.name}")
            warm_bri, cold_bri = cct_to_channels(
                bri_255,
                kelvin,
                cl.min_kelvin,
                cl.max_kelvin,
                cal=cal,
                mix_mode=cl.mix_mode,
            )
            # The channels are set directly now. With the saved correction the light
            # itself seems to show something else, and that must not be "corrected".
            self.target_check.release([eid])

            async def _push_ch(ch_eid: str, ch_bri: int) -> None:
                ch_st = self.hass.states.get(ch_eid)
                if ch_st is None or str(ch_st.state) in ("unavailable", "unknown"):
                    return
                if ch_bri > 0:
                    await async_switch(
                        self.hass, "light", "turn_on", {"entity_id": ch_eid, "brightness": ch_bri}
                    )
                else:
                    await async_switch(self.hass, "light", "turn_off", {"entity_id": ch_eid})

            results = await asyncio.gather(
                _push_ch(cl.warm_entity_id, warm_bri),
                _push_ch(cl.cold_entity_id, cold_bri),
                return_exceptions=True,
            )
            for ch_eid, res in zip((cl.warm_entity_id, cl.cold_entity_id), results, strict=True):
                if isinstance(res, Exception):
                    _LOGGER.warning("IQLight Vorschau %s (%s) Fehler: %s", cl.name, ch_eid, res)
            eff_k = max(cl.min_kelvin, min(cl.max_kelvin, kelvin + cal.kelvin_offset))
            eff_pct = cal.lamp_brightness(bri_pct, full=100)
            return {
                "entity_id": eid,
                "warm_bri": warm_bri,
                "cold_bri": cold_bri,
                "effective_kelvin": eff_k,
                "effective_brightness_pct": eff_pct,
            }

        st = self.hass.states.get(eid)
        if st is None or str(st.state) in ("unavailable", "unknown"):
            raise ValueError(f"Leuchte nicht erreichbar: {self._entity_name(eid) or eid}")
        attrs = getattr(st, "attributes", None) or {}
        modes = {str(m).lower() for m in (attrs.get("supported_color_modes") or ())}
        data: dict[str, Any] = {"entity_id": eid}
        eff_bri = cal.lamp_brightness(bri_255)
        if modes != {"onoff"}:
            data["brightness"] = eff_bri
        if self.rooms.supports_kelvin(eid):
            send_k = max(1500, min(10000, kelvin + cal.kelvin_offset))
            lo_k = attrs.get("min_color_temp_kelvin")
            hi_k = attrs.get("max_color_temp_kelvin")
            if lo_k is not None:
                send_k = max(int(lo_k), send_k)
            if hi_k is not None:
                send_k = min(int(hi_k), send_k)
            data["color_temp_kelvin"] = send_k
        await async_switch(self.hass, "light", "turn_on", data)
        return {
            "entity_id": eid,
            "effective_kelvin": data.get("color_temp_kelvin"),
            "effective_brightness_pct": max(1, min(100, int(round(eff_bri * 100 / 255.0)))),
        }

    async def preview_room_kelvin(
        self, room_id: str, *, kelvin: int, brightness_pct: int = 80
    ) -> dict[str, Any]:
        """Set all lights in a room to the same test light using saved calibrations."""
        room = self.get_room(room_id)
        kelvin = max(1500, min(10000, int(kelvin)))
        brightness_pct = max(1, min(100, int(brightness_pct)))
        with self.log.action(
            "manual",
            room_id=room.id,
            room_name=room.name,
            text=f"Testlicht {kelvin} K, {brightness_pct} %",
        ):
            result = await self.rooms.async_test_light(room, brightness_pct, kelvin)
        waiting = self.delivery.pending_for_scope(room.id)
        return {
            "room_id": room.id,
            "applied": result.applied,
            "waiting": [self._entity_name(eid) or eid for eid in waiting],
            "errors": result.errors,
        }
