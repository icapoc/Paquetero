"""Tests unitarios y de interfaz para el soporte Flatpak en Paquetero."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.cli_adapter import PrivilegedOperationBlockedError
from paquetero.backend.flatpak_adapter import (
    FLATHUB_REPO_URL,
    FlatpakCliAdapter,
    parse_flatpak_size,
    parse_permissions_ini,
)
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.cache import CatalogCache
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import (
    CatalogEntry,
    PackageSource,
    PackageStatus,
    PackageSummary,
    PendingAction,
    QueuedChange,
    aggregate_catalog_entries,
)
from paquetero.models.package_table_model import ColumnId
from paquetero.services.catalog_service import CatalogService
from paquetero.services.command_preview import CommandPreviewService
from paquetero.services.repo_service import RepoService
from paquetero.services.transaction_service import TransactionService
from paquetero.ui.dialogs.preferences_dialog import PreferencesDialog
from paquetero.ui.dialogs.repo_manager_dialog import RepoManagerDialog
from paquetero.ui.dialogs.progress_dialog import TransactionProgressDialog
from paquetero.ui.dialogs.transaction_review_dialog import TransactionReviewDialog
from paquetero.ui.main_window import MainWindow


class FlatpakAdapterTests(unittest.TestCase):
    def test_parse_flatpak_size_and_permissions(self) -> None:
        self.assertEqual(parse_flatpak_size("151.5\xa0MB"), 151_500_000)
        self.assertEqual(parse_flatpak_size("1.2 GB"), 1_200_000_000)
        self.assertEqual(parse_flatpak_size("512 KiB"), 512 * 1024)
        self.assertEqual(parse_flatpak_size("?"), 0)
        self.assertEqual(parse_flatpak_size("-"), 0)

        perms_raw = (
            "[Context]\n"
            "shared=ipc;network;\n"
            "sockets=wayland;fallback-x11;\n"
            "filesystems=host;xdg-pictures:ro;\n\n"
            "[Environment]\n"
            "TMP_DIR=/tmp\n"
        )
        perms = parse_permissions_ini(perms_raw)
        self.assertEqual(perms["shared"], ("ipc", "network"))
        self.assertEqual(perms["sockets"], ("wayland", "fallback-x11"))
        self.assertEqual(perms["filesystems"], ("host", "xdg-pictures:ro"))
        self.assertEqual(perms["Environment · TMP_DIR"], ("/tmp",))

    def test_command_builders_and_readonly_blocking(self) -> None:
        adapter_ro = FlatpakCliAdapter(read_only=True)
        install_spec = adapter_ro.build_install_cmd(
            ["org.blender.Blender"], remote="flathub", scope="user"
        )
        self.assertEqual(
            install_spec.argv,
            ("flatpak", "install", "--user", "-y", "--noninteractive", "flathub", "org.blender.Blender"),
        )
        self.assertTrue(install_spec.requires_root)

        with self.assertRaises(PrivilegedOperationBlockedError):
            asyncio.run(adapter_ro.run(install_spec))

        remote_add = adapter_ro.build_remote_add_cmd("flathub", FLATHUB_REPO_URL, scope="system")
        self.assertEqual(
            remote_add.argv,
            ("flatpak", "remote-add", "--system", "--if-not-exists", "flathub", FLATHUB_REPO_URL),
        )
        toggle_spec = adapter_ro.build_remote_modify_cmd("flathub", enabled=False, scope="user")
        self.assertEqual(
            toggle_spec.argv,
            ("flatpak", "remote-modify", "--user", "--disable", "flathub"),
        )
        del_spec = adapter_ro.build_remote_delete_cmd("flathub", scope="system")
        self.assertEqual(del_spec.argv, ("flatpak", "remote-delete", "--system", "--force", "flathub"))

    def test_parse_list_remote_ls_remotes_and_info(self) -> None:
        installed_tsv = (
            "Blender\t3D creation suite\torg.blender.Blender\t5.2.0\tstable\tx86_64\t"
            "org.freedesktop.Platform/x86_64/25.08\tflathub\tsystem\tapp/org.blender.Blender/x86_64/stable\t"
            "1.2\xa0GB\tsystem,current\n"
            "Freedesktop Platform\tShared runtime\torg.freedesktop.Platform\t25.08\t25.08\tx86_64\t"
            "\tflathub\tsystem\truntime/org.freedesktop.Platform/x86_64/25.08\t"
            "740.0 MB\tsystem,runtime\n"
        )
        installed = FlatpakCliAdapter.parse_installed_list(installed_tsv)
        self.assertEqual(len(installed), 2)
        self.assertEqual(installed[0].source, PackageSource.FLATPAK)
        self.assertEqual(installed[0].app_id, "org.blender.Blender")
        self.assertFalse(installed[0].is_runtime)
        self.assertEqual(installed[0].installation, "system")
        self.assertTrue(installed[1].is_runtime)

        remote_ls_tsv = (
            "OBS Studio\tScreen recorder\tcom.obsproject.Studio\t31.0.2\tstable\tx86_64\t"
            "org.kde.Platform/x86_64/6.9\tflathub\tapp/com.obsproject.Studio/x86_64/stable\t"
            "128.0 MB\t395.0 MB\tapp\n"
        )
        avail = FlatpakCliAdapter.parse_remote_ls(remote_ls_tsv, scope="user", remote_fallback="flathub")
        self.assertEqual(len(avail), 1)
        self.assertEqual(avail[0].installation, "user")
        self.assertEqual(avail[0].download_size, 128_000_000)
        self.assertEqual(avail[0].install_size, 395_000_000)

        remotes_tsv = (
            "fedora\tFedora Flatpaks\toci+https://registry.fedoraproject.org\tsystem,oci\t1\n"
            "flathub-beta\tFlathub Beta\thttps://flathub.org/beta-repo/\tuser,disabled\t2\n"
        )
        remotes = FlatpakCliAdapter.parse_remotes_list(remotes_tsv)
        self.assertEqual(len(remotes), 2)
        self.assertTrue(remotes[0].enabled)
        self.assertTrue(remotes[0].is_oci)
        self.assertEqual(remotes[1].scope, "user")
        self.assertFalse(remotes[1].enabled)

        info_text = (
            "Blender - Free and open source 3D creation suite\n\n"
            "            ID: org.blender.Blender\n"
            "           Ref: app/org.blender.Blender/x86_64/stable\n"
            "          Arch: x86_64\n"
            "        Branch: stable\n"
            "       Version: 5.3\n"
            "       License: GPL-3.0\n"
            "        Origin: flathub\n"
            "  Installation: system\n"
            "Installed Size: 1.2 GB\n"
            "       Runtime: org.freedesktop.Platform/x86_64/25.08\n"
            "           Sdk: org.freedesktop.Sdk/x86_64/25.08\n"
        )
        detail = FlatpakCliAdapter.parse_info_output(
            info_text, permissions_text="[Context]\nshared=network;\n", is_installed=True
        )
        self.assertEqual(detail.app_id, "org.blender.Blender")
        self.assertEqual(detail.evr, "5.3")
        self.assertEqual(detail.permissions["shared"], ("network",))
        self.assertIn("org.freedesktop.Platform/x86_64/25.08", detail.requires)

    def test_inspect_local_flatpakref_and_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ref_path = Path(tmpdir) / "org.example.Demo.flatpakref"
            ref_path.write_text(
                "[Flatpak Ref]\n"
                "Title=Demo App\n"
                "Name=org.example.Demo\n"
                "Branch=stable\n"
                "Comment=Local demo app\n"
                "SuggestRemoteName=flathub\n",
                encoding="utf-8",
            )
            pkg = FlatpakCliAdapter.inspect_local_file(str(ref_path))
            self.assertEqual(pkg.source, PackageSource.FLATPAK)
            self.assertEqual(pkg.name, "Demo App")
            self.assertEqual(pkg.app_id, "org.example.Demo")
            self.assertEqual(pkg.repo_id, "flathub")


class FlatpakModelsAndCacheTests(unittest.TestCase):
    def test_aggregate_and_cache_roundtrip_plus_schema_migration(self) -> None:
        raw = [
            PackageSummary(
                name="firefox",
                evr="138.0-1.fc45",
                arch="x86_64",
                repo_id="fedora",
                is_installed=False,
                summary="RPM Firefox",
            ),
            PackageSummary(
                name="Audacity",
                evr="3.7.8",
                arch="x86_64",
                repo_id="fedora",
                from_repo_id="fedora",
                is_installed=True,
                source="flatpak",
                app_id="org.audacityteam.Audacity",
                branch="stable",
                installation="system",
                ref="app/org.audacityteam.Audacity/x86_64/stable",
                has_update=True,
            ),
            PackageSummary(
                name="Audacity",
                evr="3.7.9",
                arch="x86_64",
                repo_id="fedora",
                is_installed=False,
                source="flatpak",
                app_id="org.audacityteam.Audacity",
                branch="stable",
                installation="system",
                ref="app/org.audacityteam.Audacity/x86_64/stable",
                has_update=True,
            ),
        ]
        entries = aggregate_catalog_entries(raw)
        self.assertEqual(len(entries), 2)
        fp_entry = next(e for e in entries if e.is_flatpak)
        self.assertEqual(fp_entry.status, PackageStatus.UPGRADABLE)
        self.assertEqual(fp_entry.repo_id, "fedora")

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "catalog.sqlite3"
            # Crear esquema antiguo sin entry_key para verificar migración automática
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE catalog_entries (name TEXT NOT NULL, arch TEXT NOT NULL, PRIMARY KEY (name, arch))"
            )
            conn.commit()
            conn.close()

            cache = CatalogCache(db_path)
            try:
                cache.save_entries(entries)
                loaded = cache.load_entries()
                self.assertEqual(loaded, entries)
            finally:
                cache.close()

    def test_mock_backend_flatpak_lifecycle_and_command_preview(self) -> None:
        backend = MockBackend()
        pkgs = asyncio.run(backend.list_flatpak_packages())
        self.assertTrue(any(p.app_id == "org.blender.Blender" for p in pkgs))

        detail = asyncio.run(
            backend.get_flatpak_detail(
                "org.blender.Blender", branch="stable", remote="flathub", installation="system"
            )
        )
        self.assertIsNotNone(detail)
        assert detail is not None
        self.assertIn("filesystems", detail.permissions)

        ok, _ = asyncio.run(backend.add_flatpak_remote("custom", "https://example.org/repo", scope="user"))
        self.assertTrue(ok)
        remotes = asyncio.run(backend.list_flatpak_remotes())
        self.assertTrue(any(r.name == "custom" and r.scope == "user" for r in remotes))

        ok_dis, _ = asyncio.run(backend.set_flatpak_remote_enabled("custom", False, scope="user"))
        self.assertTrue(ok_dis)
        ok_rm, _ = asyncio.run(backend.remove_flatpak_remote("custom", scope="user"))
        self.assertTrue(ok_rm)

        mixed_changes = [
            QueuedChange(PendingAction.INSTALL, "htop", "x86_64", "htop.x86_64"),
            QueuedChange(
                PendingAction.INSTALL,
                "OBS Studio",
                "x86_64",
                "app/com.obsproject.Studio/x86_64/stable",
                source="flatpak",
                app_id="com.obsproject.Studio",
                branch="stable",
                remote="flathub",
                installation="user",
                entry_key="flatpak:user:flathub:com.obsproject.Studio/stable",
            ),
        ]
        cmd = CommandPreviewService.transaction_command(mixed_changes)
        self.assertIn("sudo dnf5 install htop.x86_64", cmd)
        self.assertIn("flatpak install --user -y flathub app/com.obsproject.Studio/x86_64/stable", cmd)


class FlatpakUiTests(unittest.TestCase):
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
        self.repo_service = RepoService(self.bridge, self.backend)
        self.window = MainWindow(
            self.catalog_service,
            queue=self.queue,
            tx_service=self.tx_service,
            repo_service=self.repo_service,
            mode_label="Mock Flatpak",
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

    def test_unified_catalog_source_runtime_and_remote_filters(self) -> None:
        model = self.window._model

        # Por defecto: apps Flatpak visibles, runtimes ocultos
        self.window.sidebar.select_facet("source", "flatpak")
        visible_ids = {
            model.entry_at(r).app_id for r in range(model.rowCount()) if model.entry_at(r) is not None
        }
        self.assertIn("org.blender.Blender", visible_ids)
        self.assertNotIn("org.freedesktop.Platform", visible_ids)

        # Activar "Mostrar runtimes Flatpak"
        self.window.sidebar.select_facet("show_runtimes", "true")
        visible_ids_rt = {
            model.entry_at(r).app_id for r in range(model.rowCount()) if model.entry_at(r) is not None
        }
        self.assertIn("org.freedesktop.Platform", visible_ids_rt)

        # Desambiguar repo "fedora" (RPM) vs "flatpak:system:fedora" (Flatpak)
        self.window.sidebar.reset_filters()
        self.window.sidebar.select_facet("repo", "flatpak:system:fedora")
        self.assertEqual(model.rowCount(), 1)
        fp_audacity = model.entry_at(0)
        assert fp_audacity is not None
        self.assertTrue(fp_audacity.is_flatpak)
        self.assertEqual(fp_audacity.app_id, "org.audacityteam.Audacity")

        self.window.sidebar.select_facet("repo", "fedora")
        self.assertGreater(model.rowCount(), 0)
        for row in range(model.rowCount()):
            e = model.entry_at(row)
            assert e is not None
            self.assertFalse(e.is_flatpak)

    def test_flatpak_detail_permissions_and_runtime_navigation(self) -> None:
        self.window.sidebar.select_facet("source", "flatpak")
        detail_loop = QtCore.QEventLoop()
        self.catalog_service.detail_ready.connect(lambda *_: detail_loop.quit())
        self.assertTrue(self.window.package_table.select_package_key("org.blender.Blender", "x86_64"))
        QtCore.QTimer.singleShot(3000, detail_loop.quit)
        detail_loop.exec()

        dp = self.window.detail_panel
        self.assertTrue(dp._tabs.isTabVisible(6))  # Permissions
        self.assertFalse(dp._tabs.isTabVisible(2))  # Reverse deps oculto en Flatpak
        self.assertIn("org.blender.Blender", dp._desc_view.toPlainText())
        self.assertIn("broad access", dp._permissions_view.toPlainText())

        # Navegar al runtime desde la pestaña Dependencias auto-activa show_runtimes
        nav_loop = QtCore.QEventLoop()
        self.catalog_service.detail_ready.connect(lambda *_: nav_loop.quit())
        self.window._on_dependency_clicked("org.freedesktop.Platform/x86_64/25.08")
        QtCore.QTimer.singleShot(3000, nav_loop.quit)
        nav_loop.exec()
        self.assertTrue(self.window.sidebar.show_runtimes)
        current = self.window._model.entry_at(self.window.package_table.currentIndex().row())
        assert current is not None
        self.assertEqual(current.app_id, "org.freedesktop.Platform")

        # Volver a un paquete RPM oculta la pestaña Permisos y restaura pestañas RPM
        rpm_loop = QtCore.QEventLoop()
        self.catalog_service.detail_ready.connect(lambda *_: rpm_loop.quit())
        self.window.sidebar.reset_filters()
        self.assertTrue(self.window.package_table.select_package_key("plasma-desktop", "x86_64"))
        QtCore.QTimer.singleShot(3000, rpm_loop.quit)
        rpm_loop.exec()
        self.assertFalse(dp._tabs.isTabVisible(6))
        self.assertTrue(dp._tabs.isTabVisible(2))

    def test_mixed_rpm_and_flatpak_transaction_and_local_flatpakref(self) -> None:
        # Encolar RPM htop + Flatpak OBS Studio + .flatpakref local
        self.assertTrue(self.window.package_table.select_package_key("htop", "x86_64"))
        htop_entry = self.window._model.entry_at(self.window.package_table.currentIndex().row())
        assert htop_entry is not None
        self.window.mark_entry_for(htop_entry, PendingAction.INSTALL)

        self.assertTrue(self.window.package_table.select_package_key("com.obsproject.Studio", "x86_64"))
        obs_entry = self.window._model.entry_at(self.window.package_table.currentIndex().row())
        assert obs_entry is not None
        self.window.mark_entry_for(obs_entry, PendingAction.INSTALL, scope_override="user")
        self.assertEqual(self.queue.action_for(*obs_entry.key), PendingAction.INSTALL)

        with tempfile.TemporaryDirectory() as tmpdir:
            ref_path = Path(tmpdir) / "org.example.LocalApp.flatpakref"
            ref_path.write_text(
                "[Flatpak Ref]\nTitle=LocalApp\nName=org.example.LocalApp\nBranch=stable\n",
                encoding="utf-8",
            )
            q_loop = QtCore.QEventLoop()
            self.queue.queue_changed.connect(lambda: q_loop.quit())
            self.window.queue_local_flatpak(str(ref_path))
            QtCore.QTimer.singleShot(2000, q_loop.quit)
            q_loop.exec()
            self.assertEqual(
                self.queue.action_for(str(ref_path), "x86_64"),
                PendingAction.INSTALL_LOCAL_FLATPAK,
            )

        reload_done = QtCore.QEventLoop()
        self.tx_service.transaction_finished.connect(
            lambda _ok, _msg: QtCore.QTimer.singleShot(150, reload_done.quit)
        )

        def _accept_dialogs() -> None:
            dlg = self.app.activeModalWidget()
            if isinstance(dlg, TransactionReviewDialog):
                self.assertIn("flatpak install", dlg._cmd_edit.text())
                dlg.accept()
                QtCore.QTimer.singleShot(80, _accept_dialogs)
            elif isinstance(dlg, TransactionProgressDialog):
                if dlg._close_btn.isEnabled():
                    dlg.accept()
                else:
                    QtCore.QTimer.singleShot(60, _accept_dialogs)
            else:
                QtCore.QTimer.singleShot(60, _accept_dialogs)

        QtCore.QTimer.singleShot(80, _accept_dialogs)
        QtCore.QTimer.singleShot(4000, reload_done.quit)
        self.window.apply_queue()
        reload_done.exec()
        QtTest.QTest.qWait(50)

        self.assertTrue(self.queue.is_empty)
        self.assertIsNotNone(self.backend._find_pkg("htop.x86_64", installed=True))
        fp_installed = [
            p
            for p in asyncio.run(self.backend.list_flatpak_packages())
            if p.is_installed and p.app_id == "com.obsproject.Studio"
        ]
        self.assertEqual(len(fp_installed), 1)
        self.assertEqual(fp_installed[0].installation, "user")

    def test_repo_manager_flatpak_tab_and_preferences_scope_persistence(self) -> None:
        dlg = RepoManagerDialog(self.repo_service, initial_tab=2)
        loop = QtCore.QEventLoop()
        self.repo_service.repos_loaded.connect(lambda *_: loop.quit())
        QtCore.QTimer.singleShot(2000, loop.quit)
        loop.exec()
        QtTest.QTest.qWait(20)

        self.assertEqual(dlg._tabs.currentIndex(), 2)
        self.assertEqual(dlg._flatpak_table.rowCount(), 3)

        # Agregar remoto personalizado
        dlg._fp_name_edit.setText("kdeapps")
        dlg._fp_url_edit.setText("https://distribute.kde.org/kdeapps.flatpakrepo")
        loop2 = QtCore.QEventLoop()
        self.repo_service.repos_loaded.connect(lambda *_: loop2.quit())
        dlg._fp_add_btn.click()
        QtCore.QTimer.singleShot(2000, loop2.quit)
        loop2.exec()
        QtTest.QTest.qWait(20)
        self.assertEqual(dlg._flatpak_table.rowCount(), 4)

        # Eliminar remoto seleccionado con confirmación mockeada
        for r in range(dlg._flatpak_table.rowCount()):
            if dlg._flatpak_table.item(r, 1).text() == "kdeapps":
                dlg._flatpak_table.selectRow(r)
                break
        loop3 = QtCore.QEventLoop()
        self.repo_service.repos_loaded.connect(lambda *_: loop3.quit())
        with patch.object(
            QtWidgets.QMessageBox,
            "question",
            return_value=QtWidgets.QMessageBox.StandardButton.Yes,
        ):
            dlg._fp_remove_btn.click()
        QtCore.QTimer.singleShot(2000, loop3.quit)
        loop3.exec()
        QtTest.QTest.qWait(20)
        self.assertEqual(dlg._flatpak_table.rowCount(), 3)
        dlg.close()

        # Preferencias: ámbito Flatpak y persistencia QSettings
        pref = PreferencesDialog(current_theme="system", current_flatpak_scope="system")
        self.assertEqual(pref.selected_flatpak_scope, "system")
        pref._fp_user_radio.setChecked(True)
        self.assertEqual(pref.selected_flatpak_scope, "user")
        pref.close()

        with tempfile.TemporaryDirectory() as tmpdir:
            ini = Path(tmpdir) / "fp_prefs.ini"
            settings = QtCore.QSettings(str(ini), QtCore.QSettings.Format.IniFormat)
            self.window.set_flatpak_scope_preference("user", save=False)
            self.window.save_ui_state(settings)

            win2 = MainWindow(self.catalog_service, settings=settings, persist_settings=True)
            win2.restore_ui_state(settings)
            self.assertEqual(win2.flatpak_scope_preference, "user")
            self.assertEqual(win2._tx_service.default_flatpak_scope, "user")
            win2.close()


if __name__ == "__main__":
    unittest.main()
