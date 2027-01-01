"""Base entity for Chore Time."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .manager import ChoreTimeManager
from .model import ChoreList


class ChoreTimeEntity(Entity):
    """An entity that belongs to one chore list. Each list is a device."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: ChoreTimeManager, list_id: str, key: str) -> None:
        """Initialize."""
        self.manager = manager
        self.list_id = list_id
        self._attr_unique_id = f"{list_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, list_id)},
            name=manager.lists[list_id].name,
            manufacturer="Chore Time",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def chore_list(self) -> ChoreList | None:
        """Return the list, or None once it has been deleted."""
        return self.manager.lists.get(self.list_id)

    @property
    def available(self) -> bool:
        """Return whether the list still exists."""
        return self.chore_list is not None

    async def async_added_to_hass(self) -> None:
        """Follow the manager's changes."""
        self.async_on_remove(self.manager.async_add_listener(self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
