"""Servicio de catálogo, búsqueda avanzada y detalle bajo demanda."""

from __future__ import annotations

import concurrent.futures
import contextlib
import re
from collections.abc import Sequence

from PySide6 import QtCore

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.protocol import PackageBackend
from paquetero.models.cache import CatalogCache
from paquetero.models.entities import (
    CatalogEntry,
    FlatpakRemoteInfo,
    GroupInfo,
    PackageDetail,
    PackageStatus,
    PackageSummary,
    RepoInfo,
    aggregate_catalog_entries,
)
from paquetero.services.command_preview import CommandPreviewService

_CAP_SPLIT_RE = re.compile(r"\s*(?:>=|<=|==|=|>|<)\s*")


def extract_capability_name(capability: str) -> str:
    """Extrae el nombre base de una dependencia RPM descartando operadores de versión."""
    raw = capability.strip()
    if not raw:
        return ""
    base = _CAP_SPLIT_RE.split(raw, maxsplit=1)[0].strip()
    return base


class CatalogService(QtCore.QObject):
    """Orquesta la carga del catálogo, caché, búsqueda por backend y detalle."""

    loading_started = QtCore.Signal()
    loading_progress = QtCore.Signal(int)
    catalog_ready = QtCore.Signal(object, object, object)
    flatpak_remotes_ready = QtCore.Signal(object)  # list[FlatpakRemoteInfo]
    detail_ready = QtCore.Signal(object, object, object)
    search_ready = QtCore.Signal(int, object)
    dependency_resolved = QtCore.Signal(str, object)
    log_emitted = QtCore.Signal(str, str)
    error_occurred = QtCore.Signal(str)

    def __init__(
        self,
        bridge: AsyncQtBridge,
        backend: PackageBackend,
        cache: CatalogCache | None = None,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._backend = backend
        self._cache = cache or CatalogCache(":memory:")
        self._load_future: concurrent.futures.Future[object] | None = None
        self._detail_future: concurrent.futures.Future[object] | None = None
        self._search_future: concurrent.futures.Future[object] | None = None
        self._dep_future: concurrent.futures.Future[object] | None = None
        self._detail_req_id = 0
        self._search_req_id = 0

    def cancel_pending(self) -> None:
        """Cancela consultas pendientes al cerrar o recargar."""
        for attr in ("_load_future", "_detail_future", "_search_future", "_dep_future"):
            fut = getattr(self, attr)
            if fut is not None and not fut.done():
                fut.cancel()
            setattr(self, attr, None)

    def load_catalog(self, *, use_cache_first: bool = False, force_refresh: bool = False) -> None:
        """Carga paquetes, repositorios, grupos y paquetes no necesarios en segundo plano."""
        if self._load_future is not None and not self._load_future.done():
            self._load_future.cancel()

        self._cache.clear_details()
        self.loading_started.emit()
        self.log_emitted.emit(
            "Loading packages, repositories, and groups catalog...",
            CommandPreviewService.catalog_load(),
        )

        if use_cache_first:
            cached = self._cache.load_entries()
            if cached:
                self.catalog_ready.emit(cached, [], [])

        async def _work(emit_progress):
            if force_refresh:
                await self._backend.refresh_session()
            else:
                await self._backend.connect()
            seen = 0

            def _on_chunk(batch: list[PackageSummary]) -> None:
                nonlocal seen
                seen += len(batch)
                emit_progress(seen)

            raw_pkgs = await self._backend.list_packages(scope="all", on_chunk=_on_chunk)
            repos = await self._backend.list_repos(enable_disable="all")
            groups = await self._backend.list_groups(scope="all")
            unneeded = await self._backend.list_unneeded_nevras()

            fp_pkgs: list[PackageSummary] = []
            fp_remotes: list[FlatpakRemoteInfo] = []
            with contextlib.suppress(Exception):
                fp_pkgs = await self._backend.list_flatpak_packages()
                emit_progress(seen + len(fp_pkgs))
            with contextlib.suppress(Exception):
                fp_remotes = await self._backend.list_flatpak_remotes()

            entries = aggregate_catalog_entries([*raw_pkgs, *fp_pkgs], unneeded)
            if entries:
                with contextlib.suppress(Exception):
                    self._cache.save_entries(entries)
            return entries, repos, groups, fp_remotes

        def _on_success(
            payload: tuple[list[CatalogEntry], list[RepoInfo], list[GroupInfo], list[FlatpakRemoteInfo]]
        ) -> None:
            entries, repos, groups, fp_remotes = payload
            self.log_emitted.emit(
                f"Catalog ready: {len(entries)} packages, {len(repos)} repositories, {len(groups)} groups, {len(fp_remotes)} Flatpak remotes.",
                CommandPreviewService.catalog_load(),
            )
            self.flatpak_remotes_ready.emit(fp_remotes)
            self.catalog_ready.emit(entries, repos, groups)

        def _on_error(exc: BaseException) -> None:
            if isinstance(exc, concurrent.futures.CancelledError):
                return
            msg = f"Failed to load catalog: {exc}"
            self.log_emitted.emit(msg, CommandPreviewService.catalog_load())
            self.error_occurred.emit(msg)

        self._load_future = self._bridge.submit(
            _work,
            on_success=_on_success,
            on_error=_on_error,
            on_progress=self.loading_progress.emit,
        )

    def load_package_detail(
        self,
        name: str,
        arch: str,
        *,
        entry: CatalogEntry | None = None,
    ) -> None:
        """Carga detalle, versiones y dependencias inversas para el paquete seleccionado."""
        if entry is not None and entry.is_flatpak:
            cmd = CommandPreviewService.flatpak_info(
                entry.app_id or entry.name,
                remote=entry.repo_id,
                scope=entry.installation or "system",
                is_installed=entry.status != PackageStatus.AVAILABLE,
            )
            cache_key = entry.key
        else:
            cmd = CommandPreviewService.package_info(name, arch)
            cache_key = (name, arch)

        cached = self._cache.get_detail(*cache_key)
        if cached is not None:
            detail, versions, rev_deps = cached
            self.log_emitted.emit(f"Detail from cache: {cache_key[0]}.{cache_key[1]}", cmd)
            self.detail_ready.emit(detail, versions, rev_deps)
            return

        if self._detail_future is not None and not self._detail_future.done():
            self._detail_future.cancel()
        self._detail_req_id += 1
        req_id = self._detail_req_id

        self.log_emitted.emit(f"Fetching details for {name}.{arch}...", cmd)

        async def _work():
            if entry is not None and entry.is_flatpak:
                detail = await self._backend.get_flatpak_detail(
                    entry.app_id or entry.name,
                    arch=entry.arch,
                    branch=entry.branch,
                    remote=entry.repo_id,
                    installation=entry.installation or "system",
                    is_installed=entry.status != PackageStatus.AVAILABLE,
                )
                return detail, [], []

            detail = await self._backend.get_package_detail(name, arch=arch)
            versions = await self._backend.list_package_versions(name)
            caps: list[str] = [name]
            if detail and detail.provides:
                for prov in detail.provides[:4]:
                    token = extract_capability_name(prov)
                    if token and token not in caps:
                        caps.append(token)
            rev_raw = await self._backend.list_reverse_dependencies(caps)
            rev_deps = [p for p in rev_raw if not (p.name == name and p.arch == arch)]
            return detail, versions, rev_deps

        def _on_success(payload: tuple[PackageDetail | None, list[PackageSummary], list[PackageSummary]]) -> None:
            if req_id != self._detail_req_id:
                return
            detail, versions, rev_deps = payload
            self._cache.put_detail(cache_key[0], cache_key[1], detail, versions, rev_deps)
            self.detail_ready.emit(detail, versions, rev_deps)

        def _on_error(exc: BaseException) -> None:
            if req_id != self._detail_req_id or isinstance(exc, concurrent.futures.CancelledError):
                return
            msg = f"Error al consultar detalle de {name}: {exc}"
            self.log_emitted.emit(msg, cmd)
            self.error_occurred.emit(msg)

        self._detail_future = self._bridge.submit(_work(), on_success=_on_success, on_error=_on_error)

    def search_backend(self, query: str, mode: str) -> int:
        """Ejecuta búsqueda en backend por archivo o por capacidad provista."""
        if self._search_future is not None and not self._search_future.done():
            self._search_future.cancel()
        self._search_req_id += 1
        req_id = self._search_req_id
        clean_q = query.strip()
        cmd = CommandPreviewService.search(clean_q, mode)
        self.log_emitted.emit(f"Searching ({mode}): {clean_q}", cmd)

        async def _work() -> frozenset[tuple[str, str]]:
            if mode == "file":
                pattern = clean_q if "*" in clean_q else f"*{clean_q}*"
                pkgs = await self._backend.list_packages(
                    scope="all",
                    patterns=[pattern],
                    with_filenames=True,
                )
            elif mode == "provides":
                pkgs = await self._backend.list_packages(
                    scope="all",
                    whatprovides=[clean_q],
                )
            else:
                pkgs = await self._backend.list_packages(scope="all", patterns=[f"*{clean_q}*"])
            return frozenset((p.name, p.arch) for p in pkgs)

        def _on_success(keys: frozenset[tuple[str, str]]) -> None:
            if req_id != self._search_req_id:
                return
            self.search_ready.emit(req_id, keys)

        def _on_error(exc: BaseException) -> None:
            if req_id != self._search_req_id or isinstance(exc, concurrent.futures.CancelledError):
                return
            msg = f"Search error ({mode}): {exc}"
            self.log_emitted.emit(msg, cmd)
            self.error_occurred.emit(msg)

        self._search_future = self._bridge.submit(_work(), on_success=_on_success, on_error=_on_error)
        return req_id

    def resolve_dependency_provider(
        self,
        capability: str,
        entries: Sequence[CatalogEntry],
    ) -> None:
        """Resuelve el paquete al que navega un enlace de dependencia."""
        # Coincidencia directa con runtime/SDK Flatpak (ej. org.freedesktop.Platform/x86_64/25.08)
        if "/" in capability and capability.count("/") >= 1:
            parts = capability.strip().split("/")
            target_id = parts[0]
            target_arch = parts[1] if len(parts) >= 2 else ""
            target_branch = parts[2] if len(parts) >= 3 else ""
            fp_matches = [
                e
                for e in entries
                if e.is_flatpak
                and e.app_id == target_id
                and (not target_arch or e.arch == target_arch)
                and (not target_branch or e.branch == target_branch)
            ]
            if fp_matches:
                preferred = sorted(
                    fp_matches,
                    key=lambda e: (0 if e.status != PackageStatus.AVAILABLE else 1, e.installation),
                )[0]
                self.dependency_resolved.emit(capability, preferred.key)
                return

        base_name = extract_capability_name(capability)
        if not base_name:
            self.dependency_resolved.emit(capability, None)
            return

        # Coincidencia directa instantánea por nombre de paquete RPM
        direct_matches = [e for e in entries if not e.is_flatpak and e.name == base_name]
        if direct_matches:
            preferred = sorted(
                direct_matches,
                key=lambda e: (0 if e.arch == "x86_64" else 1, e.arch),
            )[0]
            self.dependency_resolved.emit(capability, preferred.key)
            return

        if self._dep_future is not None and not self._dep_future.done():
            self._dep_future.cancel()

        cmd = CommandPreviewService.search(base_name, "provides")
        self.log_emitted.emit(f"Resolviendo proveedor de '{capability}'...", cmd)

        async def _work() -> tuple[str, str] | None:
            pkgs = await self._backend.list_packages(scope="all", whatprovides=[capability])
            if not pkgs and base_name != capability.strip():
                pkgs = await self._backend.list_packages(scope="all", whatprovides=[base_name])
            if not pkgs:
                return None
            pkgs_sorted = sorted(
                pkgs,
                key=lambda p: (0 if p.is_installed else 1, 0 if p.arch == "x86_64" else 1, p.name),
            )
            best = pkgs_sorted[0]
            return (best.name, best.arch)

        def _on_success(key: tuple[str, str] | None) -> None:
            self.dependency_resolved.emit(capability, key)

        def _on_error(exc: BaseException) -> None:
            if isinstance(exc, concurrent.futures.CancelledError):
                return
            self.log_emitted.emit(f"No se pudo resolver '{capability}': {exc}", cmd)
            self.dependency_resolved.emit(capability, None)

        self._dep_future = self._bridge.submit(_work(), on_success=_on_success, on_error=_on_error)
