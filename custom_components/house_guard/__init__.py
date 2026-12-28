"""House Guard: watches the house at night and while nobody is home."""

from __future__ import annotations

import base64
from datetime import timedelta
from pathlib import Path
from typing import Any

from aiohttp import web
import voluptuous as vol

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.components.http.auth import async_sign_path
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .const import DOMAIN, IMAGE_URL, PANEL_URL, SETTINGS_SCHEMA, STATIC_URL
from .database import GuardDatabase
from .engine import SIGNAL_UPDATE, HouseGuardEngine

type HouseGuardConfigEntry = ConfigEntry[HouseGuardEngine]

PLATFORMS = [Platform.SENSOR, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
SIGNED_FOR = timedelta(hours=12)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the parts that last until Home Assistant restarts."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), False)]
    )
    hass.http.register_view(HouseGuardImageView())
    for command in (ws_subscribe, ws_save, ws_events, ws_reports, ws_delete, ws_look):
        websocket_api.async_register_command(hass, command)
    websocket_api.async_register_command(hass, ws_write)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HouseGuardConfigEntry) -> bool:
    """Start the engine and add the page to the left menu."""
    path = Path(hass.config.path(f"{DOMAIN}.db"))
    database = await hass.async_add_executor_job(GuardDatabase, path)
    engine = HouseGuardEngine(hass, database)
    await engine.async_load()
    entry.runtime_data = engine
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    version = (await async_get_integration(hass, DOMAIN)).version
    # The file time makes browsers fetch the page again when it changes.
    page = Path(__file__).parent / "frontend" / "panel.js"
    changed = int((await hass.async_add_executor_job(page.stat)).st_mtime)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL,
        webcomponent_name="house-guard-panel",
        module_url=f"{STATIC_URL}/panel.js?v={version}-{changed}",
        sidebar_title="House Guard",
        sidebar_icon="mdi:shield-home",
        require_admin=True,
    )
    entry.async_on_unload(lambda: frontend.async_remove_panel(hass, PANEL_URL))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HouseGuardConfigEntry) -> bool:
    """Stop the engine and remove the entities."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_unload()
    return unloaded


def _engine(hass: HomeAssistant) -> HouseGuardEngine | None:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data
    return None


class HouseGuardImageView(HomeAssistantView):
    """Pictures from the database, for the page and for phone alerts."""

    url = f"{IMAGE_URL}/{{event_id:[0-9]+}}/{{size:full|thumb}}"
    name = "api:house_guard:image"

    async def get(self, request: web.Request, event_id: str, size: str) -> web.Response:
        """Send a picture."""
        hass = request.app["hass"]
        engine = _engine(hass)
        image = engine and await hass.async_add_executor_job(
            engine.database.image, int(event_id), size
        )
        if not image:
            return web.Response(status=404)
        return web.Response(
            body=image,
            content_type="image/png" if image[:4] == b"\x89PNG" else "image/jpeg",
            headers={"Cache-Control": "private, max-age=86400"},
        )


def _with_links(hass: HomeAssistant, events: list[dict[str, Any]]) -> list[dict]:
    """Add links that work in an <img>, which can't log in by itself."""
    return [
        event
        | {
            size: async_sign_path(hass, f"{IMAGE_URL}/{event['id']}/{size}", SIGNED_FOR)
            for size in ("thumb", "full")
            if event["picture"]
        }
        for event in events
    ]


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "house_guard/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send the settings and status now and after every change."""
    if _engine(hass) is None:
        connection.send_error(msg["id"], "not_loaded", "House Guard is not running")
        return

    @callback
    def send() -> None:
        if engine := _engine(hass):
            connection.send_message(
                websocket_api.event_message(
                    msg["id"],
                    {
                        "settings": engine.settings,
                        "active": engine.active,
                        "duty": engine.on_duty(),
                        "report": engine.last_report and engine.last_report["id"],
                        "log": list(engine.log),
                    },
                )
            )

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(
        hass, SIGNAL_UPDATE, send
    )
    connection.send_result(msg["id"])
    send()


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "house_guard/save", vol.Required("settings"): dict}
)
@websocket_api.async_response
async def ws_save(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Save the settings from the page."""
    if (engine := _engine(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "House Guard is not running")
        return
    try:
        await engine.async_set_settings(msg["settings"])
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "house_guard/events",
        vol.Optional("before"): int,
        vol.Optional("level"): str,
    }
)
@websocket_api.async_response
async def ws_events(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send a page of events."""
    if (engine := _engine(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "House Guard is not running")
        return
    events = await hass.async_add_executor_job(
        engine.database.events, msg.get("before"), msg.get("level"), 24
    )
    connection.send_result(msg["id"], _with_links(hass, events))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "house_guard/reports", vol.Optional("before"): int}
)
@websocket_api.async_response
async def ws_reports(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send a page of reports."""
    if (engine := _engine(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "House Guard is not running")
        return
    reports = await hass.async_add_executor_job(
        engine.database.reports, msg.get("before"), 10
    )
    for report in reports:
        report["events"] = _with_links(hass, report["events"])
    connection.send_result(msg["id"], reports)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "house_guard/delete_report", vol.Required("report"): int}
)
@websocket_api.async_response
async def ws_delete(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a report."""
    if engine := _engine(hass):
        await engine.async_delete_report(msg["report"])
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "house_guard/write_report"})
@websocket_api.async_response
async def ws_write(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Write a report about the last 12 hours."""
    if (engine := _engine(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "House Guard is not running")
        return
    now = dt_util.now()
    await engine.async_write_report("now", now - timedelta(hours=12), now)
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "house_guard/look", vol.Required("item"): dict}
)
@websocket_api.async_response
async def ws_look(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Try a camera and its hint. Nothing is kept and nobody is alerted."""
    if (engine := _engine(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "House Guard is not running")
        return
    try:
        item = SETTINGS_SCHEMA({"cameras": {"items": [msg["item"]]}})["cameras"]
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    result = await engine.look(item["items"][0], "Test")
    if result["image"]:
        result["image"] = base64.b64encode(result["image"]).decode()
    connection.send_result(msg["id"], result)
