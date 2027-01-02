"""Test serving the frontend bundle and registering the panel."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.chore_time import ui
from custom_components.chore_time.websocket_api import DATA_BUNDLE_VERSION, snapshot

from .common import setup_integration


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    """Stand in for the built bundle."""
    path = tmp_path / "chore-time.js"
    path.write_text("export {};")
    return path


async def test_without_frontend_nothing_is_registered(hass: HomeAssistant) -> None:
    """A Home Assistant without a UI gets no panel and no warning."""
    with patch.object(ui.panel_custom, "async_register_panel") as register:
        await setup_integration(hass)

    register.assert_not_called()
    assert DATA_BUNDLE_VERSION not in hass.data


async def test_bundle_is_served_and_panel_added(
    hass: HomeAssistant, bundle: Path
) -> None:
    """The card is loaded everywhere and the panel is for administrators."""
    hass.config.components.add("frontend")
    with (
        patch.object(ui, "BUNDLE_PATH", bundle),
        patch.object(ui.frontend, "add_extra_js_url") as add_js,
        patch.object(ui.frontend, "async_remove_panel") as remove_panel,
        patch.object(ui.panel_custom, "async_register_panel") as register,
    ):
        entry = await setup_integration(hass)

        version = hass.data[DATA_BUNDLE_VERSION]
        assert len(version) == 12
        url = f"/chore_time/chore-time.js?v={version}"
        add_js.assert_called_once_with(hass, url)
        assert register.call_args.kwargs["module_url"] == url
        assert register.call_args.kwargs["webcomponent_name"] == "chore-time-panel"
        assert register.call_args.kwargs["require_admin"] is True
        # The frontend compares this with the version it was loaded as.
        assert snapshot(hass)["bundle_version"] == version

        assert await hass.config_entries.async_unload(entry.entry_id)
        remove_panel.assert_called_once()

        # A reload adds the panel again without serving the bundle twice.
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert register.call_count == 2
        add_js.assert_called_once()


async def test_missing_bundle_is_reported(
    hass: HomeAssistant, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A checkout that was never built still loads, without its own UI."""
    hass.config.components.add("frontend")
    with (
        patch.object(ui, "BUNDLE_PATH", tmp_path / "missing.js"),
        patch.object(ui.panel_custom, "async_register_panel") as register,
    ):
        await setup_integration(hass)

    register.assert_not_called()
    assert "card and panel are not available" in caplog.text
