"""Helpers shared by the tests."""

from __future__ import annotations

from datetime import datetime, time

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.chore_time.const import DOMAIN
from custom_components.chore_time.manager import ChoreTimeManager
from custom_components.chore_time.model import Window, WindowSource

SAT, SUN = 5, 6


def weekend_window() -> Window:
    """Return a Sat-Sun 07:00-18:00 weekly window."""
    return Window(
        source=WindowSource.WEEKLY, weekdays=[SAT, SUN], start=time(7), end=time(18)
    )


def local(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    """Return a datetime in Home Assistant's time zone."""
    return datetime(
        year, month, day, hour, minute, tzinfo=dt_util.get_default_time_zone()
    )


async def setup_integration(hass: HomeAssistant) -> MockConfigEntry:
    """Set up Chore Time and return its config entry."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def setup_manager(hass: HomeAssistant) -> ChoreTimeManager:
    """Set up Chore Time and return its manager."""
    return (await setup_integration(hass)).runtime_data


async def travel(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, when: datetime
) -> None:
    """Move the clock and let every timer that is due run."""
    freezer.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()
