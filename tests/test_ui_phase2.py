"""Tests de interfaz Fase 2 (cola Synaptic, revisión, advertencia crítica, GPG, progreso)."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.cache import CatalogCache
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import (
    GpgKeyRequest,
    PackageStatus,
    PendingAction,
    ResolvedItem,
    TransactionProgressEvent,
)
from paquetero.models.package_table_model import ColumnId
from paquetero.services.catalog_service import CatalogService
from paquetero.services.transaction_service import TransactionService
from paquetero.ui.dialogs import (
    CriticalRemovalWarningDialog,
    GpgKeyConfirmDialog,
    TransactionProgressDialog,
    TransactionReviewDialog,
)
from paquetero.ui.main_window import MainWindow


class MainWindowPhase2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self) -> None:
        self.bridge = AsyncQtBridge()
        self.bridge.start()
        self.backend = MockBackend()
        self.cache = CatalogCache(":memory:")
        self.queue = ChangeQueueModel()
        self.catalog_service = CatalogService(self.bridge, self.backend, self.cache)
        self.tx_service = TransactionService(self.bridge, self.backend, self.queue)
        self.window = MainWindow(
            self.catalog_service,
            queue=self.queue,
            tx_service=self.tx_service,
            mode_label="Mock Phase 2",
        )
        self.window.show()

        loop = QtCore.QEventLoop()
        self.catalog_service.catalog_ready.connect(lambda *_: loop.quit())
        self.window.reload_catalog()
        QtCore.QTimer.singleShot(3000, loop.quit)
        loop.exec()
        QtTest.QTest.qWait(30)

    def tearDown(self) -> None:
        self.window.close()
        self.catalog_service.cancel_pending()
        self.cache.close()
        self.bridge.stop()

    def test_mark_package_upgrade_all_and_local_rpm_update_queue_bar(self) -> None:
        self.assertFalse(self.window.queue_bar.isVisible())

        self.assertTrue(self.window.package_table.select_package_key("htop", "x86_64"))
        row = self.window.package_table.currentIndex().row()
        entry = self.window._model.entry_at(row)
        assert entry is not None
        self.window.mark_entry_for(entry, PendingAction.INSTALL)

        self.assertTrue(self.window.queue_bar.isVisible())
        self.assertEqual(self.queue.count, 1)
        self.assertIn("★ Install", str(self.window._model.index(row, int(ColumnId.STATUS)).data()))

        # Marcar todas las actualizaciones disponibles
        self.window.mark_all_upgrades()
        self.assertGreaterEqual(self.queue.count, 6)

        # Encolar un archivo .rpm local
        rpm_loop = QtCore.QEventLoop()
        self.queue.queue_changed.connect(lambda: rpm_loop.quit())
        self.window.queue_local_rpm("/tmp/mi-herramienta-1.2.0-1.fc45.x86_64.rpm")
        QtCore.QTimer.singleShot(2000, rpm_loop.quit)
        rpm_loop.exec()

        self.assertEqual(
            self.queue.action_for("/tmp/mi-herramienta-1.2.0-1.fc45.x86_64.rpm", "x86_64"),
            PendingAction.INSTALL_LOCAL_RPM,
        )

    def test_end_to_end_apply_installs_htop_and_reloads_catalog(self) -> None:
        self.assertTrue(self.window.package_table.select_package_key("htop", "x86_64"))
        row = self.window.package_table.currentIndex().row()
        entry = self.window._model.entry_at(row)
        assert entry is not None
        self.assertEqual(entry.status, PackageStatus.AVAILABLE)
        self.window.mark_entry_for(entry, PendingAction.INSTALL)

        reload_done = QtCore.QEventLoop()
        # Después de aplicar, el catálogo se recarga automáticamente
        self.tx_service.transaction_finished.connect(
            lambda _ok, _msg: QtCore.QTimer.singleShot(150, reload_done.quit)
        )

        def _accept_dialogs() -> None:
            dlg = self.app.activeModalWidget()
            if isinstance(dlg, TransactionReviewDialog):
                dlg.accept()
                QtCore.QTimer.singleShot(80, _accept_dialogs)
            elif isinstance(dlg, TransactionProgressDialog):
                if dlg._close_btn.isEnabled():
                    dlg.accept()
                else:
                    QtCore.QTimer.singleShot(50, _accept_dialogs)
            else:
                QtCore.QTimer.singleShot(40, _accept_dialogs)

        QtCore.QTimer.singleShot(50, _accept_dialogs)
        self.window.apply_queue()
        QtCore.QTimer.singleShot(4000, reload_done.quit)
        reload_done.exec()
        QtTest.QTest.qWait(40)

        self.assertTrue(self.queue.is_empty)
        self.assertTrue(self.window.package_table.select_package_key("htop", "x86_64"))
        updated_row = self.window.package_table.currentIndex().row()
        updated_entry = self.window._model.entry_at(updated_row)
        assert updated_entry is not None
        self.assertEqual(updated_entry.status, PackageStatus.INSTALLED)

    def test_critical_warning_gpg_and_progress_dialogs(self) -> None:
        # CriticalRemovalWarningDialog exige CONFIRMAR
        crit_item = ResolvedItem(
            object_type="Package",
            action="Remove",
            reason="user",
            attrs={},
            package={"name": "plasma-desktop", "evr": "6.6.1-1.fc45", "arch": "x86_64"},
        )
        crit_dlg = CriticalRemovalWarningDialog([crit_item])
        self.assertFalse(crit_dlg._proceed_btn.isEnabled())
        crit_dlg._confirm_input.setText("yes")
        self.assertFalse(crit_dlg._proceed_btn.isEnabled())
        crit_dlg._confirm_input.setText("CONFIRM")
        self.assertTrue(crit_dlg._proceed_btn.isEnabled())
        crit_dlg.close()

        # GpgKeyConfirmDialog muestra huella digital
        req = GpgKeyRequest(
            key_id="RPMFUSION-F45",
            user_ids=("RPM Fusion Free <security@rpmfusion.org>",),
            fingerprint="9E4F 8B2A 11C0 7D5E",
            url="https://rpmfusion.org/keys",
            timestamp=1765000000,
        )
        gpg_dlg = GpgKeyConfirmDialog(req)
        self.assertIn("9E4F 8B2A", gpg_dlg.findChildren(QtWidgets.QLabel)[2].text() + "".join(lbl.text() for lbl in gpg_dlg.findChildren(QtWidgets.QLabel)))
        gpg_dlg.close()

        # TransactionProgressDialog habilita Cancelar solo durante descarga
        prog_dlg = TransactionProgressDialog()
        self.assertFalse(prog_dlg._cancel_btn.isEnabled())
        prog_dlg.handle_event(TransactionProgressEvent("download", "Descargando vlc...", 40, "vlc", True))
        self.assertTrue(prog_dlg._cancel_btn.isEnabled())
        prog_dlg.handle_event(TransactionProgressEvent("transaction", "Instalando vlc...", 70, "vlc", False))
        self.assertFalse(prog_dlg._cancel_btn.isEnabled())
        prog_dlg.handle_event(TransactionProgressEvent("complete", "Listo", 100, "", False))
        self.assertTrue(prog_dlg._close_btn.isEnabled())
        prog_dlg.close()


if __name__ == "__main__":
    unittest.main()
