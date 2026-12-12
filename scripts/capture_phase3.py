#!/usr/bin/env python3
"""Captura capturas de pantalla de la Fase 3 (Grupos/Entornos comps, Repositorios y COPR)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.services.comps_service import CompsService
from paquetero.services.repo_service import RepoService
from paquetero.ui.dialogs.comps_dialog import CompsManagerDialog
from paquetero.ui.dialogs.repo_manager_dialog import RepoManagerDialog
from paquetero.ui.theme import apply_theme


def _save(widget: QtWidgets.QWidget, filename: str, out_dir: Path, brain_dir: Path) -> None:
    pm = widget.grab()
    pm.save(str(out_dir / filename))
    if brain_dir.exists():
        pm.save(str(brain_dir / filename))


def main() -> int:
    out_dir = Path("/home/ica/Agente/paquetero/docs/screenshots")
    out_dir.mkdir(parents=True, exist_ok=True)
    brain_dir = Path("/home/ica/.gemini/antigravity/brain/5cd51ea4-3894-4943-ac29-f5c76d23da28")

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    assert isinstance(app, QtWidgets.QApplication)
    apply_theme(app, style="Fusion", theme="dark")

    bridge = AsyncQtBridge(app)
    bridge.start()
    backend = MockBackend()
    comps_service = CompsService(bridge, backend)
    repo_service = RepoService(bridge, backend)

    # 1. CompsManagerDialog
    comps_dlg = CompsManagerDialog(comps_service)
    comps_loop = QtCore.QEventLoop()
    comps_service.comps_loaded.connect(lambda *_: comps_loop.quit())
    comps_dlg.show()
    QtCore.QTimer.singleShot(2000, comps_loop.quit)
    comps_loop.exec()
    QtTest.QTest.qWait(40)
    _save(comps_dlg, "phase3_comps_groups.png", out_dir, brain_dir)
    comps_dlg.close()

    # 2. RepoManagerDialog — Pestaña Repositorios RPM
    repo_dlg = RepoManagerDialog(repo_service)
    repo_loop = QtCore.QEventLoop()
    repo_service.repos_loaded.connect(lambda *_: repo_loop.quit())
    repo_dlg.show()
    QtCore.QTimer.singleShot(2000, repo_loop.quit)
    repo_loop.exec()
    QtTest.QTest.qWait(40)
    _save(repo_dlg, "phase3_repos_manager.png", out_dir, brain_dir)

    # 3. RepoManagerDialog — Pestaña COPR (Comunidad)
    repo_dlg._tabs.setCurrentIndex(1)
    QtTest.QTest.qWait(40)
    _save(repo_dlg, "phase3_copr_tab.png", out_dir, brain_dir)
    repo_dlg.close()

    bridge.stop()
    print("Capturas Fase 3 generadas en:", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
