"""Tests de UX al finalizar transacciones, actualizaciones offline y refresco tras cambios."""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.dbus_backend import DbusBackend
from paquetero.backend.flatpak_adapter import FlatpakCliAdapter
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.cache import CatalogCache
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import OfflineStatus, PackageStatus, PendingAction, TransactionProgressEvent
from paquetero.models.package_table_model import ColumnId
from paquetero.services.catalog_service import CatalogService
from paquetero.services.system_service import SystemService
from paquetero.services.transaction_service import TransactionService
from paquetero.ui.dialogs.offline_dialog import OfflineManagerDialog
from paquetero.ui.dialogs.progress_dialog import TransactionProgressDialog
from paquetero.ui.dialogs.transaction_review_dialog import TransactionReviewDialog
from paquetero.ui.main_window import MainWindow
from paquetero.ui.theme import (
    apply_desktop_font,
    build_app_stylesheet,
    detect_desktop_family,
    parse_pango_font_description,
)


class ProgressAndBackendRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_progress_dialog_highlights_completion_and_offline_buttons(self) -> None:
        dlg = TransactionProgressDialog(offline_mode=False)
        self.assertFalse(dlg._result_banner.isVisible())
        self.assertFalse(dlg._reboot_btn.isVisible())

        dlg.handle_event(TransactionProgressEvent("complete", "All done", 100, "", False))
        self.assertFalse(dlg._result_banner.isHidden())
        self.assertIn("Transaction applied successfully", dlg._result_title_lbl.text())
        self.assertIn("#27ae60", dlg._close_btn.styleSheet())
        self.assertEqual(dlg._close_btn.text(), "Done — Close")
        self.assertTrue(dlg._close_btn.isDefault())
        self.assertFalse(dlg._reboot_btn.isVisible())
        dlg.close()

        # Offline mode: cerrar difiere y emite offline_deferred una sola vez
        dlg_off = TransactionProgressDialog(offline_mode=True)
        deferred_calls: list[bool] = []
        reboot_calls: list[bool] = []
        dlg_off.offline_deferred.connect(lambda: deferred_calls.append(True))
        dlg_off.reboot_requested.connect(lambda: reboot_calls.append(True))

        dlg_off.handle_event(TransactionProgressEvent("complete", "Scheduled", 100, "", False))
        self.assertFalse(dlg_off._reboot_btn.isHidden())
        self.assertTrue(dlg_off._reboot_btn.isEnabled())
        self.assertEqual(dlg_off._close_btn.text(), "Apply on next reboot (Close)")
        dlg_off.accept()
        self.assertEqual(len(deferred_calls), 1)
        self.assertEqual(len(reboot_calls), 0)

        # Offline mode: confirmar reinicio emite reboot_requested y no offline_deferred
        dlg_reb = TransactionProgressDialog(offline_mode=True)
        deferred_calls2: list[bool] = []
        reboot_calls2: list[bool] = []
        dlg_reb.offline_deferred.connect(lambda: deferred_calls2.append(True))
        dlg_reb.reboot_requested.connect(lambda: reboot_calls2.append(True))
        dlg_reb.handle_event(TransactionProgressEvent("complete", "Scheduled", 100, "", False))
        with patch.object(
            QtWidgets.QMessageBox,
            "question",
            return_value=QtWidgets.QMessageBox.StandardButton.Yes,
        ):
            dlg_reb._reboot_btn.click()
        self.assertEqual(len(reboot_calls2), 1)
        self.assertEqual(len(deferred_calls2), 0)

    def test_dbus_backend_refreshes_session_online_and_schedules_offline(self) -> None:
        mock_client = MagicMock()
        mock_client.session_path = "/org/rpm/dnf/v0/session/1"
        mock_client.connect = AsyncMock()
        mock_client.open_session = AsyncMock(return_value="/org/rpm/dnf/v0/session/2")
        mock_client.reopen_session = AsyncMock(return_value="/org/rpm/dnf/v0/session/2")
        mock_client.goal_do_transaction = AsyncMock()
        mock_client.get_offline_status = AsyncMock(
            return_value=OfflineStatus(is_pending=False, status="download-complete", details={})
        )
        mock_client.offline_schedule_for_next_boot = AsyncMock(return_value=(True, ""))

        backend = DbusBackend(dbus_client=mock_client, read_only=False)
        ok_online = asyncio.run(backend.execute_transaction())
        self.assertTrue(ok_online)
        mock_client.reopen_session.assert_awaited_once()

        ok_off = asyncio.run(backend.execute_transaction(offline=True))
        self.assertTrue(ok_off)
        mock_client.offline_schedule_for_next_boot.assert_awaited_once_with(interactive=True)

    def test_progress_dialog_does_not_overflow_width_and_flatpak_desc_is_compact(self) -> None:
        dlg = TransactionProgressDialog(offline_mode=False)
        dlg.show()
        QtTest.QTest.qWait(20)
        long_msg = "Updating:" + ("org.fedoraproject.Platform.VAAPI.nvidia/x86_64/f45," * 40)
        dlg.handle_event(TransactionProgressEvent("transaction", long_msg, 50, "", True))
        QtTest.QTest.qWait(20)

        self.assertLessEqual(dlg.width(), dlg.maximumWidth())
        self.assertLessEqual(dlg.minimumSizeHint().width(), dlg.maximumWidth())
        self.assertLess(len(dlg._detail_label.text()), len(long_msg))
        self.assertIn(long_msg, dlg._log_edit.toPlainText())
        dlg.close()

        adapter = FlatpakCliAdapter()
        refs = [f"app/org.example.App{i}/x86_64/stable" for i in range(15)]
        spec = adapter.build_update_cmd(refs, scope="system")
        self.assertIn("15 items (", spec.description)
        self.assertLess(len(spec.description), 180)
        for ref in refs:
            self.assertIn(ref, spec.argv)

    def test_cosmic_desktop_detection_and_scoped_stylesheet(self) -> None:
        with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "COSMIC"}):
            self.assertEqual(detect_desktop_family(), "cosmic")

        qss = build_app_stylesheet(dark=True, desktop="cosmic")
        self.assertNotIn("QPushButton {", qss)
        self.assertNotIn("QLineEdit", qss)
        self.assertNotIn("QComboBox", qss)
        self.assertNotIn("QGroupBox", qss)
        self.assertIn("background-color: palette(alternate-base);", qss)
        self.assertIn("background-color: palette(window);", qss)
        self.assertIn("color: palette(window-text);", qss)
        self.assertIn("#MainToolBar", qss)
        self.assertIn("#FilterSidebar", qss)

    def test_parse_pango_font_description(self) -> None:
        f1 = parse_pango_font_description("Adwaita Sans 11")
        assert f1 is not None
        self.assertEqual(f1.family(), "Adwaita Sans")
        self.assertAlmostEqual(f1.pointSizeF(), 11.0)
        self.assertEqual(f1.weight(), QtGui.QFont.Weight.Normal)
        self.assertFalse(f1.italic())

        f2 = parse_pango_font_description("Cantarell Bold Italic 10.5")
        assert f2 is not None
        self.assertEqual(f2.family(), "Cantarell")
        self.assertAlmostEqual(f2.pointSizeF(), 10.5)
        self.assertEqual(f2.weight(), QtGui.QFont.Weight.Bold)
        self.assertTrue(f2.italic())

        f3 = parse_pango_font_description("Inter Medium 10")
        assert f3 is not None
        self.assertEqual(f3.family(), "Inter")
        self.assertAlmostEqual(f3.pointSizeF(), 10.0)
        self.assertEqual(f3.weight(), QtGui.QFont.Weight.Medium)

        f4 = parse_pango_font_description("Ubuntu, 11")
        assert f4 is not None
        self.assertEqual(f4.family(), "Ubuntu")
        self.assertAlmostEqual(f4.pointSizeF(), 11.0)

        self.assertIsNone(parse_pango_font_description(""))
        self.assertIsNone(parse_pango_font_description("   "))
        self.assertIsNone(parse_pango_font_description("11"))

    def test_apply_desktop_font_gnome(self) -> None:
        orig_font = self.app.font()
        try:
            with patch(
                "paquetero.ui.theme._read_gsetting",
                return_value="Adwaita Sans 11",
            ) as mock_gsetting:
                apply_desktop_font(self.app, "gnome")
            mock_gsetting.assert_called_once_with(
                "org.gnome.desktop.interface",
                "font-name",
                lowercase=False,
            )
            self.assertEqual(self.app.font().family(), "Adwaita Sans")
            self.assertAlmostEqual(self.app.font().pointSizeF(), 11.0)
            self.assertFalse(QtGui.QFontInfo(self.app.font()).fixedPitch())
        finally:
            self.app.setFont(orig_font)

    def test_apply_desktop_font_gnome_replaces_adwaita_mono_when_gsettings_empty(self) -> None:
        orig_font = self.app.font()
        try:
            self.app.setFont(QtGui.QFont("Adwaita Mono", 11))
            with patch(
                "paquetero.ui.theme._read_gsetting",
                return_value="",
            ):
                apply_desktop_font(self.app, "gnome")
            self.assertFalse(QtGui.QFontInfo(self.app.font()).fixedPitch())
        finally:
            self.app.setFont(orig_font)


