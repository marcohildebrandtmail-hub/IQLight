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
from dataclasses import dataclass, field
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
from .models import ExecutionResult, ProfileItem

_LOGGER = logging.getLogger(__name__)

PENDING_TTL_SECONDS = 60.0
WAKE_DELAYS_SECONDS = (4.0, 10.0)
VERIFY_DELAYS_SECONDS = (1.5, 3.5)
SCENE_POWER_VERIFY_DELAY = 2.5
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
            except (TypeError, ValueError):
                return False
            if abs(cur_kelvin - item.color_temp_kelvin) > KELVIN_TOLERANCE:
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
    power_switched_on: bool = False
    pending_items: dict[str, ProfileItem] = field(default_factory=dict)
    verify_items: dict[str, tuple[ProfileItem, int]] = field(default_factory=dict)
    pending_scene: str | None = None
    scene_watch: set[str] = field(default_factory=set)
    timers: list[Callable[[], None]] = field(default_factory=list)
    unsub: Callable[[], None] | None = None
    # deliver_items() is still switching: entities a newer command took over meanwhile.
    dispatching: bool = False
    superseded: set[str] = field(default_factory=set)
    # What caused this delivery, so late retries are logged with the same trigger.
    origin: Action | None = None

    def has_pending(self) -> bool:
        return bool(self.pending_items or (self.pending_scene and self.scene_watch))

    def has_work(self) -> bool:
        return self.has_pending() or bool(self.verify_items)


