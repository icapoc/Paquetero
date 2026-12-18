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
    """Identifica el entorno de escritorio activo ('gnome', 'kde', 'cosmic' u 'other')."""
    for var in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION"):
        raw = os.environ.get(var, "").lower()
        if not raw:
            continue
        if "cosmic" in raw:
            return "cosmic"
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


def _read_gsetting(schema: str, key: str, *, lowercase: bool = True) -> str:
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
            value = res.stdout.strip().strip("'\"")
            return value.lower() if lowercase else value
    return ""


_PANGO_STYLE_WEIGHT_TOKENS: dict[str, tuple[str, object]] = {
    "regular": ("weight", QtGui.QFont.Weight.Normal),
    "normal": ("weight", QtGui.QFont.Weight.Normal),
    "book": ("weight", QtGui.QFont.Weight.Normal),
    "thin": ("weight", QtGui.QFont.Weight.Thin),
    "light": ("weight", QtGui.QFont.Weight.Light),
    "medium": ("weight", QtGui.QFont.Weight.Medium),
    "semi-bold": ("weight", QtGui.QFont.Weight.DemiBold),
    "semibold": ("weight", QtGui.QFont.Weight.DemiBold),
    "demibold": ("weight", QtGui.QFont.Weight.DemiBold),
    "bold": ("weight", QtGui.QFont.Weight.Bold),
    "extrabold": ("weight", QtGui.QFont.Weight.ExtraBold),
    "extra-bold": ("weight", QtGui.QFont.Weight.ExtraBold),
    "black": ("weight", QtGui.QFont.Weight.Black),
    "italic": ("italic", True),
    "oblique": ("italic", True),
    "condensed": ("stretch", QtGui.QFont.Stretch.Condensed),
}

_PROPORTIONAL_FONT_FALLBACKS = (
    "Adwaita Sans",
    "Cantarell",
    "Noto Sans",
    "DejaVu Sans",
    "Sans Serif",
)


def _is_explicitly_monospace(family: str) -> bool:
    lower = family.lower()
    return any(token in lower for token in ("mono", "code", "console"))


def parse_pango_font_description(spec: str) -> QtGui.QFont | None:
    """Convierte una cadena de fuente Pango/GTK (ej. 'Adwaita Sans 11') en QFont."""
    cleaned = spec.strip().strip("'\"")
    if not cleaned:
        return None

    parts = cleaned.split()
    size: float | None = None
    if parts:
        raw_size = parts[-1].rstrip(",")
        try:
            parsed_size = float(raw_size)
        except ValueError:
            parsed_size = 0.0
        else:
            if parsed_size > 0:
                size = parsed_size
                parts.pop()

    if not parts:
        return None

    weight: QtGui.QFont.Weight | None = None
    italic = False
    stretch: QtGui.QFont.Stretch | None = None
    while len(parts) > 1:
        token = parts[-1].rstrip(",").lower()
        mapping = _PANGO_STYLE_WEIGHT_TOKENS.get(token)
        if mapping is None:
            break
        kind, value = mapping
        if kind == "weight":
            weight = value  # type: ignore[assignment]
        elif kind == "italic":
            italic = bool(value)
        elif kind == "stretch":
            stretch = value  # type: ignore[assignment]
        parts.pop()

    family = " ".join(p.rstrip(",") for p in parts).strip(" ,")
    if not family:
        return None

    font = QtGui.QFont(family)
    if size is not None:
        font.setPointSizeF(size)
    if weight is not None:
        font.setWeight(weight)
    if italic:
        font.setItalic(True)
    if stretch is not None:
        font.setStretch(stretch)
    if not _is_explicitly_monospace(family):
        font.setStyleHint(QtGui.QFont.StyleHint.SansSerif)
    return font


