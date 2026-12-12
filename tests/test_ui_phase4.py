"""Tests de interfaz Fase 4 con PySide6.QtTest (errata, historial, offline, versionlock, autoremove)."""

from __future__ import annotations

import asyncio
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.cache import CatalogCache
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import PendingAction
from paquetero.models.package_table_model import ColumnId
from paquetero.services.catalog_service import CatalogService
from paquetero.services.system_service import SystemService
from paquetero.services.transaction_service import TransactionService
from paquetero.ui.dialogs import (
    AdvisoriesDialog,
    AutoremoveDialog,
    HistoryDialog,
    OfflineManagerDialog,
    VersionlockDialog,
)
from paquetero.ui.main_window import MainWindow


class Phase4DialogsAndWindowTests(unittest.TestCase):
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
        self.system_service = SystemService(self.bridge, self.backend)
        self.window = MainWindow(
            self.catalog_service,
            queue=self.queue,
            tx_service=self.tx_service,
            system_service=self.system_service,
            mode_label="Mock Phase 4",
        )
        self.window.show()

        loop = QtCore.QEventLoop()
        self.catalog_service.catalog_ready.connect(lambda *_: loop.quit())
        self.window.reload_catalog()
        QtCore.QTimer.singleShot(3000, loop.quit)
        loop.exec()
        QtTest.QTest.qWait(40)

    def tearDown(self) -> None:
        self.window.close()
        self.catalog_service.cancel_pending()
        self.cache.close()
        self.bridge.stop()

    def test_advisories_dialog_filters_and_enqueues_upgrade(self) -> None:
        dlg = AdvisoriesDialog(self.system_service, self.window)
        dlg.packages_upgrade_requested.connect(self.window._on_advisory_packages_requested)

        loop = QtCore.QEventLoop()
        self.system_service.advisories_loaded.connect(lambda *_: loop.quit())
        QtCore.QTimer.singleShot(2000, loop.quit)
        loop.exec()
        QtTest.QTest.qWait(20)

        self.assertEqual(dlg._table.rowCount(), 4)
        dlg._search_edit.setText("CVE-2026-2104")
        self.assertEqual(dlg._table.rowCount(), 1)
        dlg._upgrade_btn.click()

        self.assertEqual(self.queue.action_for("firefox", "x86_64"), PendingAction.UPGRADE)
        dlg.close()

    def test_history_dialog_loads_and_previews_undo(self) -> None:
        dlg = HistoryDialog(self.system_service, self.window)
        loop = QtCore.QEventLoop()
        self.system_service.history_loaded.connect(lambda *_: loop.quit())
        QtCore.QTimer.singleShot(2000, loop.quit)
        loop.exec()
        QtTest.QTest.qWait(20)

        self.assertGreaterEqual(dlg._table.rowCount(), 3)
        loop2 = QtCore.QEventLoop()
        self.system_service.history_preview_ready.connect(lambda *_: loop2.quit())
        dlg._preview_btn.click()
        QtCore.QTimer.singleShot(2000, loop2.quit)
        loop2.exec()
        self.assertIn("Preview", dlg._detail_view.toPlainText())
        dlg.close()

    def test_offline_banner_and_manager_dialog(self) -> None:
        self.assertFalse(self.window.offline_banner.isVisible())
        asyncio.run(self.backend.resolve_transaction(upgrade_specs=["firefox.x86_64"]))
        self.assertTrue(asyncio.run(self.backend.execute_transaction(offline=True)))

        loop = QtCore.QEventLoop()
        self.system_service.offline_status_loaded.connect(lambda *_: loop.quit())
        self.system_service.load_offline_status()
        QtCore.QTimer.singleShot(2000, loop.quit)
        loop.exec()
        self.assertTrue(self.window.offline_banner.isVisible())

        dlg = OfflineManagerDialog(self.system_service, self.window)
        dlg.offline_changed.connect(self.system_service.load_offline_status)
        loop2 = QtCore.QEventLoop()
        self.system_service.offline_status_loaded.connect(lambda *_: loop2.quit())
        QtCore.QTimer.singleShot(2000, loop2.quit)
        loop2.exec()
        self.assertTrue(dlg._cancel_btn.isEnabled())

        loop4 = QtCore.QEventLoop()
        self.system_service.offline_status_loaded.connect(lambda *_: loop4.quit())
        loop3 = QtCore.QEventLoop()
        self.system_service.operation_finished.connect(lambda *_: loop3.quit())
        dlg._clean_btn.click()
        QtCore.QTimer.singleShot(2000, loop3.quit)
        loop3.exec()
        if self.window.offline_banner.isVisible():
            QtCore.QTimer.singleShot(2000, loop4.quit)
            loop4.exec()
        self.assertFalse(self.window.offline_banner.isVisible())
        dlg.close()

    def test_versionlock_icon_and_autoremove_dialog(self) -> None:
        # kernel-core inicia bloqueado con candado 🔒
        row_kern = self.window._model.row_for_key("kernel-core", "x86_64")
        self.assertGreaterEqual(row_kern, 0)
        self.assertTrue(str(self.window._model.index(row_kern, int(ColumnId.NAME)).data()).startswith("🔒 "))

        # VersionlockDialog agrega bloqueo a bash
        v_dlg = VersionlockDialog(self.system_service, self.window)
        v_dlg.versionlocks_changed.connect(self.system_service.load_versionlocks)
        loop = QtCore.QEventLoop()
        self.system_service.versionlocks_loaded.connect(lambda *_: loop.quit())
        QtCore.QTimer.singleShot(2000, loop.quit)
        loop.exec()
        self.assertEqual(v_dlg._table.rowCount(), 1)
        v_dlg.close()

        # AutoremoveDialog lista drpm e icoutils y los encola para quitar
        unneeded = [e for e in self.window._entries if e.is_unneeded]
        a_dlg = AutoremoveDialog(unneeded, self.window)
        a_dlg.autoremove_queue_requested.connect(self.window._on_autoremove_requested)
        self.assertEqual(a_dlg._table.rowCount(), 2)
        a_dlg._queue_btn.click()
        self.assertEqual(self.queue.action_for("drpm", "x86_64"), PendingAction.REMOVE)
        self.assertEqual(self.queue.action_for("icoutils", "x86_64"), PendingAction.REMOVE)


if __name__ == "__main__":
    unittest.main()
