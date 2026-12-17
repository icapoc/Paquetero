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
    FlatpakScope,
    GpgKeyRequest,
    PackageSource,
    PackageSummary,
    PendingAction,
    QueuedChange,
    ResolvedItem,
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
        default_flatpak_scope: str = "system",
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._backend = backend
        self._queue = queue
        self.default_flatpak_scope = default_flatpak_scope
        self._resolve_future: concurrent.futures.Future[object] | None = None
        self._exec_future: concurrent.futures.Future[object] | None = None
        self._pending_gpg: tuple[asyncio.AbstractEventLoop, asyncio.Future[bool]] | None = None
        self._last_command = ""
        self._pending_rpm_changes: list[QueuedChange] = []
        self._pending_flatpak_changes: list[QueuedChange] = []
        self._active_phase = ""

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

    def inspect_local_flatpak(
        self,
        path: str,
        on_ready: Callable[[PackageSummary], None],
        on_error: Callable[[BaseException], None] | None = None,
    ) -> None:
        """Inspecciona un archivo local .flatpak o .flatpakref de forma asíncrona."""
        async def _work() -> PackageSummary:
            return await self._backend.inspect_local_flatpak(path)

        self._bridge.submit(
            _work(),
            on_success=on_ready,
            on_error=on_error or (lambda exc: self.resolve_failed.emit(str(exc))),
        )

    @staticmethod
    def _flatpak_resolved_item(ch: QueuedChange, default_scope: str) -> ResolvedItem:
        action_map = {
            PendingAction.INSTALL: "Install",
            PendingAction.INSTALL_LOCAL_FLATPAK: "Install",
            PendingAction.UPGRADE: "Upgrade",
            PendingAction.REMOVE: "Remove",
            PendingAction.REINSTALL: "Reinstall",
        }
        scope = ch.installation or default_scope or str(FlatpakScope.SYSTEM)
        return ResolvedItem(
            object_type="Flatpak",
            action=action_map.get(ch.action, "Install"),
            reason="user",
            attrs={"scope": scope, "remote": ch.remote, "branch": ch.branch},
            package={
                "name": ch.name,
                "app_id": ch.app_id,
                "evr": ch.branch or "stable",
                "arch": ch.arch or "x86_64",
                "repo_id": ch.remote or "@local",
                "installation": scope,
                "package_size": ch.download_size,
                "install_size": ch.install_size,
                "spec": ch.local_path or ch.spec,
            },
        )

    def resolve_queue(self, *, allow_erasing: bool = False) -> None:
        """Resuelve la cola de cambios actual (RPM y/o Flatpak) sin ejecutar todavía."""
        changes = self._queue.all_changes()
        if not changes:
            self.resolve_failed.emit("The change queue is empty.")
            return

        if self._resolve_future is not None and not self._resolve_future.done():
            self._resolve_future.cancel()

        self.resolve_started.emit()
        cmd = CommandPreviewService.transaction_command(
            changes,
            allow_erasing=allow_erasing,
            default_scope=self.default_flatpak_scope,
        )
        self._last_command = cmd
        self.log_emitted.emit("Resolving transaction dependencies...", cmd)

        rpm_changes = [
            ch for ch in changes if ch.source != PackageSource.FLATPAK and ch.action != PendingAction.INSTALL_LOCAL_FLATPAK
        ]
        fp_changes = [
            ch for ch in changes if ch.source == PackageSource.FLATPAK or ch.action == PendingAction.INSTALL_LOCAL_FLATPAK
        ]
        self._pending_rpm_changes = rpm_changes
        self._pending_flatpak_changes = fp_changes

        install_specs: list[str] = []
        upgrade_specs: list[str] = []
        remove_specs: list[str] = []
        reinstall_specs: list[str] = []
        downgrade_specs: list[str] = []
        distro_sync_specs: list[str] = []

        for ch in rpm_changes:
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
            if rpm_changes:
                await self._backend.connect()
                rpm_resolved = await self._backend.resolve_transaction(
                    install_specs=install_specs,
                    upgrade_specs=upgrade_specs,
                    remove_specs=remove_specs,
                    reinstall_specs=reinstall_specs,
                    downgrade_specs=downgrade_specs,
                    distro_sync_specs=distro_sync_specs,
                    allow_erasing=allow_erasing,
                )
            else:
                rpm_resolved = ResolvedTransaction(result_code=0)

            fp_items = tuple(
                self._flatpak_resolved_item(ch, self.default_flatpak_scope)
                for ch in fp_changes
            )
            return ResolvedTransaction(
                result_code=rpm_resolved.result_code,
                items=(*rpm_resolved.items, *fp_items),
                problems=rpm_resolved.problems,
                problem_strings=rpm_resolved.problem_strings,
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
            default_scope=self.default_flatpak_scope,
        )
        self.log_emitted.emit("Starting transaction execution...", cmd)

        rpm_changes = list(self._pending_rpm_changes)
        fp_changes = list(self._pending_flatpak_changes)
        if not rpm_changes and not fp_changes:
            changes = self._queue.all_changes()
            rpm_changes = [
                ch for ch in changes if ch.source != PackageSource.FLATPAK and ch.action != PendingAction.INSTALL_LOCAL_FLATPAK
            ]
            fp_changes = [
                ch for ch in changes if ch.source == PackageSource.FLATPAK or ch.action == PendingAction.INSTALL_LOCAL_FLATPAK
            ]
            if not rpm_changes and not fp_changes:
                # Compatible con tests que resuelven directamente en el backend
                rpm_changes = [QueuedChange(PendingAction.INSTALL, "resolved", "", "resolved")]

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

            if rpm_changes:
                self._active_phase = "rpm"

                def _rpm_progress(ev: TransactionProgressEvent) -> None:
                    if fp_changes and ev.phase == "complete":
                        emit_progress(
                            TransactionProgressEvent(
                                "transaction",
                                "RPM transaction completed; continuing with Flatpak...",
                                50,
                                "",
                                True,
                            )
                        )
                        return
                    emit_progress(ev)

                ok = await self._backend.execute_transaction(
                    comment=comment,
                    offline=offline,
                    on_progress=_rpm_progress,
                    on_gpg_key_request=_on_gpg,
                )
                if not ok:
                    self._active_phase = ""
                    return False

            if fp_changes:
                self._active_phase = "flatpak"
                fp_ok, fp_msg = await self._backend.execute_flatpak_changes(
                    fp_changes,
                    default_scope=self.default_flatpak_scope,
                    on_progress=emit_progress,
                )
                self._active_phase = ""
                if not fp_ok:
                    emit_progress(
                        TransactionProgressEvent(
                            "error",
                            fp_msg or "Flatpak operation failed.",
                            0,
                            "",
                            False,
                        )
                    )
                    return False
                emit_progress(
                    TransactionProgressEvent(
                        "complete",
                        fp_msg or "Transaction completed successfully.",
                        100,
                        "",
                        False,
                    )
                )
            else:
                self._active_phase = ""

            return True

        def _on_success(success: bool) -> None:
            self._pending_rpm_changes = []
            self._pending_flatpak_changes = []
            msg = (
                "Transaction applied successfully."
                if success
                else "Transaction did not complete."
            )
            self.log_emitted.emit(msg, cmd)
            self.transaction_finished.emit(bool(success), msg)

        def _on_error(exc: BaseException) -> None:
            self._active_phase = ""
            self._pending_rpm_changes = []
            self._pending_flatpak_changes = []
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
        """Solicita cancelar la transacción (efectivo en descarga RPM o Flatpak)."""
        async def _work() -> tuple[bool, str]:
            if self._active_phase == "flatpak":
                return await self._backend.cancel_flatpak_transaction()
            return await self._backend.cancel_transaction()

        def _on_done(res: tuple[bool, str]) -> None:
            ok, msg = res
            if not ok and msg:
                self.log_emitted.emit(msg, self._last_command)

        self._bridge.submit(_work(), on_success=_on_done)

    def reset_goal(self) -> None:
        """Limpia el estado Goal del backend cuando el usuario cancela en previsualización."""
        self._pending_rpm_changes = []
        self._pending_flatpak_changes = []
        if not self._bridge.is_running:
            return
        with contextlib.suppress(Exception):
            self._bridge.submit(self._backend.reset_goal())
