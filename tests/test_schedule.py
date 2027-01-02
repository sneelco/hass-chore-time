"""Test the pure schedule math."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from custom_components.chore_time.schedule import (
    IntervalUnit,
    Span,
    active_span,
    add_interval,
    count_ended,
    daily_spans,
    effective_tolerance,
    group_spans,
    next_start,
    resolve_due,
    weekly_spans,
)

TZ = ZoneInfo("America/Los_Angeles")
SAT, SUN = 5, 6


def at(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    """Return a local datetime."""
    return datetime(year, month, day, hour, minute, tzinfo=TZ)


def weekends(first: date, last: date) -> list[Span]:
    """Return Sat-Sun 07:00-18:00 occurrences."""
    blocks = weekly_spans([SAT, SUN], time(7), time(18), first, last, TZ)
    return group_spans(blocks, group_consecutive_days=True)


WEEKENDS = weekends(date(2026, 12, 1), date(2027, 8, 1))


def due(
    completed: date,
    every: int,
    unit: IntervalUnit = IntervalUnit.WEEKS,
    *,
    tolerance: int = 3,
    lead: int = 0,
) -> datetime:
    """Resolve the due time for an interval chore completed on a day."""
    target = add_interval(completed, every, unit)
    return resolve_due(
        target=target,
        tolerance_days=effective_tolerance(tolerance, completed, target),
        lead_days=lead,
        occurrences=WEEKENDS,
        completed_on=completed,
        tz=TZ,
    ).due_at


@pytest.mark.parametrize(
    ("completed", "weeks", "expected"),
    [
        # The worked examples from docs/spec.md.
        (date(2027, 1, 3), 1, at(2027, 1, 9, 7)),  # Sunday
        (date(2027, 1, 2), 2, at(2027, 1, 16, 7)),  # Saturday
        (date(2026, 12, 29), 2, at(2027, 1, 9, 7)),  # Tuesday
        (date(2027, 1, 4), 1, at(2027, 1, 9, 7)),  # Monday, done late
        (date(2027, 1, 6), 1, at(2027, 1, 9, 7)),  # Wednesday
        (date(2027, 1, 7), 1, at(2027, 1, 16, 7)),  # Thursday
        (date(2027, 1, 2), 26, at(2027, 7, 3, 7)),
    ],
)
def test_spec_examples(completed: date, weeks: int, expected: datetime) -> None:
    """Interval chores snap to the weekend the spec says they do."""
    assert due(completed, weeks) == expected


def test_lead_days_show_chores_at_the_start_of_an_earlier_day() -> None:
    """A lead of one day shows weekend chores from Friday 00:00."""
    assert due(date(2027, 1, 3), 1, lead=1) == at(2027, 1, 8)


def test_zero_tolerance_waits_for_the_chore_time_on_or_after_the_target() -> None:
    """With no tolerance a chore done late waits a full extra window."""
    # Done Monday Jan 4, target Monday Jan 11, next weekend is Jan 16.
    assert due(date(2027, 1, 4), 1, tolerance=0) == at(2027, 1, 16, 7)


def test_completion_during_lead_does_not_come_due_in_the_same_occurrence() -> None:
    """A chore done on the Friday lead day is not due again that weekend."""
    # Every 3 days, done Friday Jan 8 while the Jan 9-10 weekend already shows.
    resolved = due(date(2027, 1, 8), 3, IntervalUnit.DAYS, lead=1)
    assert resolved == at(2027, 1, 15)


@pytest.mark.parametrize(
    ("tolerance", "gap_days", "expected"),
    [(3, 7, 3), (3, 14, 3), (3, 2, 0), (3, 3, 1), (3, 5, 2), (0, 7, 0), (5, 7, 3)],
)
def test_effective_tolerance_is_capped(
    tolerance: int, gap_days: int, expected: int
) -> None:
    """The tolerance never reaches half the interval."""
    anchor = date(2027, 1, 1)
    target = add_interval(anchor, gap_days, IntervalUnit.DAYS)
    assert effective_tolerance(tolerance, anchor, target) == expected


def test_effective_tolerance_without_anchor() -> None:
    """A chore with no completion yet uses the list's tolerance as is."""
    assert effective_tolerance(3, None, date(2027, 1, 1)) == 3


