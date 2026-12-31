"""Coordinator & Force-Refresh Engine for HACS / Marketplace repositories."""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import inspect
import logging
import time
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_CONCURRENCY,
    CONF_FILTER_OWNER,
    CONF_GITHUB_DIRECT_CHECK,
    CONF_GITHUB_TOKEN,
    CONF_INCLUDE_ALL_UPDATE_ENTITIES,
    CONF_SCAN_INTERVAL_MIN,
    DEFAULT_CONCURRENCY,
    DEFAULT_GITHUB_DIRECT_CHECK,
    DEFAULT_INCLUDE_ALL_UPDATE_ENTITIES,
    DEFAULT_SCAN_INTERVAL_MIN,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def _normalize_version(v: str | None) -> str:
    """Normalize a version tag for clean comparison (strips leading v/V and whitespace)."""
    if not v:
        return ""
    s = str(v).strip()
    if s.lower() in ("none", "null", "unknown", "unavailable"):
        return ""
    return s.lstrip("vV")


def _versions_differ(installed: str | None, available: str | None) -> bool:
    """Return True if available version is non-empty and differs from installed version."""
    inst = _normalize_version(installed)
    avail = _normalize_version(available)
    if not avail:
        return False
    if not inst:
        return True
    return inst != avail


@dataclass
class TrackedRepository:
    """Normalized representation of an installed HACS / Marketplace repository."""

    repo_id: str
    full_name: str
    name: str
    category: str = "integration"
    store: str = "hacs"  # "hacs" | "marketplace" | "ha_update"
    is_custom: bool = False
    installed: bool = True
    installed_version: str = ""
    available_version: str = ""
    github_latest_version: str = ""
    update_available: bool = False
    store_update_active: bool = False
    update_entity_id: str | None = None
    in_progress: bool = False
    release_url: str = ""
    last_refreshed: str | None = None
    refresh_status: str = "idle"  # "idle" | "ok" | "error"
    refresh_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class UpdatePulseSnapshot:
    """Complete snapshot returned by the coordinator."""

    stores_detected: list[str] = field(default_factory=list)
    repositories: list[TrackedRepository] = field(default_factory=list)
    total_repositories: int = 0
    updates_available_count: int = 0
    last_scan_iso: str | None = None
    last_scan_duration_s: float = 0.0
    last_scan_forced: bool = False
    last_scan_refreshed: int = 0
    last_scan_errors: int = 0
    scanning: bool = False
    scan_progress_current: int = 0
    scan_progress_total: int = 0
    scan_progress_pct: int = 0
    scan_progress_repo: str = ""
    github_rate_remaining: int | None = None
    github_rate_limit: int | None = None
    github_rate_reset_iso: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "stores_detected": list(self.stores_detected),
            "repositories": [r.to_dict() for r in self.repositories],
            "total_repositories": self.total_repositories,
            "updates_available_count": self.updates_available_count,
            "last_scan_iso": self.last_scan_iso,
            "last_scan_duration_s": self.last_scan_duration_s,
            "last_scan_forced": self.last_scan_forced,
            "last_scan_refreshed": self.last_scan_refreshed,
            "last_scan_errors": self.last_scan_errors,
            "scanning": self.scanning,
            "scan_progress_current": self.scan_progress_current,
            "scan_progress_total": self.scan_progress_total,
            "scan_progress_pct": self.scan_progress_pct,
            "scan_progress_repo": self.scan_progress_repo,
            "github_rate_remaining": self.github_rate_remaining,
            "github_rate_limit": self.github_rate_limit,
            "github_rate_reset_iso": self.github_rate_reset_iso,
        }


