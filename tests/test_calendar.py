"""Test chore time that comes from a calendar."""

from datetime import date, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.helpers import issue_registry as ir

from custom_components.chore_time.const import DOMAIN
from custom_components.chore_time.model import (
    ChoreStatus,
    Recurrence,
    Window,
    WindowSource,
)

from .common import local, setup_manager, travel

CALENDAR = "calendar.chores"


def event(
    start: datetime, end: datetime, summary: str = "Chore Time"
) -> dict[str, Any]:
    """Return a calendar event as calendar.get_events reports it."""
    return {"start": start.isoformat(), "end": end.isoformat(), "summary": summary}


def weekend(saturday: date) -> list[dict[str, Any]]:
    """Return Saturday and Sunday 07:00-18:00 chore-time events."""
    return [
        event(
            local(day.year, day.month, day.day, 7),
            local(day.year, day.month, day.day, 18),
        )
        for day in (saturday, saturday + timedelta(days=1))
    ]


def fake_calendar(hass: HomeAssistant, events: list[dict[str, Any]]) -> None:
    """Register a calendar.get_events action that returns the given list."""

    async def get_events(call: ServiceCall) -> ServiceResponse:
        return {call.data["entity_id"]: {"events": list(events)}}

    hass.services.async_register(
        "calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY
    )


def calendar_window() -> Window:
    """Return a window that reads "Chore Time" events from the calendar."""
    return Window(
        source=WindowSource.CALENDAR,
        calendar_entity_id=CALENDAR,
        event_name="chore time",
    )


async def test_chores_follow_the_calendar(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Chores land in calendar events, and move when the events move."""
    freezer.move_to(local(2027, 1, 3, 15))  # Sunday afternoon
    events = [
        *weekend(date(2027, 1, 9)),
        *weekend(date(2027, 1, 16)),
        # Not chore time: another event on the same calendar.
        event(local(2027, 1, 10, 19), local(2027, 1, 10, 23), "Thistle Bags"),
        # All-day events carry plain dates.
        {"start": "2027-01-23", "end": "2027-01-24", "summary": "Chore Time"},
    ]
    fake_calendar(hass, events)
    manager = await setup_manager(hass)

    chores = manager.create_list("Weekend Chores", window=calendar_window())
    await hass.async_block_till_done()
    chore = manager.add_chore(chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)
    manager.complete(chores.id, chore.id)
    await hass.async_block_till_done()
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 9, 7)
    assert manager.next_chore_time(chores.id) == local(2027, 1, 9, 7)
    assert ir.async_get(hass).issues == {}

    # Next weekend's chore time is replaced by Friday morning.
    events[0:2] = [event(local(2027, 1, 8, 9), local(2027, 1, 8, 12))]
    hass.states.async_set(CALENDAR, "off", {"message": "changed"})
    await hass.async_block_till_done()
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 8, 9)

    await travel(hass, freezer, local(2027, 1, 8, 9))
    assert chore.status is ChoreStatus.DUE
    assert hass.states.get("binary_sensor.weekend_chores_chore_time").state == "on"

    # The other event did not stretch Sunday's chore time to 23:00.
    await travel(hass, freezer, local(2027, 1, 17, 20))
    assert hass.states.get("binary_sensor.weekend_chores_chore_time").state == "off"
    assert manager.next_chore_time(chores.id) == local(2027, 1, 23)


async def test_unreadable_calendar_holds_chores_for_a_grace_period(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A chore waits an hour for the calendar, then comes due on its date."""
    start = local(2027, 1, 11, 9)
    freezer.move_to(start)
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=calendar_window())
    chore = manager.add_chore(
        chores.id,
        "Mow Lawn",
        recurrence=Recurrence.INTERVAL,
        next_due=date(2027, 1, 10),
    )
    await hass.async_block_till_done()
    issues = ir.async_get(hass)
    issue_id = f"calendar_unavailable_{chores.id}"
    assert chore.status is ChoreStatus.DONE
    assert issues.async_get_issue(DOMAIN, issue_id) is None

    await travel(hass, freezer, start + timedelta(minutes=59))
    assert chore.status is ChoreStatus.DONE

    await travel(hass, freezer, start + timedelta(hours=1))
    assert chore.status is ChoreStatus.DUE
    assert chore.due_since == local(2027, 1, 10)
    assert issues.async_get_issue(DOMAIN, issue_id) is not None

    # The calendar comes back. The next retry clears the issue.
    fake_calendar(hass, weekend(date(2027, 1, 16)))
    await travel(hass, freezer, start + timedelta(hours=1, minutes=5))
    assert issues.async_get_issue(DOMAIN, issue_id) is None
    assert manager.next_chore_time(chores.id) == local(2027, 1, 16, 7)


async def test_calendar_without_matching_events_raises_an_issue(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """With no chore-time events, chores use their target date."""
    freezer.move_to(local(2027, 1, 11, 9))
    fake_calendar(
        hass, [event(local(2027, 1, 16, 7), local(2027, 1, 16, 18), "Something else")]
    )
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=calendar_window())
    await hass.async_block_till_done()
    chore = manager.add_chore(
        chores.id,
        "Mow Lawn",
        recurrence=Recurrence.INTERVAL,
        next_due=date(2027, 1, 13),
    )
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 13)
    assert (
        ir.async_get(hass).async_get_issue(DOMAIN, f"calendar_no_events_{chores.id}")
        is not None
    )


async def test_calendar_is_read_far_enough_for_long_intervals(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A chore six months out makes the calendar be read that far ahead."""
    freezer.move_to(local(2027, 1, 2, 9))
    requested_ends: list[str] = []

    async def get_events(call: ServiceCall) -> ServiceResponse:
        requested_ends.append(call.data["end_date_time"])
        return {
            call.data["entity_id"]: {
                "events": [*weekend(date(2027, 1, 2)), *weekend(date(2027, 7, 3))]
            }
        }

    hass.services.async_register(
        "calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY
    )
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=calendar_window())
    await hass.async_block_till_done()
    assert requested_ends == [local(2027, 2, 28).isoformat()]  # the usual 8 weeks

    chore = manager.add_chore(
        chores.id, "Replace A/C Filter", recurrence=Recurrence.INTERVAL, every=26
    )
    manager.complete(chores.id, chore.id)
    await hass.async_block_till_done()
    assert chore.target == date(2027, 7, 3)
    assert requested_ends[-1] == local(2027, 7, 18).isoformat()
    assert len(requested_ends) == 2
    assert manager.next_due(chores.id, chore.id) == local(2027, 7, 3, 7)
