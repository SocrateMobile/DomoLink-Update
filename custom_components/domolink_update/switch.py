"""Switch platform for DomoLink Update (sidebar panel visibility toggle)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import async_set_sidebar_visible
from .const import CONF_SHOW_SIDEBAR, DEFAULT_SHOW_SIDEBAR
from .sensor import _device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([DomoLinkSidebarSwitch(hass, entry)])


class DomoLinkSidebarSwitch(SwitchEntity):
    """Toggle visibility of the DomoLink Update left sidebar panel."""

    _attr_has_entity_name = True
    _attr_name = "Panneau latéral visible"
    _attr_icon = "mdi:dock-left"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_sidebar_visible"
        self._attr_device_info = _device_info(entry.entry_id)

    @property
    def is_on(self) -> bool:
        if CONF_SHOW_SIDEBAR in self._entry.options:
            return bool(self._entry.options[CONF_SHOW_SIDEBAR])
        return bool(self._entry.data.get(CONF_SHOW_SIDEBAR, DEFAULT_SHOW_SIDEBAR))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await async_set_sidebar_visible(self.hass, self._entry, True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await async_set_sidebar_visible(self.hass, self._entry, False)
        self.async_write_ha_state()
