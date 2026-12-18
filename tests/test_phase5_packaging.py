"""Pruebas de Fase 5: persistencia UI, i18n, icono SVG, Acerca de y empaquetado RPM."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from PySide6 import QtCore, QtWidgets

from paquetero import __app_id__, __version__
from paquetero.app import parse_args
from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.i18n_loader import find_app_icon, install_translator
from paquetero.models.cache import CatalogCache
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.package_table_model import ColumnId
from paquetero.services.catalog_service import CatalogService
from paquetero.services.comps_service import CompsService
from paquetero.services.repo_service import RepoService
from paquetero.services.system_service import SystemService
from paquetero.services.transaction_service import TransactionService
from paquetero.ui.dialogs.about_dialog import AboutDialog
from paquetero.ui.dialogs.preferences_dialog import PreferencesDialog
from paquetero.ui.main_window import MainWindow
from paquetero.ui.theme import apply_theme, detect_desktop_family, detect_system_color_scheme, is_dark_palette

REPO_ROOT = Path(__file__).resolve().parents[1]


def _get_app() -> QtWidgets.QApplication:
    app = QtWidgets.QApplication.instance()
    if app is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QtWidgets.QApplication([])
    assert isinstance(app, QtWidgets.QApplication)
    return app


def _pump(ms: int = 80) -> None:
    app = _get_app()
    deadline = QtCore.QDeadlineTimer(ms)
    while not deadline.hasExpired():
        app.processEvents()


def _make_window(tmp_ini: Path | None = None) -> tuple[MainWindow, AsyncQtBridge, CatalogCache]:
    app = _get_app()
    bridge = AsyncQtBridge(app)
    bridge.start()
    backend = MockBackend()
    cache = CatalogCache(":memory:")
    queue = ChangeQueueModel(app)
    cat_svc = CatalogService(bridge=bridge, backend=backend, cache=cache, parent=app)
    tx_svc = TransactionService(bridge=bridge, backend=backend, queue=queue, parent=app)
    comps_svc = CompsService(bridge=bridge, backend=backend, parent=app)
    repo_svc = RepoService(bridge=bridge, backend=backend, parent=app)
    sys_svc = SystemService(bridge=bridge, backend=backend, parent=app)
    settings = (
        QtCore.QSettings(str(tmp_ini), QtCore.QSettings.Format.IniFormat)
        if tmp_ini is not None
        else None
    )
    win = MainWindow(
        cat_svc,
        queue=queue,
        tx_service=tx_svc,
        comps_service=comps_svc,
        repo_service=repo_svc,
        system_service=sys_svc,
        settings=settings,
        persist_settings=tmp_ini is not None,
    )
    return win, bridge, cache


class Phase5PackagingTests(unittest.TestCase):
    def test_cli_parse_args_modes(self) -> None:
        args_mock = parse_args(["--mock", "--mock-scale", "1000"])
        self.assertTrue(args_mock.mock)
        self.assertEqual(args_mock.mock_scale, 1000)
        self.assertFalse(args_mock.live)

        args_live = parse_args(["--live", "--theme", "dark"])
        self.assertTrue(args_live.live)
        self.assertFalse(args_live.live_readonly)
        self.assertEqual(args_live.theme, "dark")

    def test_python_m_paquetero_help(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT / "src")
        res = subprocess.run(
            [sys.executable, "-m", "paquetero", "--help"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("--live", res.stdout)

    def test_app_icon_and_about_dialog(self) -> None:
        _get_app()
        icon = find_app_icon()
        self.assertFalse(icon.isNull())
        pixmap = icon.pixmap(QtCore.QSize(64, 64))
        self.assertEqual(pixmap.width(), 64)
        self.assertEqual(pixmap.height(), 64)

        dlg = AboutDialog()
        labels = [lbl.text() for lbl in dlg.findChildren(QtWidgets.QLabel)]
        joined = "\n".join(labels)
        self.assertIn("Paquetero", joined)
        self.assertIn(__version__, joined)
        self.assertIn(__app_id__, joined)
        self.assertIn("icapoc@gmail.com", joined)
        self.assertIn("GPL-3.0-or-later", joined)
        dlg.close()

    def test_qsettings_layout_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ini_path = Path(tmpdir) / "paquetero.ini"
            win1, bridge1, cache1 = _make_window(ini_path)
            try:
                win1.show()
                _pump(50)
                win1.set_console_visible(True)
                win1.package_table.setColumnHidden(int(ColumnId.REASON), True)
                win1.save_ui_state()
                win1.close()
            finally:
                cache1.close()
                bridge1.stop()

            self.assertTrue(ini_path.is_file())

            win2, bridge2, cache2 = _make_window(ini_path)
            try:
                win2.restore_ui_state()
                win2.show()
                _pump(50)
                self.assertTrue(win2.log_console.isVisible())
                self.assertTrue(win2.package_table.isColumnHidden(int(ColumnId.REASON)))
                # La columna Nombre nunca queda oculta aunque sea restaurada
                self.assertFalse(win2.package_table.isColumnHidden(int(ColumnId.NAME)))
                self.assertTrue(win2._main_toolbar.isVisible())
                win2.close()
            finally:
                cache2.close()
                bridge2.stop()

    def test_toolbar_cannot_be_hidden_via_context_menu(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ini_path = Path(tmpdir) / "toolbar.ini"
            win1, bridge1, cache1 = _make_window(ini_path)
            try:
                win1.show()
                _pump(40)
                self.assertIsNone(win1.createPopupMenu())
                toggle_act = win1._main_toolbar.toggleViewAction()
                self.assertFalse(toggle_act.isVisible())
                self.assertFalse(toggle_act.isEnabled())
                self.assertEqual(
                    win1._main_toolbar.contextMenuPolicy(),
                    QtCore.Qt.ContextMenuPolicy.PreventContextMenu,
                )
                # Simular un archivo previo donde la barra quedó oculta en window/state
                win1._main_toolbar.setVisible(False)
                win1.save_ui_state()
                win1.close()
            finally:
                cache1.close()
                bridge1.stop()

            win2, bridge2, cache2 = _make_window(ini_path)
            try:
                win2.restore_ui_state()
                win2.show()
                _pump(40)
                self.assertTrue(win2._main_toolbar.isVisible())
                win2.close()
            finally:
                cache2.close()
                bridge2.stop()

    def test_theme_detection_preferences_and_roundtrip(self) -> None:
        app = _get_app()
        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME", "GTK_THEME": "Adwaita:dark"}):
            self.assertEqual(detect_desktop_family(), "gnome")
            self.assertEqual(detect_system_color_scheme(app), "dark")
            resolved = apply_theme(app, style="Fusion", theme="system")
            self.assertEqual(resolved, "dark")
            self.assertTrue(is_dark_palette(app.palette()))

        dlg = PreferencesDialog(current_theme="dark")
        self.assertEqual(dlg.selected_theme, "dark")
        dlg._light_radio.setChecked(True)
        self.assertEqual(dlg.selected_theme, "light")
        dlg.close()

        with tempfile.TemporaryDirectory() as tmpdir:
            ini_path = Path(tmpdir) / "theme.ini"
            win1, bridge1, cache1 = _make_window(ini_path)
            try:
                win1.set_theme_preference("dark", save=True)
                self.assertTrue(is_dark_palette(app.palette()))
                win1.set_theme_preference("light", save=True)
                self.assertFalse(is_dark_palette(app.palette()))
                win1.close()
            finally:
                cache1.close()
                bridge1.stop()

            win2, bridge2, cache2 = _make_window(ini_path)
            try:
                win2.restore_ui_state()
                self.assertEqual(win2.theme_preference, "light")
                self.assertFalse(is_dark_palette(app.palette()))
                win2.close()
            finally:
                cache2.close()
                bridge2.stop()

    def test_empty_filter_status_message_helpful(self) -> None:
        win, bridge, cache = _make_window()
        try:
            win.show()
            win.reload_catalog()
            _pump(180)
            win._search_edit.setText("paquete-inexistente-xyz-999")
            _pump(260)
            self.assertIn("No packages match", win._status_label.text())
            win.close()
        finally:
            cache.close()
            bridge.stop()

    def test_i18n_ts_catalogs_valid(self) -> None:
        for lang_file in ("paquetero_es.ts", "paquetero_en.ts"):
            ts_path = REPO_ROOT / "i18n" / lang_file
            self.assertTrue(ts_path.is_file(), f"Falta {ts_path}")
            tree = ET.parse(ts_path)
            root = tree.getroot()
            self.assertEqual(root.tag, "TS")
            self.assertEqual(root.attrib.get("version"), "2.1")
            contexts = {c.findtext("name") for c in root.findall("context")}
            self.assertIn("MainWindow", contexts)
            messages = root.findall("./context/message")
            self.assertGreaterEqual(len(messages), 300)

    def test_spanish_qm_translation_loads_and_translates(self) -> None:
        app = _get_app()
        qm_path = REPO_ROOT / "i18n" / "paquetero_es.qm"
        self.assertTrue(qm_path.is_file(), f"Missing {qm_path}")
        translator = install_translator(app, locale_name="es_ES")
        self.assertIsNotNone(translator)
        assert translator is not None
        try:
            self.assertEqual(
                QtCore.QCoreApplication.translate("MainWindow", "Upgrade all"),
                "Actualizar todo",
            )
        finally:
            app.removeTranslator(translator)

    def test_desktop_and_metainfo_files_valid(self) -> None:
        desktop = REPO_ROOT / "data" / f"{__app_id__}.desktop"
        metainfo = REPO_ROOT / "data" / f"{__app_id__}.metainfo.xml"
        spec = REPO_ROOT / "paquetero.spec"
        self.assertTrue(desktop.is_file())
        self.assertTrue(metainfo.is_file())
        self.assertTrue(spec.is_file())

        if shutil.which("desktop-file-validate"):
            res = subprocess.run(
                ["desktop-file-validate", str(desktop)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

        if shutil.which("appstreamcli"):
            res = subprocess.run(
                ["appstreamcli", "validate", "--no-net", str(metainfo)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
