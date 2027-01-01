"""Test the to-do entity: what the standard to-do actions do to chores."""

from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.todo import DATA_COMPONENT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from custom_components.chore_time.manager import ChoreTimeManager
from custom_components.chore_time.model import ChoreList, ChoreStatus, Recurrence

from .common import local, setup_manager, weekend_window

ENTITY = "todo.weekend_chores"


async def todo(
    hass: HomeAssistant, action: str, data: dict[str, Any] | None = None
) -> Any:
    """Call a to-do action on the list's entity."""
    return await hass.services.async_call(
        "todo",
        action,
        data or {},
        target={"entity_id": ENTITY},
        blocking=True,
        return_response=action == "get_items",
    )


@pytest.fixture
async def setup(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> tuple[ChoreTimeManager, ChoreList]:
    """Set up a weekend list on a Saturday morning with one recurring chore."""
    freezer.move_to(local(2027, 1, 9, 8))
    manager = await setup_manager(hass)
    chores = manager.create_list("Weekend Chores", window=weekend_window())
    manager.add_chore(chores.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)
    await hass.async_block_till_done()
    return manager, chores


async def test_items_mirror_chores(
    hass: HomeAssistant, setup: tuple[ChoreTimeManager, ChoreList]
) -> None:
    """Every chore is an item. Due is unchecked, anything else is checked."""
    manager, chores = setup
    manager.add_chore(chores.id, "Change Batteries", recurrence=Recurrence.MANUAL)
    manager.add_chore(chores.id, "Weed", notes="Planters too")
    manager.snooze(chores.id, "Weed")
    await hass.async_block_till_done()

    response = await todo(hass, "get_items")
    items = {item["summary"]: item for item in response[ENTITY]["items"]}
    assert items["Mow Lawn"]["status"] == "needs_action"
    assert items["Change Batteries"]["status"] == "completed"
    assert items["Weed"]["status"] == "completed"
    assert items["Weed"]["description"] == "Planters too"
    assert hass.states.get(ENTITY).state == "1"


async def test_checking_and_unchecking(
    hass: HomeAssistant, setup: tuple[ChoreTimeManager, ChoreList]
) -> None:
    """Checking an item completes the chore. Unchecking it undoes that."""
    manager, chores = setup
    chore = manager.get_chore(chores.id, "Mow Lawn")

    await todo(hass, "update_item", {"item": "Mow Lawn", "status": "completed"})
    assert chore.status is ChoreStatus.DONE
    assert chore.last_completed == local(2027, 1, 9, 8)

    await todo(hass, "update_item", {"item": "Mow Lawn", "status": "needs_action"})
    assert chore.status is ChoreStatus.DUE
    assert chore.last_completed is None


async def test_unchecking_a_manual_chore_marks_it_due(
    hass: HomeAssistant, setup: tuple[ChoreTimeManager, ChoreList]
) -> None:
    """An automation can drive a manual chore with plain to-do actions."""
    manager, chores = setup
    chore = manager.add_chore(
        chores.id, "Change Batteries", recurrence=Recurrence.MANUAL
    )
    await hass.async_block_till_done()

    await todo(
        hass, "update_item", {"item": "Change Batteries", "status": "needs_action"}
    )
    assert chore.status is ChoreStatus.DUE
    await todo(hass, "update_item", {"item": "Change Batteries", "status": "completed"})
    assert chore.status is ChoreStatus.DONE


async def test_rename_and_notes(
    hass: HomeAssistant, setup: tuple[ChoreTimeManager, ChoreList]
) -> None:
    """Renaming and editing the description change the chore, not its schedule."""
    manager, chores = setup
    chore = manager.get_chore(chores.id, "Mow Lawn")

    await todo(
        hass,
        "update_item",
        {"item": "Mow Lawn", "rename": "Mow Grass", "description": "Front and back"},
    )
    assert chore.name == "Mow Grass"
    assert chore.notes == "Front and back"
    assert chore.recurrence is Recurrence.INTERVAL
    assert chore.status is ChoreStatus.DUE


async def test_added_items_are_one_off_chores(
    hass: HomeAssistant, setup: tuple[ChoreTimeManager, ChoreList]
) -> None:
    """An item added through the to-do list is a due one-off chore."""
    manager, chores = setup
    await todo(
        hass, "add_item", {"item": "Fix gate latch", "description": "Long screws"}
    )
    chore = manager.get_chore(chores.id, "Fix gate latch")
    assert chore.recurrence is Recurrence.ONCE
    assert chore.status is ChoreStatus.DUE
    assert chore.notes == "Long screws"

    await todo(hass, "remove_item", {"item": "Fix gate latch"})
    assert chores.find("Fix gate latch") is None


async def test_recurring_chores_survive_to_do_deletes(
    hass: HomeAssistant, setup: tuple[ChoreTimeManager, ChoreList]
) -> None:
    """Clear completed removes finished one-offs and nothing else."""
    manager, chores = setup
    manager.add_chore(chores.id, "Weed", recurrence=Recurrence.INTERVAL)
    manager.add_chore(chores.id, "Fix gate latch")
    manager.complete(chores.id, "Weed")
    manager.complete(chores.id, "Fix gate latch")
    await hass.async_block_till_done()

    await todo(hass, "remove_completed_items")
    assert chores.find("Weed") is not None
    assert chores.find("Fix gate latch") is None

    with pytest.raises(ServiceValidationError):
        await todo(hass, "remove_item", {"item": "Mow Lawn"})
    assert chores.find("Mow Lawn") is not None


async def test_reorder(
    hass: HomeAssistant, setup: tuple[ChoreTimeManager, ChoreList]
) -> None:
    """Dragging an item in the to-do card reorders the chores."""
    manager, chores = setup
    mow = manager.get_chore(chores.id, "Mow Lawn")
    weed = manager.add_chore(chores.id, "Weed")
    await hass.async_block_till_done()

    entity = hass.data[DATA_COMPONENT].get_entity(ENTITY)
    await entity.async_move_todo_item(mow.id, weed.id)
    assert [chore.name for chore in chores.chores] == ["Weed", "Mow Lawn"]
