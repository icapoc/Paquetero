"""Captura capturas finales de Fase 5 (oscuro, claro y diálogo Acerca de)."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.i18n_loader import find_app_icon
from paquetero.models.cache import CatalogCache
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import PendingAction
from paquetero.services.catalog_service import CatalogService
from paquetero.services.comps_service import CompsService
from paquetero.services.repo_service import RepoService
from paquetero.services.system_service import SystemService
from paquetero.services.transaction_service import TransactionService
from paquetero.ui.dialogs.about_dialog import AboutDialog
from paquetero.ui.dialogs.preferences_dialog import PreferencesDialog
from paquetero.ui.main_window import MainWindow
from paquetero.ui.theme import apply_theme

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_SHOTS = REPO_ROOT / "docs" / "screenshots"
BRAIN_SHOTS = Path("/home/ica/.gemini/antigravity/brain/5cd51ea4-3894-4943-ac29-f5c76d23da28")


def _pump(app: QtWidgets.QApplication, ms: int = 160) -> None:
    timer = QtCore.QDeadlineTimer(ms)
    while not timer.hasExpired():
        app.processEvents()


def _save_shot(widget: QtWidgets.QWidget, filename: str) -> None:
    DOCS_SHOTS.mkdir(parents=True, exist_ok=True)
    BRAIN_SHOTS.mkdir(parents=True, exist_ok=True)
    out_docs = DOCS_SHOTS / filename
    out_brain = BRAIN_SHOTS / filename
    widget.grab().save(str(out_docs))
    shutil.copyfile(out_docs, out_brain)
    print(f"Saved {out_docs} and {out_brain}")


def main() -> int:
    os.environ["XDG_CURRENT_DESKTOP"] = "GNOME"
    app = QtWidgets.QApplication(sys.argv)
    app.setWindowIcon(find_app_icon())

    for theme_name, shot_name in (
        ("dark", "phase5_final_dark.png"),
        ("light", "phase5_final_light.png"),
    ):
        apply_theme(app, style="Fusion", theme=theme_name)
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

        win = MainWindow(
            cat_svc,
            queue=queue,
            tx_service=tx_svc,
            comps_service=comps_svc,
            repo_service=repo_svc,
            system_service=sys_svc,
            mode_label="Mock · Fedora 45 (v0.1.0)",
        )
        win.resize(1380, 860)
        win.show()
        win.reload_catalog()
        _pump(app, 220)

        win.package_table.select_package_key("vim-enhanced", "x86_64")
        _pump(app, 180)

        for e in win._entries:
            if e.name == "btop":
                win.mark_entry_for(e, PendingAction.INSTALL)
                break
        if theme_name == "dark":
            win.set_console_visible(True)
        _pump(app, 180)
        _save_shot(win, shot_name)

        if theme_name == "light":
            about = AboutDialog(win)
            about.adjustSize()
            about.show()
            _pump(app, 120)
            _save_shot(about, "phase5_about_dialog.png")
            about.close()

            prefs = PreferencesDialog(current_theme="system", parent=win)
            prefs.adjustSize()
            prefs.show()
            _pump(app, 120)
            _save_shot(prefs, "phase5_preferences_dialog.png")
            prefs.close()

        win.close()
        cache.close()
        bridge.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
