"""Binary sensor platform for DomoLink Update."""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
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
    async_add_entities([DomoLinkPendingUpdatesBinarySensor(coordinator, entry)])


class DomoLinkPendingUpdatesBinarySensor(
    CoordinatorEntity[DomoLinkUpdateCoordinator], BinarySensorEntity
):
    """ON when at least one HACS / Marketplace update is available."""

    _attr_has_entity_name = True
    _attr_name = "Mises à jour en attente"
    _attr_device_class = BinarySensorDeviceClass.UPDATE

    def __init__(
        self, coordinator: DomoLinkUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_updates_pending"
        self._attr_device_info = _device_info(entry.entry_id)

    @property
    def is_on(self) -> bool:
        if self.coordinator.data is None:
            return False
        return self.coordinator.data.updates_available_count > 0
