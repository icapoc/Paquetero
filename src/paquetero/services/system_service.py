"""Servicio de funciones avanzadas: errata/CVE, historial, offline, versionlock y mark."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6 import QtCore

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.cli_adapter import VersionlockEntry
from paquetero.backend.protocol import PackageBackend
from paquetero.models.entities import AdvisoryInfo, HistoryTransaction, OfflineStatus
from paquetero.services.command_preview import CommandPreviewService


class SystemService(QtCore.QObject):
    """Orquesta avisos de seguridad, historial, actualizaciones offline, versionlock y mark."""

    advisories_loaded = QtCore.Signal(object)  # list[AdvisoryInfo]
    history_loaded = QtCore.Signal(object)  # list[HistoryTransaction]
    history_preview_ready = QtCore.Signal(str, str)  # title, text
    offline_status_loaded = QtCore.Signal(object)  # OfflineStatus
    versionlocks_loaded = QtCore.Signal(object)  # list[VersionlockEntry]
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

    def load_advisories(
        self,
        *,
        availability: str = "available",
        types: Sequence[str] = (),
        severities: Sequence[str] = (),
    ) -> None:
        cmd = CommandPreviewService.advisory_list(
            availability=availability,
            types=types,
            severities=severities,
        )
        self.log_emitted.emit("Querying security advisories and errata...", cmd)

        async def _work() -> list[AdvisoryInfo]:
            await self._backend.connect()
            return await self._backend.list_advisories(
                availability=availability,
                types=types,
                severities=severities,
            )

        self._bridge.submit(
            _work(),
            on_success=lambda items: (
                self.log_emitted.emit(f"Loaded {len(items)} advisories.", cmd),
                self.advisories_loaded.emit(items),
            ),
            on_error=lambda exc: self.error_occurred.emit(f"Failed to load advisories: {exc}"),
        )

    def load_history(self, *, limit: int = 100) -> None:
        cmd = "dnf5 history list"
        self.log_emitted.emit("Querying transaction history...", cmd)

        async def _work() -> list[HistoryTransaction]:
            await self._backend.connect()
            return await self._backend.list_history(limit=limit)

        self._bridge.submit(
            _work(),
            on_success=lambda items: (
                self.log_emitted.emit(f"Loaded {len(items)} transactions.", cmd),
                self.history_loaded.emit(items),
            ),
            on_error=lambda exc: self.error_occurred.emit(f"Failed to load history: {exc}"),
        )

    def preview_history_action(self, action: str, tx_id: int) -> None:
        cmd = CommandPreviewService.history_action(action, tx_id, dry_run=True)
        self.log_emitted.emit(f"Previewing history {action} #{tx_id}...", cmd)

        async def _work() -> tuple[bool, str]:
            await self._backend.connect()
            return await self._backend.history_action(action, tx_id, dry_run=True)

        self._bridge.submit(
            _work(),
            on_success=lambda res: self.history_preview_ready.emit(
                f"Preview ({action} #{tx_id})",
                res[1],
            ),
            on_error=lambda exc: self.error_occurred.emit(f"Preview error: {exc}"),
        )

    def run_history_action(self, action: str, tx_id: int) -> None:
        cmd = CommandPreviewService.history_action(action, tx_id, dry_run=False)
        self.log_emitted.emit(f"Running history {action} #{tx_id}...", cmd)

        async def _work() -> tuple[bool, str]:
            await self._backend.connect()
            return await self._backend.history_action(action, tx_id, dry_run=False)

        self._bridge.submit(
            _work(),
            on_success=lambda res: (
                self.log_emitted.emit(res[1], cmd),
                self.operation_finished.emit(bool(res[0]), res[1]),
            ),
            on_error=lambda exc: self.operation_finished.emit(False, f"History {action} error: {exc}"),
        )

    def load_offline_status(self) -> None:
        cmd = CommandPreviewService.offline_action("status")

        async def _work() -> OfflineStatus:
            await self._backend.connect()
            return await self._backend.get_offline_status()

        self._bridge.submit(
            _work(),
            on_success=self.offline_status_loaded.emit,
            on_error=lambda exc: self.error_occurred.emit(f"Failed to query offline status: {exc}"),
        )

    def set_offline_finish_action(self, action: str) -> None:
        cmd = CommandPreviewService.offline_action("set_finish_action", action)
        self.log_emitted.emit(f"Setting post-reboot offline action: {action}", cmd)

        async def _work() -> tuple[bool, str]:
            await self._backend.connect()
            return await self._backend.offline_set_finish_action(action)

        self._bridge.submit(
            _work(),
            on_success=lambda res: (
                self.log_emitted.emit(res[1], cmd),
                self.operation_finished.emit(bool(res[0]), res[1]),
            ),
            on_error=lambda exc: self.operation_finished.emit(False, f"Offline error: {exc}"),
        )

    def cancel_offline(self) -> None:
        cmd = CommandPreviewService.offline_action("cancel")
        self.log_emitted.emit("Canceling scheduled offline transaction...", cmd)

        async def _work() -> tuple[bool, str]:
            await self._backend.connect()
            return await self._backend.offline_cancel()

        self._bridge.submit(
            _work(),
            on_success=lambda res: (
                self.log_emitted.emit(res[1], cmd),
                self.operation_finished.emit(bool(res[0]), res[1]),
            ),
            on_error=lambda exc: self.operation_finished.emit(False, f"Failed to cancel offline transaction: {exc}"),
        )

    def clean_offline(self) -> None:
        cmd = CommandPreviewService.offline_action("clean")
        self.log_emitted.emit("Cleaning offline transaction data...", cmd)

        async def _work() -> tuple[bool, str]:
            await self._backend.connect()
            return await self._backend.offline_clean()

        self._bridge.submit(
            _work(),
            on_success=lambda res: (
                self.log_emitted.emit(res[1], cmd),
                self.operation_finished.emit(bool(res[0]), res[1]),
            ),
            on_error=lambda exc: self.operation_finished.emit(False, f"Failed to clean offline data: {exc}"),
        )

    def load_versionlocks(self) -> None:
        cmd = CommandPreviewService.versionlock_action("list")

        async def _work() -> list[VersionlockEntry]:
            await self._backend.connect()
            return await self._backend.list_versionlocks()

        self._bridge.submit(
            _work(),
            on_success=lambda items: (
                self.log_emitted.emit(f"Loaded versionlock rules: {len(items)}", cmd),
                self.versionlocks_loaded.emit(items),
            ),
            on_error=lambda exc: self.error_occurred.emit(f"Failed to load versionlock rules: {exc}"),
        )

    def run_versionlock_action(self, action: str, specs: Sequence[str] = ()) -> None:
        cmd = CommandPreviewService.versionlock_action(action, specs)
        self.log_emitted.emit(f"Updating versionlock ({action})...", cmd)

        async def _work() -> tuple[bool, str]:
            await self._backend.connect()
            return await self._backend.versionlock_action(action, specs)

        self._bridge.submit(
            _work(),
            on_success=lambda res: (
                self.log_emitted.emit(res[1], cmd),
                self.operation_finished.emit(bool(res[0]), res[1]),
            ),
            on_error=lambda exc: self.operation_finished.emit(False, f"Versionlock error: {exc}"),
        )

    def change_install_reason(self, reason: str, pkg_specs: Sequence[str]) -> None:
        cmd = CommandPreviewService.mark_reason(reason, pkg_specs)
        self.log_emitted.emit(f"Changing install reason to '{reason}'...", cmd)

        async def _work() -> tuple[bool, str]:
            await self._backend.connect()
            return await self._backend.mark_install_reason(reason, pkg_specs)

        self._bridge.submit(
            _work(),
            on_success=lambda res: (
                self.log_emitted.emit(res[1], cmd),
                self.operation_finished.emit(bool(res[0]), res[1]),
            ),
            on_error=lambda exc: self.operation_finished.emit(False, f"Failed to change install reason: {exc}"),
        )

    def reboot_for_offline_update(self) -> None:
        """Solicita reiniciar el sistema para aplicar la actualización offline programada."""
        cmd = "systemctl reboot"
        self.log_emitted.emit("Requesting system reboot to apply offline update...", cmd)

        async def _work() -> tuple[bool, str]:
            return await self._backend.request_system_reboot()

        self._bridge.submit(
            _work(),
            on_success=lambda res: (
                self.log_emitted.emit(res[1], cmd),
                self.operation_finished.emit(bool(res[0]), res[1]),
            ),
            on_error=lambda exc: self.operation_finished.emit(False, f"Reboot request failed: {exc}"),
        )

    def notify_offline_scheduled(self, title: str, body: str) -> None:
        """Envía una notificación al escritorio (GNOME/Plasma) sobre el update offline."""
        async def _work() -> bool:
            return await self._backend.notify_offline_scheduled(title, body)

        self._bridge.submit(_work())
