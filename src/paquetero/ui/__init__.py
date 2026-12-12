"""Capa de interfaz gráfica Qt Widgets / PySide6 para Paquetero."""

from paquetero.ui.command_palette import CommandPaletteDialog, PaletteAction
from paquetero.ui.detail_panel import DetailPanel
from paquetero.ui.dialogs import (
    AboutDialog,
    AdvisoriesDialog,
    AutoremoveDialog,
    CompsManagerDialog,
    CriticalRemovalWarningDialog,
    GpgKeyConfirmDialog,
    HistoryDialog,
    OfflineManagerDialog,
    PreferencesDialog,
    QueueDialog,
    RepoManagerDialog,
    TransactionProgressDialog,
    TransactionReviewDialog,
    VersionlockDialog,
)
from paquetero.ui.log_console import LogConsole
from paquetero.ui.main_window import MainWindow
from paquetero.ui.package_table import PackageTableView
from paquetero.ui.queue_bar import QueueBar
from paquetero.ui.sidebar import FilterSidebar
from paquetero.ui.theme import (
    apply_theme,
    build_adwaita_dark_palette,
    build_adwaita_light_palette,
    build_breeze_dark_palette,
    build_breeze_light_palette,
    detect_desktop_family,
    detect_system_color_scheme,
)

__all__ = [
    "AboutDialog",
    "AdvisoriesDialog",
    "AutoremoveDialog",
    "CommandPaletteDialog",
    "CompsManagerDialog",
    "CriticalRemovalWarningDialog",
    "DetailPanel",
    "FilterSidebar",
    "GpgKeyConfirmDialog",
    "HistoryDialog",
    "LogConsole",
    "MainWindow",
    "OfflineManagerDialog",
    "PackageTableView",
    "PaletteAction",
    "PreferencesDialog",
    "QueueBar",
    "QueueDialog",
    "RepoManagerDialog",
    "TransactionProgressDialog",
    "TransactionReviewDialog",
    "VersionlockDialog",
    "apply_theme",
    "build_adwaita_dark_palette",
    "build_adwaita_light_palette",
    "build_breeze_dark_palette",
    "build_breeze_light_palette",
    "detect_desktop_family",
    "detect_system_color_scheme",
]
