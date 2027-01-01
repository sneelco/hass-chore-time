"""Actions of the Chore Time integration."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import voluptuous as vol
from homeassistant.const import WEEKDAYS
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service

from .const import DOMAIN
from .model import Recurrence, Window, WindowSource
from .schedule import IntervalUnit

LIST_SETTINGS: dict[vol.Marker, Any] = {
    vol.Optional("window_source"): vol.Coerce(WindowSource),
    vol.Optional("calendar"): cv.entity_domain("calendar"),
    vol.Optional("event_name"): cv.string,
    vol.Optional("weekdays"): vol.All(cv.ensure_list, [vol.In(WEEKDAYS)]),
    vol.Optional("start_time"): cv.time,
    vol.Optional("end_time"): cv.time,
    vol.Optional("group_consecutive_days"): cv.boolean,
    vol.Optional("early_tolerance_days"): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=30)
    ),
    vol.Optional("lead_days"): vol.All(vol.Coerce(int), vol.Range(min=0, max=6)),
}

CHORE_SETTINGS: dict[vol.Marker, Any] = {
    vol.Optional("notes"): cv.string,
    vol.Optional("recurrence"): vol.Coerce(Recurrence),
    vol.Optional("every"): vol.All(vol.Coerce(int), vol.Range(min=1)),
    vol.Optional("unit"): vol.Coerce(IntervalUnit),
    vol.Optional("next_due"): cv.date,
}

CHORE: dict[vol.Marker, Any] = {vol.Required("chore"): cv.string}

_WINDOW_FIELDS = {
    "window_source": "source",
    "calendar": "calendar_entity_id",
    "event_name": "event_name",
    "start_time": "start",
    "end_time": "end",
    "group_consecutive_days": "group_consecutive_days",
}


def window_from_data(data: dict[str, Any], base: Window | None) -> Window | None:
    """Build a window from action data, on top of the list's current one.

    Return None when the action data does not mention the window at all.
    """
    changes: dict[str, Any] = {
        field: data[key] for key, field in _WINDOW_FIELDS.items() if key in data
    }
    if "weekdays" in data:
        changes["weekdays"] = sorted(WEEKDAYS.index(day) for day in data["weekdays"])
    if not changes:
        return None
    return replace(base or Window(), **changes)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""

    async def create_list(call: ServiceCall) -> ServiceResponse:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="not_loaded"
            )
        chore_list = entries[0].runtime_data.create_list(
            call.data["name"],
            window=window_from_data(dict(call.data), None),
            **{
                key: call.data[key]
                for key in ("early_tolerance_days", "lead_days")
                if key in call.data
            },
        )
        return {"list_id": chore_list.id}

    service.async_register_admin_service(
        hass,
        DOMAIN,
        "create_list",
        create_list,
        schema=vol.Schema({vol.Required("name"): cv.string, **LIST_SETTINGS}),
        supports_response=SupportsResponse.OPTIONAL,
    )

    def entity_action(
        name: str,
        schema: dict[vol.Marker, Any] | None,
        *,
        admin_only: bool = False,
        supports_response: SupportsResponse = SupportsResponse.NONE,
    ) -> None:
        service.async_register_platform_entity_service(
            hass,
            DOMAIN,
            name,
            entity_domain="todo",
            schema=schema,
            func=f"async_{name}",
            admin_only=admin_only,
            supports_response=supports_response,
        )

    # Managing lists and chores is for administrators.
    entity_action(
        "update_list",
        {vol.Optional("name"): cv.string, **LIST_SETTINGS},
        admin_only=True,
    )
    entity_action("delete_list", None, admin_only=True)
    entity_action(
        "add_chore",
        {vol.Required("name"): cv.string, **CHORE_SETTINGS},
        admin_only=True,
    )
    entity_action(
        "update_chore",
        {**CHORE, vol.Optional("name"): cv.string, **CHORE_SETTINGS},
        admin_only=True,
    )
    entity_action("remove_chore", CHORE, admin_only=True)

    # Doing chores is for everyone.
    entity_action("complete_chore", CHORE)
    entity_action("skip_chore", CHORE)
    entity_action("snooze_chore", CHORE)
    entity_action("mark_due", CHORE)
    entity_action("skip_window", None)
    entity_action("get_chores", None, supports_response=SupportsResponse.ONLY)
