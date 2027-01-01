"""Binary sensor: is it chore time for a list."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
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
    """Add a chore-time sensor for every chore list."""
    manager = entry.runtime_data

    @callback
    def add(list_id: str) -> None:
        async_add_entities([ChoreTimeBinarySensor(manager, list_id)])

    for list_id in manager.lists:
        add(list_id)
    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_LIST_ADDED, add))


class ChoreTimeBinarySensor(ChoreTimeEntity, BinarySensorEntity):
    """On while a chore-time block of the list is in progress."""

    _attr_translation_key = "chore_time"

    def __init__(self, manager: ChoreTimeManager, list_id: str) -> None:
        """Initialize."""
        super().__init__(manager, list_id, "chore_time")

    @property
    def is_on(self) -> bool:
        """Return whether it is chore time."""
        return self.manager.chore_time_block(self.list_id) is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return when the current block started and ends."""
        if (block := self.manager.chore_time_block(self.list_id)) is None:
            return None
        return {"start": block.start.isoformat(), "end": block.end.isoformat()}
