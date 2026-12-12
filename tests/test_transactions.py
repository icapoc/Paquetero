"""Tests de cola Synaptic, detección crítica, resolución, GPG y cancelación."""

from __future__ import annotations

import asyncio
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from paquetero.backend.dbus_backend import DbusBackend
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import (
    CatalogEntry,
    GpgKeyRequest,
    PackageStatus,
    PendingAction,
    QueuedChange,
    TransactionProgressEvent,
)
from paquetero.services.command_preview import CommandPreviewService
from paquetero.services.safety import detect_critical_removals, is_critical_package


class TransactionCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_change_queue_operations_and_command_preview(self) -> None:
        queue = ChangeQueueModel()
        self.assertTrue(queue.is_empty)

        queue.mark(QueuedChange(PendingAction.INSTALL, "htop", "x86_64", "htop.x86_64"))
        queue.mark(QueuedChange(PendingAction.REMOVE, "drpm", "x86_64", "drpm.x86_64"))
        # Reemplazar acción sobre misma clave no duplica
        queue.mark(QueuedChange(PendingAction.REINSTALL, "drpm", "x86_64", "drpm.x86_64"))
        self.assertEqual(queue.count, 2)
        self.assertEqual(queue.action_for("drpm", "x86_64"), PendingAction.REINSTALL)

        cmd = CommandPreviewService.transaction_command(queue.all_changes(), allow_erasing=True)
        self.assertIn("sudo dnf5 install --allowerasing htop.x86_64", cmd)
        self.assertIn("sudo dnf5 reinstall --allowerasing drpm.x86_64", cmd)

        added = queue.mark_all_upgradable(
            [
                CatalogEntry(name="firefox", arch="x86_64", status=PackageStatus.UPGRADABLE),
                CatalogEntry(name="bash", arch="x86_64", status=PackageStatus.INSTALLED),
            ]
        )
        self.assertEqual(added, 1)
        self.assertEqual(queue.action_for("firefox", "x86_64"), PendingAction.UPGRADE)

        self.assertTrue(queue.unmark(("htop", "x86_64")))
        queue.clear()
        self.assertTrue(queue.is_empty)

    def test_critical_package_detection(self) -> None:
        self.assertTrue(is_critical_package("kernel-core"))
        self.assertTrue(is_critical_package("plasma-desktop"))
        self.assertTrue(is_critical_package("systemd"))
        self.assertTrue(is_critical_package("dnf5"))
        self.assertFalse(is_critical_package("htop"))

        backend = MockBackend()
        resolved = asyncio.run(backend.resolve_transaction(remove_specs=["kwin.x86_64"]))
        critical = detect_critical_removals(resolved)
        crit_names = {str(item.package.get("name")) for item in critical}
        self.assertIn("kwin", crit_names)
        self.assertIn("plasma-desktop", crit_names)

    def test_dragged_dependencies_and_conflict_allow_erasing(self) -> None:
        backend = MockBackend()

        # Instalar wine-core arrastra wine-core.i686 y mesa-dri-drivers.i686
        res_wine = asyncio.run(backend.resolve_transaction(install_specs=["wine-core.x86_64"]))
        self.assertEqual(res_wine.result_code, 0)
        names_arches = {(i.package["name"], i.package["arch"], i.reason) for i in res_wine.items}
        self.assertIn(("wine-core", "x86_64", "user"), names_arches)
        self.assertIn(("mesa-dri-drivers", "i686", "dependency"), names_arches)

        # Degradar openssl-libs sin allow_erasing da conflicto
        res_conflict = asyncio.run(
            backend.resolve_transaction(downgrade_specs=["openssl-libs.x86_64"], allow_erasing=False)
        )
        self.assertEqual(res_conflict.result_code, 2)
        self.assertGreater(len(res_conflict.problem_strings), 0)

        # Con allow_erasing=True resuelve eliminando curl
        res_ok = asyncio.run(
            backend.resolve_transaction(downgrade_specs=["openssl-libs.x86_64"], allow_erasing=True)
        )
        self.assertEqual(res_ok.result_code, 0)
        actions = {(i.package["name"], i.action) for i in res_ok.items}
        self.assertIn(("openssl-libs", "Downgrade"), actions)
        self.assertIn(("curl", "Remove"), actions)

    def test_gpg_key_handshake_and_cancellation(self) -> None:
        backend = MockBackend(latency_s=0.02)

        # 1. Instalar vlc (rpmfusion-free): rechazar GPG aborta sin instalar
        asyncio.run(backend.resolve_transaction(install_specs=["vlc.x86_64"]))
        gpg_requests: list[GpgKeyRequest] = []

        async def _reject_gpg(req: GpgKeyRequest) -> bool:
            gpg_requests.append(req)
            return False

        ok_rejected = asyncio.run(backend.execute_transaction(on_gpg_key_request=_reject_gpg))
        self.assertFalse(ok_rejected)
        self.assertEqual(len(gpg_requests), 1)
        self.assertIsNone(backend._find_pkg("vlc.x86_64", installed=True))

        # 2. Aceptar GPG instala vlc correctamente
        asyncio.run(backend.resolve_transaction(install_specs=["vlc.x86_64"]))

        async def _accept_gpg(_req: GpgKeyRequest) -> bool:
            return True

        ok_accepted = asyncio.run(backend.execute_transaction(on_gpg_key_request=_accept_gpg))
        self.assertTrue(ok_accepted)
        self.assertIsNotNone(backend._find_pkg("vlc.x86_64", installed=True))

        # 3. Cancelación durante fase de descarga aborta sin instalar htop
        async def _cancel_during_download() -> bool:
            await backend.resolve_transaction(install_specs=["htop.x86_64"])
            events: list[TransactionProgressEvent] = []

            def _on_prog(ev: TransactionProgressEvent) -> None:
                events.append(ev)
                if ev.phase == "download" and ev.cancellable:
                    asyncio.get_running_loop().create_task(backend.cancel_transaction())

            res = await backend.execute_transaction(on_progress=_on_prog)
            self.assertTrue(any(e.phase == "cancelled" for e in events))
            return res

        self.assertFalse(asyncio.run(_cancel_during_download()))
        self.assertIsNone(backend._find_pkg("htop.x86_64", installed=True))

    def test_dbus_backend_readonly_blocks_mutations(self) -> None:
        ro = DbusBackend(read_only=True)
        with self.assertRaises(PermissionError):
            asyncio.run(ro.execute_transaction())
        with self.assertRaises(PermissionError):
            asyncio.run(ro.confirm_gpg_key("KEY", True))


if __name__ == "__main__":
    unittest.main()
