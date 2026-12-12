#!/usr/bin/env python3
"""Captura capturas de pantalla de la Fase 4 (Errata, Historial, Offline y Versionlock)."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.services.system_service import SystemService
from paquetero.ui.dialogs import (
    AdvisoriesDialog,
    HistoryDialog,
    OfflineManagerDialog,
    VersionlockDialog,
)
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
    system_service = SystemService(bridge, backend)

    # 1. AdvisoriesDialog
    adv_dlg = AdvisoriesDialog(system_service)
    loop1 = QtCore.QEventLoop()
    system_service.advisories_loaded.connect(lambda *_: loop1.quit())
    adv_dlg.show()
    QtCore.QTimer.singleShot(2000, loop1.quit)
    loop1.exec()
    QtTest.QTest.qWait(40)
    _save(adv_dlg, "phase4_advisories.png", out_dir, brain_dir)
    adv_dlg.close()

    # 2. HistoryDialog + previsualización undo
    hist_dlg = HistoryDialog(system_service)
    loop2 = QtCore.QEventLoop()
    system_service.history_loaded.connect(lambda *_: loop2.quit())
    hist_dlg.show()
    QtCore.QTimer.singleShot(2000, loop2.quit)
    loop2.exec()
    loop2b = QtCore.QEventLoop()
    system_service.history_preview_ready.connect(lambda *_: loop2b.quit())
    hist_dlg._preview_btn.click()
    QtCore.QTimer.singleShot(2000, loop2b.quit)
    loop2b.exec()
    QtTest.QTest.qWait(40)
    _save(hist_dlg, "phase4_history.png", out_dir, brain_dir)
    hist_dlg.close()

    # 3. OfflineManagerDialog con transacción pendiente simulada
    asyncio.run(backend.resolve_transaction(upgrade_specs=["firefox.x86_64"]))
    asyncio.run(backend.execute_transaction(offline=True, comment="Actualización Firefox offline"))
    off_dlg = OfflineManagerDialog(system_service)
    loop3 = QtCore.QEventLoop()
    system_service.offline_status_loaded.connect(lambda *_: loop3.quit())
    off_dlg.show()
    QtCore.QTimer.singleShot(2000, loop3.quit)
    loop3.exec()
    QtTest.QTest.qWait(40)
    _save(off_dlg, "phase4_offline.png", out_dir, brain_dir)
    off_dlg.close()

    # 4. VersionlockDialog
    asyncio.run(backend.versionlock_action("exclude", ["gimp"]))
    vl_dlg = VersionlockDialog(system_service)
    loop4 = QtCore.QEventLoop()
    system_service.versionlocks_loaded.connect(lambda *_: loop4.quit())
    vl_dlg.show()
    QtCore.QTimer.singleShot(2000, loop4.quit)
    loop4.exec()
    QtTest.QTest.qWait(40)
    _save(vl_dlg, "phase4_versionlock.png", out_dir, brain_dir)
    vl_dlg.close()

    bridge.stop()
    print("Capturas Fase 4 generadas en:", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
