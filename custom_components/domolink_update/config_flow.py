"""Config & Options flow for DomoLink Update."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback

from .const import (
    CONF_CONCURRENCY,
    CONF_FILTER_OWNER,
    CONF_GITHUB_DIRECT_CHECK,
    CONF_GITHUB_TOKEN,
    CONF_INCLUDE_ALL_UPDATE_ENTITIES,
    CONF_SCAN_INTERVAL_MIN,
    CONF_SHOW_SIDEBAR,
    DEFAULT_CONCURRENCY,
    DEFAULT_GITHUB_DIRECT_CHECK,
    DEFAULT_INCLUDE_ALL_UPDATE_ENTITIES,
    DEFAULT_SCAN_INTERVAL_MIN,
    DEFAULT_SHOW_SIDEBAR,
    DOMAIN,
    NAME,
)


def _build_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    d = defaults or {}
    return vol.Schema(
        {
            vol.Optional(
                CONF_SCAN_INTERVAL_MIN,
                default=int(d.get(CONF_SCAN_INTERVAL_MIN, DEFAULT_SCAN_INTERVAL_MIN)),
            ): vol.All(vol.Coerce(int), vol.Range(min=0, max=1440)),
            vol.Optional(
                CONF_CONCURRENCY,
                default=int(d.get(CONF_CONCURRENCY, DEFAULT_CONCURRENCY)),
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=10)),
            vol.Optional(
                CONF_GITHUB_DIRECT_CHECK,
                default=bool(d.get(CONF_GITHUB_DIRECT_CHECK, DEFAULT_GITHUB_DIRECT_CHECK)),
            ): bool,
            vol.Optional(
                CONF_GITHUB_TOKEN,
                default=str(d.get(CONF_GITHUB_TOKEN, "") or ""),
            ): str,
            vol.Optional(
                CONF_FILTER_OWNER,
                default=str(d.get(CONF_FILTER_OWNER, "") or ""),
            ): str,
            vol.Optional(
                CONF_INCLUDE_ALL_UPDATE_ENTITIES,
                default=bool(
                    d.get(CONF_INCLUDE_ALL_UPDATE_ENTITIES, DEFAULT_INCLUDE_ALL_UPDATE_ENTITIES)
                ),
            ): bool,
            vol.Optional(
                CONF_SHOW_SIDEBAR,
                default=bool(d.get(CONF_SHOW_SIDEBAR, DEFAULT_SHOW_SIDEBAR)),
            ): bool,
        }
    )


class DomoLinkUpdateConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for DomoLink Update."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        if user_input is not None:
            return self.async_create_entry(title=NAME, data=user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=_build_schema(),
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> DomoLinkUpdateOptionsFlow:
        return DomoLinkUpdateOptionsFlow(config_entry)


class DomoLinkUpdateOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow for DomoLink Update."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = {**self._config_entry.data, **self._config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=_build_schema(current),
        )
