"""Test the WebSocket API used by the card and the panel."""

from __future__ import annotations

from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.models import User
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.typing import (
    MockHAClientWebSocket,
    WebSocketGenerator,
)

from custom_components.chore_time.manager import ChoreTimeManager
from custom_components.chore_time.model import ChoreStatus, Recurrence, WindowSource

from .common import local, setup_integration, setup_manager, weekend_window


async def connect(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, user: User
) -> MockHAClientWebSocket:
    """Open a WebSocket connection as a user.

    The token is made here, not by a fixture, so that it is issued at the
    frozen time and does not count as expired.
    """
    refresh_token = await hass.auth.async_create_refresh_token(
        user, "https://example.com/app"
    )
    return await hass_ws_client(
        hass, hass.auth.async_create_access_token(refresh_token)
    )


async def command(
    client: MockHAClientWebSocket, type_: str, **data: Any
) -> dict[str, Any]:
    """Send a command and return its response."""
    await client.send_json_auto_id({"type": f"chore_time/{type_}", **data})
    while True:
        response = await client.receive_json()
        if response["type"] == "result":
            return response


async def subscribe(client: MockHAClientWebSocket) -> dict[str, Any]:
    """Subscribe and return the first snapshot."""
    await client.send_json_auto_id({"type": "chore_time/subscribe"})
    assert (await client.receive_json())["success"]
    return (await client.receive_json())["event"]


