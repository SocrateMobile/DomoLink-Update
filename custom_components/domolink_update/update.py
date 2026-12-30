"""Update platform for DomoLink Update — surfaces detected HACS / Marketplace updates natively in HA."""
from __future__ import annotations

from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DomoLinkUpdateCoordinator, TrackedRepository
from .sensor import _device_info


def _make_unique_id(entry_id: str, repo_key: str) -> str:
    safe_slug = (
        repo_key.lower()
        .replace("/", "_")
        .replace("-", "_")
        .replace(".", "_")
    )
    return f"{entry_id}_upd_{safe_slug}"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up fallback UpdateEntity items only when HACS/Marketplace hasn't surfaced them."""
    coordinator: DomoLinkUpdateCoordinator = hass.data[DOMAIN]["coordinators"][
        entry.entry_id
    ]
    known_keys: set[str] = set()

    @callback
    def _sync_entities() -> None:
        snap = coordinator.data
        if snap is None:
            return
        active_fallback_uids: set[str] = set()
        new_entities: list[DomoLinkRepoUpdateEntity] = []
        for repo in snap.repositories:
            # Only create a fallback DomoLink Update entity when HACS/Marketplace
            # has NOT already surfaced its own native update.* entity as pending.
            if not repo.update_available or repo.store_update_active:
                continue
            rkey = repo.full_name or repo.repo_id
            if not rkey:
                continue
            active_fallback_uids.add(_make_unique_id(entry.entry_id, rkey))
            if rkey in known_keys:
                continue
            known_keys.add(rkey)
            new_entities.append(DomoLinkRepoUpdateEntity(coordinator, entry, rkey))

        # Clean up stale/redundant fallback update.* entities from HA entity registry
        # so no "Unavailable" ghost entities remain on the device page.
        try:
            ent_reg = er.async_get(hass)
            prefix = f"{entry.entry_id}_upd_"
            to_remove = [
                ent.entity_id
                for ent in list(ent_reg.entities.values())
                if ent.platform == DOMAIN
                and ent.domain == "update"
                and str(ent.unique_id or "").startswith(prefix)
                and ent.unique_id not in active_fallback_uids
            ]
            for eid in to_remove:
                ent_reg.async_remove(eid)
        except Exception:
            pass

        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class DomoLinkRepoUpdateEntity(
    CoordinatorEntity[DomoLinkUpdateCoordinator], UpdateEntity
):
    """Native Home Assistant UpdateEntity for a HACS / Marketplace repository."""

    _attr_has_entity_name = True
    _attr_supported_features = (
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
    )

    def __init__(
        self,
        coordinator: DomoLinkUpdateCoordinator,
        entry: ConfigEntry,
        repo_key: str,
    ) -> None:
        super().__init__(coordinator)
        self._repo_key = repo_key
        self._attr_unique_id = _make_unique_id(entry.entry_id, repo_key)
        self._attr_device_info = _device_info(entry.entry_id)
        self._installing = False

    def _repo(self) -> TrackedRepository | None:
        snap = self.coordinator.data
        if snap is None:
            return None
        for r in snap.repositories:
            if (r.full_name or r.repo_id) == self._repo_key:
                return r
        return None

    @property
    def name(self) -> str:
        r = self._repo()
        return r.name if r else self._repo_key

    @property
    def title(self) -> str | None:
        r = self._repo()
        return f"{r.name} ({r.store.upper()})" if r else self._repo_key

    @property
    def installed_version(self) -> str | None:
        r = self._repo()
        return (r.installed_version or None) if r else None

    @property
    def latest_version(self) -> str | None:
        r = self._repo()
        if not r:
            return None
        return r.available_version or r.installed_version or None

    @property
    def release_url(self) -> str | None:
        r = self._repo()
        return (r.release_url or None) if r else None

    @property
    def in_progress(self) -> bool:
        r = self._repo()
        return self._installing or bool(r and r.in_progress)

    @property
    def available(self) -> bool:
        r = self._repo()
        # Avoid duplicate entry in Settings -> Updates once HACS/Marketplace surfaces it natively
        return r is not None and not r.store_update_active

    async def async_install(
        self, version: str | None, backup: bool, **kwargs: Any
    ) -> None:
        """Install the update via HACS / Marketplace store or native update.* entity."""
        r = self._repo()
        self._installing = True
        self.async_write_ha_state()
        try:
            await self.coordinator.async_install_repository(
                repository=self._repo_key,
                entity_id=r.update_entity_id if r else None,
                version=version or (r.available_version if r else None),
            )
        finally:
            self._installing = False
            self.async_write_ha_state()
