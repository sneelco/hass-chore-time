"""Pure date math for Chore Time.

Nothing here imports Home Assistant. Callers pass timezone-aware datetimes in
the local timezone, so that `.date()` is the local calendar day.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from enum import StrEnum

# A run of chore-time days longer than this is not one occurrence: a chore time
# that happens every day is a series of daily occurrences, not one endless one.
MAX_GROUPED_DAYS = 6

_ONE_DAY = timedelta(days=1)


class IntervalUnit(StrEnum):
    """Unit of a chore's recurrence interval."""

    DAYS = "days"
    WEEKS = "weeks"
    MONTHS = "months"


@dataclass(frozen=True, order=True)
class Span:
    """A stretch of time: one chore-time block, or one whole occurrence."""

    start: datetime
    end: datetime

    @property
    def first_day(self) -> date:
        """Local day the span starts on."""
        return self.start.date()

    @property
    def last_day(self) -> date:
        """Local day the span ends on. An end at midnight counts as the day before."""
        if self.end <= self.start:
            return self.start.date()
        return (self.end - timedelta(microseconds=1)).date()

    def contains(self, moment: datetime) -> bool:
        """Return whether the moment falls inside the span."""
        return self.start <= moment < self.end


@dataclass(frozen=True)
class Resolution:
    """When a chore comes due, and the occurrence that decided it."""

    due_at: datetime
    occurrence: Span | None
    """None when no occurrence matched and the target date itself was used."""


def start_of_day(day: date, tz: tzinfo) -> datetime:
    """Return local midnight at the start of the day."""
    return datetime.combine(day, time.min, tz)


def add_interval(day: date, every: int, unit: IntervalUnit) -> date:
    """Return the day one interval later. Month ends are clamped (Jan 31 → Feb 28)."""
    if unit is IntervalUnit.DAYS:
        return day + timedelta(days=every)
    if unit is IntervalUnit.WEEKS:
        return day + timedelta(weeks=every)
    months = day.year * 12 + (day.month - 1) + every
    year, month = divmod(months, 12)
    month += 1
    next_month = date(year + month // 12, month % 12 + 1, 1)
    last_of_month = (next_month - _ONE_DAY).day
    return date(year, month, min(day.day, last_of_month))


def weekly_spans(
    weekdays: Iterable[int],
    start: time,
    end: time,
    first: date,
    last: date,
    tz: tzinfo,
) -> list[Span]:
    """Return one block per selected weekday (Monday is 0) between two days.

    An end time at or before the start time means the block ends the next day.
    """
    selected = set(weekdays)
    spans: list[Span] = []
    day = first
    while day <= last:
        if day.weekday() in selected:
            end_day = day if end > start else day + _ONE_DAY
            spans.append(
                Span(
                    datetime.combine(day, start, tz), datetime.combine(end_day, end, tz)
                )
            )
        day += _ONE_DAY
    return spans


def daily_spans(first: date, last: date, tz: tzinfo) -> list[Span]:
    """Return one all-day span per day, for lists without a chore time."""
    spans: list[Span] = []
    day = first
    while day <= last:
        spans.append(Span(start_of_day(day, tz), start_of_day(day + _ONE_DAY, tz)))
        day += _ONE_DAY
    return spans


def group_spans(spans: Iterable[Span], group_consecutive_days: bool) -> list[Span]:
    """Turn chore-time blocks into occurrences.

    With grouping on, blocks on the same or consecutive days form one
    occurrence, so a Saturday block and a Sunday block are one weekend. A run
    longer than MAX_GROUPED_DAYS is split into one occurrence per day.
    With grouping off, every block is its own occurrence.
    """
    ordered = sorted(spans)
    if not group_consecutive_days:
        return ordered

    runs: list[list[Span]] = []
    run_last_day: date | None = None
    for span in ordered:
        if run_last_day is not None and span.first_day <= run_last_day + _ONE_DAY:
            runs[-1].append(span)
            run_last_day = max(run_last_day, span.last_day)
        else:
            runs.append([span])
            run_last_day = span.last_day

    occurrences: list[Span] = []
    for run in runs:
        first_day = run[0].first_day
        last_day = max(span.last_day for span in run)
        if (last_day - first_day).days + 1 <= MAX_GROUPED_DAYS:
            occurrences.append(Span(run[0].start, max(span.end for span in run)))
            continue
        by_day: dict[date, Span] = {}
        for span in run:
            merged = by_day.get(span.first_day)
            by_day[span.first_day] = (
                span
                if merged is None
                else Span(min(merged.start, span.start), max(merged.end, span.end))
            )
        occurrences.extend(by_day[day] for day in sorted(by_day))
    return occurrences


def effective_tolerance(tolerance_days: int, anchor: date | None, target: date) -> int:
    """Cap the early tolerance at just under half the interval.

    Without the cap a chore that repeats every two days, in a list with a
    three day tolerance, would come due again the moment it was completed.
    """
    if anchor is None:
        return max(tolerance_days, 0)
    gap = (target - anchor).days
    return max(0, min(tolerance_days, (gap - 1) // 2))


def visible_from(occurrence: Span, lead_days: int, tz: tzinfo) -> datetime:
    """Return when an occurrence's chores start showing as due.

    With no lead that is when chore time opens. With a lead of N days it is
    the start of the day N days before the occurrence's first day.
    """
    if lead_days <= 0:
        return occurrence.start
    return start_of_day(occurrence.first_day - timedelta(days=lead_days), tz)


def resolve_due(
    *,
    target: date,
    tolerance_days: int,
    lead_days: int,
    occurrences: Sequence[Span],
    completed_on: date | None,
    tz: tzinfo,
) -> Resolution:
    """Find when a chore with the given target date comes due.

    In order of preference:

    1. The chore time that is on during the target date.
    2. The last chore time that ended before the target date, if it ended no
       more than `tolerance_days` before. This pulls a chore back into the
       chore time just before its date instead of making it wait for the next.
    3. The first chore time after the target date.

    An occurrence that was already showing on the day the chore was completed
    is never chosen, so a chore cannot come due twice in one chore time. If
    nothing matches, the chore is due at the start of its target date.
    """
    threshold = target - timedelta(days=tolerance_days)
    before: Resolution | None = None
    for occurrence in occurrences:
        if occurrence.last_day < threshold:
            continue
        shown_at = visible_from(occurrence, lead_days, tz)
        if completed_on is not None and shown_at.date() <= completed_on:
            continue
        resolution = Resolution(shown_at, occurrence)
        if occurrence.last_day < target:
            before = resolution
        elif occurrence.first_day <= target:
            return resolution
        else:
            return before or resolution
    return before or Resolution(start_of_day(target, tz), None)


def active_span(spans: Iterable[Span], moment: datetime) -> Span | None:
    """Return the span that contains the moment, if any."""
    return next((span for span in spans if span.contains(moment)), None)


def next_start(spans: Iterable[Span], moment: datetime) -> datetime | None:
    """Return the earliest span start after the moment."""
    return min((span.start for span in spans if span.start > moment), default=None)


def count_ended(occurrences: Iterable[Span], after: datetime, until: datetime) -> int:
    """Count occurrences that ended after one moment and at or before another."""
    return sum(1 for occurrence in occurrences if after < occurrence.end <= until)
