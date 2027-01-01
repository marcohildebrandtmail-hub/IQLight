"""Event-driven Smart Delivery engine for IQLight.

Replaces blind sleep delays with:
- immediate (0 ms) execution for every device that is already online,
- event-bus waiting for ``unavailable`` devices (delivered the instant they come online);
  ``unknown`` means "reachable, value not known yet" (e.g. a WLED preset select while no
  preset is active) and is switched right away, then verified,
- last-write-wins cancellation (a newer command, off-switch or mode change drops any
  pending delivery so ghost lights cannot happen),
- non-blocking Soll/Ist self-verification after cold boot / power-on,
- gentle ``homeassistant.update_entity`` wake-ups for devices behind freshly powered
  relays or plugs,
- clean TTL expiry so permanently offline devices never hang forever.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field, replace
from typing import Any

from homeassistant.core import HomeAssistant

from .activity_log import (
    Action,
    async_switch,
    current_action,
    follow_up,
    record_failure,
)
from .combined_lights import LightCalibration, calibrate_profile_item
from .engine import apply_item
from .group_members import group_members
from .models import ExecutionResult, ProfileItem

_LOGGER = logging.getLogger(__name__)

PENDING_TTL_SECONDS = 60.0
WAKE_DELAYS_SECONDS = (4.0, 10.0)
VERIFY_DELAYS_SECONDS = (1.5, 3.5)
SCENE_POWER_VERIFY_DELAY = 2.5
# LED controllers behind a Vorschalt-Schalter take up to 11 s to react after power-on.
# HA may show them with their old state meanwhile, so commands get lost unnoticed: keep
# checking them until they surely run.
POWER_BOOT_SECONDS = 15.0
BOOT_VERIFY_DELAY = 3.0
# HA may still report a switch as "on" for this long after it was switched off.
POWER_CUT_SECONDS = 5.0
BRIGHTNESS_TOLERANCE = 8
KELVIN_TOLERANCE = 150

# Scope of the active mode's own items (rooms use their room id as scope).
PROFILE_SCOPE = "profile"

CallLater = Callable[[float, Callable[[], Coroutine[Any, Any, None]]], Callable[[], None]]
AsyncStateCallback = Callable[[str, Any, Any], Coroutine[Any, Any, None]]
TrackStateFn = Callable[[list[str], AsyncStateCallback], Callable[[], None]]
NoteListener = Callable[[str, str], None]


def is_available(state_obj: Any) -> bool:
    """True when HA can reach the entity right now.

    ``unknown`` counts as reachable: WLED preset selects stay ``unknown`` for as long as
    no preset is active, so waiting for another state would never send the preset.
    """
    return state_obj is not None and str(state_obj.state) != "unavailable"


def needs_verify(state_obj: Any) -> bool:
    """True if a command sent now should be checked: HA does not know the state yet."""
    return state_obj is not None and str(state_obj.state) == "unknown"


def _friendly_name(hass: HomeAssistant, entity_id: str) -> str:
    st = hass.states.get(entity_id)
    if st is not None:
        attrs = getattr(st, "attributes", None) or {}
        name = attrs.get("friendly_name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    return entity_id


def _item_matches_state(item: ProfileItem, state_obj: Any) -> bool:
    """True if the entity's live state matches the desired ProfileItem."""
    if not is_available(state_obj) or needs_verify(state_obj):
        return False
    dom = item.domain
    st = str(state_obj.state)
    attrs = getattr(state_obj, "attributes", None) or {}
    if dom == "switch":
        return st == item.state
    if dom in ("select", "input_select"):
        return not item.option or st == item.option
    if dom == "light":
        if item.state == "off":
            return st == "off"
        if st != "on":
            return False
        if item.brightness is not None and attrs.get("brightness") is not None:
            try:
                cur_bri = int(round(float(attrs["brightness"])))
            except (TypeError, ValueError):
                return False
            if abs(cur_bri - item.brightness) > BRIGHTNESS_TOLERANCE:
                return False
        if item.color_temp_kelvin is not None and attrs.get("color_temp_kelvin") is not None:
            try:
                cur_kelvin = int(round(float(attrs["color_temp_kelvin"])))
                # The lamp cannot show more than its own range, e.g. 2700 K instead of 2200 K.
                want = max(item.color_temp_kelvin, attrs.get("min_color_temp_kelvin") or 0)
                want = min(want, attrs.get("max_color_temp_kelvin") or want)
            except (TypeError, ValueError):
                return False
            if abs(cur_kelvin - want) > KELVIN_TOLERANCE:
                return False
        if item.effect is not None and attrs.get("effect") is not None:
            if str(attrs["effect"]) != item.effect:
                return False
        return True
    return True