def test_short_interval_on_daily_occurrences_is_not_due_immediately() -> None:
    """Every-two-days chore on a daily list is due two days later, not today."""
    days = daily_spans(date(2027, 1, 1), date(2027, 1, 31), TZ)
    completed = date(2027, 1, 5)
    target = add_interval(completed, 2, IntervalUnit.DAYS)
    resolved = resolve_due(
        target=target,
        tolerance_days=effective_tolerance(3, completed, target),
        lead_days=0,
        occurrences=days,
        completed_on=completed,
        tz=TZ,
    )
    assert resolved.due_at == at(2027, 1, 7)


def midweek_and_saturday() -> list[Span]:
    """Return Wednesday and Saturday 09:00-18:00 occurrences, January 2027."""
    blocks = weekly_spans(
        [2, SAT], time(9), time(18), date(2027, 1, 1), date(2027, 2, 28), TZ
    )
    return group_spans(blocks, group_consecutive_days=True)


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        # On a chore time: that one, not the one three days earlier.
        (date(2027, 1, 16), at(2027, 1, 16, 9)),
        (date(2027, 1, 20), at(2027, 1, 20, 9)),
        # Just after a chore time: pulled back into it.
        (date(2027, 1, 17), at(2027, 1, 16, 9)),
        (date(2027, 1, 18), at(2027, 1, 16, 9)),
        (date(2027, 1, 19), at(2027, 1, 16, 9)),
        (date(2027, 1, 21), at(2027, 1, 20, 9)),
        (date(2027, 1, 22), at(2027, 1, 20, 9)),
    ],
)
def test_chore_times_closer_together_than_the_tolerance(
    target: date, expected: datetime
) -> None:
    """A chore time on the target date wins over an earlier one in reach."""
    resolved = resolve_due(
        target=target,
        tolerance_days=3,
        lead_days=0,
        occurrences=midweek_and_saturday(),
        completed_on=date(2027, 1, 2),
        tz=TZ,
    )
    assert resolved.due_at == expected


def test_the_closest_earlier_chore_time_is_used() -> None:
    """Of several chore times in reach before the date, the last one wins."""
    daily = daily_spans(date(2027, 1, 1), date(2027, 1, 8), TZ)
    resolved = resolve_due(
        target=date(2027, 1, 12),
        tolerance_days=5,
        lead_days=0,
        occurrences=daily,
        completed_on=date(2027, 1, 2),
        tz=TZ,
    )
    # Chore time ran out on the 8th. The 7th is in reach too, but further off.
    assert resolved.due_at == at(2027, 1, 8)


def test_completed_in_the_chore_time_on_the_target_date_moves_on() -> None:
    """The once-per-chore-time rule also applies to the preferred chore time."""
    resolved = resolve_due(
        target=date(2027, 1, 10),
        tolerance_days=0,
        lead_days=0,
        occurrences=WEEKENDS,
        completed_on=date(2027, 1, 9),
        tz=TZ,
    )
    assert resolved.due_at == at(2027, 1, 16, 7)


def test_no_matching_occurrence_falls_back_to_the_target_date() -> None:
    """With no chore time to land in, the chore is due on its target date."""
    resolved = resolve_due(
        target=date(2027, 3, 10),
        tolerance_days=3,
        lead_days=0,
        occurrences=[],
        completed_on=date(2027, 3, 3),
        tz=TZ,
    )
    assert resolved.due_at == at(2027, 3, 10)
    assert resolved.occurrence is None


def test_target_in_the_past_resolves_to_a_past_occurrence() -> None:
    """A chore whose window already passed is due as of that window."""
    resolved = resolve_due(
        target=date(2027, 1, 10),
        tolerance_days=3,
        lead_days=0,
        occurrences=WEEKENDS,
        completed_on=date(2027, 1, 3),
        tz=TZ,
    )
    assert resolved.due_at == at(2027, 1, 9, 7)


def test_weekend_blocks_group_into_one_occurrence() -> None:
    """Saturday and Sunday blocks form one weekend occurrence."""
    occurrences = weekends(date(2027, 1, 1), date(2027, 1, 17))
    assert occurrences == [
        Span(at(2027, 1, 2, 7), at(2027, 1, 3, 18)),
        Span(at(2027, 1, 9, 7), at(2027, 1, 10, 18)),
        Span(at(2027, 1, 16, 7), at(2027, 1, 17, 18)),
    ]
    assert occurrences[0].first_day == date(2027, 1, 2)
    assert occurrences[0].last_day == date(2027, 1, 3)


