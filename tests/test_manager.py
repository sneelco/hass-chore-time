"""Test chore state changes and the scheduler."""

from datetime import date

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.chore_time.const import (
    DOMAIN,
    EVENT_CHORE_COMPLETED,
    EVENT_CHORE_DUE,
    EVENT_CHORE_OVERDUE,
)
from custom_components.chore_time.model import (
    ChoreStatus,
    Recurrence,
    Window,
    WindowSource,
)
from custom_components.chore_time.schedule import IntervalUnit

from .common import local, setup_integration, setup_manager, travel, weekend_window


def names(events: list[Event]) -> list[str]:
    """Return the chore names of captured events."""
    return [event.data["chore_name"] for event in events]


async def test_interval_chore_comes_due_when_chore_time_opens(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Completed on Sunday, a weekly chore is due again Saturday at 07:00."""
    freezer.move_to(local(2027, 1, 3, 15))  # Sunday afternoon
    manager = await setup_manager(hass)
    due_events = async_capture_events(hass, EVENT_CHORE_DUE)
    completed_events = async_capture_events(hass, EVENT_CHORE_COMPLETED)

    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(
        chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL, every=1
    )
    await hass.async_block_till_done()
    assert chore.status is ChoreStatus.DUE
    assert hass.states.get("todo.weekend_chores").state == "1"

    manager.complete(chores.id, "mow lawn")
    await hass.async_block_till_done()
    assert chore.status is ChoreStatus.DONE
    assert chore.target == date(2027, 1, 10)
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 9, 7)
    assert hass.states.get("todo.weekend_chores").state == "0"
    assert names(completed_events) == ["Mow Lawn"]

    await travel(hass, freezer, local(2027, 1, 9, 6, 59))
    assert chore.status is ChoreStatus.DONE

    await travel(hass, freezer, local(2027, 1, 9, 7))
    assert chore.status is ChoreStatus.DUE
    assert chore.due_since == local(2027, 1, 9, 7)
    assert hass.states.get("todo.weekend_chores").state == "1"
    assert names(due_events) == ["Mow Lawn"]


async def test_lead_days_show_chores_the_day_before(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """With one lead day the weekend's chores are due from Friday 00:00."""
    freezer.move_to(local(2027, 1, 3, 15))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window(), lead_days=1)
    chore = manager.add_chore(chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)
    manager.complete(chores.id, chore.id)
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 8)

    await travel(hass, freezer, local(2027, 1, 7, 23, 59))
    assert chore.status is ChoreStatus.DONE
    await travel(hass, freezer, local(2027, 1, 8))
    assert chore.status is ChoreStatus.DUE


async def test_chore_left_undone_becomes_overdue(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Each chore time that ends with the chore still due counts as missed."""
    freezer.move_to(local(2027, 1, 9, 8))  # Saturday, chore time
    manager = await setup_manager(hass)
    overdue_events = async_capture_events(hass, EVENT_CHORE_OVERDUE)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.weekend_chores_overdue").state == "0"

    await travel(hass, freezer, local(2027, 1, 10, 17, 59))
    assert not chore.overdue

    await travel(hass, freezer, local(2027, 1, 10, 18))
    assert chore.missed == 1
    assert chore.overdue
    assert hass.states.get("sensor.weekend_chores_overdue").state == "1"
    assert names(overdue_events) == ["Mow Lawn"]

    await travel(hass, freezer, local(2027, 1, 17, 18))
    assert chore.missed == 2
    assert names(overdue_events) == ["Mow Lawn"]  # fired once, not per miss

    manager.complete(chores.id, chore.id)
    await hass.async_block_till_done()
    assert chore.missed == 0
    assert hass.states.get("sensor.weekend_chores_overdue").state == "0"


async def test_undo_restores_the_previous_state(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Undoing a completion puts the chore back exactly as it was."""
    freezer.move_to(local(2027, 1, 9, 8))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)
    await travel(hass, freezer, local(2027, 1, 16, 9))  # one chore time missed
    assert chore.missed == 1

    manager.complete(chores.id, chore.id)
    assert chore.status is ChoreStatus.DONE
    manager.undo(chores.id, chore.id)
    assert chore.status is ChoreStatus.DUE
    assert chore.due_since == local(2027, 1, 9, 8)
    assert chore.missed == 1
    assert chore.target is None
    assert chore.last_completed is None
    assert [entry["action"] for entry in manager.history[chore.id]] == [
        "completed",
        "undone",
    ]