@dataclass
class _ScopeDelivery:
    generation: int
    started_at: float
    transition: float = 1.0
    pending_items: dict[str, ProfileItem] = field(default_factory=dict)
    verify_items: dict[str, tuple[ProfileItem, int]] = field(default_factory=dict)
    # Scenes to repeat, each with its lamps that were unreachable.
    pending_scenes: dict[str, set[str]] = field(default_factory=dict)
    # Scenes to repeat if no light reacts to them, because their lamps were still booting.
    scene_checks: set[str] = field(default_factory=set)
    boot_until: float = 0.0  # lamps behind a fresh power-on may start up until then
    timers: list[Callable[[], None]] = field(default_factory=list)
    unsub: Callable[[], None] | None = None
    # deliver_items() is still switching: entities a newer command took over meanwhile.
    dispatching: bool = False
    superseded: set[str] = field(default_factory=set)
    # Late commands on their way: a newer command for the lamp removes its entry.
    late: dict[str, object] = field(default_factory=dict)
    # What caused this delivery, so late retries are logged with the same trigger.
    origin: Action | None = None

    @property
    def waiting(self) -> set[str]:
        """Everything this scope waits for to come online."""
        return set(self.pending_items).union(*self.pending_scenes.values())

    def has_pending(self) -> bool:
        return bool(self.waiting)

    def has_work(self) -> bool:
        return self.has_pending() or bool(self.verify_items or self.scene_checks)


