"""Servicio para grupos y entornos de paquetes (comps)."""

from __future__ import annotations

import asyncio

from PySide6 import QtCore

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.protocol import PackageBackend
from paquetero.models.entities import GroupInfo
from paquetero.services.command_preview import CommandPreviewService


class CompsService(QtCore.QObject):
    """Carga grupos y entornos comps y ejecuta acciones sobre entornos."""

    comps_loaded = QtCore.Signal(object, object)  # list[GroupInfo], list[GroupInfo]
    environment_action_finished = QtCore.Signal(bool, str)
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

    def load_comps(self, *, with_hidden: bool = False) -> None:
        """Carga grupos y entornos comps de forma asíncrona."""
        cmd = "dnf5 group list --hidden" if with_hidden else "dnf5 group list && dnf5 environment list"
        self.log_emitted.emit("Querying comps groups and environments...", cmd)

        async def _work() -> tuple[list[GroupInfo], list[GroupInfo]]:
            await self._backend.connect()
            groups, envs = await asyncio.gather(
                self._backend.list_groups(scope="all", with_hidden=with_hidden),
                self._backend.list_environments(scope="all"),
            )
            return groups, envs

        def _on_success(payload: tuple[list[GroupInfo], list[GroupInfo]]) -> None:
            groups, envs = payload
            self.log_emitted.emit(
                f"Comps loaded: {len(groups)} groups, {len(envs)} environments.",
                cmd,
            )
            self.comps_loaded.emit(groups, envs)

        def _on_error(exc: BaseException) -> None:
            msg = f"Failed to load groups and environments: {exc}"
            self.log_emitted.emit(msg, cmd)
            self.error_occurred.emit(msg)

        self._bridge.submit(_work(), on_success=_on_success, on_error=_on_error)

    def run_environment_action(self, action: str, env_id: str) -> None:
        """Instala, actualiza o quita un entorno comps vía backend."""
        cmd = CommandPreviewService.environment_action(action, env_id)
        self.log_emitted.emit(f"Running environment {action} on '{env_id}'...", cmd)

        async def _work() -> tuple[bool, str]:
            await self._backend.connect()
            return await self._backend.environment_action(action, env_id)

        def _on_success(res: tuple[bool, str]) -> None:
            ok, msg = res
            self.log_emitted.emit(msg, cmd)
            self.environment_action_finished.emit(bool(ok), msg)

        def _on_error(exc: BaseException) -> None:
            msg = f"Failed to manage environment '{env_id}': {exc}"
            self.log_emitted.emit(msg, cmd)
            self.environment_action_finished.emit(False, msg)

        self._bridge.submit(_work(), on_success=_on_success, on_error=_on_error)
