"""To-do list entity: one per chore list."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant, ServiceResponse, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ChoreTimeConfigEntry
from .const import SIGNAL_LIST_ADDED
from .entity import ChoreTimeEntity
from .manager import ChoreTimeManager, validation_error
from .model import ChoreStatus, Recurrence
from .schedule import IntervalUnit
from .services import window_from_data


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChoreTimeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a to-do entity for every chore list, now and as lists are created."""
    manager = entry.runtime_data

    @callback
    def add(list_id: str) -> None:
        async_add_entities([ChoreTodoList(manager, list_id)])

    for list_id in manager.lists:
        add(list_id)
    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_LIST_ADDED, add))


class ChoreTodoList(ChoreTimeEntity, TodoListEntity):
    """A chore list as a to-do list.

    Every chore is an item. A due chore is unchecked. Anything else is checked.
    """

    _attr_name = None
    _attr_translation_key = "chores"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.MOVE_TODO_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    def __init__(self, manager: ChoreTimeManager, list_id: str) -> None:
        """Initialize."""
        super().__init__(manager, list_id, "todo")
        self._attr_todo_items = self._items()

    def _items(self) -> list[TodoItem]:
        if (chore_list := self.chore_list) is None:
            return []
        return [
            TodoItem(
                summary=chore.name,
                uid=chore.id,
                status=(
                    TodoItemStatus.NEEDS_ACTION
                    if chore.status is ChoreStatus.DUE
                    else TodoItemStatus.COMPLETED
                ),
                description=chore.notes or None,
                completed=(
                    chore.last_completed if chore.status is ChoreStatus.DONE else None
                ),
            )
            for chore in chore_list.chores
        ]

    @callback
    def _handle_update(self) -> None:
        self._attr_todo_items = self._items()
        super()._handle_update()

    # ----- the standard to-do operations -----

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Add a one-off chore."""
        self.manager.add_chore(
            self.list_id, item.summary or "", notes=item.description or ""
        )

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Rename, edit notes, check or uncheck."""
        assert item.uid is not None
        chore = self.manager.get_chore(self.list_id, item.uid)
        name = item.summary if item.summary and item.summary != chore.name else None
        notes = item.description or ""
        if name is not None or notes != chore.notes:
            self.manager.update_chore(self.list_id, chore.id, name=name, notes=notes)

        # The to-do actions pass the status as a plain string.
        wants_due = item.status == TodoItemStatus.NEEDS_ACTION
        if wants_due and chore.status is not ChoreStatus.DUE:
            self.manager.undo(self.list_id, chore.id)
        elif not wants_due and chore.status is ChoreStatus.DUE:
            self.manager.complete(self.list_id, chore.id)

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Delete one-off chores. Recurring chores are never deleted from here.

        The to-do card's "Clear completed" deletes every checked item, which
        would wipe all recurring chores that are not due. So a recurring chore
        that is not due is left alone, and deleting one that is due is refused.
        """
        chores = [self.manager.get_chore(self.list_id, uid) for uid in uids]
        refused = [
            chore.name
            for chore in chores
            if chore.recurring and chore.status is ChoreStatus.DUE
        ]
        if refused:
            raise validation_error("recurring_delete", chores=", ".join(refused))
        for chore in chores:
            if not chore.recurring:
                self.manager.remove_chore(self.list_id, chore.id)

    async def async_move_todo_item(
        self, uid: str, previous_uid: str | None = None
    ) -> None:
        """Reorder."""
        self.manager.move_chore(self.list_id, uid, previous_uid)

    # ----- chore_time actions that target this entity -----

    async def async_update_list(self, **data: Any) -> None:
        """Change the list's settings."""
        assert self.chore_list is not None
        self.manager.update_list(
            self.list_id,
            name=data.get("name"),
            window=window_from_data(data, self.chore_list.window),
            early_tolerance_days=data.get("early_tolerance_days"),
            lead_days=data.get("lead_days"),
        )

    async def async_delete_list(self) -> None:
        """Delete the list."""
        self.manager.delete_list(self.list_id)

    async def async_skip_window(self) -> None:
        """Snooze every due chore to the next chore time."""
        self.manager.skip_window(self.list_id)

    async def async_add_chore(
        self,
        name: str,
        notes: str = "",
        recurrence: Recurrence = Recurrence.ONCE,
        every: int = 1,
        unit: IntervalUnit = IntervalUnit.WEEKS,
        next_due: date | None = None,
    ) -> None:
        """Add a chore."""
        self.manager.add_chore(
            self.list_id,
            name,
            notes=notes,
            recurrence=recurrence,
            every=every,
            unit=unit,
            next_due=next_due,
        )

    async def async_update_chore(self, chore: str, **data: Any) -> None:
        """Change a chore."""
        self.manager.update_chore(self.list_id, chore, **data)

    async def async_remove_chore(self, chore: str) -> None:
        """Delete a chore."""
        self.manager.remove_chore(self.list_id, chore)

    async def async_complete_chore(self, chore: str) -> None:
        """Mark a chore done."""
        self.manager.complete(self.list_id, chore)

    async def async_skip_chore(self, chore: str) -> None:
        """Skip a chore's current turn."""
        self.manager.skip(self.list_id, chore)

    async def async_snooze_chore(self, chore: str) -> None:
        """Hide a due chore until the next chore time."""
        self.manager.snooze(self.list_id, chore)

    async def async_mark_due(self, chore: str) -> None:
        """Make a chore due now."""
        self.manager.mark_due(self.list_id, chore)

    async def async_get_chores(self) -> ServiceResponse:
        """Return every chore with its schedule."""
        chore_list = self.manager.get_list(self.list_id)
        return {
            "list_id": chore_list.id,
            "name": chore_list.name,
            "chores": [
                self.manager.chore_summary(chore_list, chore)
                for chore in chore_list.chores
            ],
        }