class MainWindowRefreshAndOfflineUxTests(unittest.TestCase):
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
            mode_label="Mock UX",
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

    def _run_apply_accepting_dialogs(self, *, offline: bool = False, click_reboot: bool = False) -> None:
        reload_done = QtCore.QEventLoop()
        self.catalog_service.catalog_ready.connect(
            lambda *_: QtCore.QTimer.singleShot(80, reload_done.quit)
        )

        def _accept() -> None:
            dlg = self.app.activeModalWidget()
            if isinstance(dlg, TransactionReviewDialog):
                if offline:
                    dlg._offline_cb.setChecked(True)
                dlg.accept()
                QtCore.QTimer.singleShot(80, _accept)
            elif isinstance(dlg, TransactionProgressDialog):
                if dlg._close_btn.isEnabled():
                    if click_reboot and dlg._reboot_btn.isVisible():
                        with patch.object(
                            QtWidgets.QMessageBox,
                            "question",
                            return_value=QtWidgets.QMessageBox.StandardButton.Yes,
                        ):
                            dlg._reboot_btn.click()
                    else:
                        dlg._close_btn.click()
                else:
                    QtCore.QTimer.singleShot(60, _accept)
            else:
                QtCore.QTimer.singleShot(60, _accept)

        QtCore.QTimer.singleShot(80, _accept)
        QtCore.QTimer.singleShot(4500, reload_done.quit)
        self.window.apply_queue()
        reload_done.exec()
        QtTest.QTest.qWait(60)

    def test_search_install_updates_search_results_and_detail_status(self) -> None:
        self.window._search_edit.setText("htop")
        self.window._apply_search_now()
        self.assertEqual(self.window._model.rowCount(), 1)
        self.window.package_table.select_package_key("htop", "x86_64")
        entry = self.window._model.entry_at(0)
        assert entry is not None
        self.assertEqual(entry.status, PackageStatus.AVAILABLE)

        self.window.mark_entry_for(entry, PendingAction.INSTALL)
        self._run_apply_accepting_dialogs()

        self.assertEqual(self.window._search_edit.text(), "htop")
        self.assertEqual(self.window._model.rowCount(), 1)
        self.assertEqual(self.window._model.index(0, int(ColumnId.STATUS)).data(), "Installed")
        self.assertIn("Installed", self.window.detail_panel._badge_label.text())
        self.assertGreaterEqual(self.backend._refresh_count, 1)

    def test_upgradable_filter_clears_after_applying_all_upgrades(self) -> None:
        self.window.sidebar.select_facet("status", "upgradable")
        initial_upgradable = self.window._model.rowCount()
        self.assertGreater(initial_upgradable, 0)
        self.assertTrue(self.window._upgrade_all_action.isVisible())

        self.window.mark_all_upgrades()
        self._run_apply_accepting_dialogs()

        self.assertEqual(self.window.sidebar._status, "upgradable")
        self.assertEqual(self.window._model.rowCount(), 0)
        self.assertFalse(self.window._upgrade_all_action.isVisible())

    def test_offline_transaction_defer_notifies_and_reboot_triggers(self) -> None:
        self.assertTrue(self.window.package_table.select_package_key("htop", "x86_64"))
        row = self.window.package_table.currentIndex().row()
        entry = self.window._model.entry_at(row)
        assert entry is not None
        self.window.mark_entry_for(entry, PendingAction.INSTALL)

        # 1. Defer -> notificación de escritorio GNOME/Plasma
        self._run_apply_accepting_dialogs(offline=True, click_reboot=False)
        self.assertGreaterEqual(len(self.backend._sent_notifications), 1)
        self.assertIn("Offline Update Scheduled", self.backend._sent_notifications[0][0])

        # 2. OfflineManagerDialog habilita "Reboot and apply now" y solicita reinicio
        off_dlg = OfflineManagerDialog(self.system_service, self.window)
        loop = QtCore.QEventLoop()
        self.system_service.offline_status_loaded.connect(lambda *_: loop.quit())
        QtCore.QTimer.singleShot(2000, loop.quit)
        loop.exec()
        QtTest.QTest.qWait(20)
        self.assertTrue(off_dlg._reboot_btn.isEnabled())

        op_loop = QtCore.QEventLoop()
        self.system_service.operation_finished.connect(lambda *_: op_loop.quit())
        with patch.object(
            QtWidgets.QMessageBox,
            "question",
            return_value=QtWidgets.QMessageBox.StandardButton.Yes,
        ):
            off_dlg._reboot_btn.click()
        QtCore.QTimer.singleShot(2000, op_loop.quit)
        op_loop.exec()
        self.assertTrue(self.backend._reboot_requested)
        off_dlg.close()

    def test_toolbar_follows_light_and_dark_theme_preference(self) -> None:
        self.assertEqual(
            self.window.toolBarArea(self.window._main_toolbar),
            QtCore.Qt.ToolBarArea.NoToolBarArea,
        )
        self.assertIs(self.window._main_toolbar.parentWidget(), self.window.centralWidget())

        self.window.set_theme_preference("light", save=False)
        light_bg = self.window._main_toolbar.palette().color(QtGui.QPalette.ColorRole.Window)
        self.assertGreater(light_bg.lightness(), 128)
        self.assertIn(f"background-color: {light_bg.name()};", self.app.styleSheet())

        self.window.set_theme_preference("dark", save=False)
        dark_bg = self.window._main_toolbar.palette().color(QtGui.QPalette.ColorRole.Window)
        self.assertLess(dark_bg.lightness(), 128)
        self.assertIn(f"background-color: {dark_bg.name()};", self.app.styleSheet())

    def test_toolbar_layout_tools_menu_and_stale_window_state_no_gap(self) -> None:
        toolbar_actions = self.window._main_toolbar.actions()
        tools_actions = self.window._tools_menu.actions()

        for action in (
            self.window._comps_action,
            self.window._repos_action,
            self.window._palette_action,
        ):
            self.assertIn(action, tools_actions)
            self.assertNotIn(action, toolbar_actions)

        self.assertIsNotNone(self.window._columns_menu)
        assert self.window._columns_menu is not None
        self.assertIn(self.window._columns_menu.menuAction(), tools_actions)

        groups_icon = self.window._comps_action.icon()
        self.assertFalse(groups_icon.isNull())
        pm = groups_icon.pixmap(QtCore.QSize(18, 18))
        img = pm.toImage()
        corners = [
            img.pixelColor(0, 0),
            img.pixelColor(img.width() - 1, 0),
            img.pixelColor(0, img.height() - 1),
            img.pixelColor(img.width() - 1, img.height() - 1),
        ]
        self.assertEqual(sum(1 for c in corners if c.alpha() > 128 and c.lightness() < 40), 0)

        old_win = QtWidgets.QMainWindow()
        old_tb = QtWidgets.QToolBar("Main Toolbar", old_win)
        old_tb.setObjectName("MainToolBar")
        old_win.addToolBar(old_tb)
        old_win.setCentralWidget(QtWidgets.QWidget())
        old_win.resize(1200, 720)
        old_win.show()
        self.app.processEvents()
        stale_state = old_win.saveState()
        old_win.close()

        with tempfile.TemporaryDirectory() as tmpdir:
            ini_path = Path(tmpdir) / "stale.ini"
            settings = QtCore.QSettings(str(ini_path), QtCore.QSettings.Format.IniFormat)
            settings.setValue("window/state", stale_state)
            settings.sync()

            self.window.restore_ui_state(settings)
            self.app.processEvents()

            self.assertEqual(
                self.window.toolBarArea(self.window._main_toolbar),
                QtCore.Qt.ToolBarArea.NoToolBarArea,
            )
            self.assertEqual(self.window.centralWidget().geometry().y(), 0)
            self.assertEqual(self.window._main_toolbar.geometry().y(), 0)


if __name__ == "__main__":
    unittest.main()
