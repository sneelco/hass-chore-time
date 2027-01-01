"""Data model for Chore Time: chore lists, their windows, and chores."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from enum import StrEnum
from typing import Any

from .const import DEFAULT_EARLY_TOLERANCE_DAYS, DEFAULT_LEAD_DAYS
from .schedule import IntervalUnit


class Recurrence(StrEnum):
    """How a chore comes due again."""

    INTERVAL = "interval"
    """Some time after it was last completed."""
    FIXED = "fixed"
    """On a fixed schedule, whenever it was completed."""
    MANUAL = "manual"
    """Only when something marks it due."""
    ONCE = "once"
    """Never. A one-off that is removed after completion."""


class ChoreStatus(StrEnum):
    """State of a chore."""

    DUE = "due"
    DONE = "done"
    SNOOZED = "snoozed"


class WindowSource(StrEnum):
    """Where a list's chore time comes from."""

    NONE = "none"
    WEEKLY = "weekly"
    CALENDAR = "calendar"


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _iso(value: date | datetime | time | None) -> str | None:
    return value.isoformat() if value is not None else None


@dataclass
class Window:
    """A list's chore time."""

    source: WindowSource = WindowSource.NONE
    # Weekly source. Monday is 0.
    weekdays: list[int] = field(default_factory=list)
    start: time = time(0, 0)
    end: time = time(0, 0)
    # Calendar source.
    calendar_entity_id: str | None = None
    event_name: str | None = None
    group_consecutive_days: bool = True

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict."""
        return {
            "source": self.source.value,
            "weekdays": list(self.weekdays),
            "start": _iso(self.start),
            "end": _iso(self.end),
            "calendar_entity_id": self.calendar_entity_id,
            "event_name": self.event_name,
            "group_consecutive_days": self.group_consecutive_days,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Window:
        """Build from stored data."""
        return cls(
            source=WindowSource(data["source"]),
            weekdays=list(data.get("weekdays", [])),
            start=time.fromisoformat(data.get("start") or "00:00:00"),
            end=time.fromisoformat(data.get("end") or "00:00:00"),
            calendar_entity_id=data.get("calendar_entity_id"),
            event_name=data.get("event_name"),
            group_consecutive_days=data.get("group_consecutive_days", True),
        )


# The fields of a chore that completing, skipping or snoozing changes. Undo
# restores exactly these.
_UNDO_FIELDS = (
    "status",
    "anchor",
    "target",
    "due_since",
    "last_completed",
    "snoozed_on",
    "missed",
    "missed_counted_until",
)


@dataclass
class Chore:
    """A task in a chore list."""

    id: str
    name: str
    created: datetime
    notes: str = ""
    recurrence: Recurrence = Recurrence.ONCE
    every: int = 1
    unit: IntervalUnit = IntervalUnit.WEEKS
    status: ChoreStatus = ChoreStatus.DUE
    anchor: date | None = None
    """Day the chore was last completed or skipped."""
    target: date | None = None
    """Day the chore is next meant to be done, before snapping to a chore time."""
    due_since: datetime | None = None
    last_completed: datetime | None = None
    snoozed_on: date | None = None
    missed: int = 0
    """Chore times that ended while the chore was due."""
    missed_counted_until: datetime | None = None
    undo: dict[str, Any] | None = None
    """Stored state from before the last complete, skip or snooze."""

    @property
    def recurring(self) -> bool:
        """Return whether the chore outlives its completion."""
        return self.recurrence is not Recurrence.ONCE

    @property
    def overdue(self) -> bool:
        """Return whether the chore is due and has missed a chore time."""
        return self.status is ChoreStatus.DUE and self.missed > 0

    def _state_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "anchor": _iso(self.anchor),
            "target": _iso(self.target),
            "due_since": _iso(self.due_since),
            "last_completed": _iso(self.last_completed),
            "snoozed_on": _iso(self.snoozed_on),
            "missed": self.missed,
            "missed_counted_until": _iso(self.missed_counted_until),
        }

    def _apply_state(self, data: dict[str, Any]) -> None:
        self.status = ChoreStatus(data["status"])
        self.anchor = _date(data.get("anchor"))
        self.target = _date(data.get("target"))
        self.due_since = _datetime(data.get("due_since"))
        self.last_completed = _datetime(data.get("last_completed"))
        self.snoozed_on = _date(data.get("snoozed_on"))
        self.missed = data.get("missed", 0)
        self.missed_counted_until = _datetime(data.get("missed_counted_until"))

    def remember_for_undo(self) -> None:
        """Keep the current state so the next change can be undone."""
        self.undo = self._state_dict()

    def restore_undo(self) -> bool:
        """Go back to the remembered state. Return whether there was one."""
        if self.undo is None:
            return False
        self._apply_state(self.undo)
        self.undo = None
        return True

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict."""
        return {
            "id": self.id,
            "name": self.name,
            "created": _iso(self.created),
            "notes": self.notes,
            "recurrence": self.recurrence.value,
            "every": self.every,
            "unit": self.unit.value,
            **self._state_dict(),
            "undo": self.undo,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Chore:
        """Build from stored data."""
        chore = cls(
            id=data["id"],
            name=data["name"],
            created=datetime.fromisoformat(data["created"]),
            notes=data.get("notes", ""),
            recurrence=Recurrence(data["recurrence"]),
            every=data.get("every", 1),
            unit=IntervalUnit(data.get("unit", IntervalUnit.WEEKS.value)),
            undo=data.get("undo"),
        )
        chore._apply_state(data)
        return chore


@dataclass
class ChoreList:
    """A named set of chores that share one chore time."""

    id: str
    name: str
    window: Window = field(default_factory=Window)
    early_tolerance_days: int = DEFAULT_EARLY_TOLERANCE_DAYS
    lead_days: int = DEFAULT_LEAD_DAYS
    chores: list[Chore] = field(default_factory=list)
    """In display order."""

    def chore(self, chore_id: str) -> Chore | None:
        """Return the chore with this id."""
        return next((chore for chore in self.chores if chore.id == chore_id), None)

    def find(self, reference: str) -> Chore | None:
        """Return the chore with this id, or else this name (ignoring case)."""
        if (chore := self.chore(reference)) is not None:
            return chore
        wanted = reference.strip().casefold()
        return next(
            (chore for chore in self.chores if chore.name.casefold() == wanted), None
        )

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict."""
        return {
            "id": self.id,
            "name": self.name,
            "window": self.window.as_dict(),
            "early_tolerance_days": self.early_tolerance_days,
            "lead_days": self.lead_days,
            "chores": [chore.as_dict() for chore in self.chores],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChoreList:
        """Build from stored data."""
        return cls(
            id=data["id"],
            name=data["name"],
            window=Window.from_dict(data["window"]),
            early_tolerance_days=data.get(
                "early_tolerance_days", DEFAULT_EARLY_TOLERANCE_DAYS
            ),
            lead_days=data.get("lead_days", DEFAULT_LEAD_DAYS),
            chores=[Chore.from_dict(chore) for chore in data.get("chores", [])],
        )
