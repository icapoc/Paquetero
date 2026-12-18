"""Capture English v0.2.2 screenshots (light unified view, dark permissions/mixed queue, Flatpak remotes)."""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path

os.environ["LANG"] = "en_US.UTF-8"
os.environ["LC_ALL"] = "C.UTF-8"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets

from paquetero import __version__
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
from paquetero.ui.dialogs.repo_manager_dialog import RepoManagerDialog
from paquetero.ui.main_window import MainWindow
from paquetero.ui.theme import apply_theme

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_SHOTS = REPO_ROOT / "docs" / "screenshots"

_EN_SUMMARIES: dict[str, tuple[str, str]] = {
    "Audacity": (
        "Multi-track audio editor and recorder",
        "Record and edit multi-track audio with LADSPA/VST3 effects and FLAC, MP3, and Ogg export.",
    ),
    "bash": (
        "The GNU Bourne Again shell",
        "Standard sh-compatible command language interpreter with interactive editing features.",
    ),
    "Bitwarden": (
        "Secure and free password manager for all devices",
        "Encrypted password, passkey, and secure note vault synchronized across platforms.",
    ),
    "Blender": (
        "Free and open source 3D creation suite",
        "3D modeling, sculpting, animation, simulation, Cycles/EEVEE rendering, and video editing.",
    ),
    "breeze": (
        "Artwork, styles and assets for the Breeze visual style",
        "Native Breeze visual style and window decorations for Qt Widgets and KDE Plasma.",
    ),
    "breeze-icon-theme": (
        "Breeze icon theme for KDE and Qt applications",
        "Complete set of light and dark SVG vector icons for desktop applications.",
    ),
    "curl": (
        "A utility for getting files from remote servers",
        "Command-line tool and library for transferring data with URLs over HTTP, HTTPS, and FTP.",
    ),
    "dnf5": (
        "Next-generation RPM package manager",
        "Fast C++ RPM package manager with modular repository and transaction handling.",
    ),
    "dnf5daemon-server": (
        "D-Bus daemon for DNF5 package management",
        "System D-Bus service providing PolicyKit-authenticated RPM management for GUI clients.",
    ),
    "drpm": (
        "Small library for fetching information from deltarpm packages",
        "Utility library for reading and applying delta RPM packages.",
    ),
    "firefox": (
        "Mozilla Firefox Web browser",
        "Fast, privacy-focused web browser with native Wayland support.",
    ),
    "gimp": (
        "GNU Image Manipulation Program",
        "Advanced raster graphics editor for photo retouching and image composition.",
    ),
    "git": (
        "Fast Version Control System",
        "Distributed version control system designed for speed and efficiency.",
    ),
    "glibc": (
        "The GNU libc libraries",
        "Core C standard libraries (libc, libm, libpthread) required by Linux binaries.",
    ),
    "htop": (
        "Interactive process viewer",
        "Ncurses-based interactive process and system resource monitor.",
    ),
    "icoutils": (
        "Utilities for extracting and converting Windows icons",
        "Tools for creating and extracting MS Windows icon and cursor files.",
    ),
    "Inkscape": (
        "Vector graphics editor using Scalable Vector Graphics (SVG)",
        "Professional vector illustration with Bezier curves, SVG filters, and precise export.",
    ),
    "kernel-core": (
        "The Linux kernel core package",
        "Core Fedora Linux kernel image and essential modules.",
    ),
    "kwin": (
        "KDE Window Manager and Wayland compositor",
        "Manages windows, desktop effects, and Wayland compositing in KDE Plasma.",
    ),
    "OBS Studio": (
        "Free and open source software for video recording and live streaming",
        "High-performance screen capture, scene composition, audio mixer, and GPU encoding.",
    ),
    "Obsidian": (
        "Private and flexible Markdown knowledge base",
        "Organize local Markdown notes with link graphs, plugins, and visual canvases.",
    ),
    "plasma-desktop": (
        "KDE Plasma 6 Desktop Environment",
        "Modern KDE desktop shell with native Wayland support, panels, and Breeze theming.",
    ),
    "python3-dbus-fast": (
        "High-performance D-Bus client and server for Python asyncio",
        "Cython-accelerated D-Bus library supporting asyncio and file descriptor passing.",
    ),
    "python3-pyside6": (
        "Official Python bindings for Qt 6",
        "PySide6 exposes Qt Widgets, QtCore, QtGui, and QtTest to Python 3.",
    ),
    "qt6-qtbase": (
        "Qt 6 base libraries (Core, Gui, Widgets, Network, DBus)",
        "Core Qt 6 modules for native desktop applications.",
    ),
    "Spotify": (
        "Online music and podcast streaming player",
        "Desktop client for streaming music catalogs, playlists, and podcasts.",
    ),
    "Freedesktop Platform": (
        "Freedesktop 25.08 shared Flatpak runtime",
        "Base runtime providing GLib, Mesa, Wayland, GTK, and multimedia codecs.",
    ),
    "KDE Application Platform": (
        "KDE Frameworks and Qt 6 shared Flatpak runtime",
        "Shared runtime for Qt 6 and KDE Frameworks Flatpak applications.",
    ),
}


