"""DomoLink Update — Force-refresh & monitor HACS / Marketplace updates in Home Assistant."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall

from .const import (
    CONF_SHOW_SIDEBAR,
    DEFAULT_SHOW_SIDEBAR,
    DOMAIN,
    PANEL_ICON,
    PANEL_MODULE_URL,
    PANEL_TITLE,
    PANEL_URL_PATH,
    PLATFORMS,
    SERVICE_FORCE_REFRESH,
    SERVICE_INSTALL_ALL,
    SERVICE_INSTALL_UPDATE,
)
from .coordinator import DomoLinkUpdateCoordinator

_LOGGER = logging.getLogger(__name__)


def _get_primary_coordinator(hass: HomeAssistant) -> DomoLinkUpdateCoordinator | None:
    coordinators: dict[str, DomoLinkUpdateCoordinator] = (
        hass.data.get(DOMAIN, {}).get("coordinators") or {}
    )
    return next(iter(coordinators.values()), None)


async def _async_register_panel(hass: HomeAssistant, show_sidebar: bool) -> None:
    domain_data = hass.data.setdefault(DOMAIN, {})
    frontend_dir = Path(__file__).parent / "frontend"
    if not domain_data.get("static_registered") and frontend_dir.is_dir():
        try:
            await hass.http.async_register_static_paths(
                [
                    StaticPathConfig(
                        f"/{DOMAIN}_panel",
                        str(frontend_dir),
                        cache_headers=False,
                    )
                ]
            )
            domain_data["static_registered"] = True
        except Exception as err:
            _LOGGER.debug("Static path registration skipped: %s", err)

    if show_sidebar and not domain_data.get("panel_registered"):
        try:
            frontend.async_register_built_in_panel(
                hass,
                component_name="custom",
                sidebar_title=PANEL_TITLE,
                sidebar_icon=PANEL_ICON,
                frontend_url_path=PANEL_URL_PATH,
                config={
                    "_panel_custom": {
                        "name": "domolink-update-panel",
                        "embed_iframe": False,
                        "trust_external": False,
                        "module_url": PANEL_MODULE_URL,
                    }
                },
                require_admin=True,
            )
            domain_data["panel_registered"] = True
        except Exception as err:
            _LOGGER.debug("Sidebar panel registration skipped: %s", err)
    elif not show_sidebar and domain_data.get("panel_registered"):
        try:
            frontend.async_remove_panel(hass, PANEL_URL_PATH)
        except Exception:
            pass
        domain_data["panel_registered"] = False


async def async_set_sidebar_visible(
    hass: HomeAssistant, entry: ConfigEntry, visible: bool
) -> None:
    """Dynamically show or hide the DomoLink Update sidebar panel and persist option."""
    await _async_register_panel(hass, visible)
    new_options = {**entry.options, CONF_SHOW_SIDEBAR: bool(visible)}
    if entry.options.get(CONF_SHOW_SIDEBAR) != bool(visible):
        hass.config_entries.async_update_entry(entry, options=new_options)


def _register_ws_commands(hass: HomeAssistant) -> None:
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("ws_registered"):
        return

    @websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/progress"})
    @websocket_api.async_response
    async def ws_progress(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        coord = _get_primary_coordinator(hass)
        if coord is None:
            connection.send_result(
                msg["id"],
                {"scanning": False, "current": 0, "total": 0, "pct": 0, "current_repo": "", "updates_found": 0},
            )
            return
        connection.send_result(msg["id"], coord.get_progress())

    @websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/dashboard"})
    @websocket_api.async_response
    async def ws_dashboard(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        coord = _get_primary_coordinator(hass)
        if coord is None or coord.data is None:
            connection.send_result(msg["id"], {"repositories": [], "total_repositories": 0, "updates_available_count": 0})
            return
        connection.send_result(msg["id"], coord.data.to_dict())

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/force_refresh",
            vol.Optional("repository"): str,
            vol.Optional("include_github_check"): bool,
        }
    )
    @websocket_api.async_response
    async def ws_force_refresh(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        coord = _get_primary_coordinator(hass)
        if coord is None:
            connection.send_error(msg["id"], "not_ready", "DomoLink Update coordinator not loaded")
            return
        snap = await coord.async_force_refresh_all(
            target_repository=msg.get("repository"),
            include_github_check=msg.get("include_github_check"),
        )
        connection.send_result(msg["id"], snap.to_dict())

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/install_update",
            vol.Optional("entity_id"): str,
            vol.Optional("repository"): str,
            vol.Optional("version"): str,
        }
    )
    @websocket_api.async_response
    async def ws_install_update(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        coord = _get_primary_coordinator(hass)
        if coord is None:
            connection.send_error(msg["id"], "not_ready", "DomoLink Update coordinator not loaded")
            return
        try:
            await coord.async_install_repository(
                repository=msg.get("repository"),
                entity_id=msg.get("entity_id"),
                version=msg.get("version"),
            )
            connection.send_result(msg["id"], {"ok": True, "dashboard": coord.data.to_dict() if coord.data else {}})
        except Exception as err:
            connection.send_error(msg["id"], "install_failed", str(err))

    @websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/install_all_updates"})
    @websocket_api.async_response
    async def ws_install_all_updates(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        coord = _get_primary_coordinator(hass)
        if coord is None:
            connection.send_error(msg["id"], "not_ready", "DomoLink Update coordinator not loaded")
            return
        try:
            res = await coord.async_install_all_updates()
            connection.send_result(
                msg["id"],
                {
                    "ok": True,
                    **res,
                    "dashboard": coord.data.to_dict() if coord.data else {},
                },
            )
        except Exception as err:
            connection.send_error(msg["id"], "install_all_failed", str(err))

    websocket_api.async_register_command(hass, ws_progress)
    websocket_api.async_register_command(hass, ws_dashboard)
    websocket_api.async_register_command(hass, ws_force_refresh)
    websocket_api.async_register_command(hass, ws_install_update)
    websocket_api.async_register_command(hass, ws_install_all_updates)
    domain_data["ws_registered"] = True


def _register_services(hass: HomeAssistant) -> None:
    if not hass.services.has_service(DOMAIN, SERVICE_FORCE_REFRESH):

        async def _handle_force_refresh(call: ServiceCall) -> None:
            coord = _get_primary_coordinator(hass)
            if coord is not None:
                await coord.async_force_refresh_all(
                    target_repository=call.data.get("repository"),
                    include_github_check=call.data.get("include_github_check"),
                )

        hass.services.async_register(
            DOMAIN,
            SERVICE_FORCE_REFRESH,
            _handle_force_refresh,
            schema=vol.Schema(
                {
                    vol.Optional("repository"): str,
                    vol.Optional("include_github_check"): bool,
                }
            ),
        )

    if not hass.services.has_service(DOMAIN, SERVICE_INSTALL_UPDATE):

        async def _handle_install_update(call: ServiceCall) -> None:
            coord = _get_primary_coordinator(hass)
            if coord is not None:
                await coord.async_install_repository(
                    repository=call.data.get("repository"),
                    entity_id=call.data.get("entity_id"),
                    version=call.data.get("version"),
                )

        hass.services.async_register(
            DOMAIN,
            SERVICE_INSTALL_UPDATE,
            _handle_install_update,
            schema=vol.Schema(
                {
                    vol.Optional("entity_id"): str,
                    vol.Optional("repository"): str,
                    vol.Optional("version"): str,
                }
            ),
        )

    if not hass.services.has_service(DOMAIN, SERVICE_INSTALL_ALL):

        async def _handle_install_all(_call: ServiceCall) -> None:
            coord = _get_primary_coordinator(hass)
            if coord is not None:
                await coord.async_install_all_updates()

        hass.services.async_register(
            DOMAIN,
            SERVICE_INSTALL_ALL,
            _handle_install_all,
            schema=vol.Schema({}),
        )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up DomoLink Update from a config entry."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    coordinators: dict[str, DomoLinkUpdateCoordinator] = domain_data.setdefault(
        "coordinators", {}
    )

    coordinator = DomoLinkUpdateCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    coordinators[entry.entry_id] = coordinator

    show_sidebar = bool(
        entry.options.get(
            CONF_SHOW_SIDEBAR,
            entry.data.get(CONF_SHOW_SIDEBAR, DEFAULT_SHOW_SIDEBAR),
        )
    )
    await _async_register_panel(hass, show_sidebar)
    _register_ws_commands(hass)
    _register_services(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        domain_data = hass.data.get(DOMAIN, {})
        coordinators = domain_data.get("coordinators", {})
        coordinators.pop(entry.entry_id, None)
        if not coordinators and domain_data.get("panel_registered"):
            try:
                frontend.async_remove_panel(hass, PANEL_URL_PATH)
            except Exception:
                pass
            domain_data["panel_registered"] = False
    return unload_ok
