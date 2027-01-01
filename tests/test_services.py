"""Test the chore_time actions."""

from datetime import time
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from custom_components.chore_time.const import DOMAIN
from custom_components.chore_time.model import ChoreStatus, Recurrence, WindowSource

from .common import SAT, SUN, local, setup_manager

ENTITY = "todo.weekend_chores"


async def action(
    hass: HomeAssistant,
    name: str,
    data: dict[str, Any] | None = None,
    *,
    response: bool = False,
) -> Any:
    """Call a chore_time action on the list's to-do entity."""
    return await hass.services.async_call(
        DOMAIN,
        name,
        data or {},
        target={"entity_id": ENTITY},
        blocking=True,
        return_response=response,
    )


async def test_list_and_chore_lifecycle(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A list can be created, filled, worked and deleted with actions alone."""
    freezer.move_to(local(2027, 1, 9, 8))  # Saturday morning
    manager = await setup_manager(hass)

    created = await hass.services.async_call(
        DOMAIN,
        "create_list",
        {
            "name": "Weekend Chores",
            "window_source": "weekly",
            "weekdays": ["sun", "sat"],
            "start_time": "07:00",
            "end_time": "18:00",
            "lead_days": 1,
        },
        blocking=True,
        return_response=True,
    )
    await hass.async_block_till_done()
    chores = manager.get_list(created["list_id"])
    assert chores.window.source is WindowSource.WEEKLY
    assert chores.window.weekdays == [SAT, SUN]
    assert (chores.window.start, chores.window.end) == (time(7), time(18))
    assert chores.lead_days == 1
    assert chores.early_tolerance_days == 3
    assert hass.states.get(ENTITY).state == "0"
    assert hass.states.get("binary_sensor.weekend_chores_chore_time").state == "on"

    await action(
        hass,
        "add_chore",
        {"name": "Mow Lawn", "recurrence": "interval", "every": 2, "notes": "Front"},
    )
    await action(
        hass,
        "add_chore",
        {"name": "Replace A/C Filter", "recurrence": "interval", "every": 6,
         "unit": "months", "next_due": "2027-07-03"},
    )  # fmt: skip
    mow = manager.get_chore(chores.id, "Mow Lawn")
    filter_ = manager.get_chore(chores.id, "Replace A/C Filter")
    assert mow.status is ChoreStatus.DUE
    assert filter_.status is ChoreStatus.DONE

    await action(hass, "complete_chore", {"chore": "Mow Lawn"})
    assert mow.status is ChoreStatus.DONE

    result = await action(hass, "get_chores", response=True)
    listed = {chore["name"]: chore for chore in result[ENTITY]["chores"]}
    assert result[ENTITY]["name"] == "Weekend Chores"
    assert listed["Mow Lawn"]["status"] == "done"
    assert listed["Mow Lawn"]["target"] == "2027-01-23"
    # One lead day: due from Friday 00:00.
    assert listed["Mow Lawn"]["next_due"] == local(2027, 1, 22).isoformat()
    assert listed["Replace A/C Filter"]["next_due"] == local(2027, 7, 2).isoformat()

    await action(hass, "mark_due", {"chore": mow.id})
    assert mow.status is ChoreStatus.DUE
    await action(hass, "snooze_chore", {"chore": "Mow Lawn"})
    assert mow.status is ChoreStatus.SNOOZED
    await action(hass, "mark_due", {"chore": "Mow Lawn"})
    await action(hass, "skip_chore", {"chore": "Mow Lawn"})
    assert mow.status is ChoreStatus.DONE
    assert mow.last_completed == local(2027, 1, 9, 8)

    await action(
        hass,
        "update_chore",
        {"chore": "Mow Lawn", "name": "Mow Grass", "recurrence": "manual"},
    )
    assert mow.name == "Mow Grass"
    assert mow.recurrence is Recurrence.MANUAL
    assert mow.target is None

    await action(hass, "mark_due", {"chore": "Mow Grass"})
    await action(hass, "skip_window")
    assert mow.status is ChoreStatus.SNOOZED

    await action(hass, "remove_chore", {"chore": "Mow Grass"})
    assert chores.find("Mow Grass") is None

    await action(hass, "update_list", {"name": "Yard", "lead_days": 0})
    assert chores.name == "Yard"
    assert chores.lead_days == 0
    assert chores.window.source is WindowSource.WEEKLY  # untouched

    await action(hass, "update_list", {"window_source": "none"})
    assert chores.window.source is WindowSource.NONE

    await action(hass, "delete_list")
    await hass.async_block_till_done()
    assert manager.lists == {}
    assert hass.states.get(ENTITY) is None


async def test_invalid_input_is_refused(hass: HomeAssistant) -> None:
    """Bad references and incomplete windows raise a validation error."""
    manager = await setup_manager(hass)
    manager.create_list("Weekend Chores")
    await hass.async_block_till_done()

    with pytest.raises(ServiceValidationError):
        await action(hass, "complete_chore", {"chore": "Nope"})
    with pytest.raises(ServiceValidationError):
        await action(hass, "update_list", {"window_source": "calendar"})
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "create_list", {"name": "Weekend Chores"}, blocking=True
        )
