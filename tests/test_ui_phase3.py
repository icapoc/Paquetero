"""Tests de interfaz Fase 3 para CompsManagerDialog y RepoManagerDialog."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.cache import CatalogCache
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import PendingAction
from paquetero.services.catalog_service import CatalogService
from paquetero.services.comps_service import CompsService
from paquetero.services.repo_service import RepoService
from paquetero.ui.dialogs.comps_dialog import CompsManagerDialog
from paquetero.ui.dialogs.repo_manager_dialog import RepoManagerDialog
from paquetero.ui.main_window import MainWindow


class Phase3DialogsTests(unittest.TestCase):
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
        self.comps_service = CompsService(self.bridge, self.backend)
        self.repo_service = RepoService(self.bridge, self.backend)

    def tearDown(self) -> None:
        self.catalog_service.cancel_pending()
        self.cache.close()
        self.bridge.stop()

    def test_comps_dialog_hidden_toggle_and_queue_group(self) -> None:
        window = MainWindow(
            self.catalog_service,
            queue=self.queue,
            comps_service=self.comps_service,
            repo_service=self.repo_service,
        )
        dlg = CompsManagerDialog(self.comps_service, window)
        dlg.group_queue_requested.connect(window.mark_group_for)

        loop = QtCore.QEventLoop()
        self.comps_service.comps_loaded.connect(lambda *_: loop.quit())
        QtCore.QTimer.singleShot(2000, loop.quit)
        loop.exec()
        QtTest.QTest.qWait(20)

        self.assertEqual(dlg._groups_table.rowCount(), 3)
        self.assertEqual(dlg._envs_table.rowCount(), 2)

        # Mostrar grupos ocultos -> aparece "core"
        loop2 = QtCore.QEventLoop()
        self.comps_service.comps_loaded.connect(lambda *_: loop2.quit())
        dlg._hidden_cb.setChecked(True)
        QtCore.QTimer.singleShot(2000, loop2.quit)
        loop2.exec()
        QtTest.QTest.qWait(20)
        self.assertEqual(dlg._groups_table.rowCount(), 4)

        # Filtrar por "multimedia" y encolar instalación
        dlg._filter_edit.setText("multimedia")
        self.assertEqual(dlg._groups_table.rowCount(), 1)
        dlg._groups_table.selectRow(0)
        dlg._on_queue_group()

        self.assertEqual(self.queue.action_for("@multimedia", "group"), PendingAction.INSTALL)
        dlg.close()
        window.close()

    def test_repo_manager_toggle_and_copr_actions(self) -> None:
        dlg = RepoManagerDialog(self.repo_service)

        loop = QtCore.QEventLoop()
        self.repo_service.repos_loaded.connect(lambda *_: loop.quit())
        QtCore.QTimer.singleShot(2000, loop.quit)
        loop.exec()
        QtTest.QTest.qWait(20)

        self.assertEqual(dlg._repo_table.rowCount(), 5)
        self.assertEqual(dlg._copr_table.rowCount(), 1)

        # Filtrar solo deshabilitados -> habilita fedora-cisco-openh264
        idx_dis = dlg._repo_state_combo.findData("disabled")
        dlg._repo_state_combo.setCurrentIndex(idx_dis)
        self.assertEqual(dlg._repo_table.rowCount(), 1)
        self.assertEqual(dlg._repo_table.item(0, 1).text(), "fedora-cisco-openh264")

        loop2 = QtCore.QEventLoop()
        self.repo_service.repos_loaded.connect(lambda *_: loop2.quit())
        dlg._toggle_repo_btn.click()
        QtCore.QTimer.singleShot(2000, loop2.quit)
        loop2.exec()
        QtTest.QTest.qWait(20)

        self.assertEqual(dlg._repo_table.rowCount(), 0)

        # Agregar COPR con confirmación mockeada
        dlg._copr_project_edit.setText("user/demo-app")
        loop3 = QtCore.QEventLoop()
        self.repo_service.repos_loaded.connect(lambda *_: loop3.quit())
        with patch.object(
            QtWidgets.QMessageBox,
            "warning",
            return_value=QtWidgets.QMessageBox.StandardButton.Yes,
        ):
            dlg._copr_add_btn.click()
            QtCore.QTimer.singleShot(2000, loop3.quit)
            loop3.exec()
        QtTest.QTest.qWait(20)

        self.assertEqual(dlg._copr_table.rowCount(), 2)
        dlg.close()


if __name__ == "__main__":
    unittest.main()