class DomoLinkUpdateCoordinator(DataUpdateCoordinator[UpdatePulseSnapshot]):
    """Discovers and force-refreshes all installed HACS & Marketplace repositories."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        cfg = {**entry.data, **entry.options}
        interval_min = int(cfg.get(CONF_SCAN_INTERVAL_MIN, DEFAULT_SCAN_INTERVAL_MIN))
        update_interval = (
            timedelta(minutes=max(15, interval_min)) if interval_min > 0 else None
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=update_interval,
        )
        self._scan_lock = asyncio.Lock()
        self._scanning = False
        self._progress_cur = 0
        self._progress_total = 0
        self._progress_repo: str = ""
        self._progress_updates_found: int = 0
        self._last_scan_iso: str | None = None
        self._last_scan_duration_s: float = 0.0
        self._last_scan_forced: bool = False
        self._last_scan_refreshed: int = 0
        self._last_scan_errors: int = 0
        self._github_rate_remaining: int | None = None
        self._github_rate_limit: int | None = None
        self._github_rate_reset_iso: str | None = None
        self._repo_meta_cache: dict[str, dict[str, Any]] = {}

    def get_progress(self) -> dict[str, Any]:
        """Return lightweight real-time progress for the UI progress bar."""
        pct = (
            int(round((self._progress_cur / self._progress_total) * 100))
            if self._progress_total > 0
            else 0
        )
        return {
            "scanning": self._scanning,
            "current": self._progress_cur,
            "total": self._progress_total,
            "pct": min(100, max(0, pct)),
            "current_repo": self._progress_repo,
            "updates_found": self._progress_updates_found,
        }

    def _cfg(self, key: str, default: Any = None) -> Any:
        if key in self.entry.options:
            return self.entry.options[key]
        return self.entry.data.get(key, default)

    def _discover_store_managers(self) -> list[tuple[str, Any]]:
        """Locate live HACS and/or Marketplace manager objects in hass.data AND config_entries.runtime_data."""
        found: list[tuple[str, Any]] = []
        seen_ids: set[int] = set()

        def _consider(label: str, obj: Any) -> None:
            if obj is None or id(obj) in seen_ids:
                return
            if hasattr(obj, "repositories"):
                seen_ids.add(id(obj))
                found.append((label, obj))
                return
            # Some stores wrap the manager inside a dict or runtime_data dataclass
            if isinstance(obj, dict):
                for sub_k in ("hacs", "marketplace", "manager", "client", "coordinator"):
                    sub = obj.get(sub_k)
                    if sub is not None and id(sub) not in seen_ids and hasattr(sub, "repositories"):
                        seen_ids.add(id(sub))
                        found.append((label, sub))
            else:
                for attr in ("hacs", "marketplace", "manager", "coordinator"):
                    sub = getattr(obj, attr, None)
                    if sub is not None and id(sub) not in seen_ids and hasattr(sub, "repositories"):
                        seen_ids.add(id(sub))
                        found.append((label, sub))

        # 1. Check hass.data directly
        for store_key in ("hacs", "marketplace"):
            _consider(store_key, self.hass.data.get(store_key))

        # 2. Check HA 2024.10+ ConfigEntry.runtime_data for hacs / marketplace
        try:
            if hasattr(self.hass, "config_entries") and hasattr(
                self.hass.config_entries, "async_entries"
            ):
                for store_key in ("hacs", "marketplace"):
                    for ce in self.hass.config_entries.async_entries(store_key):
                        _consider(store_key, getattr(ce, "runtime_data", None))
        except Exception:
            pass

        # 3. Defensive scan for custom forks registered under another hass.data key
        for k, obj in list(self.hass.data.items()):
            if not isinstance(k, str) or id(obj) in seen_ids:
                continue
            if obj is not None and hasattr(obj, "repositories") and hasattr(obj, "configuration"):
                repos_mgr = getattr(obj, "repositories", None)
                if hasattr(repos_mgr, "list_all") or hasattr(repos_mgr, "list_downloaded"):
                    seen_ids.add(id(obj))
                    found.append((k, obj))

        return found

    @staticmethod
    def _get_installed_store_repos(store_obj: Any) -> list[Any]:
        """Extract all installed repositories (official & custom) + custom repositories added by user."""
        repos_mgr = getattr(store_obj, "repositories", None)
        if repos_mgr is None:
            return []
        collected: list[Any] = []
        seen_ids: set[int] = set()

        def _add(repo: Any) -> None:
            if id(repo) not in seen_ids:
                seen_ids.add(id(repo))
                collected.append(repo)

        # 1. All downloaded/installed repos (official + custom)
        if hasattr(repos_mgr, "list_downloaded"):
            try:
                val = repos_mgr.list_downloaded
                for r in (val() if callable(val) else val):
                    _add(r)
            except Exception:
                pass

        # 2. Scan list_all to ensure every installed repo AND every user-added custom repository is included
        if hasattr(repos_mgr, "list_all"):
            try:
                val = repos_mgr.list_all
                for r in (val() if callable(val) else val):
                    rdata = getattr(r, "data", None)
                    if rdata is None:
                        continue
                    is_inst = bool(getattr(rdata, "installed", False))
                    is_custom = bool(
                        getattr(rdata, "custom", False)
                        or getattr(r, "custom", False)
                    )
                    if is_inst or is_custom:
                        _add(r)
            except Exception:
                pass

        return collected

    def _map_update_entities(self) -> dict[str, tuple[str, str, Any]]:
        """Map normalized repo identifiers & platform names to HA update.* entities.

        Returns {entity_id: (platform, unique_id, state_obj)}.
        """
        result: dict[str, tuple[str, str, Any]] = {}
        try:
            ent_reg = er.async_get(self.hass)
            for ent in ent_reg.entities.values():
                if ent.domain != "update" or ent.disabled or ent.platform == DOMAIN:
                    continue
                st = self.hass.states.get(ent.entity_id)
                result[ent.entity_id] = (
                    str(ent.platform or ""),
                    str(ent.unique_id or ""),
                    st,
                )
        except Exception:
            # Fallback if entity_registry is unavailable in minimal mocks
            for st in self.hass.states.async_all("update"):
                if not st.entity_id.startswith(f"update.{DOMAIN}_"):
                    result[st.entity_id] = ("", "", st)
        return result

    @staticmethod
    def _match_update_entity(
        repo_id: str,
        full_name: str,
        display_name: str,
        update_map: dict[str, tuple[str, str, Any]],
    ) -> str | None:
        """Find the HA update.* entity matching a HACS/Marketplace repository."""
        rid = str(repo_id).strip().lower()
        fn_low = full_name.strip().lower()
        slug_repo = fn_low.split("/")[-1].replace("-", "_") if fn_low else ""
        name_low = display_name.strip().lower()

        for eid, (platform, unique_id, st) in update_map.items():
            if platform and platform not in ("hacs", "marketplace"):
                continue
            uid_low = unique_id.lower()
            if rid and (uid_low == rid or uid_low.endswith(f"_{rid}") or rid in uid_low):
                return eid
            if fn_low and fn_low in uid_low:
                return eid
            if st is not None:
                attrs = st.attributes or {}
                title = str(attrs.get("title") or attrs.get("friendly_name") or "").lower()
                rel_url = str(attrs.get("release_url") or "").lower()
                if fn_low and fn_low in rel_url:
                    return eid
                if name_low and title and (title == name_low or title == f"{name_low} update"):
                    return eid
            if slug_repo and slug_repo in eid.lower():
                return eid
        return None

    def _get_effective_github_token(self, stores: list[tuple[str, Any]]) -> str | None:
        """Use user-configured GitHub PAT or in-memory HACS token (never persisted/logged)."""
        user_tok = str(self._cfg(CONF_GITHUB_TOKEN, "") or "").strip()
        if user_tok:
            return user_tok
        for _, store_obj in stores:
            cfg = getattr(store_obj, "configuration", None)
            tok = getattr(cfg, "token", None) if cfg is not None else None
            if tok and isinstance(tok, str) and tok.strip():
                return tok.strip()
        return None

    async def _force_update_store_repo(self, repo: Any) -> None:
        """Invoke HACS / Marketplace internal repository refresh in forced mode."""
        fn = getattr(repo, "update_repository", None)
        if fn is None or not callable(fn):
            fn = getattr(repo, "async_update_repository", None)
        if fn is None or not callable(fn):
            return

        sig = None
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            sig = None

        kwargs: dict[str, Any] = {}
        if sig is not None:
            if "ignore_issues" in sig.parameters:
                kwargs["ignore_issues"] = True
            if "force" in sig.parameters:
                kwargs["force"] = True
        else:
            kwargs = {"ignore_issues": True, "force": True}

        try:
            res = fn(**kwargs)
            if inspect.isawaitable(res):
                await res
        except TypeError:
            # Older/custom forks with different parameter signature
            res = fn()
            if inspect.isawaitable(res):
                await res

    async def _fetch_github_latest_release(
        self,
        full_name: str,
        token: str | None,
    ) -> tuple[str | None, str | None]:
        """Query GitHub REST API for the latest published release tag (or latest tag)."""
        if not full_name or "/" not in full_name:
            return None, None
        session = async_get_clientsession(self.hass)
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "DomoLink-Update/1.0",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"

        url = f"https://api.github.com/repos/{full_name}/releases/latest"
        try:
            async with session.get(
                url, headers=headers, timeout=aiohttp.ClientTimeout(total=12)
            ) as resp:
                rem = resp.headers.get("X-RateLimit-Remaining")
                lim = resp.headers.get("X-RateLimit-Limit")
                rst = resp.headers.get("X-RateLimit-Reset")
                if rem is not None and rem.isdigit():
                    self._github_rate_remaining = int(rem)
                if lim is not None and lim.isdigit():
                    self._github_rate_limit = int(lim)
                if rst is not None and rst.isdigit():
                    self._github_rate_reset_iso = datetime.fromtimestamp(
                        int(rst), tz=timezone.utc
                    ).isoformat()

                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    tag = str(data.get("tag_name") or "").strip() or None
                    html_url = str(data.get("html_url") or "").strip() or None
                    return tag, html_url
                if resp.status == 404:
                    # Repo uses tags without GitHub Releases
                    tags_url = f"https://api.github.com/repos/{full_name}/tags?per_page=1"
                    async with session.get(
                        tags_url, headers=headers, timeout=aiohttp.ClientTimeout(total=10)
                    ) as resp2:
                        if resp2.status == 200:
                            tags = await resp2.json(content_type=None)
                            if isinstance(tags, list) and tags:
                                tag = str(tags[0].get("name") or "").strip() or None
                                return tag, f"https://github.com/{full_name}/releases"
                return None, None
        except (aiohttp.ClientError, TimeoutError):
            return None, None

    def _build_snapshot(
        self,
        stores: list[tuple[str, Any]],
        update_map: dict[str, tuple[str, str, Any]],
    ) -> UpdatePulseSnapshot:
        """Build a normalized UpdatePulseSnapshot from live stores + HA update entities."""
        filter_owner = str(self._cfg(CONF_FILTER_OWNER, "") or "").strip().lower()
        include_all_updates = bool(
            self._cfg(CONF_INCLUDE_ALL_UPDATE_ENTITIES, DEFAULT_INCLUDE_ALL_UPDATE_ENTITIES)
        )

        tracked: list[TrackedRepository] = []
        matched_eids: set[str] = set()
        seen_keys: set[str] = set()

        for store_name, store_obj in stores:
            for repo in self._get_installed_store_repos(store_obj):
                rdata = getattr(repo, "data", None)
                if rdata is None:
                    continue
                repo_id = str(getattr(rdata, "id", "") or "")
                full_name = str(getattr(rdata, "full_name", "") or "")
                if filter_owner and not full_name.lower().startswith(f"{filter_owner}/"):
                    continue
                dedup_key = f"{store_name}:{full_name.lower() or repo_id}"
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)

                disp_name = str(
                    getattr(repo, "display_name", None)
                    or getattr(rdata, "name", None)
                    or full_name
                    or repo_id
                )
                category = str(getattr(rdata, "category", "integration") or "integration")
                is_inst = bool(getattr(rdata, "installed", True))
                is_custom = bool(
                    getattr(rdata, "custom", False) or getattr(repo, "custom", False)
                )
                inst_ver = str(
                    getattr(repo, "display_installed_version", None)
                    or getattr(rdata, "installed_version", None)
                    or getattr(rdata, "installed_commit", None)
                    or ""
                )
                avail_ver = str(
                    getattr(repo, "display_available_version", None)
                    or getattr(rdata, "last_version", None)
                    or getattr(rdata, "last_commit", None)
                    or ""
                )
                pending = bool(getattr(repo, "pending_update", False))

                eid = self._match_update_entity(repo_id, full_name, disp_name, update_map)
                in_progress = False
                store_update_active = False
                release_url = f"https://github.com/{full_name}/releases" if full_name else ""
                if eid:
                    matched_eids.add(eid)
                    st = update_map[eid][2]
                    if st is not None:
                        attrs = st.attributes or {}
                        if not inst_ver and attrs.get("installed_version"):
                            inst_ver = str(attrs["installed_version"])
                        if not avail_ver and attrs.get("latest_version"):
                            avail_ver = str(attrs["latest_version"])
                        if st.state == "on":
                            pending = True
                            store_update_active = True
                        in_progress = bool(attrs.get("in_progress"))
                        if attrs.get("release_url"):
                            release_url = str(attrs["release_url"])

                cached = self._repo_meta_cache.get(dedup_key, {})
                gh_latest = str(cached.get("github_latest_version") or "")
                if cached.get("release_url"):
                    release_url = str(cached["release_url"])
                effective_avail = avail_ver
                if gh_latest and _versions_differ(inst_ver, gh_latest):
                    if not effective_avail or _normalize_version(effective_avail) == _normalize_version(inst_ver):
                        effective_avail = gh_latest

                has_update = is_inst and (pending or _versions_differ(inst_ver, effective_avail))
                tracked.append(
                    TrackedRepository(
                        repo_id=repo_id or full_name,
                        full_name=full_name,
                        name=disp_name,
                        category=category,
                        store=store_name,
                        is_custom=is_custom,
                        installed=is_inst,
                        installed_version=inst_ver,
                        available_version=effective_avail,
                        github_latest_version=gh_latest,
                        update_available=has_update,
                        store_update_active=store_update_active,
                        update_entity_id=eid,
                        in_progress=in_progress,
                        release_url=release_url,
                        last_refreshed=cached.get("last_refreshed"),
                        refresh_status=str(cached.get("refresh_status") or "idle"),
                        refresh_error=cached.get("refresh_error"),
                    )
                )

        # Include remaining HACS/Marketplace update.* entities (or all update.* if opted in)
        for eid, (platform, unique_id, st) in update_map.items():
            if eid in matched_eids or st is None:
                continue
            if not include_all_updates and platform not in ("hacs", "marketplace"):
                continue
            attrs = st.attributes or {}
            title = str(attrs.get("title") or attrs.get("friendly_name") or eid)
            inst_ver = str(attrs.get("installed_version") or "")
            avail_ver = str(attrs.get("latest_version") or "")
            rel_url = str(attrs.get("release_url") or "")
            full_name = ""
            if "github.com/" in rel_url:
                parts = rel_url.split("github.com/", 1)[1].split("/")
                if len(parts) >= 2:
                    full_name = f"{parts[0]}/{parts[1]}"
            if filter_owner and full_name and not full_name.lower().startswith(f"{filter_owner}/"):
                continue
            cached = self._repo_meta_cache.get(f"entity:{eid}", {})
            gh_latest = str(cached.get("github_latest_version") or "")
            effective_avail = avail_ver
            if gh_latest and _versions_differ(inst_ver, gh_latest):
                if not effective_avail or _normalize_version(effective_avail) == _normalize_version(inst_ver):
                    effective_avail = gh_latest
            has_update = (st.state == "on") or _versions_differ(inst_ver, effective_avail)
            tracked.append(
                TrackedRepository(
                    repo_id=unique_id or eid,
                    full_name=full_name or eid,
                    name=title,
                    category="integration",
                    store=platform or "ha_update",
                    is_custom=False,
                    installed=True,
                    installed_version=inst_ver,
                    available_version=effective_avail,
                    github_latest_version=gh_latest,
                    update_available=has_update,
                    store_update_active=(st.state == "on"),
                    update_entity_id=eid,
                    in_progress=bool(attrs.get("in_progress")),
                    release_url=rel_url,
                    last_refreshed=cached.get("last_refreshed"),
                    refresh_status=str(cached.get("refresh_status") or "idle"),
                    refresh_error=cached.get("refresh_error"),
                )
            )

        # Sort: updates available first, then alphabetical by name
        tracked.sort(key=lambda r: (not r.update_available, r.name.lower()))
        updates_cnt = sum(1 for r in tracked if r.update_available)
        stores_detected = [name for name, _ in stores]
        if not stores_detected and tracked:
            stores_detected = sorted({r.store for r in tracked})

        return UpdatePulseSnapshot(
            stores_detected=stores_detected,
            repositories=tracked,
            total_repositories=len(tracked),
            updates_available_count=updates_cnt,
            last_scan_iso=self._last_scan_iso,
            last_scan_duration_s=self._last_scan_duration_s,
            last_scan_forced=self._last_scan_forced,
            last_scan_refreshed=self._last_scan_refreshed,
            last_scan_errors=self._last_scan_errors,
            scanning=self._scanning,
            scan_progress_current=self._progress_cur,
            scan_progress_total=self._progress_total,
            scan_progress_pct=(
                min(100, max(0, int(round((self._progress_cur / self._progress_total) * 100))))
                if self._progress_total > 0
                else 0
            ),
            scan_progress_repo=self._progress_repo,
            github_rate_remaining=self._github_rate_remaining,
            github_rate_limit=self._github_rate_limit,
            github_rate_reset_iso=self._github_rate_reset_iso,
        )

    async def _async_update_data(self) -> UpdatePulseSnapshot:
        """Periodic coordinator refresh (runs forced scan if interval > 0 and already initialized)."""
        if self.data is not None and int(self._cfg(CONF_SCAN_INTERVAL_MIN, DEFAULT_SCAN_INTERVAL_MIN)) > 0:
            return await self.async_force_refresh_all()
        stores = self._discover_store_managers()
        update_map = self._map_update_entities()
        return self._build_snapshot(stores, update_map)

    async def async_force_refresh_all(
        self,
        *,
        target_repository: str | None = None,
        include_github_check: bool | None = None,
    ) -> UpdatePulseSnapshot:
        """Force-refresh all installed HACS / Marketplace repositories (or a single target)."""
        async with self._scan_lock:
            t0 = time.monotonic()
            stores = self._discover_store_managers()
            update_map = self._map_update_entities()
            gh_check = (
                bool(include_github_check)
                if include_github_check is not None
                else bool(self._cfg(CONF_GITHUB_DIRECT_CHECK, DEFAULT_GITHUB_DIRECT_CHECK))
            )
            gh_token = self._get_effective_github_token(stores) if gh_check else None
            concurrency = max(1, min(10, int(self._cfg(CONF_CONCURRENCY, DEFAULT_CONCURRENCY))))
            filter_owner = str(self._cfg(CONF_FILTER_OWNER, "") or "").strip().lower()
            target_low = str(target_repository or "").strip().lower()

            # Build work list of (store_name, store_obj, repo_obj, dedup_key, full_name, eid)
            work_items: list[tuple[str, Any, Any, str, str, str | None]] = []
            seen_keys: set[str] = set()
            matched_eids: set[str] = set()

            for store_name, store_obj in stores:
                for repo in self._get_installed_store_repos(store_obj):
                    rdata = getattr(repo, "data", None)
                    if rdata is None:
                        continue
                    repo_id = str(getattr(rdata, "id", "") or "")
                    full_name = str(getattr(rdata, "full_name", "") or "")
                    disp_name = str(
                        getattr(repo, "display_name", None)
                        or getattr(rdata, "name", None)
                        or full_name
                        or repo_id
                    )
                    if filter_owner and not full_name.lower().startswith(f"{filter_owner}/"):
                        continue
                    if target_low and target_low not in (
                        full_name.lower(),
                        repo_id.lower(),
                        disp_name.lower(),
                    ):
                        continue
                    dedup_key = f"{store_name}:{full_name.lower() or repo_id}"
                    if dedup_key in seen_keys:
                        continue
                    seen_keys.add(dedup_key)
                    eid = self._match_update_entity(repo_id, full_name, disp_name, update_map)
                    if eid:
                        matched_eids.add(eid)
                    work_items.append((store_name, store_obj, repo, dedup_key, full_name, eid))

            # Fallback work items for unmatched HACS/Marketplace update.* entities
            include_all_updates = bool(
                self._cfg(CONF_INCLUDE_ALL_UPDATE_ENTITIES, DEFAULT_INCLUDE_ALL_UPDATE_ENTITIES)
            )
            entity_only_items: list[tuple[str, str]] = []
            for eid, (platform, unique_id, st) in update_map.items():
                if eid in matched_eids or st is None:
                    continue
                if not include_all_updates and platform not in ("hacs", "marketplace"):
                    continue
                attrs = st.attributes or {}
                rel_url = str(attrs.get("release_url") or "")
                full_name = ""
                if "github.com/" in rel_url:
                    parts = rel_url.split("github.com/", 1)[1].split("/")
                    if len(parts) >= 2:
                        full_name = f"{parts[0]}/{parts[1]}"
                if target_low and target_low not in (
                    eid.lower(),
                    full_name.lower(),
                    unique_id.lower(),
                ):
                    continue
                entity_only_items.append((eid, full_name))

            total_work = len(work_items) + len(entity_only_items)
            self._scanning = True
            self._progress_cur = 0
            self._progress_total = total_work
            self._progress_repo = ""
            self._progress_updates_found = 0
            self.async_set_updated_data(self._build_snapshot(stores, update_map))

            sem = asyncio.Semaphore(concurrency)
            refreshed = 0
            errors = 0

            async def _process_store_item(
                item: tuple[str, Any, Any, str, str, str | None]
            ) -> None:
                nonlocal refreshed, errors
                _store_name, _store_obj, repo, dedup_key, full_name, eid = item
                async with sem:
                    self._progress_repo = full_name or dedup_key
                    now_iso = datetime.now(tz=timezone.utc).isoformat()
                    meta = self._repo_meta_cache.setdefault(dedup_key, {})
                    try:
                        await self._force_update_store_repo(repo)
                        if gh_check and full_name:
                            gh_tag, gh_url = await self._fetch_github_latest_release(
                                full_name, gh_token
                            )
                            if gh_tag:
                                meta["github_latest_version"] = gh_tag
                                # Keep store metadata in sync when GitHub has a newer release
                                rdata = getattr(repo, "data", None)
                                if rdata is not None and _versions_differ(
                                    getattr(rdata, "installed_version", None), gh_tag
                                ):
                                    try:
                                        if not getattr(rdata, "last_version", None) or _normalize_version(
                                            getattr(rdata, "last_version", None)
                                        ) != _normalize_version(gh_tag):
                                            rdata.last_version = gh_tag
                                    except Exception:
                                        pass
                            if gh_url:
                                meta["release_url"] = gh_url
                        # Wake up HACS / Marketplace internal dispatcher so its update.* entities refresh
                        dispatch_fn = getattr(_store_obj, "async_dispatch", None)
                        if callable(dispatch_fn):
                            try:
                                rdata = getattr(repo, "data", None)
                                rid = getattr(rdata, "id", None) if rdata is not None else None
                                dispatch_fn("hacs_dispatch_repository", {"id": rid, "action": "update"})
                            except Exception:
                                pass
                        if eid and hasattr(self.hass, "services") and self.hass.states.get(eid) is not None:
                            try:
                                await self.hass.services.async_call(
                                    "homeassistant",
                                    "update_entity",
                                    {"entity_id": eid},
                                    blocking=True,
                                )
                            except Exception:
                                pass
                        meta["last_refreshed"] = now_iso
                        meta["refresh_status"] = "ok"
                        meta["refresh_error"] = None
                        rdata = getattr(repo, "data", None)
                        is_inst = bool(getattr(rdata, "installed", True)) if rdata is not None else True
                        inst_v = str(
                            getattr(repo, "display_installed_version", None)
                            or (getattr(rdata, "installed_version", None) if rdata is not None else None)
                            or ""
                        )
                        avail_v = str(
                            meta.get("github_latest_version")
                            or getattr(repo, "display_available_version", None)
                            or (getattr(rdata, "last_version", None) if rdata is not None else None)
                            or ""
                        )
                        if is_inst and (bool(getattr(repo, "pending_update", False)) or _versions_differ(inst_v, avail_v)):
                            self._progress_updates_found += 1
                        refreshed += 1
                    except Exception as err:
                        _LOGGER.warning(
                            "DomoLink Update: failed to force-refresh %s: %s",
                            full_name or dedup_key,
                            err,
                        )
                        meta["last_refreshed"] = now_iso
                        meta["refresh_status"] = "error"
                        meta["refresh_error"] = str(err)
                        errors += 1
                    finally:
                        self._progress_cur += 1

            async def _process_entity_item(item: tuple[str, str]) -> None:
                nonlocal refreshed, errors
                eid, full_name = item
                async with sem:
                    self._progress_repo = full_name or eid
                    now_iso = datetime.now(tz=timezone.utc).isoformat()
                    meta = self._repo_meta_cache.setdefault(f"entity:{eid}", {})
                    try:
                        if hasattr(self.hass, "services") and self.hass.states.get(eid) is not None:
                            await self.hass.services.async_call(
                                "homeassistant",
                                "update_entity",
                                {"entity_id": eid},
                                blocking=True,
                            )
                        if gh_check and full_name:
                            gh_tag, gh_url = await self._fetch_github_latest_release(
                                full_name, gh_token
                            )
                            if gh_tag:
                                meta["github_latest_version"] = gh_tag
                            if gh_url:
                                meta["release_url"] = gh_url
                        meta["last_refreshed"] = now_iso
                        meta["refresh_status"] = "ok"
                        meta["refresh_error"] = None
                        rdata = getattr(repo, "data", None)
                        is_inst = bool(getattr(rdata, "installed", True)) if rdata is not None else True
                        inst_v = str(
                            getattr(repo, "display_installed_version", None)
                            or (getattr(rdata, "installed_version", None) if rdata is not None else None)
                            or ""
                        )
                        avail_v = str(
                            meta.get("github_latest_version")
                            or getattr(repo, "display_available_version", None)
                            or (getattr(rdata, "last_version", None) if rdata is not None else None)
                            or ""
                        )
                        if is_inst and (bool(getattr(repo, "pending_update", False)) or _versions_differ(inst_v, avail_v)):
                            self._progress_updates_found += 1
                        refreshed += 1
                    except Exception as err:
                        meta["last_refreshed"] = now_iso
                        meta["refresh_status"] = "error"
                        meta["refresh_error"] = str(err)
                        errors += 1
                    finally:
                        self._progress_cur += 1

            try:
                tasks = [_process_store_item(it) for it in work_items] + [
                    _process_entity_item(it) for it in entity_only_items
                ]
                if tasks:
                    await asyncio.gather(*tasks)

                # Trigger HACS / Marketplace data save & UI dispatch if available
                for _, store_obj in stores:
                    async_save = getattr(getattr(store_obj, "data", None), "async_write", None)
                    if callable(async_save):
                        try:
                            res = async_save()
                            if inspect.isawaitable(res):
                                await res
                        except Exception:
                            pass
            finally:
                self._scanning = False
                self._progress_repo = ""
                self._last_scan_iso = datetime.now(tz=timezone.utc).isoformat()
                self._last_scan_duration_s = round(time.monotonic() - t0, 2)
                self._last_scan_forced = True
                self._last_scan_refreshed = refreshed
                self._last_scan_errors = errors

            # Re-read fresh update.* states after forced refresh
            fresh_update_map = self._map_update_entities()
            snapshot = self._build_snapshot(stores, fresh_update_map)
            self.async_set_updated_data(snapshot)
            _LOGGER.info(
                "DomoLink Update forced refresh complete: %d/%d repos refreshed, %d updates available, %d errors (%.2fs)",
                refreshed,
                total_work,
                snapshot.updates_available_count,
                errors,
                self._last_scan_duration_s,
            )
            return snapshot

    async def async_install_update(self, entity_id: str) -> None:
        """Install an available update via Home Assistant's native update.install service."""
        await self.async_install_repository(entity_id=entity_id)

    async def async_install_repository(
        self,
        *,
        repository: str | None = None,
        entity_id: str | None = None,
        version: str | None = None,
    ) -> None:
        """Install an available update directly via HACS/Marketplace or native update.install."""
        installed = False
        target_low = str(repository or "").strip().lower()
        stores = self._discover_store_managers()

        # 1. Direct HACS / Marketplace repository install (works even if HACS update.* entity is stale)
        matched_repo_obj: Any = None
        matched_store_obj: Any = None
        if target_low:
            for _store_name, store_obj in stores:
                for repo in self._get_installed_store_repos(store_obj):
                    rdata = getattr(repo, "data", None)
                    if rdata is None:
                        continue
                    rid = str(getattr(rdata, "id", "") or "").lower()
                    fn = str(getattr(rdata, "full_name", "") or "").lower()
                    name = str(getattr(repo, "display_name", "") or getattr(rdata, "name", "") or "").lower()
                    if target_low not in (rid, fn, name):
                        continue
                    matched_repo_obj = repo
                    matched_store_obj = store_obj
                    target_ver = version or getattr(rdata, "last_version", None)
                    # Force-sync repo metadata first so HACS/Marketplace knows about the new release
                    try:
                        await self._force_update_store_repo(repo)
                    except Exception:
                        pass
                    if target_ver:
                        try:
                            rdata.selected_tag = target_ver
                        except Exception:
                            pass
                    for fn_name in (
                        "async_install",
                        "async_download_repository",
                        "install",
                        "download_repository",
                    ):
                        meth = getattr(repo, fn_name, None)
                        if not callable(meth):
                            continue
                        try:
                            sig = inspect.signature(meth)
                            kw: dict[str, Any] = {}
                            if target_ver and "version" in sig.parameters:
                                kw["version"] = target_ver
                            elif target_ver and "ref" in sig.parameters:
                                kw["ref"] = target_ver
                            res = meth(**kw)
                            if inspect.isawaitable(res):
                                await res
                            installed = True
                            break
                        except TypeError:
                            res = meth()
                            if inspect.isawaitable(res):
                                await res
                            installed = True
                            break
                    if installed:
                        break
                if installed:
                    break

        # 2. Fallback to Home Assistant native update.install on the store's update.* entity
        if not installed and entity_id and entity_id.startswith("update."):
            if self.hass.states.get(entity_id) is not None:
                # Refresh the store's update.* entity first so HA sees the pending update
                try:
                    await self.hass.services.async_call(
                        "homeassistant",
                        "update_entity",
                        {"entity_id": entity_id},
                        blocking=True,
                    )
                except Exception:
                    pass
            st = self.hass.states.get(entity_id)
            if st is not None and st.state == "on":
                await self.hass.services.async_call(
                    "update",
                    "install",
                    {"entity_id": entity_id},
                    blocking=True,
                )
                installed = True
            else:
                _LOGGER.warning(
                    "DomoLink Update: store entity %s still reports state=%s (repo_found=%s, store_found=%s)",
                    entity_id,
                    st.state if st else "missing",
                    matched_repo_obj is not None,
                    matched_store_obj is not None,
                )
                raise ValueError(
                    f"Le store HACS/Marketplace n'a pas encore rafraîchi {entity_id} — relancez « Forcer l'actualisation » puis réessayez."
                )

        if not installed:
            raise ValueError(
                f"Impossible d'installer la mise à jour (dépôt={repository}, entité={entity_id})"
            )

        # Refresh state snapshot right after launching install
        update_map = self._map_update_entities()
        self.async_set_updated_data(self._build_snapshot(stores, update_map))

    async def async_install_all_updates(self) -> dict[str, Any]:
        """Install all currently detected HACS / Marketplace updates sequentially."""
        snap = self.data
        if snap is None:
            stores = self._discover_store_managers()
            snap = self._build_snapshot(stores, self._map_update_entities())
        pending = [r for r in snap.repositories if r.update_available]
        installed: list[str] = []
        failed: list[dict[str, str]] = []
        for repo in pending:
            rkey = repo.full_name or repo.repo_id
            try:
                await self.async_install_repository(
                    repository=rkey,
                    entity_id=repo.update_entity_id,
                    version=repo.available_version or None,
                )
                installed.append(repo.name)
            except Exception as err:
                _LOGGER.warning("DomoLink Update: failed to install %s: %s", rkey, err)
                failed.append({"name": repo.name, "error": str(err)})
        return {"installed": installed, "failed": failed}
