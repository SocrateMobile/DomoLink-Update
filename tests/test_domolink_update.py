"""Unit tests for DomoLink Update (HACS / Marketplace Force Refresh)."""
from __future__ import annotations

import asyncio
from enum import StrEnum
from pathlib import Path
import sys
import types
from typing import Any
from unittest.mock import AsyncMock, MagicMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _install_ha_stubs() -> None:
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    sys.modules["homeassistant"] = ha

    core = types.ModuleType("homeassistant.core")

    class HomeAssistant:
        def __init__(self) -> None:
            self.data: dict[str, Any] = {}
            self.services = MagicMock()
            self.services.async_call = AsyncMock()
            self.services.has_service = MagicMock(return_value=False)
            self.services.async_register = MagicMock()
            self.states = MagicMock()
            self.states.get = MagicMock(return_value=None)
            self.states.async_all = MagicMock(return_value=[])
            self.http = MagicMock()
            self.http.async_register_static_paths = AsyncMock()
            self.config_entries = MagicMock()
            self.config_entries.async_forward_entry_setups = AsyncMock()
            self.config_entries.async_unload_platforms = AsyncMock(return_value=True)
            self.config_entries.async_reload = AsyncMock()

    core.HomeAssistant = HomeAssistant
    core.ServiceCall = MagicMock
    core.callback = lambda fn: fn
    sys.modules["homeassistant.core"] = core

    ce = types.ModuleType("homeassistant.config_entries")

    class ConfigEntry:
        def __init__(self, entry_id: str = "e1", data: dict | None = None, options: dict | None = None) -> None:
            self.entry_id = entry_id
            self.data = data or {}
            self.options = options or {}

        def async_on_unload(self, _cb: Any) -> None:
            pass

        def add_update_listener(self, _cb: Any) -> Any:
            return _cb

    class ConfigFlow:
        def __init_subclass__(cls, **kwargs: Any) -> None:
            pass

    class OptionsFlow:
        pass

    ce.ConfigEntry = ConfigEntry
    ce.ConfigFlow = ConfigFlow
    ce.ConfigFlowResult = dict
    ce.OptionsFlow = OptionsFlow
    sys.modules["homeassistant.config_entries"] = ce

    helpers = types.ModuleType("homeassistant.helpers")
    sys.modules["homeassistant.helpers"] = helpers

    er_mod = types.ModuleType("homeassistant.helpers.entity_registry")
    er_mod.async_get = MagicMock(return_value=MagicMock(entities={}))
    sys.modules["homeassistant.helpers.entity_registry"] = er_mod

    aio_mod = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aio_mod.async_get_clientsession = MagicMock()
    sys.modules["homeassistant.helpers.aiohttp_client"] = aio_mod

    dr_mod = types.ModuleType("homeassistant.helpers.device_registry")
    dr_mod.DeviceInfo = dict
    sys.modules["homeassistant.helpers.device_registry"] = dr_mod

    ep_mod = types.ModuleType("homeassistant.helpers.entity_platform")
    ep_mod.AddEntitiesCallback = Any
    sys.modules["homeassistant.helpers.entity_platform"] = ep_mod

    uc_mod = types.ModuleType("homeassistant.helpers.update_coordinator")

    class DataUpdateCoordinator:
        def __class_getitem__(cls, _item: Any) -> Any:
            return cls

        def __init__(self, hass: Any, logger: Any, *, name: str, update_interval: Any = None) -> None:
            self.hass = hass
            self.logger = logger
            self.name = name
            self.update_interval = update_interval
            self.data: Any = None

        def async_set_updated_data(self, data: Any) -> None:
            self.data = data
            for cb in list(getattr(self, "_listeners", [])):
                cb()

        def async_add_listener(self, cb: Any) -> Any:
            self._listeners = getattr(self, "_listeners", [])
            self._listeners.append(cb)
            return lambda: self._listeners.remove(cb) if cb in self._listeners else None

        async def async_config_entry_first_refresh(self) -> None:
            self.data = await self._async_update_data()

    class CoordinatorEntity:
        def __class_getitem__(cls, _item: Any) -> Any:
            return cls

        def __init__(self, coordinator: Any) -> None:
            self.coordinator = coordinator

    uc_mod.DataUpdateCoordinator = DataUpdateCoordinator
    uc_mod.CoordinatorEntity = CoordinatorEntity
    sys.modules["homeassistant.helpers.update_coordinator"] = uc_mod

    comp = types.ModuleType("homeassistant.components")
    sys.modules["homeassistant.components"] = comp

    fe = types.ModuleType("homeassistant.components.frontend")
    fe.async_register_built_in_panel = MagicMock()
    fe.async_remove_panel = MagicMock()
    comp.frontend = fe
    sys.modules["homeassistant.components.frontend"] = fe

    ws = types.ModuleType("homeassistant.components.websocket_api")
    ws.websocket_command = lambda _schema: (lambda fn: fn)
    ws.async_response = lambda fn: fn
    ws.async_register_command = MagicMock()
    ws.ActiveConnection = Any
    comp.websocket_api = ws
    sys.modules["homeassistant.components.websocket_api"] = ws

    http = types.ModuleType("homeassistant.components.http")
    http.StaticPathConfig = MagicMock
    sys.modules["homeassistant.components.http"] = http

    sensor = types.ModuleType("homeassistant.components.sensor")
    sensor.SensorDeviceClass = type("SensorDeviceClass", (), {"TIMESTAMP": "timestamp"})
    sensor.SensorStateClass = type("SensorStateClass", (), {"MEASUREMENT": "measurement"})
    sensor.SensorEntity = type("SensorEntity", (), {})
    sys.modules["homeassistant.components.sensor"] = sensor

    bs = types.ModuleType("homeassistant.components.binary_sensor")
    bs.BinarySensorDeviceClass = type("BinarySensorDeviceClass", (), {"UPDATE": "update"})
    bs.BinarySensorEntity = type("BinarySensorEntity", (), {})
    sys.modules["homeassistant.components.binary_sensor"] = bs

    btn = types.ModuleType("homeassistant.components.button")
    btn.ButtonEntity = type("ButtonEntity", (), {})
    sys.modules["homeassistant.components.button"] = btn

    sw = types.ModuleType("homeassistant.components.switch")
    sw.SwitchEntity = type("SwitchEntity", (), {"async_write_ha_state": lambda self: None})
    sys.modules["homeassistant.components.switch"] = sw

    upd = types.ModuleType("homeassistant.components.update")
    from enum import IntFlag

    class UpdateEntityFeature(IntFlag):
        INSTALL = 1
        PROGRESS = 16

    class UpdateEntity:
        def async_write_ha_state(self) -> None:
            pass

    upd.UpdateEntity = UpdateEntity
    upd.UpdateEntityFeature = UpdateEntityFeature
    sys.modules["homeassistant.components.update"] = upd