def test_every_day_is_split_into_daily_occurrences() -> None:
    """A chore time on all seven days is one occurrence per day."""
    blocks = weekly_spans(
        range(7), time(19), time(21), date(2027, 1, 1), date(2027, 1, 14), TZ
    )
    occurrences = group_spans(blocks, group_consecutive_days=True)
    assert len(occurrences) == 14
    assert occurrences[0] == Span(at(2027, 1, 1, 19), at(2027, 1, 1, 21))


def test_weekdays_group_into_one_occurrence_per_week() -> None:
    """Monday to Friday is short enough to be one occurrence."""
    blocks = weekly_spans(
        range(5), time(8), time(9), date(2027, 1, 4), date(2027, 1, 17), TZ
    )
    occurrences = group_spans(blocks, group_consecutive_days=True)
    assert [(o.first_day, o.last_day) for o in occurrences] == [
        (date(2027, 1, 4), date(2027, 1, 8)),
        (date(2027, 1, 11), date(2027, 1, 15)),
    ]


def test_grouping_off_keeps_every_block() -> None:
    """Without grouping, Saturday and Sunday are separate occurrences."""
    blocks = weekly_spans(
        [SAT, SUN], time(7), time(18), date(2027, 1, 2), date(2027, 1, 3), TZ
    )
    assert group_spans(blocks, group_consecutive_days=False) == blocks
    assert len(blocks) == 2


def test_overnight_block_ends_the_next_day() -> None:
    """An end time before the start time rolls into the next day."""
    (block,) = weekly_spans(
        [SAT], time(22), time(2), date(2027, 1, 2), date(2027, 1, 2), TZ
    )
    assert block == Span(at(2027, 1, 2, 22), at(2027, 1, 3, 2))
    assert block.last_day == date(2027, 1, 3)


def test_all_day_span_ends_on_its_own_day() -> None:
    """A span ending at midnight belongs to the day before."""
    (day,) = daily_spans(date(2027, 1, 2), date(2027, 1, 2), TZ)
    assert day.first_day == day.last_day == date(2027, 1, 2)


@pytest.mark.parametrize(
    ("start", "every", "unit", "expected"),
    [
        (date(2027, 1, 2), 3, IntervalUnit.DAYS, date(2027, 1, 5)),
        (date(2027, 1, 2), 2, IntervalUnit.WEEKS, date(2027, 1, 16)),
        (date(2027, 1, 31), 1, IntervalUnit.MONTHS, date(2027, 2, 28)),
        (date(2027, 11, 15), 3, IntervalUnit.MONTHS, date(2028, 2, 15)),
        (date(2027, 12, 31), 12, IntervalUnit.MONTHS, date(2028, 12, 31)),
        (date(2028, 1, 31), 1, IntervalUnit.MONTHS, date(2028, 2, 29)),
    ],
)
def test_add_interval(
    start: date, every: int, unit: IntervalUnit, expected: date
) -> None:
    """Intervals add in days, weeks and clamped months."""
    assert add_interval(start, every, unit) == expected


def test_active_and_next() -> None:
    """Chore time is active inside a block and the next start is found."""
    blocks = weekly_spans(
        [SAT, SUN], time(7), time(18), date(2027, 1, 2), date(2027, 1, 10), TZ
    )
    assert active_span(blocks, at(2027, 1, 2, 12)) == blocks[0]
    assert active_span(blocks, at(2027, 1, 2, 18)) is None
    assert active_span(blocks, at(2027, 1, 2, 20)) is None
    assert next_start(blocks, at(2027, 1, 2, 20)) == at(2027, 1, 3, 7)
    assert next_start(blocks, at(2027, 1, 10, 7)) is None


def test_count_ended() -> None:
    """Only occurrences ending inside the interval are counted."""
    occurrences = weekends(date(2027, 1, 1), date(2027, 1, 31))
    assert count_ended(occurrences, at(2027, 1, 9, 7), at(2027, 1, 10, 18)) == 1
    assert count_ended(occurrences, at(2027, 1, 9, 7), at(2027, 1, 10, 17)) == 0
    assert count_ended(occurrences, at(2027, 1, 1), at(2027, 1, 31)) == 4
    assert count_ended(occurrences, at(2027, 1, 10, 18), at(2027, 1, 12)) == 0
