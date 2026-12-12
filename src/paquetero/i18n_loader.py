"""Utilidades de localización (i18n) y recursos gráficos de Paquetero."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6 import QtCore, QtGui

from paquetero import __app_id__


def _candidate_roots() -> list[Path]:
    """Rutas raíz candidatas en ejecución desde fuente o paquete instalado."""
    here = Path(__file__).resolve()
    roots = [
        here.parents[2],  # /home/.../paquetero (desarrollo)
        Path.cwd(),
    ]
    rpm_buildroot = os.environ.get("RPM_BUILD_ROOT")
    if rpm_buildroot:
        br_path = Path(rpm_buildroot)
        roots.extend([br_path / "usr/share/paquetero", br_path / "usr/share"])
    roots.extend(
        [
            Path("/usr/share/paquetero"),
            Path("/usr/share"),
            Path("/usr/local/share/paquetero"),
            Path("/usr/local/share"),
        ]
    )
    return roots


def find_app_icon() -> QtGui.QIcon:
    """Devuelve el icono principal de Paquetero desde el tema o archivo SVG."""
    themed = QtGui.QIcon.fromTheme(__app_id__)
    if not themed.isNull():
        return themed

    rel_candidates = (
        Path("data/icons/hicolor/scalable/apps") / f"{__app_id__}.svg",
        Path("icons/hicolor/scalable/apps") / f"{__app_id__}.svg",
    )
    for root in _candidate_roots():
        for rel in rel_candidates:
            svg_path = root / rel
            if svg_path.is_file():
                icon = QtGui.QIcon(str(svg_path))
                if not icon.isNull():
                    return icon

    system_svg = Path("/usr/share/icons/hicolor/scalable/apps") / f"{__app_id__}.svg"
    if system_svg.is_file():
        return QtGui.QIcon(str(system_svg))

    return QtGui.QIcon.fromTheme("system-software-install")


def find_translation_dirs() -> list[Path]:
    """Directorios donde buscar catálogos `.qm` compilados."""
    dirs: list[Path] = []
    for root in _candidate_roots():
        for sub in ("i18n", "translations"):
            candidate = root / sub
            if candidate.is_dir():
                dirs.append(candidate)
    return dirs


def install_translator(
    app: QtCore.QCoreApplication,
    locale_name: str | None = None,
) -> QtCore.QTranslator | None:
    """Instala un QTranslator `.qm` si existe para el idioma activo."""
    loc = QtCore.QLocale(locale_name) if locale_name else QtCore.QLocale.system()
    for base_dir in find_translation_dirs():
        translator = QtCore.QTranslator(app)
        if translator.load(loc, "paquetero", "_", str(base_dir)):
            app.installTranslator(translator)
            return translator
    return None
