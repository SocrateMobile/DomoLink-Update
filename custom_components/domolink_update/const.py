"""Constants for DomoLink Update (HACS / Marketplace Force Refresh)."""
from __future__ import annotations

DOMAIN = "domolink_update"
NAME = "DomoLink Update"
VERSION = "1.2.2"

PANEL_URL_PATH = "domolink-update"
PANEL_TITLE = "DomoLink Update"
PANEL_ICON = "mdi:package-up"
PANEL_MODULE_URL = f"/{DOMAIN}_panel/domolink-update-panel.js?v={VERSION}"

CONF_SCAN_INTERVAL_MIN = "scan_interval_min"
CONF_CONCURRENCY = "concurrency"
CONF_GITHUB_DIRECT_CHECK = "github_direct_check"
CONF_GITHUB_TOKEN = "github_token"
CONF_INCLUDE_ALL_UPDATE_ENTITIES = "include_all_update_entities"
CONF_SHOW_SIDEBAR = "show_sidebar"
CONF_FILTER_OWNER = "filter_owner"

DEFAULT_SCAN_INTERVAL_MIN = 120  # 2 heures (0 = manuel uniquement)
DEFAULT_CONCURRENCY = 4
DEFAULT_GITHUB_DIRECT_CHECK = True
DEFAULT_INCLUDE_ALL_UPDATE_ENTITIES = False
DEFAULT_SHOW_SIDEBAR = True

SERVICE_FORCE_REFRESH = "force_refresh"
SERVICE_INSTALL_UPDATE = "install_update"
SERVICE_INSTALL_ALL = "install_all_updates"

PLATFORMS = ("sensor", "binary_sensor", "button", "switch", "update")