class SmartDelivery:
    """Coordinates immediate execution, event-driven retries and self-verification."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        now: Callable[[], float] = time.time,
        call_later: CallLater,
        track_state: TrackStateFn | None = None,
        on_change: Callable[[], None] | None = None,
        on_note: NoteListener | None = None,
        get_calibrations: Callable[[], dict[str, LightCalibration]] | None = None,
    ) -> None:
        self.hass = hass
        self._now = now
        self._call_later = call_later
        self._track_state = track_state
        self._on_change = on_change or (lambda: None)
        self._get_calibrations = get_calibrations or (lambda: {})
        self._note_listeners: list[NoteListener] = []
        if on_note is not None:
            self._note_listeners.append(on_note)
        self._scopes: dict[str, _ScopeDelivery] = {}
        self._gen = 0
        # When a power switch went on / off, and when a waited-on lamp came online.
        self._powered_at: dict[str, float] = {}
        self._cut_at: dict[str, float] = {}
        self._online_at: dict[str, float] = {}

    def beside(self, hass: HomeAssistant) -> SmartDelivery:
        """A second one for the same lamps, with `hass` as its view of them."""
        other = SmartDelivery(
            hass,
            now=self._now,
            call_later=self._call_later,
            track_state=self._track_state,
            on_change=self._on_change,
            get_calibrations=self._get_calibrations,
        )
        # Both have to know when a power switch in front of the lamps went on or off.
        other._powered_at, other._cut_at = self._powered_at, self._cut_at
        other._online_at = self._online_at
        return other

    def add_note_listener(self, listener: NoteListener) -> None:
        if listener not in self._note_listeners:
            self._note_listeners.append(listener)

    def _apply_calibration(self, item: ProfileItem) -> ProfileItem:
        """Apply per-light calibration unless the entity is an IQLight combined light."""
        if item.domain != "light" or item.state != "on":
            return item
        calibrations = self._get_calibrations()
        if not calibrations:
            return item
        cal = calibrations.get(item.entity_id)
        if cal is None or cal.is_identity():
            return item
        st = self.hass.states.get(item.entity_id)
        attrs = getattr(st, "attributes", None) or {}
        if "iqlight_combined_id" in attrs:
            return item
        return calibrate_profile_item(item, cal, attrs.get("supported_color_modes") or ())

    def calibrated(self, item: ProfileItem) -> ProfileItem:
        """The values that are really sent to the light for `item`."""
        return self._apply_calibration(item)

    def _emit_note(self, scope: str, text: str) -> None:
        _LOGGER.debug("IQLight SmartDelivery [%s]: %s", scope, text)
        if (action := current_action()) is not None:
            action.note(text)
        for listener in list(self._note_listeners):
            try:
                listener(scope, text)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("IQLight delivery note listener error: %s", err)

    def _next_gen(self) -> int:
        self._gen += 1
        return self._gen

    def _dispose_scope(self, sc: _ScopeDelivery) -> None:
        for cancel in sc.timers:
            try:
                cancel()
            except Exception:  # noqa: BLE001
                pass
        sc.timers.clear()
        if sc.unsub is not None:
            try:
                sc.unsub()
            except Exception:  # noqa: BLE001
                pass
            sc.unsub = None

    def _schedule(
        self,
        sc: _ScopeDelivery,
        delay: float,
        factory: Callable[[], Coroutine[Any, Any, None]],
    ) -> None:
        cancel = self._call_later(delay, factory)
        sc.timers.append(cancel)

    def _refresh_watch(self, scope: str, sc: _ScopeDelivery) -> None:
        if sc.unsub is not None:
            try:
                sc.unsub()
            except Exception:  # noqa: BLE001
                pass
            sc.unsub = None
        if self._track_state is None:
            return
        watch = sorted(sc.waiting)
        if not watch:
            return
        gen = sc.generation

        async def _cb(entity_id: str, old: Any, new: Any) -> None:
            cur = self._scopes.get(scope)
            if cur is None or cur.generation != gen:
                return
            await self.async_handle_state_change(entity_id, old, new)

        sc.unsub = self._track_state(watch, _cb)

    def _cleanup_if_idle(self, scope: str, sc: _ScopeDelivery) -> None:
        if not sc.has_work():
            self._dispose_scope(sc)
            if self._scopes.get(scope) is sc:
                self._scopes.pop(scope, None)
            self._on_change()

    def _arm_pending_timers(self, scope: str, sc: _ScopeDelivery) -> None:
        gen = sc.generation
        for delay in WAKE_DELAYS_SECONDS:
            self._schedule(sc, delay, lambda g=gen: self._run_wake(scope, g))
        self._schedule(sc, PENDING_TTL_SECONDS, lambda g=gen: self._run_expire(scope, g))

    def _ensure_scope(
        self, scope: str, *, transition: float, cancel_existing: bool
    ) -> _ScopeDelivery:
        if cancel_existing:
            self.cancel_scope(scope, notify=False)
        existing = self._scopes.get(scope)
        if existing is not None:
            existing.origin = current_action() or existing.origin
            return existing
        sc = _ScopeDelivery(
            generation=self._next_gen(),
            started_at=self._now(),
            transition=transition,
            origin=current_action(),
        )
        self._scopes[scope] = sc
        return sc

    # -------------------------------------------------------------- public API
    def cancel_scope(self, scope: str, *, notify: bool = True) -> None:
        """Cancel all pending deliveries, wake-ups and verifications for `scope`."""
        sc = self._scopes.pop(scope, None)
        if sc is None:
            return
        sc.generation = -1
        self._dispose_scope(sc)
        if notify:
            self._on_change()

    def cancel_items(self, scope: str, entities: list[str]) -> None:
        """Supersede part of a pending room action without losing unrelated lights."""
        sc = self._scopes.get(scope)
        if sc is None:
            return
        # A pending scene cannot be replayed for just the remaining lights.
        sc.pending_scenes.clear()
        sc.scene_checks.clear()
        entities = [*entities, *(m for eid in entities for m in self.members(eid))]
        for eid in entities:
            sc.pending_items.pop(eid, None)
            sc.verify_items.pop(eid, None)
            sc.late.pop(eid, None)
        if sc.dispatching:
            sc.superseded.update(entities)
        elif sc.has_work():
            self._refresh_watch(scope, sc)
        else:
            self.cancel_scope(scope, notify=False)

    def drop(self, entities: list[str]) -> None:
        """Whatever still waits for these lamps is out of date."""
        for scope in list(self._scopes):
            self.cancel_items(scope, entities)

    def cancel_all(self) -> None:
        """Cancel all pending deliveries across every scope."""
        had_any = bool(self._scopes)
        for scope in list(self._scopes):
            self.cancel_scope(scope, notify=False)
        if had_any:
            self._on_change()

    def stop(self) -> None:
        """Stop all active watchers and timers on unload/shutdown."""
        self.cancel_all()

    def pending_for_scope(self, scope: str) -> list[str]:
        """Return sorted entity IDs currently waiting to come online in `scope`."""
        sc = self._scopes.get(scope)
        if sc is None:
            return []
        return sorted(sc.waiting)

    def takes_care_of(self, scope: str) -> set[str]:
        """The entities that wait for a command of `scope`, or have got it a moment late."""
        sc = self._scopes.get(scope)
        return {*sc.waiting, *sc.late, *sc.verify_items} if sc is not None else set()

    async def turn_on_power_switches(
        self,
        power_switches: list[str],
        *,
        skip: set[str] | None = None,
    ) -> tuple[int, list[str], bool]:
        """Immediately turn ON upstream power switches without sleeping.

        The last value tells whether the lamps behind them may still be booting, also
        when the power came on a moment ago already (Vorwärmen, by hand).
        """
        switches = [eid for eid in power_switches if not skip or eid not in skip]
        off_switches = [
            eid
            for eid in switches
            if not self._is_on(eid) or self._recent(self._cut_at, eid, POWER_CUT_SECONDS)
        ]
        if not off_switches:
            return 0, [], any(
                self._recent(self._powered_at, eid, POWER_BOOT_SECONDS) for eid in switches
            )
        try:
            await async_switch(self.hass, "switch", "turn_on", {"entity_id": off_switches})
        except Exception as err:  # noqa: BLE001
            return 0, [f"switch.turn_on: {err}"], False
        for eid in off_switches:
            self.mark_powered(eid)
        return len(off_switches), [], True

    def _is_on(self, entity_id: str) -> bool:
        return str(getattr(self.hass.states.get(entity_id), "state", "")) == "on"

    def _recent(self, times: dict[str, float], entity_id: str, seconds: float) -> bool:
        at = times.get(entity_id)
        return at is not None and self._now() - at < seconds

    def mark_powered(self, power_switch: str) -> None:
        """This switch just came on: the lamps behind it need a few seconds."""
        self._powered_at[power_switch] = self._now()
        self._cut_at.pop(power_switch, None)

    async def turn_off_power_switch(self, power_switch: str) -> str | None:
        """Cut the power of the lamps behind `power_switch`. Returns an error or None."""
        # Light wanted right now must switch it on again, whatever HA still reports.
        self._cut_at[power_switch] = self._now()
        self._powered_at.pop(power_switch, None)
        try:
            await async_switch(self.hass, "switch", "turn_off", {"entity_id": [power_switch]})
            return None
        except Exception as err:  # noqa: BLE001
            self._cut_at.pop(power_switch, None)
            return f"switch.turn_off: {err}"

    def members(self, light: str) -> list[str]:
        """Single lamps of a light group (empty for a lamp)."""
        if not light.startswith("light."):
            return []
        return [
            eid
            for eid in group_members(self.hass.states.get(light))
            if eid.startswith("light.") and self.hass.states.get(eid) is not None
        ]

    def after_power_on(
        self, item: ProfileItem, targeted: set[str]
    ) -> tuple[list[ProfileItem], list[ProfileItem]]:
        """(waiting, to check) after `item` was sent while its lamps may still be booting.

        A light group is reachable as soon as one lamp is and skips the others, so each
        lamp is followed up on its own. `targeted` lamps have their own command.
        """
        members = self.members(item.entity_id) if item.state == "on" else []
        if not members:
            return [], [item]
        items = [replace(item, entity_id=eid) for eid in members if eid not in targeted]
        waiting = [i for i in items if not is_available(self.hass.states.get(i.entity_id))]
        return waiting, [i for i in items if i not in waiting]

    def _mark_booting(self, sc: _ScopeDelivery, booting: bool) -> None:
        if booting:
            sc.boot_until = self._now() + POWER_BOOT_SECONDS

    def queue_room_items(
        self,
        scope: str,
        offline_items: list[ProfileItem],
        *,
        verify_items: list[ProfileItem] | None = None,
        power_switched_on: bool = False,
        transition: float = 0.0,
    ) -> None:
        """Track offline items for event-driven delivery and optional Soll/Ist verify."""
        v_items = verify_items or []
        if not offline_items and not v_items:
            return
        sc = self._ensure_scope(scope, transition=transition, cancel_existing=False)
        self._mark_booting(sc, power_switched_on)
        for item in offline_items:
            sc.pending_items[item.entity_id] = item
        for item in v_items:
            sc.verify_items[item.entity_id] = (item, 0)
        if offline_items:
            names = ", ".join(_friendly_name(self.hass, i.entity_id) for i in offline_items)
            self._emit_note(scope, f"Warte auf Gerät ({names})…")
            self._refresh_watch(scope, sc)
            self._arm_pending_timers(scope, sc)
        if v_items:
            gen = sc.generation
            self._schedule(
                sc, VERIFY_DELAYS_SECONDS[0], lambda g=gen: self._run_verify(scope, g, 0)
            )
        self._on_change()

    async def deliver_items(
        self,
        scope: str,
        items: list[ProfileItem],
        *,
        power_switches: list[str] | None = None,
        transition: float = 1.0,
        cancel_existing: bool = True,
    ) -> ExecutionResult:
        """Apply all online items immediately and wait event-driven for offline ones."""
        result = ExecutionResult(profile_id=scope)
        if cancel_existing:
            self.cancel_scope(scope, notify=False)
        if not items and not power_switches:
            self._on_change()
            return result

        sc = self._ensure_scope(scope, transition=transition, cancel_existing=False)
        sc.superseded.clear()
        sc.dispatching = True
        try:
            self._mark_booting(
                sc,
                await self._dispatch_items(
                    scope, sc, items, power_switches, transition, result
                ),
            )
        finally:
            sc.dispatching = False
        if self._scopes.get(scope) is not sc:
            return result  # a newer command took over this scope meanwhile

        if sc.pending_items:
            names = ", ".join(_friendly_name(self.hass, eid) for eid in sc.pending_items)
            self._emit_note(scope, f"Warte auf Gerät ({names})…")
            self._refresh_watch(scope, sc)
            self._arm_pending_timers(scope, sc)
        if sc.verify_items:
            gen = sc.generation
            self._schedule(
                sc, VERIFY_DELAYS_SECONDS[0], lambda g=gen: self._run_verify(scope, g, 0)
            )
        self._cleanup_if_idle(scope, sc)
        self._on_change()
        return result

    async def _dispatch_items(
        self,
        scope: str,
        sc: _ScopeDelivery,
        items: list[ProfileItem],
        power_switches: list[str] | None,
        transition: float,
        result: ExecutionResult,
    ) -> bool:
        """Switch everything that is online now, queue the rest. True if power came on."""
        # Stage 1 (0 ms, no sleep): upstream power switches & explicit switch-on items.
        item_ids = {i.entity_id for i in items}
        power_switched_on = False
        if power_switches:
            sw_applied, sw_errors, did_turn_on = await self.turn_on_power_switches(
                power_switches, skip=item_ids
            )
            result.applied += sw_applied
            result.errors.extend(sw_errors)
            power_switched_on = power_switched_on or did_turn_on

        switches_on = [i for i in items if i.domain == "switch" and i.state == "on"]
        switches_off = [i for i in items if i.domain == "switch" and i.state != "on"]
        scenes = [i for i in items if i.domain == "scene"]
        selects = [i for i in items if i.domain in ("select", "input_select")]
        lights = [i for i in items if i.domain == "light"]

        async def _dispatch_batch(batch: list[ProfileItem]) -> None:
            if not batch or self._scopes.get(scope) is not sc:
                return  # nothing to do, or a newer command took over this scope
            to_run: list[ProfileItem] = []
            unsure: set[str] = set()
            for item in batch:
                if item.entity_id in sc.superseded:
                    result.skipped += 1
                    continue
                if item.domain == "scene":
                    to_run.append(item)
                    continue
                st = self.hass.states.get(item.entity_id)
                if st is None:
                    record_failure(item.entity_id, "nicht gefunden")
                    result.errors.append(f"Entität nicht gefunden: {item.entity_id}")
                    continue
                if not is_available(st):
                    if item.state == "off":
                        result.skipped += 1
                    else:
                        sc.pending_items[item.entity_id] = item
                    continue
                if needs_verify(st):
                    unsure.add(item.entity_id)
                to_run.append(item)

            if not to_run:
                return
            outcomes = await asyncio.gather(
                *(
                    apply_item(self.hass, self._apply_calibration(item), transition)
                    for item in to_run
                ),
                return_exceptions=False,
            )
            for item, (applied, err) in zip(to_run, outcomes, strict=True):
                if (
                    # A lamp that is still booting often answers with an error.
                    (applied or (err and power_switched_on))
                    and item.entity_id not in sc.superseded
                    and (power_switched_on or item.entity_id in unsure)
                    and item.domain in ("light", "select", "input_select", "switch")
                    and item.state != "off"
                ):
                    waiting, check = (
                        self.after_power_on(item, item_ids)
                        if power_switched_on
                        else ([], [item])
                    )
                    sc.pending_items.update((i.entity_id, i) for i in waiting)
                    sc.verify_items.update((i.entity_id, (i, 0)) for i in check)
                if applied:
                    result.applied += 1
                elif err:
                    result.errors.append(err)
                else:
                    result.skipped += 1

        # Track whether any explicit switch-on flipped a switch from non-on.
        for item in switches_on:
            st = self.hass.states.get(item.entity_id)
            if st is not None and is_available(st) and str(st.state) != "on":
                power_switched_on = True

        # Stage 2 (0 ms): execute all currently online items in deterministic order.
        for batch in (switches_on, scenes, selects, lights, switches_off):
            await _dispatch_batch(batch)
        return power_switched_on

    async def deliver_scene(
        self,
        scope: str,
        scene_id: str,
        *,
        watch_candidates: list[str] | None = None,
        power_switches: list[str] | None = None,
        cancel_existing: bool = True,
        accompanying_relays: list[str] | None = None,
    ) -> ExecutionResult:
        """Fire a scene now. Outside mode activation, recover offline scenes as before."""
        result = ExecutionResult(profile_id=scope)
        if cancel_existing:
            self.cancel_scope(scope, notify=False)
        sc = self._ensure_scope(scope, transition=0.0, cancel_existing=False)

        power_switched_on = False
        if power_switches:
            sw_applied, sw_errors, did_turn_on = await self.turn_on_power_switches(power_switches)
            result.applied += sw_applied
            result.errors.extend(sw_errors)
            power_switched_on = did_turn_on

        scene_state = self.hass.states.get(scene_id)
        members = group_members(scene_state)
        relays = [eid for eid in accompanying_relays or [] if eid not in members]
        for eid in relays:
            item = ProfileItem(entity_id=eid, state="on")
            state = self.hass.states.get(eid)
            if state is not None and not is_available(state):
                sc.pending_items[eid] = item
                continue
            applied, err = await apply_item(self.hass, item, 0.0)
            if applied:
                result.applied += 1
            if err:
                result.errors.append(err)

        try:
            await async_switch(self.hass, "scene", "turn_on", {"entity_id": scene_id})
            result.applied += 1
        except Exception as err:  # noqa: BLE001
            result.errors.append(f"scene.turn_on: {err}")
            if self._scopes.get(scope) is sc:
                self.cancel_scope(scope)
            return result
        if self._scopes.get(scope) is not sc:
            return result  # a newer command took over while the scene was running

        # A mode's scene does not expose per-lamp targets. Replaying it could
        # overwrite lamps that already followed it or have since been changed.
        action = current_action()
        candidates: list[str] = []
        if action is None or action.source != "mode":
            lamps = [eid for eid in watch_candidates or [] if eid not in relays]
            if power_switched_on:
                lamps += [member for eid in lamps for member in self.members(eid)]
            candidates = list(dict.fromkeys(
                lamps + [eid for eid in members if isinstance(eid, str)]
            ))
        offline = [
            eid
            for eid in candidates
            if (st := self.hass.states.get(eid)) is not None and not is_available(st)
        ]

        self._mark_booting(sc, power_switched_on)
        if offline:
            sc.pending_scenes[scene_id] = set(offline)
            names = ", ".join(_friendly_name(self.hass, eid) for eid in offline)
            self._emit_note(scope, f"Warte auf Gerät ({names})…")
        elif power_switched_on and candidates:
            gen = sc.generation
            sc.scene_checks.add(scene_id)
            self._schedule(
                sc,
                SCENE_POWER_VERIFY_DELAY,
                lambda g=gen: self._run_scene_power_verify(
                    scope, g, scene_id, list(candidates)
                ),
            )

        if sc.has_pending():
            self._refresh_watch(scope, sc)
            self._arm_pending_timers(scope, sc)
        self._cleanup_if_idle(scope, sc)
        self._on_change()
        return result

    # ------------------------------------------------------------ event & timers
    async def async_handle_state_change(self, entity_id: str, old: Any, new: Any) -> None:
        """Deliver queued commands the instant a waited-on device comes online."""
        if not is_available(new):
            return
        if old is not None and not is_available(old):
            self._online_at[entity_id] = self._now()
        for scope in list(self._scopes):
            sc = self._scopes.get(scope)
            if sc is not None:
                with follow_up(sc.origin):
                    await self._deliver_late(scope, sc, entity_id)

    async def _deliver_late(self, scope: str, sc: _ScopeDelivery, entity_id: str) -> None:
        gen = sc.generation
        changed = False

        if entity_id in sc.pending_items:
            item = sc.pending_items.pop(entity_id)
            name = _friendly_name(self.hass, entity_id)
            cal_item = self._apply_calibration(item)
            # A lamp that has to stay off is only switched if it came back lit.
            dark = item.state == "off" and not self._is_on(entity_id)
            token = sc.late[entity_id] = object()
            applied, err = (
                (True, None) if dark else await apply_item(self.hass, cal_item, sc.transition)
            )
            if self._scopes.get(scope) is not sc or sc.generation != gen:
                return
            if sc.late.get(entity_id) is not token:
                return  # switched by a newer command meanwhile: do not check the old one
            del sc.late[entity_id]
            elapsed = max(0.0, self._now() - sc.started_at)
            if applied and not dark:
                self._emit_note(scope, f"Nachgeliefert ({elapsed:.1f} s): {name}")
            elif err:
                self._emit_note(scope, f"Nachlieferung fehlgeschlagen ({name}): {err}")
            if err and needs_verify(self.hass.states.get(entity_id)):
                # Still booting: try again with its first real state.
                sc.pending_items[entity_id] = item
            elif applied or err:
                sc.verify_items[entity_id] = (item, 0)
                self._schedule(
                    sc,
                    VERIFY_DELAYS_SECONDS[0],
                    lambda s=scope, g=gen: self._run_verify(s, g, 0),
                )
            changed = True

        for scene_id, watch in list(sc.pending_scenes.items()):
            if entity_id not in watch:
                continue
            watch.discard(entity_id)
            try:
                await async_switch(self.hass, "scene", "turn_on", {"entity_id": scene_id})
                if self._scopes.get(scope) is not sc or sc.generation != gen:
                    return
                elapsed = max(0.0, self._now() - sc.started_at)
                name = _friendly_name(self.hass, entity_id)
                self._emit_note(scope, f"Nachgeliefert ({elapsed:.1f} s): {name}")
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Szene %s ließ sich nicht nachliefern", scene_id)
            if not watch:
                sc.pending_scenes.pop(scene_id, None)
            changed = True

        if changed:
            self._refresh_watch(scope, sc)
            self._cleanup_if_idle(scope, sc)
            self._on_change()

    async def _run_verify(self, scope: str, generation: int, retry_idx: int) -> None:
        sc = self._scopes.get(scope)
        if sc is None or sc.generation != generation:
            return
        with follow_up(sc.origin):
            await self._verify(scope, sc, generation, retry_idx)

    async def _verify(
        self, scope: str, sc: _ScopeDelivery, generation: int, retry_idx: int
    ) -> None:
        targets = [
            (eid, item)
            for eid, (item, idx) in list(sc.verify_items.items())
            if idx == retry_idx
        ]
        if not targets:
            return

        need_next = False
        watch_changed = False
        for eid, item in targets:
            if eid not in sc.verify_items:
                continue
            st = self.hass.states.get(eid)
            cal_item = self._apply_calibration(item)
            booting = self._now() < sc.boot_until and not self._recent(
                self._online_at, eid, 2 * POWER_BOOT_SECONDS
            )
            if _item_matches_state(cal_item, st):
                if booting:
                    # Perhaps only what HA expects: the lamp may still start up and
                    # come back with its own power-on state.
                    sc.verify_items[eid] = (item, retry_idx + 1)
                    need_next = True
                else:
                    sc.verify_items.pop(eid, None)
                continue
            if st is not None and not is_available(st):
                # Device dropped offline right after power-on: wait for event instead.
                sc.verify_items.pop(eid, None)
                sc.pending_items[eid] = item
                watch_changed = True
                continue
            applied, _err = await apply_item(self.hass, cal_item, sc.transition)
            if self._scopes.get(scope) is not sc or sc.generation != generation:
                return
            if eid not in sc.verify_items:
                continue
            if applied:
                name = _friendly_name(self.hass, eid)
                self._emit_note(scope, f"Soll-Zustand nachgezogen: {name}")
            if booting or retry_idx + 1 < len(VERIFY_DELAYS_SECONDS):
                sc.verify_items[eid] = (item, retry_idx + 1)
                need_next = True
            else:
                sc.verify_items.pop(eid, None)

        if watch_changed:
            self._refresh_watch(scope, sc)
            self._arm_pending_timers(scope, sc)
        if need_next:
            next_idx = retry_idx + 1
            self._schedule(
                sc,
                (
                    VERIFY_DELAYS_SECONDS[next_idx]
                    if next_idx < len(VERIFY_DELAYS_SECONDS)
                    else BOOT_VERIFY_DELAY
                ),
                lambda g=generation, i=next_idx: self._run_verify(scope, g, i),
            )
        self._cleanup_if_idle(scope, sc)

    async def _run_scene_power_verify(
        self, scope: str, generation: int, scene_id: str, candidates: list[str]
    ) -> None:
        sc = self._scopes.get(scope)
        if sc is None or sc.generation != generation or scene_id not in sc.scene_checks:
            return
        lamps = [eid for eid in candidates if eid.startswith("light.")]
        off = [eid for eid in lamps if not self._is_on(eid)]
        booting = self._now() < sc.boot_until
        if off and booting:
            self._schedule(
                sc,
                BOOT_VERIFY_DELAY,
                lambda: self._run_scene_power_verify(scope, generation, scene_id, candidates),
            )
        else:
            sc.scene_checks.discard(scene_id)
        # While booting only a completely dark room is a clear sign. In the end a single
        # dark lamp is enough: it may just have missed the scene.
        if off and (len(off) == len(lamps) or not booting):
            try:
                with follow_up(sc.origin) as action:
                    if action is not None:
                        action.note("Szene nachgezogen (nach Vorschalt-Schalter)")
                    await async_switch(
                        self.hass, "scene", "turn_on", {"entity_id": scene_id}
                    )
                if self._scopes.get(scope) is sc and sc.generation == generation:
                    self._emit_note(scope, "Szene nachgezogen (nach Vorschalt-Schalter)")
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Szene %s ließ sich nicht nachziehen", scene_id)
        self._cleanup_if_idle(scope, sc)

    async def _run_wake(self, scope: str, generation: int) -> None:
        sc = self._scopes.get(scope)
        if sc is None or sc.generation != generation:
            return
        still_offline = [
            eid
            for eid in sorted(sc.waiting)
            if (st := self.hass.states.get(eid)) is not None and not is_available(st)
        ]
        if not still_offline:
            return
        try:
            await self.hass.services.async_call(
                "homeassistant",
                "update_entity",
                {"entity_id": still_offline},
                blocking=False,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("IQLight update_entity fehlgeschlagen: %s", err)

    async def _run_expire(self, scope: str, generation: int) -> None:
        sc = self._scopes.get(scope)
        if sc is None or sc.generation != generation:
            return
        remaining = sorted(sc.waiting)
        if remaining:
            names = ", ".join(_friendly_name(self.hass, eid) for eid in remaining)
            with follow_up(sc.origin):
                self._emit_note(scope, f"Nicht erreichbar (übersprungen): {names}")
                for eid in remaining:
                    record_failure(eid, "nicht erreichbar")
        self.cancel_scope(scope)