async def test_undo_with_nothing_to_undo_marks_due(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Unchecking a chore that has no remembered state makes it due now."""
    freezer.move_to(local(2027, 1, 5, 12))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(
        chores.id, "Change Batteries", recurrence=Recurrence.MANUAL
    )
    assert chore.status is ChoreStatus.DONE

    manager.undo(chores.id, chore.id)
    assert chore.status is ChoreStatus.DUE
    assert chore.due_since == local(2027, 1, 5, 12)


async def test_snooze_hides_until_the_next_chore_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A chore snoozed during chore time returns at the next one, overdue."""
    freezer.move_to(local(2027, 1, 9, 8))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)

    manager.snooze(chores.id, chore.id)
    assert chore.status is ChoreStatus.SNOOZED
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 16, 7)

    await travel(hass, freezer, local(2027, 1, 10, 12))  # still this weekend
    assert chore.status is ChoreStatus.SNOOZED

    await travel(hass, freezer, local(2027, 1, 16, 7))
    assert chore.status is ChoreStatus.DUE
    assert chore.due_since == local(2027, 1, 9, 8)
    assert chore.missed == 1


async def test_snooze_between_chore_times_returns_at_the_next_one(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Snoozed on a weekday, a chore returns the coming weekend."""
    freezer.move_to(local(2027, 1, 6, 12))  # Wednesday
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)
    manager.snooze(chores.id, chore.id)
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 9, 7)


async def test_skip_window_snoozes_everything_due(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Skipping the chore time snoozes due chores and leaves done ones alone."""
    freezer.move_to(local(2027, 1, 9, 8))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    mow = manager.add_chore(chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)
    weed = manager.add_chore(chores.id, "Weed", recurrence=Recurrence.INTERVAL)
    manager.complete(chores.id, weed.id)

    manager.skip_window(chores.id)
    assert mow.status is ChoreStatus.SNOOZED
    assert weed.status is ChoreStatus.DONE


async def test_skip_moves_on_without_a_completion(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Skipping schedules the next turn but records no completion."""
    freezer.move_to(local(2027, 1, 9, 8))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(
        chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL, every=2
    )
    manager.skip(chores.id, chore.id)
    assert chore.status is ChoreStatus.DONE
    assert chore.last_completed is None
    assert chore.target == date(2027, 1, 23)
    assert manager.history[chore.id][-1]["action"] == "skipped"

    # Skipping again while it is not due pushes it out one more interval.
    manager.skip(chores.id, chore.id)
    assert chore.target == date(2027, 2, 6)


async def test_fixed_chore_keeps_its_schedule_when_done_late(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A fixed chore's next date counts from its schedule, not the completion."""
    freezer.move_to(local(2027, 1, 4, 12))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(
        chores.id,
        "Thistle Bags",
        recurrence=Recurrence.FIXED,
        every=8,
        next_due=date(2027, 1, 24),
    )
    assert chore.status is ChoreStatus.DONE
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 23, 7)

    await travel(hass, freezer, local(2027, 1, 27, 12))  # done late, on Wednesday
    assert chore.status is ChoreStatus.DUE
    manager.complete(chores.id, chore.id)
    assert chore.target == date(2027, 3, 21)


async def test_manual_chore_only_comes_due_when_marked(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A manual chore waits to be marked due and never returns on its own."""
    freezer.move_to(local(2027, 1, 4, 12))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(
        chores.id, "Change Batteries", recurrence=Recurrence.MANUAL
    )

    await travel(hass, freezer, local(2027, 2, 15, 12))
    assert chore.status is ChoreStatus.DONE

    manager.mark_due(chores.id, chore.id)
    assert chore.status is ChoreStatus.DUE
    manager.complete(chores.id, chore.id)
    assert chore.status is ChoreStatus.DONE
    assert chore.target is None
    assert manager.next_due(chores.id, chore.id) is None


async def test_one_off_chore_is_removed_a_week_after_completion(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A completed one-off stays for a week so it can be undone, then goes."""
    freezer.move_to(local(2027, 1, 4, 12))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(chores.id, "Fix gate latch")
    manager.complete(chores.id, chore.id)

    await travel(hass, freezer, local(2027, 1, 11, 11, 59))
    assert chores.chore(chore.id) is not None
    await travel(hass, freezer, local(2027, 1, 11, 12))
    assert chores.chore(chore.id) is None
    assert chore.id not in manager.history


async def test_list_without_chore_time_uses_the_target_date(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """With no window a chore is due at the start of its target date."""
    freezer.move_to(local(2027, 1, 5, 20))
    manager = await setup_manager(hass)
    chores = manager.create_list("Daily Chores")
    chore = manager.add_chore(
        chores.id,
        "Water plants",
        recurrence=Recurrence.INTERVAL,
        every=2,
        unit=IntervalUnit.DAYS,
    )
    manager.complete(chores.id, chore.id)
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 7)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.daily_chores_chore_time").state == "off"
    assert hass.states.get("sensor.daily_chores_next_chore_time").state == "unknown"

    await travel(hass, freezer, local(2027, 1, 7))
    assert chore.status is ChoreStatus.DUE
    await travel(hass, freezer, local(2027, 1, 8))
    assert chore.missed == 1


async def test_chore_time_sensors_follow_the_window(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """The binary sensor is on during each block and the next start is shown."""
    freezer.move_to(local(2027, 1, 8, 12))  # Friday
    manager = await setup_manager(hass)
    manager.create_list("Weekend Chores", window=weekend_window())
    await hass.async_block_till_done()
    chore_time = "binary_sensor.weekend_chores_chore_time"
    next_time = "sensor.weekend_chores_next_chore_time"
    assert hass.states.get(chore_time).state == "off"
    assert hass.states.get(next_time).state == "2027-01-09T15:00:00+00:00"

    await travel(hass, freezer, local(2027, 1, 9, 7))
    assert hass.states.get(chore_time).state == "on"
    assert hass.states.get(next_time).state == "2027-01-10T15:00:00+00:00"

    await travel(hass, freezer, local(2027, 1, 9, 18))
    assert hass.states.get(chore_time).state == "off"


async def test_changes_while_home_assistant_was_down_are_applied_on_start(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """State survives a reload, and a chore that came due meanwhile is due."""
    freezer.move_to(local(2027, 1, 3, 15))
    entry = await setup_integration(hass)
    manager = entry.runtime_data
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(
        chores.id, "Mow Lawn", notes="Front and back", recurrence=Recurrence.INTERVAL
    )
    manager.complete(chores.id, chore.id)
    await hass.async_block_till_done()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    freezer.move_to(local(2027, 1, 11, 9))  # Monday, a whole chore time later
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    manager = entry.runtime_data
    restored = manager.get_chore(chores.id, "Mow Lawn")
    assert restored.id == chore.id
    assert restored.notes == "Front and back"
    assert restored.status is ChoreStatus.DUE
    assert restored.due_since == local(2027, 1, 9, 7)
    assert restored.missed == 1
    assert manager.history[chore.id][0]["action"] == "completed"
    assert hass.states.get("todo.weekend_chores").state == "1"


async def test_editing_the_interval_reschedules_a_done_chore(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Changing the interval recounts from the last completion."""
    freezer.move_to(local(2027, 1, 3, 15))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    chore = manager.add_chore(chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)
    manager.complete(chores.id, chore.id)

    manager.update_chore(chores.id, chore.id, every=3)
    assert chore.target == date(2027, 1, 24)
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 23, 7)

    manager.update_chore(chores.id, chore.id, next_due=date(2027, 1, 9))
    assert manager.next_due(chores.id, chore.id) == local(2027, 1, 9, 7)


async def test_names_must_be_unique(hass: HomeAssistant) -> None:
    """Lists and the chores in a list cannot share a name."""
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores")
    manager.add_chore(chores.id, "Mow Lawn")

    with pytest.raises(ServiceValidationError):
        manager.create_list("weekend chores")
    with pytest.raises(ServiceValidationError):
        manager.add_chore(chores.id, " mow lawn ")
    with pytest.raises(ServiceValidationError):
        manager.add_chore(chores.id, "  ")
    with pytest.raises(ServiceValidationError):
        manager.complete(chores.id, "Nope")
    with pytest.raises(ServiceValidationError):
        manager.create_list("Broken", window=Window(source=WindowSource.CALENDAR))
    with pytest.raises(ServiceValidationError):
        manager.create_list("Broken", window=Window(source=WindowSource.WEEKLY))


async def test_move_chore(hass: HomeAssistant) -> None:
    """Chores can be reordered."""
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores")
    a = manager.add_chore(chores.id, "A")
    b = manager.add_chore(chores.id, "B")
    c = manager.add_chore(chores.id, "C")

    manager.move_chore(chores.id, c.id, None)
    assert [chore.name for chore in chores.chores] == ["C", "A", "B"]
    manager.move_chore(chores.id, c.id, b.id)
    assert [chore.name for chore in chores.chores] == ["A", "B", "C"]
    manager.move_chore(chores.id, a.id, b.id)
    assert [chore.name for chore in chores.chores] == ["B", "A", "C"]


async def test_rename_and_delete_list(hass: HomeAssistant) -> None:
    """Renaming updates the device. Deleting removes it and its entities."""
    entry = await setup_integration(hass)
    manager = entry.runtime_data
    chores = manager.create_list("Weekend Chores")
    await hass.async_block_till_done()
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    device = devices.async_get_device_by_identifier((DOMAIN, chores.id), entry.entry_id)
    assert device is not None and device.name == "Weekend Chores"
    assert len(er.async_entries_for_device(entities, device.id)) == 4

    manager.update_list(chores.id, name="Yard Chores")
    assert devices.async_get(device.id).name == "Yard Chores"

    manager.delete_list(chores.id)
    await hass.async_block_till_done()
    assert devices.async_get(device.id) is None
    assert entities.async_get("todo.weekend_chores") is None
    assert hass.states.get("todo.weekend_chores") is None
