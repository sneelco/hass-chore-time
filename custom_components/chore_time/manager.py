"""Owns the chore lists: persistence, every state change, and the scheduler."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

import voluptuous as vol
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_state_change_event,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.ulid import ulid_now

from .const import (
    CALENDAR_GRACE,
    CALENDAR_REFRESH,
    CALENDAR_RETRY,
    DEFAULT_EARLY_TOLERANCE_DAYS,
    DEFAULT_LEAD_DAYS,
    DOMAIN,
    EVENT_CHORE_COMPLETED,
    EVENT_CHORE_DUE,
    EVENT_CHORE_OVERDUE,
    HISTORY_LIMIT,
    HORIZON,
    LOOKBACK,
    MAX_HORIZON,
    ONCE_RETENTION,
    SIGNAL_LIST_ADDED,
    STORAGE_KEY,
    STORAGE_KEY_HISTORY,
    STORAGE_VERSION,
    TARGET_MARGIN,
)
from .model import Chore, ChoreList, ChoreStatus, Recurrence, Window, WindowSource
from .schedule import (
    IntervalUnit,
    Resolution,
    Span,
    active_span,
    add_interval,
    count_ended,
    daily_spans,
    effective_tolerance,
    group_spans,
    next_start,
    resolve_due,
    start_of_day,
    weekly_spans,
)

_LOGGER = logging.getLogger(__name__)

SAVE_DELAY = 1
_ONE_DAY = timedelta(days=1)


def validation_error(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders,
    )


@dataclass
class ListRuntime:
    """What is known about a list's chore time right now. Not stored."""

    blocks: list[Span] = field(default_factory=list)
    """Individual chore-time blocks, for the chore-time sensors."""
    occurrences: list[Span] = field(default_factory=list)
    """Blocks grouped into occurrences, for snapping chores."""
    source_ok: bool = True
    unavailable_since: datetime | None = None
    next_due: dict[str, datetime] = field(default_factory=dict)
    """When each chore that is not due will next come due, by chore id."""
    read_until: date | None = None
    """Last day the calendar was read up to."""


