"""Sensor platform for DomoLink Update."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, NAME, VERSION
from .coordinator import DomoLinkUpdateCoordinator


def _device_info(entry_id: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry_id)},
        name=NAME,
        manufacturer="DomoLink",
        model="HACS / Marketplace Force Refresh",
        sw_version=VERSION,
    )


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
            DomoLinkUpdatesAvailableSensor(coordinator, entry),
            DomoLinkUpdatesListSensor(coordinator, entry),
            DomoLinkTrackedReposSensor(coordinator, entry),
            DomoLinkLastScanSensor(coordinator, entry),
        ]
    )


class DomoLinkUpdatesAvailableSensor(
    CoordinatorEntity[DomoLinkUpdateCoordinator], SensorEntity
):
    """Number of pending updates across HACS / Marketplace."""

    _attr_has_entity_name = True
    _attr_name = "Mises à jour disponibles"
    _attr_icon = "mdi:package-up"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: DomoLinkUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_updates_available"
        self._attr_device_info = _device_info(entry.entry_id)

    @property
    def native_value(self) -> int:
        if self.coordinator.data is None:
            return 0
        return self.coordinator.data.updates_available_count

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        snap = self.coordinator.data
        if snap is None:
            return {}
        pending = [
            {
                "name": r.name,
                "full_name": r.full_name,
                "store": r.store,
                "category": r.category,
                "installed": r.installed_version,
                "available": r.available_version,
                "entity_id": r.update_entity_id,
                "release_url": r.release_url,
            }
            for r in snap.repositories
            if r.update_available
        ]
        return {
            "stores_detected": snap.stores_detected,
            "pending_updates": pending,
            "github_rate_remaining": snap.github_rate_remaining,
            "github_rate_limit": snap.github_rate_limit,
        }


class DomoLinkUpdatesListSensor(
    CoordinatorEntity[DomoLinkUpdateCoordinator], SensorEntity
):
    """Human-readable summary of available updates right on the device card."""

    _attr_has_entity_name = True
    _attr_name = "Détail des mises à jour"
    _attr_icon = "mdi:format-list-bulleted"

    def __init__(
        self, coordinator: DomoLinkUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_updates_list"
        self._attr_device_info = _device_info(entry.entry_id)

    @property
    def native_value(self) -> str:
        snap = self.coordinator.data
        if snap is None:
            return "Aucune"
        pending = [
            f"{r.name} ({r.available_version})" if r.available_version else r.name
            for r in snap.repositories
            if r.update_available
        ]
        if not pending:
            return "Aucune"
        joined = ", ".join(pending)
        return joined[:252] + "…" if len(joined) > 255 else joined


class DomoLinkTrackedReposSensor(
    CoordinatorEntity[DomoLinkUpdateCoordinator], SensorEntity
):
    """Total installed HACS / Marketplace repositories tracked."""

    _attr_has_entity_name = True
    _attr_name = "Dépôts installés"
    _attr_icon = "mdi:package-variant-closed"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: DomoLinkUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_total_repositories"
        self._attr_device_info = _device_info(entry.entry_id)

    @property
    def native_value(self) -> int:
        if self.coordinator.data is None:
            return 0
        return self.coordinator.data.total_repositories


class DomoLinkLastScanSensor(
    CoordinatorEntity[DomoLinkUpdateCoordinator], SensorEntity
):
    """Timestamp of the last forced refresh."""

    _attr_has_entity_name = True
    _attr_name = "Dernière analyse forcée"
    _attr_icon = "mdi:clock-check-outline"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(
        self, coordinator: DomoLinkUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_last_scan"
        self._attr_device_info = _device_info(entry.entry_id)

    @property
    def native_value(self) -> datetime | None:
        snap = self.coordinator.data
        if snap is None or not snap.last_scan_iso:
            return None
        try:
            return datetime.fromisoformat(snap.last_scan_iso)
        except ValueError:
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        snap = self.coordinator.data
        if snap is None:
            return {}
        return {
            "duration_seconds": snap.last_scan_duration_s,
            "refreshed_count": snap.last_scan_refreshed,
            "errors_count": snap.last_scan_errors,
            "forced": snap.last_scan_forced,
        }
