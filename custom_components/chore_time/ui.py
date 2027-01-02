"""Serves the frontend bundle and registers the card and the sidebar panel.

The bundle holds both the dashboard card and the panel. It is built from
`frontend/` in the repository and is not committed, so a checkout that was
never built has no bundle. The integration then works without its own UI.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .websocket_api import DATA_BUNDLE_VERSION

_LOGGER = logging.getLogger(__name__)

BUNDLE_PATH = Path(__file__).parent / "frontend" / "chore-time.js"
BUNDLE_URL = f"/{DOMAIN}/chore-time.js"
PANEL_URL_PATH = "chore-time"
PANEL_ELEMENT = "chore-time-panel"


def _bundle_version() -> str | None:
    """Return a short hash of the bundle, or None when there is no bundle."""
    try:
        return hashlib.sha256(BUNDLE_PATH.read_bytes()).hexdigest()[:12]
    except OSError:
        return None


async def async_setup_ui(hass: HomeAssistant) -> None:
    """Serve the bundle, load it on every dashboard and add the panel."""
    if "frontend" not in hass.config.components:
        return

    if DATA_BUNDLE_VERSION not in hass.data:
        version = await hass.async_add_executor_job(_bundle_version)
        if version is None:
            _LOGGER.warning(
                "The Chore Time card and panel are not available: %s is missing. "
                "Install a release, or build the frontend from the repository",
                BUNDLE_PATH,
            )
            return
        # The hash is part of the URL, so a new bundle is never served from a
        # browser's cache of the old one.
        await hass.http.async_register_static_paths(
            [StaticPathConfig(BUNDLE_URL, str(BUNDLE_PATH), cache_headers=True)]
        )
        frontend.add_extra_js_url(hass, f"{BUNDLE_URL}?v={version}")
        hass.data[DATA_BUNDLE_VERSION] = version

    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_ELEMENT,
        sidebar_title="Chores",
        sidebar_icon="mdi:broom",
        module_url=f"{BUNDLE_URL}?v={hass.data[DATA_BUNDLE_VERSION]}",
        require_admin=True,
        config={},
    )


@callback
def async_remove_ui(hass: HomeAssistant) -> None:
    """Take the panel out of the sidebar. The card stays loaded."""
    if DATA_BUNDLE_VERSION in hass.data:
        frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)