class ChoreTimeManager:
    """Holds the chore lists and drives them."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize."""
        self.hass = hass
        self._entry_id = entry_id
        self.lists: dict[str, ChoreList] = {}
        self.history: dict[str, list[dict[str, str]]] = {}
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._history_store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, STORAGE_KEY_HISTORY
        )
        self._runtime: dict[str, ListRuntime] = {}
        self._listeners: list[Callable[[], None]] = []
        self._unsub_start: CALLBACK_TYPE | None = None
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._unsub_calendars: CALLBACK_TYPE | None = None
        self._refresh_lock = asyncio.Lock()
        self._running = False

    # ----- lifecycle -----

    async def async_load(self) -> None:
        """Read stored lists and history."""
        data = await self._store.async_load() or {}
        self.lists = {
            stored["id"]: ChoreList.from_dict(stored)
            for stored in data.get("lists", [])
        }
        history = await self._history_store.async_load() or {}
        self.history = history.get("history", {})

    @callback
    def async_start(self) -> None:
        """Start the scheduler once Home Assistant has started.

        Waiting matters for calendar lists: during startup the calendar is
        not readable yet, and chores must not be judged without it.
        """
        self._unsub_start = async_at_started(self.hass, self._async_on_started)

    async def _async_on_started(self, hass: HomeAssistant) -> None:
        self._running = True
        self._track_calendars()
        await self.async_refresh()

    async def async_stop(self) -> None:
        """Stop the scheduler and write pending changes."""
        self._running = False
        for unsub in (self._unsub_start, self._unsub_timer, self._unsub_calendars):
            if unsub is not None:
                unsub()
        self._unsub_start = self._unsub_timer = self._unsub_calendars = None
        await self._store.async_save(self._data_to_save())
        await self._history_store.async_save(self._history_to_save())

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call the listener after every change. Return a function to stop."""
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            self._listeners.remove(listener)

        return remove

    # ----- reading -----

    def get_list(self, list_id: str) -> ChoreList:
        """Return a list, or raise if it does not exist."""
        if (chore_list := self.lists.get(list_id)) is None:
            raise validation_error("list_not_found", list=list_id)
        return chore_list

    def get_chore(self, list_id: str, reference: str) -> Chore:
        """Return a chore by id or name, or raise if the list has none."""
        chore_list = self.get_list(list_id)
        if (chore := chore_list.find(reference)) is None:
            raise validation_error(
                "chore_not_found", chore=reference, list=chore_list.name
            )
        return chore

    def chore_time_block(self, list_id: str) -> Span | None:
        """Return the chore-time block in progress, if any."""
        chore_list = self.lists.get(list_id)
        if chore_list is None or chore_list.window.source is WindowSource.NONE:
            return None
        return active_span(self._rt(chore_list).blocks, dt_util.now())

    def next_chore_time(self, list_id: str) -> datetime | None:
        """Return when the next chore-time block starts."""
        chore_list = self.lists.get(list_id)
        if chore_list is None or chore_list.window.source is WindowSource.NONE:
            return None
        return next_start(self._rt(chore_list).blocks, dt_util.now())

    def source_ok(self, list_id: str) -> bool:
        """Return whether the list's chore time could be read."""
        runtime = self._runtime.get(list_id)
        return runtime.source_ok if runtime else True

    def next_due(self, list_id: str, chore_id: str) -> datetime | None:
        """Return when a chore that is not due will come due, if known."""
        runtime = self._runtime.get(list_id)
        return runtime.next_due.get(chore_id) if runtime else None

    def chore_summary(self, chore_list: ChoreList, chore: Chore) -> dict[str, Any]:
        """Return a chore as plain data, for action responses."""
        next_due = self.next_due(chore_list.id, chore.id)
        return {
            "id": chore.id,
            "name": chore.name,
            "notes": chore.notes,
            "recurrence": chore.recurrence.value,
            "every": chore.every,
            "unit": chore.unit.value,
            "status": chore.status.value,
            "overdue": chore.overdue,
            "missed": chore.missed,
            "due_since": chore.due_since.isoformat() if chore.due_since else None,
            "last_completed": (
                chore.last_completed.isoformat() if chore.last_completed else None
            ),
            "target": chore.target.isoformat() if chore.target else None,
            "next_due": next_due.isoformat() if next_due else None,
        }

    # ----- lists -----

    @callback
    def create_list(
        self,
        name: str,
        *,
        window: Window | None = None,
        early_tolerance_days: int = DEFAULT_EARLY_TOLERANCE_DAYS,
        lead_days: int = DEFAULT_LEAD_DAYS,
    ) -> ChoreList:
        """Create a chore list. Its entities are added right away."""
        name = self._valid_list_name(name)
        window = window or Window()
        self._validate_window(window)
        chore_list = ChoreList(
            id=ulid_now(),
            name=name,
            window=window,
            early_tolerance_days=early_tolerance_days,
            lead_days=lead_days,
        )
        self.lists[chore_list.id] = chore_list
        async_dispatcher_send(self.hass, SIGNAL_LIST_ADDED, chore_list.id)
        self._window_changed(chore_list)
        self._commit()
        return chore_list

    @callback
    def update_list(
        self,
        list_id: str,
        *,
        name: str | None = None,
        window: Window | None = None,
        early_tolerance_days: int | None = None,
        lead_days: int | None = None,
    ) -> ChoreList:
        """Change a list's settings. Arguments left as None stay as they are."""
        chore_list = self.get_list(list_id)
        if name is not None and name.strip() != chore_list.name:
            chore_list.name = self._valid_list_name(name, ignore=chore_list)
            if device := self._device(list_id):
                dr.async_get(self.hass).async_update_device(
                    device.id, name=chore_list.name
                )
        if early_tolerance_days is not None:
            chore_list.early_tolerance_days = early_tolerance_days
        if lead_days is not None:
            chore_list.lead_days = lead_days
        if window is not None and window != chore_list.window:
            self._validate_window(window)
            chore_list.window = window
            self._window_changed(chore_list)
        self._commit()
        return chore_list

    @callback
    def delete_list(self, list_id: str) -> None:
        """Delete a list with its chores, history, device and entities."""
        chore_list = self.get_list(list_id)
        del self.lists[list_id]
        self._runtime.pop(list_id, None)
        for chore in chore_list.chores:
            self.history.pop(chore.id, None)
        for issue in ("calendar_unavailable", "calendar_no_events"):
            ir.async_delete_issue(self.hass, DOMAIN, f"{issue}_{list_id}")
        if device := self._device(list_id):
            dr.async_get(self.hass).async_remove_device(device.id)
        self._track_calendars()
        self._save_history()
        self._commit()

    def _device(self, list_id: str) -> dr.DeviceEntry | None:
        return dr.async_get(self.hass).async_get_device_by_identifier(
            (DOMAIN, list_id), self._entry_id
        )

    def _valid_list_name(self, name: str, ignore: ChoreList | None = None) -> str:
        name = name.strip()
        if not name:
            raise validation_error("name_required")
        taken = {
            other.name.casefold()
            for other in self.lists.values()
            if other is not ignore
        }
        if name.casefold() in taken:
            raise validation_error("list_exists", list=name)
        return name

    @staticmethod
    def _validate_window(window: Window) -> None:
        if window.source is WindowSource.CALENDAR and not window.calendar_entity_id:
            raise validation_error("window_needs_calendar")
        if window.source is WindowSource.WEEKLY and not window.weekdays:
            raise validation_error("window_needs_weekdays")

    @callback
    def _window_changed(self, chore_list: ChoreList) -> None:
        """Forget what was known about a list's chore time and read it again."""
        self._runtime.pop(chore_list.id, None)
        self._track_calendars()
        if chore_list.window.source is WindowSource.CALENDAR and self._running:
            self.hass.async_create_task(self.async_refresh())

    # ----- chores -----

    @callback
    def add_chore(
        self,
        list_id: str,
        name: str,
        *,
        notes: str = "",
        recurrence: Recurrence = Recurrence.ONCE,
        every: int = 1,
        unit: IntervalUnit = IntervalUnit.WEEKS,
        next_due: date | None = None,
    ) -> Chore:
        """Add a chore.

        It is due straight away, unless a next due date is given or it is a
        manual chore, which waits to be marked due.
        """
        chore_list = self.get_list(list_id)
        now = dt_util.now()
        chore = Chore(
            id=ulid_now(),
            name=self._valid_chore_name(chore_list, name),
            created=now,
            notes=notes,
            recurrence=recurrence,
            every=every,
            unit=unit,
        )
        if next_due is not None:
            chore.status = ChoreStatus.DONE
            chore.target = next_due
        elif recurrence is Recurrence.MANUAL:
            chore.status = ChoreStatus.DONE
        else:
            chore.due_since = chore.missed_counted_until = now
        chore_list.chores.append(chore)
        self._commit()
        return chore

    @callback
    def update_chore(
        self,
        list_id: str,
        reference: str,
        *,
        name: str | None = None,
        notes: str | None = None,
        recurrence: Recurrence | None = None,
        every: int | None = None,
        unit: IntervalUnit | None = None,
        next_due: date | None = None,
    ) -> Chore:
        """Change a chore. Arguments left as None stay as they are."""
        chore_list = self.get_list(list_id)
        chore = self.get_chore(list_id, reference)
        if name is not None and name.strip() != chore.name:
            chore.name = self._valid_chore_name(chore_list, name, ignore=chore)
        if notes is not None:
            chore.notes = notes

        schedule_before = (chore.recurrence, chore.every, chore.unit)
        if recurrence is not None:
            chore.recurrence = recurrence
        if every is not None:
            chore.every = every
        if unit is not None:
            chore.unit = unit

        if next_due is not None:
            # An explicit date wins over everything, including a completion
            # earlier today.
            chore.status = ChoreStatus.DONE
            chore.target = next_due
            chore.anchor = chore.snoozed_on = chore.undo = None
            chore.due_since = chore.missed_counted_until = None
            chore.missed = 0
        elif (
            schedule_before != (chore.recurrence, chore.every, chore.unit)
            and chore.status is ChoreStatus.DONE
        ):
            chore.target = self._target_after_edit(chore, dt_util.now().date())
        self._commit()
        return chore

    @staticmethod
    def _target_after_edit(chore: Chore, today: date) -> date | None:
        """Return the target of a done chore whose schedule was just edited."""
        if chore.recurrence is Recurrence.INTERVAL:
            return add_interval(chore.anchor or today, chore.every, chore.unit)
        if chore.recurrence is Recurrence.FIXED:
            return chore.target or add_interval(
                chore.anchor or today, chore.every, chore.unit
            )
        return None

    @callback
    def remove_chore(self, list_id: str, reference: str) -> None:
        """Delete a chore and its history."""
        chore_list = self.get_list(list_id)
        chore = self.get_chore(list_id, reference)
        chore_list.chores.remove(chore)
        if self.history.pop(chore.id, None) is not None:
            self._save_history()
        self._commit()

    @callback
    def move_chore(self, list_id: str, chore_id: str, after_id: str | None) -> None:
        """Move a chore to just after another one, or to the top."""
        chore_list = self.get_list(list_id)
        chore = self.get_chore(list_id, chore_id)
        chore_list.chores.remove(chore)
        index = 0
        if after_id is not None:
            after = self.get_chore(list_id, after_id)
            index = chore_list.chores.index(after) + 1
        chore_list.chores.insert(index, chore)
        self._commit()

    def _valid_chore_name(
        self, chore_list: ChoreList, name: str, ignore: Chore | None = None
    ) -> str:
        name = name.strip()
        if not name:
            raise validation_error("name_required")
        taken = {
            other.name.casefold() for other in chore_list.chores if other is not ignore
        }
        if name.casefold() in taken:
            raise validation_error("chore_exists", chore=name, list=chore_list.name)
        return name

    # ----- chore actions -----

    @callback
    def complete(self, list_id: str, reference: str) -> None:
        """Mark a chore done and work out when it is next meant to be done."""
        chore_list = self.get_list(list_id)
        chore = self.get_chore(list_id, reference)
        now = dt_util.now()
        if chore.status is ChoreStatus.DONE:
            # Done again before it came due: count the interval from today.
            chore.anchor = now.date()
            if chore.recurrence is Recurrence.INTERVAL:
                chore.target = add_interval(chore.anchor, chore.every, chore.unit)
        else:
            chore.remember_for_undo()
            self._advance(chore, now.date())
        chore.last_completed = now
        self._record(chore, "completed", now)
        self._fire(EVENT_CHORE_COMPLETED, chore_list, chore)
        self._commit()

    @callback
    def skip(self, list_id: str, reference: str) -> None:
        """Move a chore on by one interval without recording a completion."""
        chore = self.get_chore(list_id, reference)
        now = dt_util.now()
        if chore.status is ChoreStatus.DONE:
            if chore.target is not None and chore.recurrence in (
                Recurrence.INTERVAL,
                Recurrence.FIXED,
            ):
                chore.target = add_interval(chore.target, chore.every, chore.unit)
        else:
            chore.remember_for_undo()
            self._advance(chore, now.date())
        self._record(chore, "skipped", now)
        self._commit()

    @callback
    def snooze(self, list_id: str, reference: str) -> None:
        """Hide a due chore until the next chore time."""
        chore = self.get_chore(list_id, reference)
        if self._snooze(chore, dt_util.now()):
            self._commit()

    @callback
    def skip_window(self, list_id: str) -> None:
        """Snooze every due chore in a list to the next chore time."""
        now = dt_util.now()
        snoozed = [self._snooze(chore, now) for chore in self.get_list(list_id).chores]
        if any(snoozed):
            self._commit()

    def _snooze(self, chore: Chore, now: datetime) -> bool:
        if chore.status is not ChoreStatus.DUE:
            return False
        chore.remember_for_undo()
        chore.status = ChoreStatus.SNOOZED
        chore.snoozed_on = now.date()
        self._record(chore, "snoozed", now)
        return True

    @callback
    def mark_due(self, list_id: str, reference: str) -> None:
        """Make a chore due now."""
        chore_list = self.get_list(list_id)
        chore = self.get_chore(list_id, reference)
        if chore.status is ChoreStatus.DUE:
            return
        now = dt_util.now()
        self._make_due(chore_list, chore, now, fresh=True)
        self._record(chore, "marked_due", now)
        self._commit()

    @callback
    def undo(self, list_id: str, reference: str) -> None:
        """Take back the last complete, skip or snooze.

        A chore with nothing to take back is marked due instead, which is what
        unchecking it in a to-do list means.
        """
        chore = self.get_chore(list_id, reference)
        if not chore.restore_undo():
            self.mark_due(list_id, reference)
            return
        self._record(chore, "undone", dt_util.now())
        self._commit()

    @staticmethod
    def _advance(chore: Chore, today: date) -> None:
        """Put a chore into the done state and set its next target."""
        chore.status = ChoreStatus.DONE
        chore.snoozed_on = None
        chore.due_since = chore.missed_counted_until = None
        chore.missed = 0
        chore.anchor = today
        if chore.recurrence is Recurrence.INTERVAL:
            chore.target = add_interval(today, chore.every, chore.unit)
        elif chore.recurrence is Recurrence.FIXED:
            target = chore.target or today
            while target <= today:
                target = add_interval(target, chore.every, chore.unit)
            chore.target = target
        else:
            chore.target = None

    def _make_due(
        self, chore_list: ChoreList, chore: Chore, at: datetime, *, fresh: bool = False
    ) -> None:
        """Put a chore into the due state.

        A chore coming back from a snooze keeps how long it has been due and
        how many chore times it missed, unless it is marked due by hand.
        """
        resumed = (
            not fresh
            and chore.status is ChoreStatus.SNOOZED
            and chore.due_since is not None
        )
        chore.status = ChoreStatus.DUE
        chore.snoozed_on = None
        chore.undo = None
        if not resumed:
            chore.due_since = chore.missed_counted_until = at
            chore.missed = 0
        self._fire(EVENT_CHORE_DUE, chore_list, chore)

    # ----- scheduler -----

    async def async_refresh(self) -> None:
        """Read the calendars again, then re-evaluate every chore."""
        async with self._refresh_lock:
            now = dt_util.now()
            for chore_list in list(self.lists.values()):
                if chore_list.window.source is WindowSource.CALENDAR:
                    await self._async_read_calendar(chore_list, now)
            self._commit(save=False)

    async def _async_read_calendar(self, chore_list: ChoreList, now: datetime) -> None:
        entity_id = chore_list.window.calendar_entity_id
        runtime = self._rt(chore_list)
        last_day = self._last_day(chore_list, now)
        try:
            response = await self.hass.services.async_call(
                "calendar",
                "get_events",
                {
                    "entity_id": entity_id,
                    "start_date_time": (now - LOOKBACK).isoformat(),
                    "end_date_time": start_of_day(
                        last_day + _ONE_DAY, _tz(now)
                    ).isoformat(),
                },
                blocking=True,
                return_response=True,
            )
            events = response[entity_id]["events"]  # type: ignore[index, call-overload]
        except (HomeAssistantError, vol.Invalid, KeyError, TypeError) as err:
            _LOGGER.debug(
                "Could not read %s for %s: %s", entity_id, chore_list.name, err
            )
            if chore_list.id in self.lists and runtime.source_ok:
                runtime.source_ok = False
                runtime.unavailable_since = now
            return

        wanted = (chore_list.window.event_name or "").strip().casefold()
        blocks: list[Span] = []
        for event in events:
            if wanted and str(event.get("summary", "")).strip().casefold() != wanted:
                continue
            start = _parse_event_time(event.get("start"))
            end = _parse_event_time(event.get("end"))
            if start is not None and end is not None and end > start:
                blocks.append(Span(start, end))
        runtime.blocks = sorted(blocks)
        runtime.source_ok = True
        runtime.unavailable_since = None
        runtime.read_until = last_day

    @staticmethod
    def _last_day(chore_list: ChoreList, now: datetime) -> date:
        """Return the last day chore time is needed for.

        Normally the horizon. A chore with a long interval pushes it out, so
        that its chore time can be found and shown long before it arrives.
        """
        last_day = (now + HORIZON).date()
        targets = [chore.target for chore in chore_list.chores if chore.target]
        if targets:
            last_day = max(last_day, max(targets) + TARGET_MARGIN)
        return min(last_day, (now + MAX_HORIZON).date())

    def _rt(self, chore_list: ChoreList) -> ListRuntime:
        runtime = self._runtime.get(chore_list.id)
        if runtime is None:
            runtime = self._runtime[chore_list.id] = ListRuntime()
            if chore_list.window.source is WindowSource.CALENDAR:
                # Not read yet. The grace period starts now.
                runtime.source_ok = False
                runtime.unavailable_since = dt_util.now()
        return runtime

    def _recompute_occurrences(self, chore_list: ChoreList, now: datetime) -> None:
        runtime = self._rt(chore_list)
        window = chore_list.window
        tz = _tz(now)
        first, last = (now - LOOKBACK).date(), self._last_day(chore_list, now)
        if window.source is WindowSource.NONE:
            runtime.blocks = daily_spans(first, last, tz)
            runtime.occurrences = runtime.blocks
            return
        if window.source is WindowSource.WEEKLY:
            runtime.blocks = weekly_spans(
                window.weekdays, window.start, window.end, first, last, tz
            )
        elif (
            self._running
            and runtime.source_ok
            and runtime.read_until is not None
            and runtime.read_until < last
        ):
            # A chore now reaches past what was read from the calendar.
            runtime.read_until = last
            self.hass.async_create_task(self.async_refresh())
        runtime.occurrences = group_spans(runtime.blocks, window.group_consecutive_days)

    def _resolve(
        self, chore_list: ChoreList, chore: Chore, runtime: ListRuntime, tz: tzinfo
    ) -> Resolution | None:
        """Work out when a chore that is not due comes due. None means never."""
        no_window = chore_list.window.source is WindowSource.NONE
        lead_days = 0 if no_window else chore_list.lead_days
        if chore.status is ChoreStatus.SNOOZED and chore.snoozed_on is not None:
            return resolve_due(
                target=chore.snoozed_on + _ONE_DAY,
                tolerance_days=0,
                lead_days=lead_days,
                occurrences=runtime.occurrences,
                completed_on=chore.snoozed_on,
                tz=tz,
            )
        if chore.target is None:
            return None
        tolerance = (
            0
            if no_window
            else effective_tolerance(
                chore_list.early_tolerance_days, chore.anchor, chore.target
            )
        )
        return resolve_due(
            target=chore.target,
            tolerance_days=tolerance,
            lead_days=lead_days,
            occurrences=runtime.occurrences,
            completed_on=chore.anchor,
            tz=tz,
        )

    def _evaluate(self, now: datetime) -> bool:
        """Apply every change that time has brought. Return whether any was made."""
        changed = False
        tz = _tz(now)
        for chore_list in self.lists.values():
            runtime = self._rt(chore_list)
            runtime.next_due = {}
            # A calendar that cannot be read holds chores back, but only for
            # the grace period. After that they come due on their target date.
            fallback_ok = runtime.source_ok or (
                runtime.unavailable_since is not None
                and now - runtime.unavailable_since >= CALENDAR_GRACE
            )
            for chore in list(chore_list.chores):
                if chore.status is not ChoreStatus.DUE:
                    resolution = self._resolve(chore_list, chore, runtime, tz)
                    if resolution is not None and (
                        resolution.occurrence is not None or fallback_ok
                    ):
                        if resolution.due_at <= now:
                            self._make_due(chore_list, chore, resolution.due_at)
                            changed = True
                        else:
                            runtime.next_due[chore.id] = resolution.due_at

                if chore.status is ChoreStatus.DUE:
                    since = chore.missed_counted_until or chore.due_since or now
                    if ended := count_ended(runtime.occurrences, since, now):
                        newly_overdue = chore.missed == 0
                        chore.missed += ended
                        chore.missed_counted_until = now
                        changed = True
                        if newly_overdue:
                            self._fire(EVENT_CHORE_OVERDUE, chore_list, chore)
                elif (
                    chore.recurrence is Recurrence.ONCE
                    and chore.target is None
                    and chore.last_completed is not None
                    and now - chore.last_completed >= ONCE_RETENTION
                ):
                    chore_list.chores.remove(chore)
                    self.history.pop(chore.id, None)
                    changed = True
        return changed

    @callback
    def _commit(self, *, save: bool = True) -> None:
        """Re-evaluate, reschedule, save and tell the entities."""
        now = dt_util.now()
        for chore_list in self.lists.values():
            self._recompute_occurrences(chore_list, now)
        changed = self._evaluate(now)
        self._schedule(now)
        self._update_issues(now)
        if save or changed:
            self._store.async_delay_save(self._data_to_save, SAVE_DELAY)
        for listener in list(self._listeners):
            listener()

    def _schedule(self, now: datetime) -> None:
        """Set one timer for the next moment anything can change."""
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None
        if not self._running:
            return
        moments: list[datetime] = []
        for chore_list in self.lists.values():
            runtime = self._rt(chore_list)
            moments.extend(runtime.next_due.values())
            moments.extend(block.start for block in runtime.blocks)
            moments.extend(block.end for block in runtime.blocks)
            moments.extend(
                chore.last_completed + ONCE_RETENTION
                for chore in chore_list.chores
                if chore.recurrence is Recurrence.ONCE
                and chore.status is ChoreStatus.DONE
                and chore.last_completed is not None
            )
            if chore_list.window.source is WindowSource.CALENDAR:
                if runtime.source_ok:
                    moments.append(now + CALENDAR_REFRESH)
                else:
                    moments.append(now + CALENDAR_RETRY)
                    if runtime.unavailable_since is not None:
                        moments.append(runtime.unavailable_since + CALENDAR_GRACE)
        upcoming = [moment for moment in moments if moment > now]
        if upcoming:
            self._unsub_timer = async_track_point_in_time(
                self.hass, self._on_timer, min(upcoming)
            )

    @callback
    def _on_timer(self, now: datetime) -> None:
        self._unsub_timer = None
        self.hass.async_create_task(self.async_refresh())

    @callback
    def _track_calendars(self) -> None:
        """Re-read a calendar whenever its entity changes state."""
        if self._unsub_calendars is not None:
            self._unsub_calendars()
            self._unsub_calendars = None
        entity_ids = sorted(
            {
                chore_list.window.calendar_entity_id
                for chore_list in self.lists.values()
                if chore_list.window.source is WindowSource.CALENDAR
                and chore_list.window.calendar_entity_id
            }
        )
        if entity_ids and self._running:
            self._unsub_calendars = async_track_state_change_event(
                self.hass, entity_ids, self._on_calendar_changed
            )

    @callback
    def _on_calendar_changed(self, event: Event[Any]) -> None:
        self.hass.async_create_task(self.async_refresh())

    def _update_issues(self, now: datetime) -> None:
        """Raise or clear the repair issues for calendar lists."""
        for chore_list in self.lists.values():
            runtime = self._rt(chore_list)
            is_calendar = chore_list.window.source is WindowSource.CALENDAR
            problems = {
                "calendar_unavailable": is_calendar
                and not runtime.source_ok
                and runtime.unavailable_since is not None
                and now - runtime.unavailable_since >= CALENDAR_GRACE,
                "calendar_no_events": is_calendar
                and runtime.source_ok
                and not any(block.end > now for block in runtime.blocks),
            }
            for key, present in problems.items():
                issue_id = f"{key}_{chore_list.id}"
                if present:
                    ir.async_create_issue(
                        self.hass,
                        DOMAIN,
                        issue_id,
                        is_fixable=False,
                        severity=ir.IssueSeverity.WARNING,
                        translation_key=key,
                        translation_placeholders={
                            "list": chore_list.name,
                            "calendar": chore_list.window.calendar_entity_id or "",
                        },
                    )
                else:
                    ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    # ----- events, history, storage -----

    def _fire(self, event_type: str, chore_list: ChoreList, chore: Chore) -> None:
        self.hass.bus.async_fire(
            event_type,
            {
                "list_id": chore_list.id,
                "list_name": chore_list.name,
                "chore_id": chore.id,
                "chore_name": chore.name,
            },
        )

    def _record(self, chore: Chore, action: str, now: datetime) -> None:
        entries = self.history.setdefault(chore.id, [])
        entries.append({"at": now.isoformat(), "action": action})
        del entries[:-HISTORY_LIMIT]
        self._save_history()

    def _save_history(self) -> None:
        self._history_store.async_delay_save(self._history_to_save, SAVE_DELAY)

    def _data_to_save(self) -> dict[str, Any]:
        return {"lists": [chore_list.as_dict() for chore_list in self.lists.values()]}

    def _history_to_save(self) -> dict[str, Any]:
        return {"history": self.history}


def _tz(now: datetime) -> tzinfo:
    return now.tzinfo or dt_util.get_default_time_zone()


def _parse_event_time(value: Any) -> datetime | None:
    """Parse a calendar event's start or end. All-day events carry a date."""
    if not isinstance(value, str):
        return None
    if (parsed := dt_util.parse_datetime(value)) is not None:
        return dt_util.as_local(parsed)
    if (day := dt_util.parse_date(value)) is not None:
        return start_of_day(day, dt_util.get_default_time_zone())
    return None