@pytest.fixture
async def manager(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> ChoreTimeManager:
    """Return a manager with one weekend list, on a Saturday morning."""
    freezer.move_to(local(2027, 1, 9, 8))
    manager = await setup_manager(hass)
    manager.create_list("Weekend Chores", window=weekend_window(), lead_days=1)
    await hass.async_block_till_done()
    return manager


async def test_snapshot(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_admin_user: User,
    manager: ChoreTimeManager,
) -> None:
    """The first message describes every list in the vocabulary of the actions."""
    (chore_list,) = manager.lists.values()
    manager.add_chore(
        chore_list.id, "Mow Lawn", recurrence=Recurrence.INTERVAL, every=2
    )
    client = await connect(hass, hass_ws_client, hass_admin_user)

    data = await subscribe(client)

    assert data["loaded"] is True
    (listed,) = data["lists"]
    assert listed["id"] == chore_list.id
    assert listed["name"] == "Weekend Chores"
    assert listed["entity_id"] == "todo.weekend_chores"
    assert listed["window_source"] == "weekly"
    assert listed["weekdays"] == ["sat", "sun"]
    assert listed["start_time"] == "07:00:00"
    assert listed["end_time"] == "18:00:00"
    assert listed["lead_days"] == 1
    assert listed["early_tolerance_days"] == 3
    assert listed["source_ok"] is True
    assert listed["chore_time"] == {
        "start": local(2027, 1, 9, 7).isoformat(),
        "end": local(2027, 1, 9, 18).isoformat(),
    }
    assert listed["next_chore_time"] == local(2027, 1, 10, 7).isoformat()
    (chore,) = listed["chores"]
    assert chore["name"] == "Mow Lawn"
    assert chore["status"] == "due"
    assert chore["recurrence"] == "interval"
    assert chore["every"] == 2
    assert chore["can_undo"] is False


async def test_changes_are_pushed(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_admin_user: User,
    manager: ChoreTimeManager,
) -> None:
    """Every change arrives as a new snapshot, whoever made it."""
    (chore_list,) = manager.lists.values()
    chore = manager.add_chore(
        chore_list.id, "Mow Lawn", recurrence=Recurrence.INTERVAL, every=2
    )
    client = await connect(hass, hass_ws_client, hass_admin_user)
    await subscribe(client)

    # A change made outside the WebSocket API, as an action would.
    manager.complete(chore_list.id, chore.id)

    pushed = (await client.receive_json())["event"]["lists"][0]["chores"][0]
    assert pushed["status"] == "done"
    assert pushed["can_undo"] is True
    assert pushed["target"] == "2027-01-23"
    # Two weeks on is a Saturday, and the list shows chores a day early.
    assert pushed["next_due"] == local(2027, 1, 22).isoformat()


async def test_manage_lists(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_admin_user: User,
    manager: ChoreTimeManager,
) -> None:
    """Lists can be created, changed and deleted."""
    client = await connect(hass, hass_ws_client, hass_admin_user)

    created = await command(
        client,
        "list/create",
        name="Daily",
        window_source="weekly",
        weekdays=["mon", "wed"],
        start_time="08:00:00",
        end_time="09:30:00",
        early_tolerance_days=0,
    )
    assert created["success"]
    list_id = created["result"]["list_id"]
    daily = manager.lists[list_id]
    assert daily.window.source is WindowSource.WEEKLY
    assert daily.window.weekdays == [0, 2]
    assert daily.early_tolerance_days == 0

    updated = await command(
        client,
        "list/update",
        list_id=list_id,
        name="Weekdays",
        weekdays=["tue"],
        lead_days=2,
    )
    assert updated["success"]
    assert daily.name == "Weekdays"
    assert daily.window.weekdays == [1]
    # What was not sent stays as it was.
    assert daily.window.start.isoformat() == "08:00:00"
    assert daily.lead_days == 2

    assert (await command(client, "list/delete", list_id=list_id))["success"]
    assert list_id not in manager.lists


async def test_manage_chores(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_admin_user: User,
    manager: ChoreTimeManager,
) -> None:
    """Chores can be added, changed, worked and removed."""
    (chore_list,) = manager.lists.values()
    client = await connect(hass, hass_ws_client, hass_admin_user)

    added = await command(
        client,
        "chore/add",
        list_id=chore_list.id,
        name="Mow Lawn",
        recurrence="interval",
        every=2,
        unit="weeks",
        notes="Front and back",
    )
    assert added["success"]
    chore = chore_list.chore(added["result"]["chore_id"])
    assert chore is not None
    assert chore.recurrence is Recurrence.INTERVAL
    assert chore.notes == "Front and back"
    ids = {"list_id": chore_list.id, "chore_id": chore.id}

    assert (await command(client, "chore/update", **ids, name="Mow", every=3))[
        "success"
    ]
    assert (chore.name, chore.every) == ("Mow", 3)

    for action, status in (
        ("complete", ChoreStatus.DONE),
        ("undo", ChoreStatus.DUE),
        ("snooze", ChoreStatus.SNOOZED),
        ("mark_due", ChoreStatus.DUE),
        ("skip", ChoreStatus.DONE),
    ):
        assert (await command(client, "chore/action", **ids, action=action))["success"]
        assert chore.status is status, action

    history = await command(client, "chore/history", **ids)
    assert [entry["action"] for entry in history["result"]["history"]] == [
        "skipped",
        "marked_due",
        "snoozed",
        "undone",
        "completed",
    ]

    assert (await command(client, "chore/update", **ids, next_due="2027-03-06"))[
        "success"
    ]
    assert chore.target is not None
    assert chore.target.isoformat() == "2027-03-06"

    assert (await command(client, "chore/remove", **ids))["success"]
    assert chore_list.chores == []


async def test_skip_window(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_admin_user: User,
    manager: ChoreTimeManager,
) -> None:
    """Skipping the chore time snoozes everything that is due."""
    (chore_list,) = manager.lists.values()
    chore = manager.add_chore(chore_list.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)
    client = await connect(hass, hass_ws_client, hass_admin_user)

    assert (await command(client, "list/skip_window", list_id=chore_list.id))["success"]

    assert chore.status is ChoreStatus.SNOOZED


async def test_errors_carry_a_readable_message(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_admin_user: User,
    manager: ChoreTimeManager,
) -> None:
    """A refused change comes back with text the UI can show as it is."""
    client = await connect(hass, hass_ws_client, hass_admin_user)

    response = await command(client, "list/create", name="weekend chores")

    assert not response["success"]
    assert response["error"]["translation_key"] == "list_exists"
    # Home Assistant drops the full stop at the end of the message.
    assert (
        response["error"]["message"].rstrip(".")
        == 'A chore list named "weekend chores" already exists'
    )


async def test_managing_needs_an_admin(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_user: User,
    manager: ChoreTimeManager,
) -> None:
    """Other users can see and do chores, but not manage them."""
    (chore_list,) = manager.lists.values()
    chore = manager.add_chore(chore_list.id, "Mow Lawn", recurrence=Recurrence.INTERVAL)
    ids = {"list_id": chore_list.id, "chore_id": chore.id}
    client = await connect(hass, hass_ws_client, hass_read_only_user)

    assert len((await subscribe(client))["lists"]) == 1

    for type_, data in (
        ("list/create", {"name": "Another"}),
        ("list/update", {"list_id": chore_list.id, "name": "Renamed"}),
        ("list/delete", {"list_id": chore_list.id}),
        ("chore/add", {"list_id": chore_list.id, "name": "Another"}),
        ("chore/update", {**ids, "name": "Renamed"}),
        ("chore/remove", ids),
    ):
        response = await command(client, type_, **data)
        assert not response["success"], type_
        assert response["error"]["code"] == "unauthorized", type_
    assert chore_list.name == "Weekend Chores"
    assert [chore.name for chore in chore_list.chores] == ["Mow Lawn"]

    assert (await command(client, "chore/action", **ids, action="complete"))["success"]
    assert chore.status is ChoreStatus.DONE


async def test_unloading_tells_subscribers(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_admin_user: User,
) -> None:
    """A subscription outlives a reload of the integration."""
    entry = await setup_integration(hass)
    entry.runtime_data.create_list("Weekend Chores")
    await hass.async_block_till_done()
    client = await connect(hass, hass_ws_client, hass_admin_user)
    assert (await subscribe(client))["loaded"] is True

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    unloaded = (await client.receive_json())["event"]
    assert unloaded == {"loaded": False, "bundle_version": None, "lists": []}
    refused = await command(client, "list/create", name="Another")
    assert refused["error"]["translation_key"] == "not_loaded"

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    while not (reloaded := (await client.receive_json())["event"])["loaded"]:
        pass
    assert [listed["name"] for listed in reloaded["lists"]] == ["Weekend Chores"]
