"""Tests de interfaz Fase 1 con PySide6.QtTest en modo offscreen."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.cache import CatalogCache
from paquetero.models.package_table_model import ColumnId
from paquetero.services.catalog_service import CatalogService
from paquetero.ui.command_palette import CommandPaletteDialog
from paquetero.ui.main_window import MainWindow


class MainWindowPhase1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self) -> None:
        self.bridge = AsyncQtBridge()
        self.bridge.start()
        self.backend = MockBackend()
        self.cache = CatalogCache(":memory:")
        self.service = CatalogService(self.bridge, self.backend, self.cache)
        self.window = MainWindow(self.service, mode_label="Mock Test")
        self.window.show()

        loop = QtCore.QEventLoop()
        self.service.catalog_ready.connect(lambda *_: loop.quit())
        self.window.reload_catalog()
        QtCore.QTimer.singleShot(3000, loop.quit)
        loop.exec()
        QtTest.QTest.qWait(30)

    def tearDown(self) -> None:
        self.window.close()
        self.service.cancel_pending()
        self.cache.close()
        self.bridge.stop()

    def test_catalog_loaded_and_filters_work(self) -> None:
        model = self.window.package_table.model()
        total = model.rowCount()
        self.assertGreater(total, 20)

        # Filtrar por actualizables
        self.window.sidebar.select_facet("status", "upgradable")
        upgradable_count = model.rowCount()
        self.assertGreater(upgradable_count, 0)
        self.assertLess(upgradable_count, total)

        # Filtrar por i686 después de limpiar estado
        self.window.sidebar.select_facet("status", "all")
        self.window.sidebar.select_facet("arch", "i686")
        self.assertGreater(model.rowCount(), 0)
        for row in range(model.rowCount()):
            self.assertEqual(model.index(row, int(ColumnId.ARCH)).data(), "i686")

        # Filtrar por grupo comps
        self.window.sidebar.reset_filters()
        self.window.sidebar.select_facet("group", "multimedia")
        names = {model.index(r, int(ColumnId.NAME)).data() for r in range(model.rowCount())}
        self.assertEqual(names, {"gimp", "vlc"})

    def test_search_modes_name_file_and_provides(self) -> None:
        model = self.window.package_table.model()

        # Búsqueda local instantánea por nombre/resumen
        self.window._search_edit.setText("firefox")
        self.window._apply_search_now()
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.index(0, int(ColumnId.NAME)).data(), "firefox")

        # Búsqueda por archivo (/usr/bin/bash)
        self.window._search_edit.clear()
        idx_file = self.window._search_mode_combo.findData("file")
        self.window._search_mode_combo.setCurrentIndex(idx_file)
        loop = QtCore.QEventLoop()
        self.service.search_ready.connect(lambda *_: loop.quit())
        self.window._search_edit.setText("/usr/bin/bash")
        self.window._apply_search_now()
        QtCore.QTimer.singleShot(3000, loop.quit)
        loop.exec()
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.index(0, int(ColumnId.NAME)).data(), "bash")

        # Búsqueda por Qué provee (webclient -> firefox)
        idx_prov = self.window._search_mode_combo.findData("provides")
        self.window._search_mode_combo.setCurrentIndex(idx_prov)
        loop2 = QtCore.QEventLoop()
        self.service.search_ready.connect(lambda *_: loop2.quit())
        self.window._search_edit.setText("webclient")
        self.window._apply_search_now()
        QtCore.QTimer.singleShot(3000, loop2.quit)
        loop2.exec()
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.index(0, int(ColumnId.NAME)).data(), "firefox")

    def test_detail_tabs_and_dependency_link_navigation(self) -> None:
        detail_loop = QtCore.QEventLoop()
        self.service.detail_ready.connect(lambda *_: detail_loop.quit())
        self.assertTrue(self.window.package_table.select_package_key("plasma-desktop", "x86_64"))
        QtCore.QTimer.singleShot(3000, detail_loop.quit)
        detail_loop.exec()

        dp = self.window.detail_panel
        self.assertIn("plasma-desktop", dp._title_label.text())
        self.assertIn("Plasma Desktop", dp._desc_view.toPlainText())
        self.assertIn("kwin >= 6.6.0", dp._deps_view.toPlainText())
        self.assertIn("kwin", dp._deps_view.toHtml())
        self.assertIn("/usr/bin/plasmashell", dp._files_view.toPlainText())
        self.assertIn("Actualización", dp._changelog_view.toPlainText())
        self.assertGreaterEqual(dp._versions_table.rowCount(), 2)

        # Hacer clic en enlace de dependencia -> navega a kwin
        detail_loop2 = QtCore.QEventLoop()
        self.service.detail_ready.connect(lambda *_: detail_loop2.quit())
        dp._on_dep_anchor_clicked(QtCore.QUrl("dep:kwin >= 6.6.0"))
        QtCore.QTimer.singleShot(3000, detail_loop2.quit)
        detail_loop2.exec()

        cur_row = self.window.package_table.currentIndex().row()
        self.assertEqual(self.window._model.entry_at(cur_row).name, "kwin")

        # Volver atrás -> plasma-desktop
        detail_loop3 = QtCore.QEventLoop()
        self.service.detail_ready.connect(lambda *_: detail_loop3.quit())
        self.window.navigate_back()
        QtCore.QTimer.singleShot(3000, detail_loop3.quit)
        detail_loop3.exec()

        cur_row_back = self.window.package_table.currentIndex().row()
        self.assertEqual(self.window._model.entry_at(cur_row_back).name, "plasma-desktop")

    def test_console_toggle_column_visibility_and_command_palette(self) -> None:
        # Consola desplegable
        self.assertFalse(self.window.log_console.isVisible())
        self.window.set_console_visible(True)
        self.assertTrue(self.window.log_console.isVisible())
        self.assertIn("dnf5", self.window.log_console.latest_command)

        # Columnas configurables
        self.assertFalse(self.window.package_table.isColumnHidden(int(ColumnId.REASON)))
        self.window.package_table.toggle_column(ColumnId.REASON)
        self.assertTrue(self.window.package_table.isColumnHidden(int(ColumnId.REASON)))

        # Paleta de comandos ejecutando filtro de actualizables
        def _drive_palette() -> None:
            dlg = self.app.activeModalWidget()
            self.assertIsInstance(dlg, CommandPaletteDialog)
            assert isinstance(dlg, CommandPaletteDialog)
            dlg._search.setText("upgradable")
            QtTest.QTest.keyClick(dlg._search, QtCore.Qt.Key.Key_Return)

        QtCore.QTimer.singleShot(60, _drive_palette)
        self.window.open_command_palette()
        QtTest.QTest.qWait(30)
        self.assertEqual(self.window._status_filter, "upgradable")


if __name__ == "__main__":
    unittest.main()
