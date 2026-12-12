"""Integración de tema adaptativo (GNOME Adwaita / KDE Breeze) y claro/oscuro."""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

VALID_THEMES = ("system", "light", "dark")


def detect_desktop_family() -> str:
    """Identifica el entorno de escritorio activo ('gnome', 'kde' u 'other')."""
    raw = " ".join(
        filter(
            None,
            (
                os.environ.get("XDG_CURRENT_DESKTOP", ""),
                os.environ.get("XDG_SESSION_DESKTOP", ""),
                os.environ.get("DESKTOP_SESSION", ""),
            ),
        )
    ).lower()
    if any(token in raw for token in ("gnome", "ubuntu", "unity", "budgie", "cinnamon", "pantheon")):
        return "gnome"
    if any(token in raw for token in ("kde", "plasma")):
        return "kde"
    return "other"


def ensure_icon_theme_paths() -> None:
    """Asegura rutas XDG de iconos estándar (indispensable en GNOME y headless)."""
    paths = list(QtGui.QIcon.themeSearchPaths())
    extra = [
        str(Path.home() / ".local" / "share" / "icons"),
        "/usr/local/share/icons",
        "/usr/share/icons",
    ]
    changed = False
    for candidate in reversed(extra):
        if Path(candidate).is_dir() and candidate not in paths:
            paths.insert(0, candidate)
            changed = True
    if changed:
        QtGui.QIcon.setThemeSearchPaths(paths)


def _read_gsetting(schema: str, key: str) -> str:
    if not shutil.which("gsettings"):
        return ""
    with contextlib.suppress(Exception):
        res = subprocess.run(
            ["gsettings", "get", schema, key],
            capture_output=True,
            text=True,
            timeout=0.4,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip().strip("'\"").lower()
    return ""


def detect_system_color_scheme(app: QtGui.QGuiApplication | None = None) -> str:
    """Detecta si el sistema usa esquema 'dark' o 'light' (Qt StyleHints + GNOME/GTK)."""
    qapp = app or QtGui.QGuiApplication.instance()
    if qapp is not None:
        hints = qapp.styleHints()
        scheme = hints.colorScheme()
        if scheme == QtCore.Qt.ColorScheme.Dark:
            return "dark"
        if scheme == QtCore.Qt.ColorScheme.Light:
            return "light"

    gtk_theme = os.environ.get("GTK_THEME", "").lower()
    if gtk_theme.endswith(":dark") or "-dark" in gtk_theme:
        return "dark"

    if detect_desktop_family() == "gnome" or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        color_scheme = _read_gsetting("org.gnome.desktop.interface", "color-scheme")
        if "dark" in color_scheme:
            return "dark"
        if color_scheme == "prefer-light":
            return "light"
        gnome_gtk = _read_gsetting("org.gnome.desktop.interface", "gtk-theme")
        if "-dark" in gnome_gtk or gnome_gtk.endswith(":dark"):
            return "dark"

    if isinstance(qapp, QtWidgets.QApplication):
        if is_dark_palette(qapp.style().standardPalette()):
            return "dark"
    return "light"


def is_dark_palette(palette: QtGui.QPalette) -> bool:
    """Determina si la paleta activa corresponde a un esquema oscuro."""
    bg = palette.color(QtGui.QPalette.ColorRole.Window)
    return bg.lightness() < 128


def build_breeze_light_palette() -> QtGui.QPalette:
    """Construye una paleta fiel a Breeze Light."""
    pal = QtGui.QPalette()
    pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("#eff0f1"))
    pal.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor("#232629"))
    pal.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.AlternateBase, QtGui.QColor("#f7f7f7"))
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipBase, QtGui.QColor("#232629"))
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipText, QtGui.QColor("#eff0f1"))
    pal.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor("#232629"))
    pal.setColor(QtGui.QPalette.ColorRole.Button, QtGui.QColor("#eff0f1"))
    pal.setColor(QtGui.QPalette.ColorRole.ButtonText, QtGui.QColor("#232629"))
    pal.setColor(QtGui.QPalette.ColorRole.BrightText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.Highlight, QtGui.QColor("#3daee9"))
    pal.setColor(QtGui.QPalette.ColorRole.HighlightedText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.Link, QtGui.QColor("#2980b9"))
    pal.setColor(QtGui.QPalette.ColorRole.PlaceholderText, QtGui.QColor("#7f8c8d"))
    pal.setColor(QtGui.QPalette.ColorRole.Mid, QtGui.QColor("#bdc3c7"))
    pal.setColor(
        QtGui.QPalette.ColorGroup.Disabled,
        QtGui.QPalette.ColorRole.Text,
        QtGui.QColor("#7f8c8d"),
    )
    pal.setColor(
        QtGui.QPalette.ColorGroup.Disabled,
        QtGui.QPalette.ColorRole.ButtonText,
        QtGui.QColor("#7f8c8d"),
    )
    return pal