def apply_desktop_font(app: QtWidgets.QApplication, desktop: str) -> None:
    """Aplica la fuente proporcional del escritorio (GNOME) y evita monoespaciada accidental."""
    if desktop == "gnome":
        spec = _read_gsetting("org.gnome.desktop.interface", "font-name", lowercase=False)
        parsed = parse_pango_font_description(spec)
        if parsed is not None:
            family = parsed.family()
            if _is_explicitly_monospace(family) or not QtGui.QFontInfo(parsed).fixedPitch():
                app.setFont(parsed)
                return

    current_font = app.font()
    if QtGui.QFontInfo(current_font).fixedPitch() and (
        desktop == "gnome" or not _is_explicitly_monospace(current_font.family())
    ):
        available = {f.lower(): f for f in QtGui.QFontDatabase.families()}
        for candidate in _PROPORTIONAL_FONT_FALLBACKS:
            matched = available.get(candidate.lower())
            if matched is None:
                continue
            replacement = QtGui.QFont(matched)
            if current_font.pointSizeF() > 0:
                replacement.setPointSizeF(current_font.pointSizeF())
            elif current_font.pixelSize() > 0:
                replacement.setPixelSize(current_font.pixelSize())
            replacement.setStyleHint(QtGui.QFont.StyleHint.SansSerif)
            app.setFont(replacement)
            return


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


def build_app_stylesheet(
    *,
    dark: bool,
    desktop: str,
    palette: QtGui.QPalette | None = None,
) -> str:
    """Hoja de estilo ligera limitada a widgets propios por objectName, respetando el QStyle nativo."""
    accent = "#3584e4" if desktop == "gnome" else "#3daee9"
    accent_hover = "#4a92ea" if dark else "#2974d1"
    if palette is not None:
        win_bg = palette.color(QtGui.QPalette.ColorRole.Window).name()
        win_fg = palette.color(QtGui.QPalette.ColorRole.WindowText).name()
        alt_bg = palette.color(QtGui.QPalette.ColorRole.AlternateBase).name()
        placeholder_fg = palette.color(QtGui.QPalette.ColorRole.PlaceholderText).name()
    else:
        win_bg = "palette(window)"
        win_fg = "palette(window-text)"
        alt_bg = "palette(alternate-base)"
        placeholder_fg = "palette(placeholder-text)"
    if dark:
        border = "rgba(255, 255, 255, 0.14)"
        subtle_border = "rgba(255, 255, 255, 0.08)"
        badge_bg = "rgba(255, 255, 255, 0.07)"
        hover_bg = "rgba(255, 255, 255, 0.10)"
    else:
        border = "rgba(0, 0, 0, 0.14)"
        subtle_border = "rgba(0, 0, 0, 0.08)"
        badge_bg = "rgba(0, 0, 0, 0.05)"
        hover_bg = "rgba(0, 0, 0, 0.08)"

    return f"""
    QToolBar#MainToolBar {{
        background-color: {win_bg};
        color: {win_fg};
        border: none;
        border-bottom: 1px solid {border};
        spacing: 4px;
        padding: 4px 8px;
    }}
    QToolBar#MainToolBar::separator {{
        background-color: {border};
        width: 1px;
        margin: 4px 3px;
    }}
    QToolBar#MainToolBar QToolButton {{
        background-color: transparent;
        color: {win_fg};
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 4px 7px;
    }}
    QToolBar#MainToolBar QToolButton:hover {{
        background-color: {hover_bg};
        border-color: {subtle_border};
    }}
    QToolBar#MainToolBar QToolButton:pressed,
    QToolBar#MainToolBar QToolButton:checked {{
        background-color: {badge_bg};
        border-color: {accent};
    }}
    QPushButton#PrimaryApplyButton {{
        background-color: {accent};
        border: 1px solid {accent};
        border-radius: 6px;
        padding: 5px 12px;
        color: #ffffff;
        font-weight: bold;
    }}
    QPushButton#PrimaryApplyButton:hover {{
        background-color: {accent_hover};
        border-color: {accent_hover};
    }}
    QWidget#FilterSidebar {{
        background-color: {alt_bg};
        border-right: 1px solid {subtle_border};
    }}
    QTreeWidget#SidebarTree {{
        background-color: {alt_bg};
        border: none;
        outline: 0;
    }}
    QTreeWidget#SidebarTree::item {{
        padding: 3px 6px;
        border-radius: 5px;
    }}
    QTreeWidget#SidebarTree::item:hover {{
        background-color: {hover_bg};
    }}
    QLabel#DetailBadge {{
        background-color: {badge_bg};
        border: 1px solid {subtle_border};
        border-radius: 10px;
        padding: 3px 10px;
        color: {win_fg};
    }}
    QLabel#ModeBadge {{
        background-color: {badge_bg};
        border: 1px solid {subtle_border};
        border-radius: 10px;
        padding: 3px 10px;
        color: {placeholder_fg};
    }}
    QFrame#QueueBar {{
        background-color: {alt_bg};
        border: none;
        border-top: 1px solid {border};
    }}
    """