def _englishize_backend(backend: MockBackend) -> None:
    backend._summaries = [
        replace(s, summary=_EN_SUMMARIES[s.name][0]) if s.name in _EN_SUMMARIES else s
        for s in backend._summaries
    ]
    backend._flatpak_summaries = [
        replace(s, summary=_EN_SUMMARIES[s.name][0]) if s.name in _EN_SUMMARIES else s
        for s in backend._flatpak_summaries
    ]
    for key, detail in list(backend._details_by_key.items()):
        if detail.name in _EN_SUMMARIES:
            summ, desc = _EN_SUMMARIES[detail.name]
            backend._details_by_key[key] = replace(detail, summary=summ, description=desc)
    for key, detail in list(backend._flatpak_details_by_key.items()):
        if detail.name in _EN_SUMMARIES:
            summ, desc = _EN_SUMMARIES[detail.name]
            backend._flatpak_details_by_key[key] = replace(detail, summary=summ, description=desc)


def _pump(app: QtWidgets.QApplication, ms: int = 180) -> None:
    timer = QtCore.QDeadlineTimer(ms)
    while not timer.hasExpired():
        app.processEvents()


def _save_shot(widget: QtWidgets.QWidget, filename: str) -> None:
    DOCS_SHOTS.mkdir(parents=True, exist_ok=True)
    out = DOCS_SHOTS / filename
    widget.grab().save(str(out))
    print(f"Saved {out}")


def _make_window(app: QtWidgets.QApplication, theme_name: str):
    apply_theme(app, style="Fusion", theme=theme_name)
    bridge = AsyncQtBridge(app)
    bridge.start()
    backend = MockBackend()
    _englishize_backend(backend)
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
        mode_label=f"Mock · Fedora 45 (v{__version__})",
        persist_settings=False,
    )
    win.resize(1380, 860)
    win.show()
    win.reload_catalog()
    _pump(app, 260)
    return win, repo_svc, cache, bridge


def main() -> int:
    os.environ["XDG_CURRENT_DESKTOP"] = "GNOME"
    app = QtWidgets.QApplication(sys.argv)
    app.setWindowIcon(find_app_icon())

    # 1. Light theme: unified RPM + Flatpak catalog with Blender selected
    win_light, repo_svc, cache_l, bridge_l = _make_window(app, "light")
    win_light.package_table.select_package_key("org.blender.Blender", "x86_64")
    _pump(app, 200)
    _save_shot(win_light, "v022_main_light.png")

    # 2. Flatpak Remotes tab in Repositories dialog
    dlg = RepoManagerDialog(repo_svc, win_light, initial_tab=2)
    dlg.show()
    _pump(app, 220)
    _save_shot(dlg, "v022_flatpak_remotes.png")
    dlg.close()

    win_light.close()
    cache_l.close()
    bridge_l.stop()

    # 3. Dark theme: Flatpak Permissions tab + mixed RPM/Flatpak queue + command console
    win_dark, _repo_d, cache_d, bridge_d = _make_window(app, "dark")
    win_dark.package_table.select_package_key("org.blender.Blender", "x86_64")
    _pump(app, 200)
    win_dark.detail_panel._tabs.setCurrentIndex(6)  # Permissions tab

    for entry in win_dark._entries:
        if not entry.is_flatpak and entry.name == "htop":
            win_dark.mark_entry_for(entry, PendingAction.INSTALL)
        elif entry.is_flatpak and entry.app_id == "com.obsproject.Studio":
            win_dark.mark_entry_for(entry, PendingAction.INSTALL, scope_override="user")

    win_dark.set_console_visible(True)
    _pump(app, 200)
    _save_shot(win_dark, "v022_main_dark.png")

    win_dark.close()
    cache_d.close()
    bridge_d.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