def build_breeze_dark_palette() -> QtGui.QPalette:
    """Construye una paleta fiel a Breeze Dark."""
    pal = QtGui.QPalette()
    pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("#232629"))
    pal.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor("#eff0f1"))
    pal.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor("#1b1e20"))
    pal.setColor(QtGui.QPalette.ColorRole.AlternateBase, QtGui.QColor("#232629"))
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipBase, QtGui.QColor("#31363b"))
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipText, QtGui.QColor("#eff0f1"))
    pal.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor("#eff0f1"))
    pal.setColor(QtGui.QPalette.ColorRole.Button, QtGui.QColor("#31363b"))
    pal.setColor(QtGui.QPalette.ColorRole.ButtonText, QtGui.QColor("#eff0f1"))
    pal.setColor(QtGui.QPalette.ColorRole.BrightText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.Highlight, QtGui.QColor("#3daee9"))
    pal.setColor(QtGui.QPalette.ColorRole.HighlightedText, QtGui.QColor("#eff0f1"))
    pal.setColor(QtGui.QPalette.ColorRole.Link, QtGui.QColor("#52b8f0"))
    pal.setColor(QtGui.QPalette.ColorRole.PlaceholderText, QtGui.QColor("#95a5a6"))
    pal.setColor(QtGui.QPalette.ColorRole.Mid, QtGui.QColor("#4d4d4d"))
    pal.setColor(
        QtGui.QPalette.ColorGroup.Disabled,
        QtGui.QPalette.ColorRole.Text,
        QtGui.QColor("#7f8c8d"),
    )
    pal.setColor(
        QtGui.QPalette.ColorGroup.Disabled,
        QtGui.QPalette.ColorRole.ButtonText,
        QtGui.QColor("#7f8c8d"),
    )
    return pal


def build_adwaita_light_palette() -> QtGui.QPalette:
    """Construye una paleta inspirada en GNOME Adwaita Light (libadwaita)."""
    pal = QtGui.QPalette()
    pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("#fafafa"))
    pal.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor("#2e3436"))
    pal.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.AlternateBase, QtGui.QColor("#f5f5f5"))
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipBase, QtGui.QColor("#2e3436"))
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor("#2e3436"))
    pal.setColor(QtGui.QPalette.ColorRole.Button, QtGui.QColor("#ebebeb"))
    pal.setColor(QtGui.QPalette.ColorRole.ButtonText, QtGui.QColor("#2e3436"))
    pal.setColor(QtGui.QPalette.ColorRole.BrightText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.Highlight, QtGui.QColor("#3584e4"))
    pal.setColor(QtGui.QPalette.ColorRole.HighlightedText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.Link, QtGui.QColor("#1c71d8"))
    pal.setColor(QtGui.QPalette.ColorRole.PlaceholderText, QtGui.QColor("#77767b"))
    pal.setColor(QtGui.QPalette.ColorRole.Mid, QtGui.QColor("#d4d4d4"))
    pal.setColor(
        QtGui.QPalette.ColorGroup.Disabled,
        QtGui.QPalette.ColorRole.Text,
        QtGui.QColor("#9a9996"),
    )
    pal.setColor(
        QtGui.QPalette.ColorGroup.Disabled,
        QtGui.QPalette.ColorRole.ButtonText,
        QtGui.QColor("#9a9996"),
    )
    return pal


