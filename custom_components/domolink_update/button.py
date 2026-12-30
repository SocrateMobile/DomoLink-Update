"""Button platform for DomoLink Update."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DomoLinkUpdateCoordinator
from .sensor import _device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DomoLinkUpdateCoordinator = hass.data[DOMAIN]["coordinators"][
        entry.entry_id
    ]
    async_add_entities(
        [
            DomoLinkForceRefreshButton(coordinator, entry),
            DomoLinkInstallAllUpdatesButton(coordinator, entry),
        ]
    )


class DomoLinkForceRefreshButton(
    CoordinatorEntity[DomoLinkUpdateCoordinator], ButtonEntity
):
    """Trigger an immediate forced refresh of all HACS / Marketplace repositories."""

    _attr_has_entity_name = True
    _attr_name = "Forcer l'actualisation HACS / Marketplace"
    _attr_icon = "mdi:refresh-auto"

    def __init__(
        self, coordinator: DomoLinkUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_force_refresh"
        self._attr_device_info = _device_info(entry.entry_id)

    async def async_press(self) -> None:
        await self.coordinator.async_force_refresh_all()


class DomoLinkInstallAllUpdatesButton(
    CoordinatorEntity[DomoLinkUpdateCoordinator], ButtonEntity
):
    """Install all currently available HACS / Marketplace updates in one click."""

    _attr_has_entity_name = True
    _attr_name = "Lancer toutes les mises à jour"
    _attr_icon = "mdi:download-multiple"

    def __init__(
        self, coordinator: DomoLinkUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_install_all_updates"
        self._attr_device_info = _device_info(entry.entry_id)

    async def async_press(self) -> None:
        await self.coordinator.async_install_all_updates()
