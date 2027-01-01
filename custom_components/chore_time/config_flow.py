"""Config flow for the Chore Time integration."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN


class ChoreTimeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the single Chore Time entry. Chore lists are data, not entries."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm setup."""
        if user_input is not None:
            return self.async_create_entry(title="Chore Time", data={})
        return self.async_show_form(step_id="user")