def build_adwaita_dark_palette() -> QtGui.QPalette:
    """Construye una paleta inspirada en GNOME Adwaita Dark (libadwaita)."""
    pal = QtGui.QPalette()
    pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("#1e1e1e"))
    pal.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor("#f2f2f2"))
    pal.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor("#242424"))
    pal.setColor(QtGui.QPalette.ColorRole.AlternateBase, QtGui.QColor("#2a2a2a"))
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipBase, QtGui.QColor("#363636"))
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor("#f2f2f2"))
    pal.setColor(QtGui.QPalette.ColorRole.Button, QtGui.QColor("#303030"))
    pal.setColor(QtGui.QPalette.ColorRole.ButtonText, QtGui.QColor("#f2f2f2"))
    pal.setColor(QtGui.QPalette.ColorRole.BrightText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.Highlight, QtGui.QColor("#3584e4"))
    pal.setColor(QtGui.QPalette.ColorRole.HighlightedText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ColorRole.Link, QtGui.QColor("#78aeed"))
    pal.setColor(QtGui.QPalette.ColorRole.PlaceholderText, QtGui.QColor("#9a9996"))
    pal.setColor(QtGui.QPalette.ColorRole.Mid, QtGui.QColor("#404040"))
    pal.setColor(
        QtGui.QPalette.ColorGroup.Disabled,
        QtGui.QPalette.ColorRole.Text,
        QtGui.QColor("#77767b"),
    )
    pal.setColor(
        QtGui.QPalette.ColorGroup.Disabled,
        QtGui.QPalette.ColorRole.ButtonText,
        QtGui.QColor("#77767b"),
    )
    return pal


def build_app_stylesheet(*, dark: bool, desktop: str) -> str:
    """Hoja de estilo limpia estilo GNOME/Adwaita y KDE moderna para bordes, barras y pestañas."""
    if dark:
        win_bg = "#1e1e1e" if desktop == "gnome" else "#232629"
        header_bg = "#262626" if desktop == "gnome" else "#2b2f34"
        surface_bg = "#242424" if desktop == "gnome" else "#1b1e20"
        ctrl_bg = "#323232"
        ctrl_hover = "#3d3d3d"
        border = "#3c3c3c"
        subtle_border = "#323232"
        text_fg = "#f2f2f2"
        muted_fg = "#a3a3a3"
        accent = "#3584e4" if desktop == "gnome" else "#3daee9"
        accent_hover = "#4a92ea"
        badge_bg = "rgba(255, 255, 255, 0.07)"
    else:
        win_bg = "#fafafa" if desktop == "gnome" else "#eff0f1"
        header_bg = "#f2f2f2" if desktop == "gnome" else "#e8eaec"
        surface_bg = "#ffffff"
        ctrl_bg = "#e8e8e8"
        ctrl_hover = "#dcdcdc"
        border = "#d5d5d5"
        subtle_border = "#e4e4e4"
        text_fg = "#2e3436"
        muted_fg = "#6e6e6e"
        accent = "#3584e4" if desktop == "gnome" else "#3daee9"
        accent_hover = "#2974d1"
        badge_bg = "rgba(0, 0, 0, 0.05)"

    return f"""
    QMainWindow {{
        background-color: {win_bg};
    }}
    QToolBar#MainToolBar {{
        background-color: {header_bg};
        border: none;
        border-bottom: 1px solid {border};
        spacing: 4px;
        padding: 6px 8px;
    }}
    QToolBar#MainToolBar::separator {{
        background-color: {border};
        width: 1px;
        margin: 4px 3px;
    }}
    QToolBar#MainToolBar QToolButton {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 4px 7px;
        color: {text_fg};
    }}
    QToolBar#MainToolBar QToolButton:hover {{
        background-color: {ctrl_hover};
        border-color: {border};
    }}
    QToolBar#MainToolBar QToolButton:pressed,
    QToolBar#MainToolBar QToolButton:checked {{
        background-color: {ctrl_bg};
        border-color: {accent};
    }}
    QToolBar#MainToolBar QToolButton::menu-indicator {{
        subcontrol-position: right center;
        padding-right: 2px;
    }}
    QLineEdit, QComboBox {{
        background-color: {surface_bg};
        border: 1px solid {border};
        border-radius: 7px;
        padding: 5px 10px;
        color: {text_fg};
        min-height: 20px;
    }}
    QLineEdit:focus, QComboBox:focus {{
        border: 1px solid {accent};
    }}
    QPushButton {{
        background-color: {ctrl_bg};
        border: 1px solid {border};
        border-radius: 6px;
        padding: 5px 12px;
        color: {text_fg};
    }}
    QPushButton:hover {{
        background-color: {ctrl_hover};
    }}
    QPushButton#PrimaryApplyButton {{
        background-color: {accent};
        border-color: {accent};
        color: #ffffff;
        font-weight: bold;
    }}
    QPushButton#PrimaryApplyButton:hover {{
        background-color: {accent_hover};
    }}
    QTreeWidget#SidebarTree {{
        background-color: transparent;
        border: none;
        outline: 0;
    }}
    QTreeWidget#SidebarTree::item {{
        padding: 4px 6px;
        border-radius: 6px;
    }}
    QTreeWidget#SidebarTree::item:hover {{
        background-color: {badge_bg};
    }}
    QWidget#FilterSidebar {{
        background-color: {header_bg};
        border-right: 1px solid {subtle_border};
    }}
    QTableView {{
        background-color: {surface_bg};
        border: none;
        outline: 0;
    }}
    QHeaderView::section {{
        background-color: {header_bg};
        color: {muted_fg};
        border: none;
        border-bottom: 1px solid {border};
        border-right: 1px solid {subtle_border};
        padding: 5px 8px;
        font-weight: 600;
    }}
    QTabWidget::pane {{
        border: 1px solid {subtle_border};
        border-radius: 7px;
        background-color: {surface_bg};
        top: -1px;
    }}
    QTabBar::tab {{
        background-color: transparent;
        color: {muted_fg};
        padding: 7px 14px;
        margin-right: 2px;
        border-bottom: 2px solid transparent;
        font-weight: 500;
    }}
    QTabBar::tab:hover {{
        color: {text_fg};
        background-color: {badge_bg};
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
    }}
    QTabBar::tab:selected {{
        color: {text_fg};
        font-weight: 600;
        border-bottom: 2px solid {accent};
    }}
    QLabel#DetailBadge {{
        background-color: {badge_bg};
        border: 1px solid {subtle_border};
        border-radius: 10px;
        padding: 3px 10px;
        color: {text_fg};
    }}
    QLabel#ModeBadge {{
        background-color: {badge_bg};
        border: 1px solid {subtle_border};
        border-radius: 10px;
        padding: 3px 10px;
        color: {muted_fg};
    }}
    QFrame#QueueBar {{
        background-color: {header_bg};
        border: none;
        border-top: 1px solid {border};
    }}
    QSplitter::handle {{
        background-color: {subtle_border};
    }}
    QStatusBar {{
        background-color: {header_bg};
        border-top: 1px solid {subtle_border};
        color: {muted_fg};
    }}
    QGroupBox {{
        border: 1px solid {border};
        border-radius: 8px;
        margin-top: 12px;
        padding-top: 10px;
        background-color: {surface_bg};
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 12px;
        padding: 0 6px;
        color: {text_fg};
        font-weight: 600;
    }}
    """


