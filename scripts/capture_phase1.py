#!/usr/bin/env python3
"""Captura capturas de pantalla de la Fase 1 en Breeze claro, Breeze oscuro y paleta Ctrl+K."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.cache import CatalogCache
from paquetero.services.catalog_service import CatalogService
from paquetero.ui.command_palette import CommandPaletteDialog, PaletteAction
from paquetero.ui.main_window import MainWindow
from paquetero.ui.theme import apply_theme


def _load_and_select(window: MainWindow, service: CatalogService, pkg_name: str, arch: str) -> None:
    load_loop = QtCore.QEventLoop()
    service.catalog_ready.connect(lambda *_: load_loop.quit())
    window.reload_catalog()
    QtCore.QTimer.singleShot(3000, load_loop.quit)
    load_loop.exec()

    detail_loop = QtCore.QEventLoop()
    service.detail_ready.connect(lambda *_: detail_loop.quit())
    window.package_table.select_package_key(pkg_name, arch)
    QtCore.QTimer.singleShot(3000, detail_loop.quit)
    detail_loop.exec()
    QtTest.QTest.qWait(40)


def main() -> int:
    out_dir = Path("/home/ica/Agente/paquetero/docs/screenshots")
    out_dir.mkdir(parents=True, exist_ok=True)
    brain_dir = Path("/home/ica/.gemini/antigravity/brain/5cd51ea4-3894-4943-ac29-f5c76d23da28")

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    assert isinstance(app, QtWidgets.QApplication)

    # 1. Breeze Light — vista principal + pestaña Descripción
    apply_theme(app, style="Fusion", theme="light")
    bridge = AsyncQtBridge(app)
    bridge.start()
    backend = MockBackend()
    cache = CatalogCache(":memory:")
    service = CatalogService(bridge, backend, cache)
    window = MainWindow(service, mode_label="Mock (Fase 1)")
    window.resize(1360, 860)
    window.show()
    _load_and_select(window, service, "plasma-desktop", "x86_64")
    window.detail_panel._tabs.setCurrentIndex(0)
    QtTest.QTest.qWait(40)

    light_path = out_dir / "phase1_breeze_light.png"
    window.grab().save(str(light_path))
    if brain_dir.exists():
        window.grab().save(str(brain_dir / "phase1_breeze_light.png"))

    # 2. Breeze Dark — pestaña Dependencias + Consola dnf5 desplegada
    apply_theme(app, style="Fusion", theme="dark")
    window._model.invalidate_icon_cache()
    window.sidebar._update_active_markers()
    window.set_console_visible(True)
    window.detail_panel._tabs.setCurrentIndex(1)
    QtTest.QTest.qWait(40)

    dark_path = out_dir / "phase1_breeze_dark.png"
    window.grab().save(str(dark_path))
    if brain_dir.exists():
        window.grab().save(str(brain_dir / "phase1_breeze_dark.png"))

    # 3. Paleta de comandos (Ctrl+K) sobre Breeze Dark
    actions = [
        PaletteAction("reload", "Recargar catálogo", "Catálogo", "F5", lambda: None),
        PaletteAction("upgradable", "Mostrar solo paquetes actualizables", "Filtros", "", lambda: None),
        PaletteAction("i686", "Filtrar arquitectura i686 (32 bits)", "Arquitectura", "", lambda: None),
        PaletteAction("file", "Cambiar búsqueda a: Archivo", "Búsqueda", "", lambda: None),
        PaletteAction("console", "Mostrar u ocultar consola dnf5", "Vista", "Ctrl+L", lambda: None),
    ]
    palette_dlg = CommandPaletteDialog(actions, window)
    palette_dlg.show()
    palette_dlg._search.setText("filtr")
    QtTest.QTest.qWait(40)

    palette_path = out_dir / "phase1_command_palette.png"
    palette_dlg.grab().save(str(palette_path))
    if brain_dir.exists():
        palette_dlg.grab().save(str(brain_dir / "phase1_command_palette.png"))

    palette_dlg.close()
    window.close()
    service.cancel_pending()
    cache.close()
    bridge.stop()

    print("Capturas generadas:", light_path, dark_path, palette_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
