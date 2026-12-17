"""Application entry point for the Paquetero RPM package manager GUI."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero import __app_id__, __version__
from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.dbus_backend import DbusBackend
from paquetero.backend.mock_backend import MockBackend
from paquetero.i18n_loader import find_app_icon, install_translator
from paquetero.models.cache import CatalogCache
from paquetero.models.change_queue import ChangeQueueModel
from paquetero.services.catalog_service import CatalogService
from paquetero.services.comps_service import CompsService
from paquetero.services.repo_service import RepoService
from paquetero.services.system_service import SystemService
from paquetero.services.transaction_service import TransactionService
from paquetero.ui.main_window import MainWindow
from paquetero.ui.theme import apply_theme


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="paquetero",
        description="Graphical RPM package manager for Fedora (PySide6 + dnf5daemon-server)",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--mock",
        action="store_true",
        help="Run using the simulated backend (default when no --live flag is given).",
    )
    mode_group.add_argument(
        "--live-readonly",
        action="store_true",
        help="Connect to real dnf5daemon-server in strictly read-only mode.",
    )
    mode_group.add_argument(
        "--live",
        action="store_true",
        help="Connect to real dnf5daemon-server allowing transactions via PolicyKit.",
    )
    parser.add_argument(
        "--mock-scale",
        type=int,
        default=0,
        metavar="N",
        help="Generate up to N synthetic packages in --mock mode (e.g. 75000).",
    )
    parser.add_argument(
        "--theme",
        choices=("system", "light", "dark"),
        default=None,
        help="Color scheme override: system (auto-detect GNOME/KDE), light, or dark.",
    )
    parser.add_argument(
        "--style",
        default=None,
        help="Explicit Qt style name (e.g. Fusion or Breeze).",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    assert isinstance(app, QtWidgets.QApplication)
    app.setApplicationName("Paquetero")
    app.setApplicationDisplayName("Paquetero")
    app.setApplicationVersion(__version__)
    QtGui.QGuiApplication.setDesktopFileName(__app_id__)
    install_translator(app)
    app.setWindowIcon(find_app_icon())
    settings = QtCore.QSettings("paquetero", "Paquetero")
    saved_theme = str(settings.value("appearance/theme", "system") or "system")
    effective_theme = args.theme if args.theme is not None else saved_theme
    apply_theme(app, style=args.style, theme=effective_theme)

    bridge = AsyncQtBridge(app)
    bridge.start()

    if args.live:
        backend = DbusBackend(read_only=False)
        mode_label = "Live D-Bus · Polkit"
        cache = CatalogCache()
    elif args.live_readonly:
        backend = DbusBackend(read_only=True)
        mode_label = "Live D-Bus · Read-only"
        cache = CatalogCache()
    else:
        backend = MockBackend(scale_count=args.mock_scale)
        mode_label = (
            f"Mock ({args.mock_scale:,}) · Simulation"
            if args.mock_scale
            else "Mock · Simulation"
        )
        cache = CatalogCache(":memory:")
    queue = ChangeQueueModel(app)
    saved_fp_scope = str(settings.value("flatpak/default_scope", "system") or "system")
    service = CatalogService(bridge=bridge, backend=backend, cache=cache, parent=app)
    tx_service = TransactionService(
        bridge=bridge,
        backend=backend,
        queue=queue,
        default_flatpak_scope="user" if saved_fp_scope == "user" else "system",
        parent=app,
    )
    comps_service = CompsService(bridge=bridge, backend=backend, parent=app)
    repo_service = RepoService(bridge=bridge, backend=backend, parent=app)
    system_service = SystemService(bridge=bridge, backend=backend, parent=app)

    window = MainWindow(
        service,
        queue=queue,
        tx_service=tx_service,
        comps_service=comps_service,
        repo_service=repo_service,
        system_service=system_service,
        mode_label=mode_label,
        settings=settings,
        persist_settings=True,
        style_override=args.style,
        theme_override=args.theme,
    )
    app.styleHints().colorSchemeChanged.connect(
        lambda _scheme: (
            window.set_theme_preference("system", save=False)
            if window.theme_preference == "system"
            else None
        )
    )
    window.restore_ui_state()
    window.show()
    QtCore.QTimer.singleShot(0, window.reload_catalog)

    try:
        return app.exec()
    finally:
        service.cancel_pending()
        try:
            bridge.run_sync(backend.disconnect(), timeout=3.0)
        except Exception:
            pass
        cache.close()
        bridge.stop()


if __name__ == "__main__":
    raise SystemExit(main())