def apply_theme(
    app: QtWidgets.QApplication,
    *,
    style: str | None = None,
    theme: str = "system",
) -> str:
    """Aplica estilo, paleta claro/oscuro y QSS adaptado a GNOME o KDE. Devuelve 'light' o 'dark'."""
    ensure_icon_theme_paths()
    desktop = detect_desktop_family()
    available_styles = {s.lower(): s for s in QtWidgets.QStyleFactory.keys()}
    is_offscreen = os.environ.get("QT_QPA_PLATFORM") == "offscreen"

    if style and style.lower() in available_styles:
        app.setStyle(available_styles[style.lower()])
    elif style is None and not is_offscreen:
        if desktop == "gnome" and "fusion" in available_styles:
            app.setStyle(available_styles["fusion"])
        elif desktop == "kde" and "breeze" in available_styles:
            app.setStyle(available_styles["breeze"])
        elif "fusion" in available_styles and app.style().objectName().lower() not in ("breeze", "fusion"):
            app.setStyle(available_styles["fusion"])
    elif is_offscreen and style is None and "fusion" in available_styles:
        app.setStyle(available_styles["fusion"])

    resolved = theme if theme in ("light", "dark") else detect_system_color_scheme(app)
    if desktop == "gnome" or (style and style.lower() == "fusion"):
        palette = build_adwaita_dark_palette() if resolved == "dark" else build_adwaita_light_palette()
    else:
        palette = build_breeze_dark_palette() if resolved == "dark" else build_breeze_light_palette()
    app.setPalette(palette)

    dark = resolved == "dark"
    if desktop == "gnome":
        QtGui.QIcon.setThemeName("Adwaita")
        QtGui.QIcon.setFallbackThemeName("breeze-dark" if dark else "breeze")
    else:
        QtGui.QIcon.setThemeName("breeze-dark" if dark else "breeze")
        QtGui.QIcon.setFallbackThemeName("Adwaita")

    app.setStyleSheet(build_app_stylesheet(dark=dark, desktop=desktop))
    return resolved


def get_theme_icon(names: tuple[str, ...], fallback_text: str = "") -> QtGui.QIcon:
    """Obtiene el primer icono disponible del tema actual o sus temas de respaldo."""
    del fallback_text
    ensure_icon_theme_paths()
    for name in names:
        icon = QtGui.QIcon.fromTheme(name)
        if not icon.isNull():
            return icon
    return QtGui.QIcon()