class SmartDelivery:
    """Coordinates immediate execution, event-driven retries and self-verification."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        now: Callable[[], float] = time.time,
        call_later: CallLater | None = None,
        track_state: TrackStateFn | None = None,
        on_change: Callable[[], None] | None = None,
        on_note: NoteListener | None = None,
        get_calibrations: Callable[[], dict[str, LightCalibration]] | None = None,
    ) -> None:
        self.hass = hass
        self._now = now
        self._call_later = call_later or self._default_call_later
        self._track_state = track_state
        self._on_change = on_change or (lambda: None)
        self._get_calibrations = get_calibrations or (lambda: {})
        self._note_listeners: list[NoteListener] = []
        if on_note is not None:
            self._note_listeners.append(on_note)
        self._scopes: dict[str, _ScopeDelivery] = {}
        self._gen = 0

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
        return calibrate_profile_item(item, cal)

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

    def _default_call_later(
        self, delay: float, factory: Callable[[], Coroutine[Any, Any, None]]
    ) -> Callable[[], None]:
        handle = self.hass.loop.call_later(delay, lambda: self.hass.async_create_task(factory()))
        return handle.cancel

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
        watch = sorted(set(sc.pending_items.keys()) | set(sc.scene_watch))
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
        sc.pending_scene = None
        sc.scene_watch.clear()
        for eid in entities:
            sc.pending_items.pop(eid, None)
            sc.verify_items.pop(eid, None)
        if sc.dispatching:
            sc.superseded.update(entities)
        elif sc.has_work():
            self._refresh_watch(scope, sc)
        else:
            self.cancel_scope(scope, notify=False)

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
        out = set(sc.pending_items.keys())
        if sc.pending_scene:
            out.update(sc.scene_watch)
        return sorted(out)

    async def turn_on_power_switches(
        self,
        power_switches: list[str],
        *,
        skip: set[str] | None = None,
    ) -> tuple[int, list[str], bool]:
        """Immediately turn ON upstream power switches without sleeping."""
        off_switches = [
            eid
            for eid in power_switches
            if (not skip or eid not in skip)
            and str(getattr(self.hass.states.get(eid), "state", "")) != "on"
        ]
        if not off_switches:
            return 0, [], False
        try:
            await async_switch(self.hass, "switch", "turn_on", {"entity_id": off_switches})
            return len(off_switches), [], True
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("IQLight switch.turn_on fehlgeschlagen: %s", err)
            return 0, [f"switch.turn_on: {err}"], False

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
        sc.power_switched_on = sc.power_switched_on or power_switched_on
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
            sc.power_switched_on = await self._dispatch_items(
                scope, sc, items, power_switches, transition, result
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
                if applied:
                    result.applied += 1
                    if (
                        item.entity_id not in sc.superseded
                        and (power_switched_on or item.entity_id in unsure)
                        and item.domain in ("light", "select", "input_select", "switch")
                        and item.state != "off"
                    ):
                        sc.verify_items[item.entity_id] = (item, 0)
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
        """Fire a scene immediately (0 ms) and re-apply if offline devices appear."""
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
        scene_attrs = getattr(scene_state, "attributes", None) or {}
        members = scene_attrs.get("entity_id")
        members = members if isinstance(members, (list, tuple)) else ()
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
            _LOGGER.warning("IQLight scene.turn_on %s fehlgeschlagen: %s", scene_id, err)
            result.errors.append(f"scene.turn_on: {err}")
            if self._scopes.get(scope) is sc:
                self.cancel_scope(scope)
            return result
        if self._scopes.get(scope) is not sc:
            return result  # a newer command took over while the scene was running

        # Collect candidate entities that belong to this scene/room.
        candidates = list(dict.fromkeys(
            [eid for eid in watch_candidates or [] if eid not in relays]
            + [eid for eid in members if isinstance(eid, str)]
        ))

        offline = [
            eid
            for eid in candidates
            if (st := self.hass.states.get(eid)) is not None and not is_available(st)
        ]

        sc.power_switched_on = power_switched_on
        if offline:
            sc.pending_scene = scene_id
            sc.scene_watch = set(offline)
            names = ", ".join(_friendly_name(self.hass, eid) for eid in offline)
            self._emit_note(scope, f"Warte auf Gerät ({names})…")
        elif power_switched_on and candidates:
            gen = sc.generation
            sc.pending_scene = scene_id
            self._schedule(
                sc,
                SCENE_POWER_VERIFY_DELAY,
                lambda g=gen: self._run_scene_power_verify(scope, g, list(candidates)),
            )

        if sc.has_pending():
            self._refresh_watch(scope, sc)
            self._arm_pending_timers(scope, sc)
        self._cleanup_if_idle_keeping_timers(scope, sc, keep=bool(power_switched_on and candidates))
        self._on_change()
        return result

    def _cleanup_if_idle_keeping_timers(
        self, scope: str, sc: _ScopeDelivery, *, keep: bool
    ) -> None:
        if keep and sc.pending_scene:
            return
        self._cleanup_if_idle(scope, sc)

    # ------------------------------------------------------------ event & timers
    async def async_handle_state_change(self, entity_id: str, old: Any, new: Any) -> None:
        """Deliver queued commands the instant a waited-on device comes online."""
        if not is_available(new):
            return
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
            applied, err = await apply_item(self.hass, cal_item, sc.transition)
            if self._scopes.get(scope) is not sc or sc.generation != gen:
                return
            elapsed = max(0.0, self._now() - sc.started_at)
            if applied:
                self._emit_note(scope, f"Nachgeliefert ({elapsed:.1f} s): {name}")
                sc.verify_items[entity_id] = (item, 0)
                self._schedule(
                    sc,
                    VERIFY_DELAYS_SECONDS[0],
                    lambda s=scope, g=gen: self._run_verify(s, g, 0),
                )
            elif err:
                self._emit_note(scope, f"Nachlieferung fehlgeschlagen ({name}): {err}")
                if needs_verify(self.hass.states.get(entity_id)):
                    # Still booting: try again with its first real state.
                    sc.pending_items[entity_id] = item
            changed = True

        if sc.pending_scene and entity_id in sc.scene_watch:
            sc.scene_watch.discard(entity_id)
            scene_id = sc.pending_scene
            try:
                await async_switch(self.hass, "scene", "turn_on", {"entity_id": scene_id})
                if self._scopes.get(scope) is not sc or sc.generation != gen:
                    return
                elapsed = max(0.0, self._now() - sc.started_at)
                name = _friendly_name(self.hass, entity_id)
                self._emit_note(scope, f"Nachgeliefert ({elapsed:.1f} s): {name}")
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning(
                    "IQLight Szene %s Nachlieferung fehlgeschlagen: %s", scene_id, err
                )
            if not sc.scene_watch:
                sc.pending_scene = None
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
            if _item_matches_state(cal_item, st):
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
            if retry_idx + 1 < len(VERIFY_DELAYS_SECONDS):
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
                VERIFY_DELAYS_SECONDS[next_idx],
                lambda g=generation, i=next_idx: self._run_verify(scope, g, i),
            )
        self._cleanup_if_idle(scope, sc)

    async def _run_scene_power_verify(
        self, scope: str, generation: int, candidates: list[str]
    ) -> None:
        sc = self._scopes.get(scope)
        if sc is None or sc.generation != generation or not sc.pending_scene:
            return
        scene_id = sc.pending_scene
        sc.pending_scene = None
        light_candidates = [eid for eid in candidates if eid.startswith("light.")]
        any_on = any(
            str(getattr(self.hass.states.get(eid), "state", "")) == "on"
            for eid in light_candidates
        )
        if light_candidates and not any_on:
            try:
                with follow_up(sc.origin) as action:
                    if action is not None:
                        action.note("Szene nachgezogen (nach Vorschalt-Schalter)")
                    await async_switch(
                        self.hass, "scene", "turn_on", {"entity_id": scene_id}
                    )
                if self._scopes.get(scope) is sc and sc.generation == generation:
                    self._emit_note(scope, "Szene nachgezogen (nach Vorschalt-Schalter)")
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("IQLight Szene-Verify %s fehlgeschlagen: %s", scene_id, err)
        self._cleanup_if_idle(scope, sc)

    async def _run_wake(self, scope: str, generation: int) -> None:
        sc = self._scopes.get(scope)
        if sc is None or sc.generation != generation:
            return
        still_offline = [
            eid
            for eid in sorted(set(sc.pending_items.keys()) | set(sc.scene_watch))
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
        remaining = sorted(set(sc.pending_items.keys()) | set(sc.scene_watch))
        if remaining:
            names = ", ".join(_friendly_name(self.hass, eid) for eid in remaining)
            with follow_up(sc.origin):
                self._emit_note(scope, f"Nicht erreichbar (übersprungen): {names}")
                for eid in remaining:
                    record_failure(eid, "nicht erreichbar")
        self.cancel_scope(scope)
