"""Servicio de resolución, validación de seguridad y ejecución de transacciones."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
from collections.abc import Callable

from PySide6 import QtCore

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.protocol import PackageBackend
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import (
    GpgKeyRequest,
    PackageSummary,
    PendingAction,
    ResolvedTransaction,
    TransactionProgressEvent,
)
from paquetero.services.command_preview import CommandPreviewService
from paquetero.services.safety import detect_critical_removals


class TransactionService(QtCore.QObject):
    """Orquesta resolución Goal, detección de críticos, clave GPG, progreso y cancelación."""

    resolve_started = QtCore.Signal()
    resolve_ready = QtCore.Signal(object, object, str)  # ResolvedTransaction, critical_items, dnf5_cmd
    resolve_failed = QtCore.Signal(str)
    progress_updated = QtCore.Signal(object)  # TransactionProgressEvent
    gpg_key_requested = QtCore.Signal(object)  # GpgKeyRequest
    transaction_finished = QtCore.Signal(bool, str)
    log_emitted = QtCore.Signal(str, str)

    def __init__(
        self,
        bridge: AsyncQtBridge,
        backend: PackageBackend,
        queue: ChangeQueueModel,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._backend = backend
        self._queue = queue
        self._resolve_future: concurrent.futures.Future[object] | None = None
        self._exec_future: concurrent.futures.Future[object] | None = None
        self._pending_gpg: tuple[asyncio.AbstractEventLoop, asyncio.Future[bool]] | None = None
        self._last_command = ""

    def inspect_local_rpm(
        self,
        path: str,
        on_ready: Callable[[PackageSummary], None],
        on_error: Callable[[BaseException], None] | None = None,
    ) -> None:
        """Inspecciona un archivo .rpm local de forma asíncrona."""
        async def _work() -> PackageSummary:
            await self._backend.connect()
            return await self._backend.inspect_local_rpm(path)

        self._bridge.submit(
            _work(),
            on_success=on_ready,
            on_error=on_error or (lambda exc: self.resolve_failed.emit(str(exc))),
        )

    def resolve_queue(self, *, allow_erasing: bool = False) -> None:
        """Resuelve la cola de cambios actual sin ejecutar todavía."""
        changes = self._queue.all_changes()
        if not changes:
            self.resolve_failed.emit("The change queue is empty.")
            return

        if self._resolve_future is not None and not self._resolve_future.done():
            self._resolve_future.cancel()

        self.resolve_started.emit()
        cmd = CommandPreviewService.transaction_command(changes, allow_erasing=allow_erasing)
        self._last_command = cmd
        self.log_emitted.emit("Resolving transaction dependencies...", cmd)

        install_specs: list[str] = []
        upgrade_specs: list[str] = []
        remove_specs: list[str] = []
        reinstall_specs: list[str] = []
        downgrade_specs: list[str] = []
        distro_sync_specs: list[str] = []

        for ch in changes:
            if ch.action in (PendingAction.INSTALL, PendingAction.INSTALL_LOCAL_RPM):
                install_specs.append(ch.local_path or ch.spec)
            elif ch.action == PendingAction.UPGRADE:
                upgrade_specs.append(ch.spec)
            elif ch.action == PendingAction.REMOVE:
                remove_specs.append(ch.spec)
            elif ch.action == PendingAction.REINSTALL:
                reinstall_specs.append(ch.spec)
            elif ch.action == PendingAction.DOWNGRADE:
                downgrade_specs.append(ch.spec)
            elif ch.action == PendingAction.DISTRO_SYNC:
                distro_sync_specs.append(ch.spec)

        async def _work() -> ResolvedTransaction:
            await self._backend.connect()
            return await self._backend.resolve_transaction(
                install_specs=install_specs,
                upgrade_specs=upgrade_specs,
                remove_specs=remove_specs,
                reinstall_specs=reinstall_specs,
                downgrade_specs=downgrade_specs,
                distro_sync_specs=distro_sync_specs,
                allow_erasing=allow_erasing,
            )

        def _on_success(resolved: ResolvedTransaction) -> None:
            critical = detect_critical_removals(resolved)
            self.log_emitted.emit(
                f"Transaction resolved: {len(resolved.items)} items, {len(resolved.problem_strings)} problems.",
                cmd,
            )
            self.resolve_ready.emit(resolved, critical, cmd)

        def _on_error(exc: BaseException) -> None:
            if isinstance(exc, concurrent.futures.CancelledError):
                return
            msg = f"Failed to resolve transaction: {exc}"
            self.log_emitted.emit(msg, cmd)
            self.resolve_failed.emit(msg)

        self._resolve_future = self._bridge.submit(_work(), on_success=_on_success, on_error=_on_error)

    def execute_resolved(self, *, comment: str = "", offline: bool = False) -> None:
        """Ejecuta la transacción previamente resuelta en segundo plano."""
        cmd = self._last_command or CommandPreviewService.transaction_command(
            self._queue.all_changes(),
            offline=offline,
        )
        self.log_emitted.emit("Starting transaction execution...", cmd)

        async def _work(emit_progress: Callable[[TransactionProgressEvent], None]) -> bool:
            loop = asyncio.get_running_loop()

            async def _on_gpg(req: GpgKeyRequest) -> bool:
                fut: asyncio.Future[bool] = loop.create_future()
                self._pending_gpg = (loop, fut)
                self._bridge.emit_to_main(self.gpg_key_requested.emit, req)
                try:
                    return await fut
                finally:
                    self._pending_gpg = None

            return await self._backend.execute_transaction(
                comment=comment,
                offline=offline,
                on_progress=emit_progress,
                on_gpg_key_request=_on_gpg,
            )

        def _on_success(success: bool) -> None:
            msg = (
                "Transaction applied successfully."
                if success
                else "Transaction did not complete."
            )
            self.log_emitted.emit(msg, cmd)
            self.transaction_finished.emit(bool(success), msg)

        def _on_error(exc: BaseException) -> None:
            msg = f"Transaction error: {exc}"
            self.log_emitted.emit(msg, cmd)
            self.progress_updated.emit(TransactionProgressEvent("error", msg, 0, "", False))
            self.transaction_finished.emit(False, msg)

        self._exec_future = self._bridge.submit(
            _work,
            on_success=_on_success,
            on_error=_on_error,
            on_progress=self.progress_updated.emit,
        )

    def submit_gpg_decision(self, key_id: str, confirmed: bool) -> None:
        """Entrega la decisión del usuario para la clave GPG solicitada."""
        pending = self._pending_gpg
        if pending is None:
            return
        loop, fut = pending
        self.log_emitted.emit(
            f"GPG key {key_id}: {'accepted' if confirmed else 'rejected'} by user.",
            self._last_command,
        )

        def _resolve() -> None:
            if not fut.done():
                fut.set_result(bool(confirmed))

        loop.call_soon_threadsafe(_resolve)

    def cancel_running(self) -> None:
        """Solicita cancelar la transacción (efectivo solo en fase de descarga)."""
        async def _work() -> tuple[bool, str]:
            return await self._backend.cancel_transaction()

        def _on_done(res: tuple[bool, str]) -> None:
            ok, msg = res
            if not ok and msg:
                self.log_emitted.emit(msg, self._last_command)

        self._bridge.submit(_work(), on_success=_on_done)

    def reset_goal(self) -> None:
        """Limpia el estado Goal del backend cuando el usuario cancela en previsualización."""
        if not self._bridge.is_running:
            return
        with contextlib.suppress(Exception):
            self._bridge.submit(self._backend.reset_goal())