def apply_theme(
    app: QtWidgets.QApplication,
    *,
    style: str | None = None,
    theme: str = "system",
) -> str:
    """Respeta el QStyle/paleta nativa del escritorio y aplica ajustes claro/oscuro."""
    ensure_icon_theme_paths()
    desktop = detect_desktop_family()
    available_styles = {s.lower(): s for s in QtWidgets.QStyleFactory.keys()}
    is_offscreen = os.environ.get("QT_QPA_PLATFORM") == "offscreen"

    native_style = app.property("_paquetero_native_style")
    if not isinstance(native_style, str) or not native_style:
        native_style = app.style().objectName() if app.style() is not None else ""
        app.setProperty("_paquetero_native_style", native_style)

    native_pal = app.property("_paquetero_native_palette")
    if not isinstance(native_pal, QtGui.QPalette):
        native_pal = QtGui.QPalette(app.palette())
        app.setProperty("_paquetero_native_palette", native_pal)

    if style and style.lower() in available_styles:
        app.setStyle(available_styles[style.lower()])
    elif is_offscreen and style is None and "fusion" in available_styles:
        app.setStyle(available_styles["fusion"])
    elif style is None:
        current_style = app.style().objectName().lower() if app.style() is not None else ""
        if current_style in ("", "windows"):
            if "breeze" in available_styles:
                app.setStyle(available_styles["breeze"])
            elif "fusion" in available_styles:
                app.setStyle(available_styles["fusion"])
        elif native_style.lower() in available_styles and current_style != native_style.lower():
            app.setStyle(available_styles[native_style.lower()])

    resolved = theme if theme in ("light", "dark") else detect_system_color_scheme(app)
    native_matches_scheme = is_dark_palette(native_pal) == (resolved == "dark")

    if theme == "system" and style is None and not is_offscreen and native_matches_scheme:
        app.setPalette(native_pal)
    else:
        if desktop == "gnome" or (style and style.lower() == "fusion"):
            palette = build_adwaita_dark_palette() if resolved == "dark" else build_adwaita_light_palette()
        else:
            palette = build_breeze_dark_palette() if resolved == "dark" else build_breeze_light_palette()
        app.setPalette(palette)

    dark = resolved == "dark"
    current_icon_theme = QtGui.QIcon.themeName().lower()
    if not current_icon_theme:
        if desktop == "gnome":
            QtGui.QIcon.setThemeName("Adwaita")
        else:
            QtGui.QIcon.setThemeName("breeze-dark" if dark else "breeze")
    elif current_icon_theme in ("breeze", "breeze-dark"):
        QtGui.QIcon.setThemeName("breeze-dark" if dark else "breeze")

    active_icon_theme = QtGui.QIcon.themeName().lower()
    if "breeze" in active_icon_theme:
        QtGui.QIcon.setFallbackThemeName("Adwaita")
    else:
        QtGui.QIcon.setFallbackThemeName("breeze-dark" if dark else "breeze")

    apply_desktop_font(app, desktop)
    app.setStyleSheet(build_app_stylesheet(dark=dark, desktop=desktop, palette=app.palette()))
    for w in app.topLevelWidgets():
        w.update()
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
