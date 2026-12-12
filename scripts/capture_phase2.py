#!/usr/bin/env python3
"""Captura capturas de pantalla de la Fase 2 (cola Synaptic y diálogos de transacción)."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.cache import CatalogCache
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import (
    GpgKeyRequest,
    PendingAction,
    TransactionProgressEvent,
)
from paquetero.services.catalog_service import CatalogService
from paquetero.services.command_preview import CommandPreviewService
from paquetero.services.safety import detect_critical_removals
from paquetero.services.transaction_service import TransactionService
from paquetero.ui.dialogs import (
    CriticalRemovalWarningDialog,
    GpgKeyConfirmDialog,
    TransactionProgressDialog,
    TransactionReviewDialog,
)
from paquetero.ui.main_window import MainWindow
from paquetero.ui.theme import apply_theme


def _save(widget: QtWidgets.QWidget, filename: str, out_dir: Path, brain_dir: Path) -> None:
    pixmap = widget.grab()
    pixmap.save(str(out_dir / filename))
    if brain_dir.exists():
        pixmap.save(str(brain_dir / filename))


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
    cache = CatalogCache(":memory:")
    queue = ChangeQueueModel()
    catalog_service = CatalogService(bridge, backend, cache)
    tx_service = TransactionService(bridge, backend, queue)

    window = MainWindow(
        catalog_service,
        queue=queue,
        tx_service=tx_service,
        mode_label="Mock (Fase 2)",
    )
    window.resize(1360, 860)
    window.show()

    loop = QtCore.QEventLoop()
    catalog_service.catalog_ready.connect(lambda *_: loop.quit())
    window.reload_catalog()
    QtCore.QTimer.singleShot(3000, loop.quit)
    loop.exec()
    QtTest.QTest.qWait(40)

    # 1. MainWindow con marcas Synaptic y QueueBar visible
    for name, arch, action in (
        ("firefox", "x86_64", PendingAction.UPGRADE),
        ("htop", "x86_64", PendingAction.INSTALL),
        ("drpm", "x86_64", PendingAction.REMOVE),
    ):
        assert window.package_table.select_package_key(name, arch)
        entry = window._model.entry_at(window.package_table.currentIndex().row())
        assert entry is not None
        window.mark_entry_for(entry, action)

    window.package_table.select_package_key("firefox", "x86_64")
    QtTest.QTest.qWait(40)
    _save(window, "phase2_queue_bar.png", out_dir, brain_dir)

    # 2. TransactionReviewDialog (wine-core arrastrando deps i686 + firefox upgrade + kwin remove)
    resolved = asyncio.run(
        backend.resolve_transaction(
            install_specs=["wine-core.x86_64"],
            upgrade_specs=["firefox.x86_64"],
            remove_specs=["kwin.x86_64"],
        )
    )
    critical = detect_critical_removals(resolved)
    cmd = "sudo dnf5 install wine-core.x86_64 && sudo dnf5 upgrade firefox.x86_64 && sudo dnf5 remove kwin.x86_64"
    review_dlg = TransactionReviewDialog(resolved, critical, cmd, window)
    review_dlg.show()
    QtTest.QTest.qWait(40)
    _save(review_dlg, "phase2_transaction_review.png", out_dir, brain_dir)
    review_dlg.close()

    # 3. CriticalRemovalWarningDialog
    crit_dlg = CriticalRemovalWarningDialog(critical, window)
    crit_dlg.show()
    QtTest.QTest.qWait(40)
    _save(crit_dlg, "phase2_critical_warning.png", out_dir, brain_dir)
    crit_dlg.close()

    # 4. GpgKeyConfirmDialog
    gpg_req = GpgKeyRequest(
        key_id="RPMFUSION-F45-FREE",
        user_ids=("RPM Fusion free repository for Fedora 45 <rpmfusion-buildsys@lists.rpmfusion.org>",),
        fingerprint="9E4F 8B2A 11C0 7D5E 441A  F82B 9931 0A12 5C4E 8810",
        url="https://rpmfusion.org/keys/RPM-GPG-KEY-rpmfusion-free-fedora-45",
        timestamp=1765000000,
        repo_hint="rpmfusion-free",
    )
    gpg_dlg = GpgKeyConfirmDialog(gpg_req, window)
    gpg_dlg.show()
    QtTest.QTest.qWait(40)
    _save(gpg_dlg, "phase2_gpg_dialog.png", out_dir, brain_dir)
    gpg_dlg.close()

    # 5. TransactionProgressDialog en fase de descarga (Cancelar habilitado)
    prog_dlg = TransactionProgressDialog(window)
    prog_dlg.show()
    prog_dlg.handle_event(
        TransactionProgressEvent("download", "Descargando wine-core-10.4-1.fc45.x86_64...", 35, "wine-core", True)
    )
    prog_dlg.handle_event(
        TransactionProgressEvent("download", "Descargando mesa-dri-drivers-26.0.2-1.fc45.i686 (2/3)...", 66, "mesa-dri-drivers", True)
    )
    QtTest.QTest.qWait(40)
    _save(prog_dlg, "phase2_progress_dialog.png", out_dir, brain_dir)
    prog_dlg.close()

    window.close()
    catalog_service.cancel_pending()
    cache.close()
    bridge.stop()
    print("Capturas Fase 2 generadas en:", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
