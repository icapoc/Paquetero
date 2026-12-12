"""Servicio para gestionar repositorios RPM, caché y COPR."""

from __future__ import annotations

import asyncio

from PySide6 import QtCore

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.cli_adapter import CoprRepoEntry
from paquetero.backend.protocol import PackageBackend
from paquetero.models.entities import RepoInfo
from paquetero.services.command_preview import CommandPreviewService


class RepoService(QtCore.QObject):
    """Orquesta consulta y gestión de repositorios RPM, caché y COPR."""

    repos_loaded = QtCore.Signal(object, object)  # list[RepoInfo], list[CoprRepoEntry]
    operation_finished = QtCore.Signal(bool, str)
    log_emitted = QtCore.Signal(str, str)
    error_occurred = QtCore.Signal(str)

    def __init__(
        self,
        bridge: AsyncQtBridge,
        backend: PackageBackend,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._backend = backend

    def load_all(self) -> None:
        """Carga repositorios RPM y entradas COPR."""
        cmd = "dnf5 repo list --all && dnf5 copr list"
        self.log_emitted.emit("Querying RPM and COPR repositories...", cmd)

        async def _work() -> tuple[list[RepoInfo], list[CoprRepoEntry]]:
            await self._backend.connect()
            repos, coprs = await asyncio.gather(
                self._backend.list_repos(enable_disable="all"),
                self._backend.list_copr_repos(),
            )
            return repos, coprs

        def _on_success(payload: tuple[list[RepoInfo], list[CoprRepoEntry]]) -> None:
            repos, coprs = payload
            self.log_emitted.emit(
                f"Repositories loaded: {len(repos)} RPM, {len(coprs)} COPR.",
                cmd,
            )
            self.repos_loaded.emit(repos, coprs)

        def _on_error(exc: BaseException) -> None:
            msg = f"Failed to list repositories: {exc}"
            self.log_emitted.emit(msg, cmd)
            self.error_occurred.emit(msg)

        self._bridge.submit(_work(), on_success=_on_success, on_error=_on_error)

    def toggle_repo(self, repo_id: str, enabled: bool) -> None:
        """Habilita o deshabilita un repositorio RPM."""
        cmd = CommandPreviewService.repo_toggle(repo_id, enabled)
        verb = "Enabling" if enabled else "Disabling"
        self.log_emitted.emit(f"{verb} repository '{repo_id}'...", cmd)

        async def _work() -> None:
            await self._backend.connect()
            await self._backend.set_repo_enabled(repo_id, enabled)

        def _on_success(_res: None) -> None:
            msg = f"Repository '{repo_id}' {'enabled' if enabled else 'disabled'}."
            self.log_emitted.emit(msg, cmd)
            self.operation_finished.emit(True, msg)

        def _on_error(exc: BaseException) -> None:
            msg = f"Failed to modify repository '{repo_id}': {exc}"
            self.log_emitted.emit(msg, cmd)
            self.operation_finished.emit(False, msg)

        self._bridge.submit(_work(), on_success=_on_success, on_error=_on_error)

    def clean_and_refresh(self, cache_type: str = "metadata") -> None:
        """Limpia caché DNF y recarga metadatos."""
        cmd = CommandPreviewService.cache_clean(cache_type)
        self.log_emitted.emit(f"Cleaning cache ({cache_type}) and refreshing metadata...", cmd)

        async def _work() -> tuple[bool, str]:
            await self._backend.connect()
            ok, err = await self._backend.clean_cache(cache_type)
            if not ok:
                return False, err or "Could not clean cache"
            refreshed = await self._backend.refresh_repos()
            if not refreshed:
                return False, "Cache cleaned, but metadata refresh failed"
            return True, f"Cache '{cache_type}' cleaned and metadata refreshed."

        def _on_success(res: tuple[bool, str]) -> None:
            ok, msg = res
            self.log_emitted.emit(msg, cmd)
            self.operation_finished.emit(bool(ok), msg)

        def _on_error(exc: BaseException) -> None:
            msg = f"Failed to clean cache: {exc}"
            self.log_emitted.emit(msg, cmd)
            self.operation_finished.emit(False, msg)

        self._bridge.submit(_work(), on_success=_on_success, on_error=_on_error)

    def copr_action(self, action: str, project: str, *, hub: str | None = None) -> None:
        """Ejecuta enable, disable o remove sobre un repositorio COPR."""
        cmd = CommandPreviewService.copr_action(action, project, hub=hub)
        self.log_emitted.emit(f"COPR {action}: {project}...", cmd)

        async def _work() -> tuple[bool, str]:
            await self._backend.connect()
            return await self._backend.copr_action(action, project, hub=hub)

        def _on_success(res: tuple[bool, str]) -> None:
            ok, msg = res
            self.log_emitted.emit(msg, cmd)
            self.operation_finished.emit(bool(ok), msg)

        def _on_error(exc: BaseException) -> None:
            msg = f"COPR error ({project}): {exc}"
            self.log_emitted.emit(msg, cmd)
            self.operation_finished.emit(False, msg)

        self._bridge.submit(_work(), on_success=_on_success, on_error=_on_error)
