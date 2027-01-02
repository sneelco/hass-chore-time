"""WebSocket API used by the Chore Time card and panel.

`chore_time/subscribe` pushes a full snapshot of every list after each change.
The data is small, and a full snapshot keeps the frontend free of merge logic.
Everything else is a command that changes something and lets the resulting
snapshot carry the new state.

Managing lists and chores is for administrators. Doing chores is for everyone.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.const import WEEKDAYS
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN
from .manager import ChoreTimeManager, validation_error
from .model import ChoreList
from .services import CHORE_SETTINGS, LIST_SETTINGS, window_from_data

DATA_MANAGER: HassKey[ChoreTimeManager] = HassKey(f"{DOMAIN}_manager")
DATA_SUBSCRIBERS: HassKey[set[Callable[[dict[str, Any]], None]]] = HassKey(
    f"{DOMAIN}_subscribers"
)
DATA_BUNDLE_VERSION: HassKey[str] = HassKey(f"{DOMAIN}_bundle_version")

CHORE_ACTIONS = ("complete", "undo", "skip", "snooze", "mark_due")

_LIST = {vol.Required("list_id"): cv.string}
_CHORE = {**_LIST, vol.Required("chore_id"): cv.string}
_LIST_KEYS = ("early_tolerance_days", "lead_days")
_CHORE_KEYS = ("notes", "recurrence", "every", "unit", "next_due")


@callback
def async_setup_websocket_api(hass: HomeAssistant) -> None:
    """Register the commands."""
    hass.data[DATA_SUBSCRIBERS] = set()
    for command in (
        ws_subscribe,
        ws_create_list,
        ws_update_list,
        ws_delete_list,
        ws_skip_window,
        ws_add_chore,
        ws_update_chore,
        ws_remove_chore,
        ws_chore_action,
        ws_chore_history,
    ):
        websocket_api.async_register_command(hass, command)


@callback
def async_set_manager(hass: HomeAssistant, manager: ChoreTimeManager | None) -> None:
    """Point the API at the loaded manager, or at nothing once it is unloaded."""
    if manager is None:
        hass.data.pop(DATA_MANAGER, None)
    else:
        hass.data[DATA_MANAGER] = manager
    async_push_snapshot(hass)


@callback
def async_push_snapshot(hass: HomeAssistant) -> None:
    """Send the current state to every subscriber."""
    if subscribers := hass.data.get(DATA_SUBSCRIBERS):
        data = snapshot(hass)
        for subscriber in list(subscribers):
            subscriber(data)


def _manager(hass: HomeAssistant) -> ChoreTimeManager:
    if (manager := hass.data.get(DATA_MANAGER)) is None:
        raise validation_error("not_loaded")
    return manager


def snapshot(hass: HomeAssistant) -> dict[str, Any]:
    """Return every list and chore as plain data."""
    manager = hass.data.get(DATA_MANAGER)
    return {
        "loaded": manager is not None,
        "bundle_version": hass.data.get(DATA_BUNDLE_VERSION),
        "lists": (
            [_list_snapshot(hass, manager, chores) for chores in manager.lists.values()]
            if manager is not None
            else []
        ),
    }


def _list_snapshot(
    hass: HomeAssistant, manager: ChoreTimeManager, chore_list: ChoreList
) -> dict[str, Any]:
    window = chore_list.window
    block = manager.chore_time_block(chore_list.id)
    upcoming = manager.next_chore_time(chore_list.id)
    return {
        "id": chore_list.id,
        "name": chore_list.name,
        "entity_id": er.async_get(hass).async_get_entity_id(
            "todo", DOMAIN, f"{chore_list.id}_todo"
        ),
        # The settings use the same names as the actions, so that a form can
        # send back what it was given.
        "window_source": window.source.value,
        "calendar": window.calendar_entity_id,
        "event_name": window.event_name or "",
        "weekdays": [WEEKDAYS[day] for day in window.weekdays],
        "start_time": window.start.isoformat(),
        "end_time": window.end.isoformat(),
        "group_consecutive_days": window.group_consecutive_days,
        "early_tolerance_days": chore_list.early_tolerance_days,
        "lead_days": chore_list.lead_days,
        "source_ok": manager.source_ok(chore_list.id),
        "chore_time": (
            {"start": block.start.isoformat(), "end": block.end.isoformat()}
            if block is not None
            else None
        ),
        "next_chore_time": upcoming.isoformat() if upcoming else None,
        "chores": [
            {
                **manager.chore_summary(chore_list, chore),
                "can_undo": chore.undo is not None,
            }
            for chore in chore_list.chores
        ],
    }


@websocket_api.websocket_command({vol.Required("type"): "chore_time/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send a snapshot now and after every change."""

    @callback
    def forward(data: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], data))

    subscribers = hass.data[DATA_SUBSCRIBERS]
    subscribers.add(forward)
    connection.subscriptions[msg["id"]] = lambda: subscribers.discard(forward)
    connection.send_result(msg["id"])
    forward(snapshot(hass))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "chore_time/list/create",
        vol.Required("name"): cv.string,
        **LIST_SETTINGS,
    }
)
@callback
def ws_create_list(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Create a list."""
    chore_list = _manager(hass).create_list(
        msg["name"],
        window=window_from_data(msg, None),
        **{key: msg[key] for key in _LIST_KEYS if key in msg},
    )
    connection.send_result(msg["id"], {"list_id": chore_list.id})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "chore_time/list/update",
        **_LIST,
        vol.Optional("name"): cv.string,
        **LIST_SETTINGS,
    }
)
@callback
def ws_update_list(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Change a list's name or settings."""
    manager = _manager(hass)
    chore_list = manager.get_list(msg["list_id"])
    manager.update_list(
        chore_list.id,
        name=msg.get("name"),
        window=window_from_data(msg, chore_list.window),
        **{key: msg[key] for key in _LIST_KEYS if key in msg},
    )
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "chore_time/list/delete", **_LIST}
)
@callback
def ws_delete_list(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a list and everything in it."""
    _manager(hass).delete_list(msg["list_id"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {vol.Required("type"): "chore_time/list/skip_window", **_LIST}
)
@callback
def ws_skip_window(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Snooze every due chore in a list to the next chore time."""
    _manager(hass).skip_window(msg["list_id"])
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "chore_time/chore/add",
        **_LIST,
        vol.Required("name"): cv.string,
        **CHORE_SETTINGS,
    }
)
@callback
def ws_add_chore(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Add a chore to a list."""
    chore = _manager(hass).add_chore(
        msg["list_id"],
        msg["name"],
        **{key: msg[key] for key in _CHORE_KEYS if key in msg},
    )
    connection.send_result(msg["id"], {"chore_id": chore.id})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "chore_time/chore/update",
        **_CHORE,
        vol.Optional("name"): cv.string,
        **CHORE_SETTINGS,
    }
)
@callback
def ws_update_chore(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Change a chore."""
    _manager(hass).update_chore(
        msg["list_id"],
        msg["chore_id"],
        name=msg.get("name"),
        **{key: msg[key] for key in _CHORE_KEYS if key in msg},
    )
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "chore_time/chore/remove", **_CHORE}
)
@callback
def ws_remove_chore(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a chore."""
    _manager(hass).remove_chore(msg["list_id"], msg["chore_id"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "chore_time/chore/action",
        **_CHORE,
        vol.Required("action"): vol.In(CHORE_ACTIONS),
    }
)
@callback
def ws_chore_action(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Complete, undo, skip, snooze or mark a chore due."""
    getattr(_manager(hass), msg["action"])(msg["list_id"], msg["chore_id"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {vol.Required("type"): "chore_time/chore/history", **_CHORE}
)
@callback
def ws_chore_history(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return what was done to a chore, newest first."""
    manager = _manager(hass)
    chore = manager.get_chore(msg["list_id"], msg["chore_id"])
    connection.send_result(
        msg["id"], {"history": list(reversed(manager.history.get(chore.id, [])))}
    )
