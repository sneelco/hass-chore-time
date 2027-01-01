"""Sensors: next chore time and overdue count for a list."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ChoreTimeConfigEntry
from .const import SIGNAL_LIST_ADDED
from .entity import ChoreTimeEntity
from .manager import ChoreTimeManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChoreTimeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors for every chore list."""
    manager = entry.runtime_data

    @callback
    def add(list_id: str) -> None:
        async_add_entities(
            [NextChoreTimeSensor(manager, list_id), OverdueSensor(manager, list_id)]
        )

    for list_id in manager.lists:
        add(list_id)
    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_LIST_ADDED, add))


class NextChoreTimeSensor(ChoreTimeEntity, SensorEntity):
    """When the list's next chore-time block starts."""

    _attr_translation_key = "next_chore_time"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, manager: ChoreTimeManager, list_id: str) -> None:
        """Initialize."""
        super().__init__(manager, list_id, "next_chore_time")

    @property
    def native_value(self) -> datetime | None:
        """Return the start of the next block."""
        return self.manager.next_chore_time(self.list_id)


class OverdueSensor(ChoreTimeEntity, SensorEntity):
    """How many of the list's chores are overdue."""

    _attr_translation_key = "overdue"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "chores"

    def __init__(self, manager: ChoreTimeManager, list_id: str) -> None:
        """Initialize."""
        super().__init__(manager, list_id, "overdue")

    @property
    def native_value(self) -> int | None:
        """Return the number of overdue chores."""
        if (chore_list := self.chore_list) is None:
            return None
        return sum(1 for chore in chore_list.chores if chore.overdue)