_install_ha_stubs()

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from custom_components.domolink_update.coordinator import (
    DomoLinkUpdateCoordinator,
    _normalize_version,
    _versions_differ,
)


class _FakeRepoData:
    def __init__(
        self,
        rid: str,
        full_name: str,
        inst: str,
        avail: str,
        cat: str = "integration",
        custom: bool = False,
        installed: bool = True,
    ) -> None:
        self.id = rid
        self.full_name = full_name
        self.name = full_name.split("/")[-1]
        self.category = cat
        self.custom = custom
        self.installed = installed
        self.installed_version = inst
        self.last_version = avail


class _FakeRepo:
    def __init__(
        self,
        rid: str,
        full_name: str,
        inst: str,
        avail: str,
        next_avail: str | None = None,
        custom: bool = False,
        installed: bool = True,
    ) -> None:
        self.data = _FakeRepoData(rid, full_name, inst, avail, custom=custom, installed=installed)
        self.display_name = full_name.split("/")[-1]
        self.display_installed_version = inst
        self.display_available_version = avail
        self._next_avail = next_avail
        self.force_calls: list[dict[str, Any]] = []

    @property
    def pending_update(self) -> bool:
        return _versions_differ(self.display_installed_version, self.display_available_version)

    async def update_repository(self, ignore_issues: bool = False, force: bool = False) -> None:
        self.force_calls.append({"ignore_issues": ignore_issues, "force": force})
        if self._next_avail:
            self.display_available_version = self._next_avail
            self.data.last_version = self._next_avail

    async def async_install(self, version: str | None = None) -> None:
        if version:
            self.display_installed_version = version
            self.data.installed_version = version


