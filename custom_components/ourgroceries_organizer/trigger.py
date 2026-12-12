"""Event-driven trigger manager.

The official OurGroceries integration owns the todo entities and polls the
cloud. This integration listens to those entities, debounces changes, and then
uses the ``ourgroceries`` library to decide whether anything actually needs to
be organized (the organizer's own writes also change the todo entity, so a
diff against the persisted baseline is essential).
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from functools import partial

from aiohttp import ClientError
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util
from ourgroceries.exceptions import InvalidLoginException

from .const import (
    CATCH_UP_AFTER_SECONDS,
    EVENT_RUN_COMPLETED,
    STARTUP_GRACE_SECONDS,
)
from .models import RunResult
from .runtime import OrganizerRuntime

_LOGGER = logging.getLogger(__name__)


class TriggerManager:
    """Listen for list growth and nightly schedules, then run the pipeline."""

    def __init__(self, hass: HomeAssistant, runtime: OrganizerRuntime) -> None:
        self.hass = hass
        self.runtime = runtime
        self._state_unsub: CALLBACK_TYPE | None = None
        self._nightly_unsub: CALLBACK_TYPE | None = None
        self._timers: dict[str, CALLBACK_TYPE] = {}
        self._timer_force: dict[str, bool] = {}
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        # One run at a time per account: the lists share a client and the
        # canonical-name cache, and merging while another list is mid-run
        # could lose learned names.
        self._entry_lock = asyncio.Lock()
        self._running: set[str] = set()
        self._rerun: set[str] = set()
        self._entity_to_list = {
            entity_id: list_id
            for list_id, entity_id in runtime.config.todo_entities.items()
            if entity_id
        }
        if len(set(self._entity_to_list)) != len(self._entity_to_list):
            _LOGGER.warning(
                "Two lists are mapped to the same todo entity; only one will trigger"
            )

    async def async_start(self) -> None:
        """Attach listeners and schedule catch-up runs."""
        if self._entity_to_list:
            self._state_unsub = async_track_state_change_event(
                self.hass,
                list(self._entity_to_list),
                self._handle_state_change,
            )

        run_at = self.runtime.config.run_at
        self._nightly_unsub = async_track_time_change(
            self.hass,
            self._handle_nightly,
            hour=run_at.hour,
            minute=run_at.minute,
            second=run_at.second,
        )

        await self._async_startup_checks()

    async def async_stop(self) -> None:
        """Detach listeners/timers. Safe to call more than once."""
        for unsub in (self._state_unsub, self._nightly_unsub):
            if unsub is not None:
                unsub()
        self._state_unsub = None
        self._nightly_unsub = None
        for cancel in self._timers.values():
            cancel()
        self._timers.clear()
        self._timer_force.clear()

    @callback
    def _handle_state_change(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        if not entity_id:
            return
        list_id = self._entity_to_list.get(entity_id)
        if not list_id:
            return
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if old_state is None or new_state is None:
            return
        try:
            old_count = int(old_state.state)
            new_count = int(new_state.state)
        except (TypeError, ValueError):
            return
        if new_count <= old_count:
            return
        _LOGGER.debug(
            "%s grew from %s to %s; scheduling %s",
            entity_id,
            old_count,
            new_count,
            self.runtime.list_name(list_id),
        )
        self._schedule(list_id)

    async def _handle_nightly(self, _now) -> None:
        _LOGGER.debug("Nightly OurGroceries organization starting")
        await self.async_run_all(force=True)

    def _schedule(
        self,
        list_id: str,
        *,
        delay: float | None = None,
        force: bool = False,
    ) -> None:
        if list_id in self._running:
            self._rerun.add(list_id)
            return
        cancel = self._timers.pop(list_id, None)
        if cancel is not None:
            cancel()
        wait = self.runtime.config.debounce_seconds if delay is None else delay
        self._timer_force[list_id] = force
        self._timers[list_id] = async_call_later(
            self.hass, wait, partial(self._handle_timer, list_id)
        )

    @callback
    def _handle_timer(self, list_id: str, _now) -> None:
        self._timers.pop(list_id, None)
        force = self._timer_force.pop(list_id, False)
        self.hass.async_create_task(self.async_run_list(list_id, force=force))

    async def async_run_all(
        self, *, force: bool = False, dry_run: bool = False
    ) -> None:
        """Run every configured list sequentially."""
        for list_id in list(self.runtime.lists):
            await self.async_run_list(list_id, force=force, dry_run=dry_run)

    async def async_run_list(
        self,
        list_id: str,
        *,
        force: bool = False,
        dry_run: bool = False,
    ) -> RunResult | None:
        """Organize one list. Runs are serialized per account."""
        if list_id not in self.runtime.lists:
            _LOGGER.warning("Ignoring unknown OurGroceries list %s", list_id)
            return None
        if list_id in self._running:
            self._rerun.add(list_id)
            return None

        # A manual or nightly run makes a pending debounce for this list
        # redundant.
        pending = self._timers.pop(list_id, None)
        if pending is not None:
            pending()
            self._timer_force.pop(list_id, None)

        # Mark the list before waiting for the account lock so another event
        # during the wait asks for a rerun instead of queuing a second run.
        self._running.add(list_id)
        try:
            async with self._entry_lock, self._locks[list_id]:
                return await self._async_run_locked(
                    list_id, force=force, dry_run=dry_run
                )
        finally:
            self._running.discard(list_id)
            if list_id in self._rerun:
                self._rerun.discard(list_id)
                self._schedule(list_id)

    async def _async_run_locked(
        self,
        list_id: str,
        *,
        force: bool,
        dry_run: bool,
    ) -> RunResult | None:
        name = self.runtime.list_name(list_id)
        try:
            if not force and not dry_run and not await self._has_changes(list_id):
                _LOGGER.debug("No relevant changes on %s; skipping run", name)
                return None

            result = await self.runtime.organizer.async_run(
                list_id, name, dry_run=dry_run
            )
            await self._after_run(result, dry_run)
            return result
        except InvalidLoginException as err:
            _LOGGER.warning("OurGroceries login failed: %s", err)
            self.runtime.entry.async_start_reauth(self.hass)
            return None
        except (TimeoutError, ClientError) as err:
            _LOGGER.warning("Could not reach OurGroceries for %s: %s", name, err)
            return None
        except Exception:
            _LOGGER.exception("Unexpected error organizing %s", name)
            return None

    async def _has_changes(self, list_id: str) -> bool:
        items = await self.runtime.client.async_get_items(list_id)
        current = {item.id: item.value for item in items}
        baseline = self.runtime.state.baseline.get(list_id)
        if baseline is None:
            return True
        if set(current) - set(baseline):
            return True
        return any(current[item_id] != baseline[item_id] for item_id in current)

    async def _after_run(self, result: RunResult, dry_run: bool) -> None:
        if not dry_run:
            items = None
            try:
                items = await self.runtime.client.async_get_items(result.list_id)
            except (TimeoutError, ClientError) as err:
                _LOGGER.warning(
                    "Could not refresh %s after organizing: %s",
                    result.list_name,
                    err,
                )

            if items is not None:
                self.runtime.state.baseline[result.list_id] = {
                    item.id: item.value for item in items
                }
            self.runtime.state.last_run[result.list_id] = dt_util.utcnow().isoformat()
            self.runtime.state.last_stats[result.list_id] = result.as_dict()
            todo_count = self.runtime.todo_count(result.list_id)
            if todo_count is not None:
                self.runtime.state.todo_counts[result.list_id] = todo_count
            await self.runtime.store.async_save(self.runtime.state)

            if items is not None:
                await self.runtime.async_update_list_snapshot(result.list_id)

        self.hass.bus.async_fire(
            EVENT_RUN_COMPLETED,
            {
                "entry_id": self.runtime.entry.entry_id,
                "username": self.runtime.config.username,
                "dry_run": dry_run,
                "list": result.as_dict(),
            },
        )

    async def _async_startup_checks(self) -> None:
        now = dt_util.utcnow()
        to_run: dict[str, bool] = {}

        if self.runtime.state.is_new or self.runtime.config.run_on_start:
            for list_id in self.runtime.lists:
                to_run[list_id] = self.runtime.config.run_on_start

        for list_id in self.runtime.lists:
            last_run = self.runtime.state.last_run.get(list_id)
            if not last_run:
                continue
            last_dt = dt_util.parse_datetime(last_run)
            if (
                last_dt is not None
                and (now - last_dt).total_seconds() >= CATCH_UP_AFTER_SECONDS
            ):
                # A catch-up run is unconditional: things can have changed
                # while Home Assistant was off in ways the diff cannot see
                # (for example categories edited in the app).
                to_run.setdefault(list_id, True)

        for list_id, entity_id in self.runtime.config.todo_entities.items():
            if list_id not in self.runtime.lists or not entity_id:
                continue
            current = self.runtime.todo_count(list_id)
            if current is None:
                continue
            stored = self.runtime.state.todo_counts.get(list_id)
            if stored is None or current > stored:
                to_run.setdefault(list_id, False)

        for list_id, force in to_run.items():
            _LOGGER.debug(
                "Scheduling startup run for %s (force=%s)",
                self.runtime.list_name(list_id),
                force,
            )
            self._schedule(list_id, delay=STARTUP_GRACE_SECONDS, force=force)
