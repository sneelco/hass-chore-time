"""The Chore Time integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .manager import ChoreTimeManager
from .services import async_setup_services
from .ui import async_remove_ui, async_setup_ui
from .websocket_api import (
    async_push_snapshot,
    async_set_manager,
    async_setup_websocket_api,
)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.TODO]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ChoreTimeConfigEntry = ConfigEntry[ChoreTimeManager]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions and the WebSocket commands."""
    async_setup_services(hass)
    async_setup_websocket_api(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ChoreTimeConfigEntry) -> bool:
    """Set up Chore Time from a config entry."""
    manager = ChoreTimeManager(hass, entry.entry_id)
    await manager.async_load()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await async_setup_ui(hass)
    async_set_manager(hass, manager)
    entry.async_on_unload(manager.async_add_listener(lambda: async_push_snapshot(hass)))
    manager.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ChoreTimeConfigEntry) -> bool:
    """Unload a config entry."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_stop()
        async_remove_ui(hass)
        async_set_manager(hass, None)
    return unloaded