def test_version_helpers() -> None:
    assert _normalize_version("v1.10.5") == "1.10.5"
    assert _versions_differ("1.10.4", "v1.10.5") is True
    assert _versions_differ("v1.10.5", "1.10.5") is False
    assert _versions_differ("1.0.0", "") is False


def test_force_refresh_discovers_hacs_and_marketplace_and_updates_repos() -> None:
    hass = HomeAssistant()
    r1 = _FakeRepo("101", "SocrateMobile/DomoLink-Box", "4.8.1", "4.8.1", next_avail="4.8.2", custom=False)
    r2 = _FakeRepo("102", "SocrateMobile/DomoLink-Eau", "1.0.17", "1.0.17", custom=True)
    r3_custom_only = _FakeRepo("103", "SocrateMobile/DomoLink-Custom", "", "1.0.0", custom=True, installed=False)

    hacs_mgr = MagicMock()
    hacs_mgr.repositories.list_downloaded = [r1]
    hacs_mgr.repositories.list_all = [r1, r3_custom_only]
    hacs_mgr.configuration.token = None
    hacs_mgr.data.async_write = AsyncMock()

    mkt_mgr = MagicMock()
    mkt_mgr.repositories.list_downloaded = [r2]
    mkt_mgr.repositories.list_all = [r2]
    mkt_mgr.configuration.token = None
    mkt_mgr.data.async_write = AsyncMock()

    hass.data["hacs"] = hacs_mgr
    hass.data["marketplace"] = mkt_mgr

    entry = ConfigEntry(
        entry_id="e_upd",
        data={"github_direct_check": False, "scan_interval_min": 0},
    )
    coord = DomoLinkUpdateCoordinator(hass, entry)

    async def _run() -> None:
        await coord.async_config_entry_first_refresh()
        assert coord.data.total_repositories == 3
        assert coord.data.updates_available_count == 0
        assert set(coord.data.stores_detected) == {"hacs", "marketplace"}
        custom_repos = [r for r in coord.data.repositories if r.is_custom]
        assert len(custom_repos) == 2

        # Run forced refresh -> r1 discovers 4.8.2, and custom-added r3 is refreshed too!
        snap = await coord.async_force_refresh_all()
        assert snap.last_scan_forced is True
        assert snap.last_scan_refreshed == 3
        assert snap.last_scan_errors == 0
        assert snap.updates_available_count == 1
        prog = coord.get_progress()
        assert prog["scanning"] is False
        assert prog["current"] == 3
        assert prog["total"] == 3
        assert prog["pct"] == 100
        assert prog["updates_found"] == 1
        assert r1.force_calls == [{"ignore_issues": True, "force": True}]
        assert r2.force_calls == [{"ignore_issues": True, "force": True}]
        assert r3_custom_only.force_calls == [{"ignore_issues": True, "force": True}]
        assert snap.repositories[0].full_name == "SocrateMobile/DomoLink-Box"
        assert snap.repositories[0].update_available is True
        assert snap.repositories[0].available_version == "4.8.2"

        # Verify direct install via HACS/Marketplace repo object
        await coord.async_install_repository(repository="SocrateMobile/DomoLink-Box", version="4.8.2")
        assert r1.display_installed_version == "4.8.2"
        assert coord.data.updates_available_count == 0

    asyncio.run(_run())


def test_all_platforms_importable() -> None:
    import importlib
    from custom_components.domolink_update.const import PLATFORMS

    for platform in PLATFORMS:
        mod = importlib.import_module(f"custom_components.domolink_update.{platform}")
        assert hasattr(mod, "async_setup_entry")
