"""Backend falso (MockBackend) realista y escalable hasta >75.000 paquetes."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from paquetero.backend.cli_adapter import CoprRepoEntry, VersionlockEntry
from paquetero.backend.dbus_backend import parse_rpm_filename
from paquetero.backend.flatpak_adapter import FlatpakCliAdapter
from paquetero.models.entities import (
    AdvisoryInfo,
    FlatpakRemoteInfo,
    FlatpakScope,
    GpgKeyRequest,
    GroupInfo,
    HistoryTransaction,
    OfflineStatus,
    PackageDetail,
    PackageSource,
    PackageSummary,
    PendingAction,
    QueuedChange,
    RepoInfo,
    ResolvedItem,
    ResolvedTransaction,
    TransactionProgressEvent,
    compare_evr,
)


@dataclass(frozen=True, slots=True)
class _SeedPkg:
    name: str
    arch: str
    installed_evr: str | None
    available_evr: str | None
    repo_id: str
    from_repo_id: str
    install_size: int
    download_size: int
    summary: str
    description: str
    reason: str = ""
    group: str = ""
    license: str = "GPL-3.0-or-later"
    url: str = "https://fedoraproject.org/"
    vendor: str = "Fedora Project"
    requires: tuple[str, ...] = ()
    requires_pre: tuple[str, ...] = ()
    provides: tuple[str, ...] = ()
    recommends: tuple[str, ...] = ()
    suggests: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    obsoletes: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    extra_versions: tuple[tuple[str, str, int], ...] = ()  # (evr, repo_id, size)
    unneeded: bool = False


_SEED_PACKAGES: tuple[_SeedPkg, ...] = (
    _SeedPkg(
        name="plasma-desktop",
        arch="x86_64",
        installed_evr="6.6.1-1.fc45",
        available_evr="6.6.1-1.fc45",
        repo_id="updates",
        from_repo_id="updates",
        install_size=48_200_000,
        download_size=14_500_000,
        summary="Escritorio KDE Plasma 6 completo y moderno",
        description=(
            "Plasma Desktop ofrece el entorno de escritorio de KDE con integración "
            "nativa en Wayland, paneles configurables, tema Breeze claro/oscuro "
            "y herramientas de administración del sistema."
        ),
        reason="group",
        group="kde-desktop",
        url="https://kde.org/plasma-desktop/",
        requires=("kwin >= 6.6.0", "qt6-qtbase >= 6.11.0", "breeze >= 6.6.0", "systemd >= 257"),
        recommends=("breeze-icon-theme", "firefox"),
        suggests=("gimp", "libreoffice-core"),
        provides=("plasma-desktop = 6.6.1-1.fc45", "desktop-environment(plasma)"),
        files=(
            "/usr/bin/plasmashell",
            "/usr/share/plasma/shells/org.kde.plasma.desktop/contents/layout.js",
            "/usr/share/applications/org.kde.plasmashell.desktop",
        ),
        extra_versions=(("6.6.0-1.fc45", "fedora", 47_900_000),),
    ),
    _SeedPkg(
        name="kwin",
        arch="x86_64",
        installed_evr="6.6.1-2.fc45",
        available_evr="6.6.1-2.fc45",
        repo_id="updates",
        from_repo_id="updates",
        install_size=26_400_000,
        download_size=8_100_000,
        summary="Gestor de ventanas y compositor Wayland/X11 de KDE",
        description="KWin gestiona ventanas, efectos de escritorio y composición Wayland en Plasma.",
        reason="dependency",
        group="kde-desktop",
        url="https://invent.kde.org/plasma/kwin",
        requires=("qt6-qtbase >= 6.11.0", "mesa-dri-drivers", "glibc >= 2.44"),
        provides=("kwin = 6.6.1-2.fc45", "kwin-wayland"),
        files=("/usr/bin/kwin_wayland", "/usr/bin/kwin_x11", "/usr/lib64/libkwin.so.6"),
    ),
    _SeedPkg(
        name="breeze",
        arch="x86_64",
        installed_evr="6.6.1-1.fc45",
        available_evr="6.6.1-1.fc45",
        repo_id="updates",
        from_repo_id="updates",
        install_size=14_100_000,
        download_size=4_900_000,
        summary="Estilo visual y decoración Breeze para Qt y Plasma",
        description="Implementa el tema nativo Breeze para Qt Widgets, Qt Quick y decoraciones KWin.",
        reason="dependency",
        group="kde-desktop",
        requires=("qt6-qtbase >= 6.11.0", "breeze-icon-theme"),
        provides=("breeze = 6.6.1-1.fc45",),
        files=("/usr/lib64/qt6/plugins/styles/breeze6.so",),
    ),
    _SeedPkg(
        name="breeze-icon-theme",
        arch="noarch",
        installed_evr="6.32.0-1.fc45",
        available_evr="6.32.0-1.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=42_800_000,
        download_size=9_200_000,
        summary="Tema de iconos Breeze para aplicaciones KDE y Qt",
        description="Conjunto completo de iconos vectoriales SVG claros y oscuros.",
        reason="dependency",
        group="kde-desktop",
        provides=("breeze-icon-theme = 6.32.0-1.fc45",),
        files=("/usr/share/icons/breeze/index.theme", "/usr/share/icons/breeze-dark/index.theme"),
    ),
    _SeedPkg(
        name="qt6-qtbase",
        arch="x86_64",
        installed_evr="6.11.2-4.fc45",
        available_evr="6.11.2-4.fc45",
        repo_id="updates",
        from_repo_id="updates",
        install_size=19_500_000,
        download_size=5_600_000,
        summary="Biblioteca base de Qt 6 (Core, Gui, Widgets, Network, DBus)",
        description="Módulos centrales de Qt 6 para aplicaciones nativas de escritorio.",
        reason="dependency",
        license="LGPL-3.0-only",
        url="https://www.qt.io/",
        requires=("glibc >= 2.44", "openssl-libs >= 3.2"),
        provides=("qt6-qtbase = 6.11.2-4.fc45", "libQt6Widgets.so.6()(64bit)"),
        files=("/usr/lib64/libQt6Core.so.6", "/usr/lib64/libQt6Widgets.so.6"),
    ),
    _SeedPkg(
        name="qt6-qtbase",
        arch="i686",
        installed_evr=None,
        available_evr="6.11.2-4.fc45",
        repo_id="updates",
        from_repo_id="",
        install_size=18_900_000,
        download_size=5_400_000,
        summary="Biblioteca base de Qt 6 (arquitectura de 32 bits i686)",
        description="Bibliotecas Qt 6 de 32 bits para compatibilidad multiarquitectura.",
        license="LGPL-3.0-only",
        url="https://www.qt.io/",
        requires=("glibc", "openssl-libs"),
        provides=("qt6-qtbase = 6.11.2-4.fc45", "libQt6Widgets.so.6"),
        files=("/usr/lib/libQt6Core.so.6", "/usr/lib/libQt6Widgets.so.6"),
    ),
    _SeedPkg(
        name="python3-pyside6",
        arch="x86_64",
        installed_evr="6.11.2-2.fc45",
        available_evr="6.11.2-3.fc45",
        repo_id="updates",
        from_repo_id="fedora",
        install_size=61_400_000,
        download_size=15_800_000,
        summary="Bindings oficiales de Python para Qt 6",
        description="PySide6 expone Qt Widgets, QtCore, QtGui y QtTest para Python 3.",
        reason="user",
        group="development-tools",
        license="LGPL-3.0-only",
        url="https://wiki.qt.io/Qt_for_Python",
        requires=("qt6-qtbase >= 6.11.0", "glibc >= 2.44"),
        provides=("python3-pyside6 = 6.11.2-3.fc45", "python3dist(pyside6)"),
        files=("/usr/lib64/python3.15/site-packages/PySide6/__init__.py",),
        extra_versions=(("6.11.2-2.fc45", "fedora", 61_200_000),),
    ),
    _SeedPkg(
        name="python3-dbus-fast",
        arch="x86_64",
        installed_evr="5.0.22-1.20260913gitv5.0.22.fc45",
        available_evr="5.0.22-1.20260913gitv5.0.22.fc45",
        repo_id="updates",
        from_repo_id="updates",
        install_size=2_900_000,
        download_size=825_000,
        summary="Cliente y servidor D-Bus de alto rendimiento para Python asyncio",
        description="Implementación D-Bus acelerada con Cython compatible con asyncio y paso de FDs.",
        reason="user",
        group="development-tools",
        license="MIT",
        requires=("glibc >= 2.44",),
        provides=("python3-dbus-fast = 5.0.22", "python3dist(dbus-fast)"),
        files=("/usr/lib64/python3.15/site-packages/dbus_fast/aio/message_bus.py",),
    ),
    _SeedPkg(
        name="firefox",
        arch="x86_64",
        installed_evr="138.0-1.fc45",
        available_evr="138.0.2-1.fc45",
        repo_id="updates",
        from_repo_id="fedora",
        install_size=245_000_000,
        download_size=74_200_000,
        summary="Navegador web Mozilla Firefox",
        description="Navegador web rápido y respetuoso con la privacidad con soporte Wayland nativo.",
        reason="user",
        license="MPL-2.0",
        url="https://www.mozilla.org/firefox/",
        requires=("glibc >= 2.44", "openssl-libs >= 3.2", "mesa-dri-drivers"),
        provides=("firefox = 138.0.2-1.fc45", "webclient"),
        files=("/usr/bin/firefox", "/usr/lib64/firefox/firefox-bin"),
        extra_versions=(("138.0-1.fc45", "fedora", 244_000_000),),
    ),
    _SeedPkg(
        name="glibc",
        arch="x86_64",
        installed_evr="2.44-2.fc45",
        available_evr="2.44-2.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=14_700_000,
        download_size=2_300_000,
        summary="Bibliotecas estándar C de GNU (x86_64)",
        description="Provee las bibliotecas fundamentales del sistema GNU/Linux (libc, libm, libpthread).",
        reason="dependency",
        license="LGPL-2.1-or-later",
        provides=("glibc = 2.44-2.fc45", "libc.so.6(GLIBC_2.38)(64bit)", "rtld(GNU_HASH)"),
        files=("/usr/lib64/libc.so.6", "/usr/lib64/libm.so.6"),
    ),
    _SeedPkg(
        name="glibc",
        arch="i686",
        installed_evr="2.44-2.fc45",
        available_evr="2.44-2.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=13_900_000,
        download_size=2_150_000,
        summary="Bibliotecas estándar C de GNU (32 bits i686)",
        description="Provee libc y bibliotecas estándar para ejecutables de 32 bits (Steam, Wine).",
        reason="dependency",
        license="LGPL-2.1-or-later",
        provides=("glibc = 2.44-2.fc45", "libc.so.6(GLIBC_2.38)"),
        files=("/usr/lib/libc.so.6", "/usr/lib/libm.so.6"),
    ),
    _SeedPkg(
        name="mesa-dri-drivers",
        arch="x86_64",
        installed_evr="26.0.1-1.fc45",
        available_evr="26.0.2-1.fc45",
        repo_id="updates",
        from_repo_id="fedora",
        install_size=52_100_000,
        download_size=11_400_000,
        summary="Controladores gráficos Mesa DRI/Vulkan (64 bits)",
        description="Controladores OpenGL y aceleración gráfica de código abierto para AMD, Intel y Nouveau.",
        reason="dependency",
        requires=("glibc >= 2.44",),
        provides=("mesa-dri-drivers = 26.0.2-1.fc45", "libwayland-client.so.0()(64bit)"),
        files=("/usr/lib64/dri/radeonsi_dri.so", "/usr/lib64/dri/iris_dri.so"),
    ),
    _SeedPkg(
        name="mesa-dri-drivers",
        arch="i686",
        installed_evr=None,
        available_evr="26.0.2-1.fc45",
        repo_id="updates",
        from_repo_id="",
        install_size=49_800_000,
        download_size=10_900_000,
        summary="Controladores gráficos Mesa DRI (32 bits i686)",
        description="Controladores DRI de 32 bits requeridos por juegos y Wine.",
        requires=("glibc",),
        provides=("mesa-dri-drivers = 26.0.2-1.fc45",),
        files=("/usr/lib/dri/radeonsi_dri.so",),
    ),
    _SeedPkg(
        name="wine-core",
        arch="x86_64",
        installed_evr=None,
        available_evr="10.4-1.fc45",
        repo_id="fedora",
        from_repo_id="",
        install_size=142_000_000,
        download_size=31_500_000,
        summary="Núcleo de compatibilidad Wine (x86_64)",
        description="Capa de compatibilidad para ejecutar aplicaciones Windows en Linux.",
        requires=("glibc >= 2.44", "mesa-dri-drivers"),
        recommends=("wine-core(x86-32)",),
        provides=("wine-core = 10.4-1.fc45",),
        files=("/usr/bin/wine64",),
    ),
    _SeedPkg(
        name="wine-core",
        arch="i686",
        installed_evr=None,
        available_evr="10.4-1.fc45",
        repo_id="fedora",
        from_repo_id="",
        install_size=128_000_000,
        download_size=28_700_000,
        summary="Núcleo de compatibilidad Wine (32 bits i686)",
        description="Soporte de ejecutables Windows de 32 bits.",
        requires=("glibc", "mesa-dri-drivers"),
        provides=("wine-core = 10.4-1.fc45", "wine-core(x86-32)"),
        files=("/usr/bin/wine",),
    ),
    _SeedPkg(
        name="kernel-core",
        arch="x86_64",
        installed_evr="6.18.0-1.fc45",
        available_evr="6.18.2-1.fc45",
        repo_id="updates",
        from_repo_id="fedora",
        install_size=88_500_000,
        download_size=21_300_000,
        summary="Núcleo Linux principal de Fedora",
        description="Kernel Linux compilado para Fedora 45 con soporte completo de hardware.",
        reason="user",
        license="GPL-2.0-only",
        requires=("systemd >= 257",),
        provides=("kernel-core = 6.18.2-1.fc45", "kernel-uname-r = 6.18.2-1.fc45.x86_64"),
        files=("/usr/lib/modules/6.18.0-1.fc45.x86_64/vmlinuz",),
    ),
    _SeedPkg(
        name="systemd",
        arch="x86_64",
        installed_evr="258.1-1.fc45",
        available_evr="258.1-1.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=18_200_000,
        download_size=5_400_000,
        summary="Administrador de sistema y servicios",
        description="Sistema init, gestor de servicios, journald, logind y actualizaciones offline.",
        reason="dependency",
        requires=("glibc >= 2.44",),
        provides=("systemd = 258.1-1.fc45", "/bin/systemctl"),
        files=("/usr/bin/systemctl", "/usr/lib/systemd/systemd"),
    ),
    _SeedPkg(
        name="dnf5",
        arch="x86_64",
        installed_evr="5.4.9.0-1.fc45",
        available_evr="5.4.9.0-1.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=3_400_000,
        download_size=920_000,
        summary="Gestor de paquetes de nueva generación DNF5",
        description="Herramienta de línea de comandos para gestionar paquetes RPM, repositorios y transacciones.",
        reason="user",
        requires=("glibc >= 2.44", "openssl-libs >= 3.2"),
        provides=("dnf5 = 5.4.9.0-1.fc45", "dnf = 5.4.9.0-1.fc45"),
        files=("/usr/bin/dnf5", "/usr/bin/dnf"),
    ),
    _SeedPkg(
        name="dnf5daemon-server",
        arch="x86_64",
        installed_evr="5.4.9.0-1.fc45",
        available_evr="5.4.9.0-1.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=1_150_000,
        download_size=340_000,
        summary="Servicio D-Bus del gestor de paquetes DNF5",
        description="Expone org.rpm.dnf.v0 en el bus del sistema con autorización Polkit.",
        reason="user",
        requires=("dnf5 = 5.4.9.0-1.fc45", "systemd"),
        provides=("dnf5daemon-server = 5.4.9.0-1.fc45",),
        files=(
            "/usr/bin/dnf5daemon-server",
            "/usr/share/dbus-1/interfaces/org.rpm.dnf.v0.Base.xml",
            "/usr/share/polkit-1/actions/org.rpm.dnf.v0.policy",
        ),
    ),
    _SeedPkg(
        name="bash",
        arch="x86_64",
        installed_evr="5.3.0-1.fc45",
        available_evr="5.3.0-1.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=8_450_000,
        download_size=1_890_000,
        summary="El intérprete de órdenes GNU Bourne Again (bash)",
        description="Shell estándar compatible con sh y funciones interactivas avanzadas.",
        reason="user",
        requires=("glibc >= 2.44",),
        provides=("bash = 5.3.0-1.fc45", "/bin/sh", "/bin/bash"),
        files=("/usr/bin/bash", "/etc/bashrc", "/usr/share/doc/bash/README"),
    ),
    _SeedPkg(
        name="openssl-libs",
        arch="x86_64",
        installed_evr="3.4.0-1.fc45",
        available_evr="3.4.1-1.fc45",
        repo_id="updates",
        from_repo_id="fedora",
        install_size=6_100_000,
        download_size=2_200_000,
        summary="Bibliotecas criptográficas OpenSSL",
        description="Implementación TLS/SSL y algoritmos criptográficos de uso general.",
        reason="dependency",
        requires=("glibc >= 2.44",),
        provides=("openssl-libs = 3.4.1-1.fc45", "libssl.so.3()(64bit)"),
        files=("/usr/lib64/libssl.so.3", "/usr/lib64/libcrypto.so.3"),
    ),
    _SeedPkg(
        name="htop",
        arch="x86_64",
        installed_evr=None,
        available_evr="3.4.0-1.fc45",
        repo_id="fedora",
        from_repo_id="",
        install_size=465_000,
        download_size=175_000,
        summary="Visor interactivo de procesos para terminal",
        description="Alternativa moderna y en color a top con árboles de procesos y métricas.",
        requires=("glibc >= 2.44",),
        provides=("htop = 3.4.0-1.fc45",),
        files=("/usr/bin/htop", "/usr/share/man/man1/htop.1.gz"),
    ),
    _SeedPkg(
        name="ripgrep",
        arch="x86_64",
        installed_evr=None,
        available_evr="15.0.0-1.fc45",
        repo_id="fedora",
        from_repo_id="",
        install_size=5_800_000,
        download_size=1_720_000,
        summary="Buscador recursivo de texto ultrarrápido que respeta .gitignore",
        description="Herramienta de línea de comandos orientada a líneas escrita en Rust.",
        group="development-tools",
        license="MIT",
        requires=("glibc >= 2.44",),
        provides=("ripgrep = 15.0.0-1.fc45", "rg"),
        files=("/usr/bin/rg",),
    ),
    _SeedPkg(
        name="neovim",
        arch="x86_64",
        installed_evr="0.11.0-1.fc45",
        available_evr="0.11.0-1.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=28_500_000,
        download_size=7_400_000,
        summary="Editor de texto extensible enfocado en productividad y LSP",
        description="Bifurcación moderna de Vim con soporte Lua integrado y cliente LSP nativo.",
        reason="user",
        group="development-tools",
        requires=("glibc >= 2.44",),
        provides=("neovim = 0.11.0-1.fc45", "nvim"),
        files=("/usr/bin/nvim", "/usr/share/nvim/runtime/lua/vim/lsp.lua"),
    ),
    _SeedPkg(
        name="git",
        arch="x86_64",
        installed_evr="2.49.0-1.fc45",
        available_evr="2.49.0-1.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=24_800_000,
        download_size=5_100_000,
        summary="Sistema rápido de control de versiones distribuido",
        description="Git gestiona proyectos de software con ramificación ligera y verificación criptográfica.",
        reason="user",
        group="development-tools",
        requires=("curl", "openssl-libs >= 3.2", "glibc >= 2.44"),
        provides=("git = 2.49.0-1.fc45", "git-core"),
        files=("/usr/bin/git",),
    ),
    _SeedPkg(
        name="curl",
        arch="x86_64",
        installed_evr="8.12.1-1.fc45",
        available_evr="8.12.1-1.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=820_000,
        download_size=345_000,
        summary="Herramienta para transferir datos mediante URLs",
        description="Soporta HTTP, HTTPS, FTP, SFTP y múltiples protocolos de red.",
        reason="dependency",
        requires=("openssl-libs >= 3.2", "glibc >= 2.44"),
        provides=("curl = 8.12.1-1.fc45",),
        files=("/usr/bin/curl",),
    ),
    _SeedPkg(
        name="gimp",
        arch="x86_64",
        installed_evr=None,
        available_evr="3.0.2-1.fc45",
        repo_id="fedora",
        from_repo_id="",
        install_size=112_000_000,
        download_size=24_100_000,
        summary="Programa de manipulación de imágenes GNU",
        description="Editor avanzado de imágenes raster, retoque fotográfico y composición.",
        group="multimedia",
        requires=("glibc >= 2.44",),
        provides=("gimp = 3.0.2-1.fc45",),
        files=("/usr/bin/gimp",),
    ),
    _SeedPkg(
        name="vlc",
        arch="x86_64",
        installed_evr=None,
        available_evr="3.0.21-3.fc45",
        repo_id="rpmfusion-free",
        from_repo_id="",
        install_size=68_400_000,
        download_size=18_200_000,
        summary="Reproductor multimedia multiplataforma VLC",
        description="Reproduce prácticamente cualquier formato de audio, vídeo y transmisión en red.",
        group="multimedia",
        requires=("qt6-qtbase", "glibc >= 2.44"),
        provides=("vlc = 3.0.21-3.fc45",),
        files=("/usr/bin/vlc",),
    ),
    _SeedPkg(
        name="yumex",
        arch="noarch",
        installed_evr=None,
        available_evr="5.2.0-1.fc45",
        repo_id="copr:copr.fedorainfracloud.org:timlau:yumex-ng",
        from_repo_id="",
        install_size=1_450_000,
        download_size=390_000,
        summary="Interfaz gráfica Yum Extender de nueva generación",
        description="Gestor de paquetes gráfico para DNF5 desde repositorio comunitario COPR.",
        requires=("dnf5daemon-server",),
        provides=("yumex = 5.2.0-1.fc45",),
        files=("/usr/bin/yumex",),
    ),
    _SeedPkg(
        name="drpm",
        arch="x86_64",
        installed_evr="0.5.3-4.fc45",
        available_evr="0.5.3-4.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=134_463,
        download_size=58_000,
        summary="Biblioteca para leer y aplicar paquetes Delta RPM",
        description="Dependencia huérfana de demostración para filtros de limpieza (autoremove).",
        reason="dependency",
        requires=("glibc >= 2.44",),
        provides=("drpm = 0.5.3-4.fc45",),
        files=("/usr/lib64/libdrpm.so.0",),
        unneeded=True,
    ),
    _SeedPkg(
        name="icoutils",
        arch="x86_64",
        installed_evr="0.32.3-21.fc45",
        available_evr="0.32.3-21.fc45",
        repo_id="fedora",
        from_repo_id="fedora",
        install_size=196_387,
        download_size=89_000,
        summary="Utilidades para extraer y convertir iconos de Windows (.ico/.cur)",
        description="Herramientas icotool y wrestool instaladas como dependencia ya no requerida.",
        reason="dependency",
        requires=("glibc >= 2.44",),
        provides=("icoutils = 0.32.3-21.fc45",),
        files=("/usr/bin/icotool", "/usr/bin/wrestool"),
        unneeded=True,
    ),
)


class MockBackend:
    """Backend simulado determinista para desarrollo, pruebas UI y estrés a 75k paquetes."""

    def __init__(self, *, scale_count: int = 0, latency_s: float = 0.0) -> None:
        self._scale_count = max(0, int(scale_count))
        self._latency_s = max(0.0, float(latency_s))
        self._connected = False
        self._summaries: list[PackageSummary] = []
        self._details_by_key: dict[tuple[str, str], PackageDetail] = {}
        self._versions_by_name: dict[str, list[PackageSummary]] = {}
        self._unneeded_nevras: set[str] = set()
        self._repos: list[RepoInfo] = []
        self._groups: list[GroupInfo] = []
        self._environments: list[GroupInfo] = []
        self._copr_repos: list[CoprRepoEntry] = []
        self._advisories: list[AdvisoryInfo] = []
        self._history: list[HistoryTransaction] = []
        self._offline_status = OfflineStatus(is_pending=False, status="", details={})
        self._versionlocks: list[VersionlockEntry] = []
        self._pending_resolved: ResolvedTransaction | None = None
        self._cancel_requested = False
        self._in_download_phase = False
        self._imported_gpg_repos: set[str] = {"fedora", "updates"}
        self._gpg_event: asyncio.Event | None = None
        self._gpg_confirmed = False
        self._flatpak_remotes: list[FlatpakRemoteInfo] = []
        self._flatpak_summaries: list[PackageSummary] = []
        self._flatpak_details_by_key: dict[tuple[str, str, str, str], PackageDetail] = {}
        self._flatpak_cancel_requested = False
        self._refresh_count = 0
        self._reboot_requested = False
        self._sent_notifications: list[tuple[str, str]] = []
        self._build_dataset()

    def _build_dataset(self) -> None:
        self._summaries.clear()
        self._details_by_key.clear()
        self._versions_by_name.clear()
        self._unneeded_nevras.clear()
        self._repos = [
            RepoInfo(
                id="fedora",
                name="Fedora 45 - x86_64",
                enabled=True,
                metalink="https://mirrors.fedoraproject.org/metalink?repo=fedora-45&arch=x86_64",
                gpgcheck=True,
                priority=99,
            ),
            RepoInfo(
                id="updates",
                name="Fedora 45 - x86_64 - Updates",
                enabled=True,
                metalink="https://mirrors.fedoraproject.org/metalink?repo=updates-released-f45&arch=x86_64",
                gpgcheck=True,
                priority=99,
            ),
            RepoInfo(
                id="rpmfusion-free",
                name="RPM Fusion for Fedora 45 - Free",
                enabled=True,
                metalink="https://mirrors.rpmfusion.org/metalink?repo=free-fedora-45&arch=x86_64",
                gpgcheck=True,
                priority=99,
            ),
            RepoInfo(
                id="copr:copr.fedorainfracloud.org:timlau:yumex-ng",
                name="Copr repo for yumex-ng owned by timlau",
                enabled=True,
                baseurl=("https://download.copr.fedorainfracloud.org/results/timlau/yumex-ng/fedora-45-x86_64/",),
                gpgcheck=True,
                is_copr=True,
                priority=99,
            ),
            RepoInfo(
                id="fedora-cisco-openh264",
                name="Fedora 45 openh264 (From Cisco) - x86_64",
                enabled=False,
                metalink="https://codecs.fedoraproject.org/metalink?repo=fedora-openh264-45&arch=x86_64",
                gpgcheck=True,
                priority=99,
            ),
        ]
        self._copr_repos = [
            CoprRepoEntry(
                hub="copr.fedorainfracloud.org",
                owner="timlau",
                project="yumex-ng",
                enabled=True,
            )
        ]
        self._groups = [
            GroupInfo(
                groupid="kde-desktop",
                name="Escritorio KDE Plasma",
                description="Entorno gráfico KDE Plasma, KWin y tema Breeze.",
                installed=True,
                uservisible=True,
                packages=("plasma-desktop", "kwin", "breeze", "breeze-icon-theme"),
            ),
            GroupInfo(
                groupid="development-tools",
                name="Herramientas de desarrollo",
                description="Compiladores, editores y bibliotecas de desarrollo.",
                installed=False,
                uservisible=True,
                packages=("git", "neovim", "ripgrep", "python3-pyside6", "python3-dbus-fast"),
            ),
            GroupInfo(
                groupid="multimedia",
                name="Audio y vídeo",
                description="Aplicaciones de edición de imagen y reproducción multimedia.",
                installed=False,
                uservisible=True,
                packages=("gimp", "vlc"),
            ),
            GroupInfo(
                groupid="core",
                name="Núcleo mínimo (Core)",
                description="Paquetes base mínimos del sistema Fedora.",
                installed=True,
                uservisible=False,
                packages=("systemd", "dnf5", "bash", "glibc"),
            ),
        ]
        self._environments = [
            GroupInfo(
                groupid="kde-desktop-environment",
                name="KDE Plasma Workspaces",
                description="Experiencia completa de escritorio KDE Plasma para Fedora.",
                installed=True,
                uservisible=True,
                is_environment=True,
            ),
            GroupInfo(
                groupid="workstation-product-environment",
                name="Fedora Workstation",
                description="Entorno predeterminado GNOME de Fedora Workstation.",
                installed=False,
                uservisible=True,
                is_environment=True,
            ),
        ]
        self._advisories = [
            AdvisoryInfo(
                advisoryid="FEDORA-2026-KRN618",
                name="FEDORA-2026-KRN618",
                title="Actualización crítica de seguridad del kernel Linux 6.18.2",
                type="security",
                severity="Critical",
                status="final",
                vendor="Fedora Project",
                description="Mitiga vulnerabilidad de escalada de privilegios en el subsistema de red y eBPF.",
                buildtime=1765320000,
                references=(
                    {"id": "CVE-2026-1092", "type": "cve", "url": "https://nvd.nist.gov/vuln/detail/CVE-2026-1092"},
                    {"id": "2341901", "type": "bugzilla", "url": "https://bugzilla.redhat.com/2341901"},
                ),
                collections=({"packages": [{"name": "kernel-core", "evr": "6.18.2-1.fc45", "arch": "x86_64"}]},),
            ),
            AdvisoryInfo(
                advisoryid="FEDORA-2026-FF138",
                name="FEDORA-2026-FF138",
                title="Actualización de seguridad de Firefox 138.0.2",
                type="security",
                severity="Important",
                status="final",
                vendor="Fedora Project",
                description="Corrige vulnerabilidades de corrupción de memoria en el motor JavaScript y WebGPU.",
                buildtime=1765250000,
                references=(
                    {"id": "CVE-2026-2104", "type": "cve", "url": "https://nvd.nist.gov/vuln/detail/CVE-2026-2104"},
                ),
                collections=({"packages": [{"name": "firefox", "evr": "138.0.2-1.fc45", "arch": "x86_64"}]},),
            ),
            AdvisoryInfo(
                advisoryid="FEDORA-2026-OSSL341",
                name="FEDORA-2026-OSSL341",
                title="Corrección moderada TLS en OpenSSL 3.4.1",
                type="security",
                severity="Moderate",
                status="final",
                vendor="Fedora Project",
                description="Evita lectura fuera de límites al procesar certificados X.509 malformados.",
                buildtime=1765180000,
                references=(
                    {"id": "CVE-2026-0881", "type": "cve", "url": "https://nvd.nist.gov/vuln/detail/CVE-2026-0881"},
                ),
                collections=({"packages": [{"name": "openssl-libs", "evr": "3.4.1-1.fc45", "arch": "x86_64"}]},),
            ),
            AdvisoryInfo(
                advisoryid="FEDORA-2026-QT611",
                name="FEDORA-2026-QT611",
                title="Corrección de errores en PySide6 6.11.2-3",
                type="bugfix",
                severity="Low",
                status="final",
                vendor="Fedora Project",
                description="Resuelve pérdidas de referencias en señales personalizadas bajo Wayland.",
                buildtime=1765100000,
                references=({"id": "2340112", "type": "bugzilla"},),
                collections=({"packages": [{"name": "python3-pyside6", "evr": "6.11.2-3.fc45", "arch": "x86_64"}]},),
            ),
        ]
        self._history = [
            HistoryTransaction(
                id=376,
                start=1765300000,
                end=1765300017,
                user_id=1000,
                description="/usr/bin/dnf5 install -y python3-dbus-fast",
                status="Ok",
                releasever="45",
                installed=({"name": "python3-dbus-fast", "arch": "x86_64", "evr": "5.0.22-1.fc45"},),
            ),
            HistoryTransaction(
                id=375,
                start=1765200000,
                end=1765200042,
                user_id=1000,
                description="dnf5 upgrade plasma-desktop kwin",
                status="Ok",
                releasever="45",
                upgraded=(
                    {"name": "plasma-desktop", "arch": "x86_64", "evr": "6.6.1-1.fc45", "original_evr": "6.6.0-1.fc45"},
                    {"name": "kwin", "arch": "x86_64", "evr": "6.6.1-2.fc45", "original_evr": "6.6.0-1.fc45"},
                ),
            ),
            HistoryTransaction(
                id=374,
                start=1765100000,
                end=1765100015,
                user_id=1000,
                description="dnf5 remove xorg-x11-drv-ati",
                status="Ok",
                releasever="45",
                removed=({"name": "xorg-x11-drv-ati", "arch": "x86_64", "evr": "22.0.0-3.fc45"},),
            ),
        ]
        self._offline_status = OfflineStatus(is_pending=False, status="", details={})
        self._versionlocks = [
            VersionlockEntry(
                package_spec="kernel-core",
                mode="lock",
                raw_block="Package name: kernel-core\nevr = 6.18.0-1.fc45",
            )
        ]

        for seed in _SEED_PACKAGES:
            versions: list[PackageSummary] = self._versions_by_name.setdefault(seed.name, [])
            if seed.installed_evr:
                nevra = f"{seed.name}-{seed.installed_evr}.{seed.arch}"
                inst_summary = PackageSummary(
                    name=seed.name,
                    evr=seed.installed_evr,
                    arch=seed.arch,
                    nevra=nevra,
                    repo_id="@System",
                    from_repo_id=seed.from_repo_id or seed.repo_id,
                    is_installed=True,
                    install_size=seed.install_size,
                    download_size=0,
                    summary=seed.summary,
                    reason=seed.reason or "user",
                    group=seed.group,
                )
                self._summaries.append(inst_summary)
                versions.append(inst_summary)
                if seed.unneeded:
                    self._unneeded_nevras.add(nevra)

            if seed.available_evr:
                avail_nevra = f"{seed.name}-{seed.available_evr}.{seed.arch}"
                avail_summary = PackageSummary(
                    name=seed.name,
                    evr=seed.available_evr,
                    arch=seed.arch,
                    nevra=avail_nevra,
                    repo_id=seed.repo_id,
                    from_repo_id="",
                    is_installed=False,
                    install_size=seed.install_size,
                    download_size=seed.download_size,
                    summary=seed.summary,
                    reason="",
                    group=seed.group,
                )
                self._summaries.append(avail_summary)
                versions.append(avail_summary)

            for extra_evr, extra_repo, extra_size in seed.extra_versions:
                extra_summary = PackageSummary(
                    name=seed.name,
                    evr=extra_evr,
                    arch=seed.arch,
                    nevra=f"{seed.name}-{extra_evr}.{seed.arch}",
                    repo_id=extra_repo,
                    from_repo_id="",
                    is_installed=False,
                    install_size=extra_size,
                    download_size=max(1, extra_size // 3),
                    summary=seed.summary,
                    group=seed.group,
                )
                versions.append(extra_summary)

            active_evr = seed.installed_evr or seed.available_evr or "1.0-1.fc45"
            self._details_by_key[(seed.name, seed.arch)] = PackageDetail(
                name=seed.name,
                evr=active_evr,
                arch=seed.arch,
                nevra=f"{seed.name}-{active_evr}.{seed.arch}",
                repo_id=seed.repo_id,
                from_repo_id=seed.from_repo_id,
                is_installed=bool(seed.installed_evr),
                install_size=seed.install_size,
                download_size=seed.download_size,
                summary=seed.summary,
                reason=seed.reason,
                group=seed.group,
                description=seed.description,
                url=seed.url,
                license=seed.license,
                vendor=seed.vendor,
                sourcerpm=f"{seed.name}-{active_evr}.src.rpm",
                buildtime=1765000000,
                install_time=1765200000 if seed.installed_evr else 0,
                files=seed.files,
                changelogs=(
                    {
                        "timestamp": 1765000000,
                        "author": "Equipo Fedora <releng@fedoraproject.org>",
                        "text": f"- Actualización a {active_evr} para Fedora 45\n- Correcciones de estabilidad",
                    },
                    {
                        "timestamp": 1762000000,
                        "author": "Mantenedor Fedora <maint@fedoraproject.org>",
                        "text": "- Reconstrucción masiva Fedora 45",
                    },
                ),
                provides=seed.provides,
                requires=seed.requires,
                requires_pre=seed.requires_pre,
                conflicts=seed.conflicts,
                obsoletes=seed.obsoletes,
                recommends=seed.recommends,
                suggests=seed.suggests,
            )

        self._build_flatpak_dataset()

        unique_curated = len({(s.name, s.arch) for s in self._summaries})
        if self._scale_count > unique_curated:
            remaining = self._scale_count - unique_curated
            arches = ("noarch", "x86_64", "i686")
            repos = ("fedora", "updates", "rpmfusion-free")
            prefixes = ("lib", "python3-", "kf6-", "perl-", "texlive-", "golang-", "rust-")
            for i in range(remaining):
                prefix = prefixes[i % len(prefixes)]
                arch = arches[i % len(arches)]
                repo = repos[i % len(repos)]
                name = f"{prefix}paquete-sintetico-{i:05d}"
                is_inst = (i % 25) == 0
                evr = f"1.{(i % 9) + 1}.0-{1 + (i % 4)}.fc45"
                self._summaries.append(
                    PackageSummary(
                        name=name,
                        evr=evr,
                        arch=arch,
                        nevra=f"{name}-{evr}.{arch}",
                        repo_id="@System" if is_inst else repo,
                        from_repo_id=repo if is_inst else "",
                        is_installed=is_inst,
                        install_size=120_000 + (i % 500) * 4096,
                        download_size=40_000 + (i % 250) * 2048,
                        summary=f"Módulo sintético {i} para pruebas de escala en Fedora 45",
                        reason="user" if is_inst else "",
                    )
                )

    async def connect(self) -> None:
        if self._latency_s:
            await asyncio.sleep(self._latency_s)
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    async def list_packages(
        self,
        *,
        scope: str = "all",
        patterns: Sequence[str] = (),
        arches: Sequence[str] = (),
        repos: Sequence[str] = (),
        with_filenames: bool = False,
        with_provides: bool = False,
        whatprovides: Sequence[str] = (),
        whatrequires: Sequence[str] = (),
        on_chunk: Callable[[list[PackageSummary]], None] | None = None,
    ) -> list[PackageSummary]:
        if self._latency_s:
            await asyncio.sleep(self._latency_s)

        results: list[PackageSummary] = []
        pat_lowers = [p.lower().strip("*") for p in patterns if p]
        prov_lowers = [w.lower() for w in whatprovides if w]
        req_lowers = [w.lower() for w in whatrequires if w]

        for pkg in self._summaries:
            if scope == "installed" and not pkg.is_installed:
                continue
            if scope == "available" and pkg.is_installed:
                continue
            if arches and pkg.arch not in arches:
                continue
            if repos and pkg.repo_id not in repos and pkg.from_repo_id not in repos:
                continue

            detail = self._details_by_key.get((pkg.name, pkg.arch))
            if pat_lowers:
                matched = False
                for pat in pat_lowers:
                    if pat in pkg.name.lower():
                        matched = True
                        break
                    if with_filenames and detail and any(pat in f.lower() for f in detail.files):
                        matched = True
                        break
                    if with_provides and detail and any(pat in pr.lower() for pr in detail.provides):
                        matched = True
                        break
                if not matched:
                    continue

            if prov_lowers:
                if detail is None:
                    continue
                if not any(
                    any(prov in item.lower() for item in detail.provides) or prov == pkg.name.lower()
                    for prov in prov_lowers
                ):
                    continue

            if req_lowers:
                if detail is None:
                    continue
                all_deps = (*detail.requires, *detail.requires_pre, *detail.recommends)
                if not any(any(req in dep.lower() for dep in all_deps) for req in req_lowers):
                    continue

            results.append(pkg)

        if on_chunk is not None and results:
            chunk_size = 5000
            for start in range(0, len(results), chunk_size):
                on_chunk(results[start : start + chunk_size])
                await asyncio.sleep(0)

        return results

    async def get_package_detail(
        self,
        name: str,
        *,
        arch: str | None = None,
        evr: str | None = None,
    ) -> PackageDetail | None:
        if self._latency_s:
            await asyncio.sleep(self._latency_s)
        if arch and (name, arch) in self._details_by_key:
            return self._details_by_key[(name, arch)]
        for (pkg_name, _pkg_arch), detail in self._details_by_key.items():
            if pkg_name == name:
                return detail
        # Generar detalle al vuelo para paquetes sintéticos del modo escala
        for pkg in self._summaries:
            if pkg.name == name and (not arch or pkg.arch == arch):
                return PackageDetail(
                    name=pkg.name,
                    evr=pkg.evr,
                    arch=pkg.arch,
                    nevra=pkg.nevra,
                    repo_id=pkg.repo_id,
                    from_repo_id=pkg.from_repo_id,
                    is_installed=pkg.is_installed,
                    install_size=pkg.install_size,
                    download_size=pkg.download_size,
                    summary=pkg.summary,
                    reason=pkg.reason,
                    description=f"{pkg.summary}.\nPaquete sintético generado para validar el rendimiento de Paquetero.",
                    license="GPL-3.0-or-later",
                    url="https://fedoraproject.org/",
                    vendor="Fedora Project",
                    requires=("glibc >= 2.44",),
                    provides=(f"{pkg.name} = {pkg.evr}",),
                    files=(f"/usr/share/{pkg.name}/README.md",),
                )
        return None

    async def list_package_versions(self, name: str) -> list[PackageSummary]:
        versions = self._versions_by_name.get(name)
        if versions:
            return list(versions)
        return [pkg for pkg in self._summaries if pkg.name == name]

    async def list_reverse_dependencies(self, capabilities: Sequence[str]) -> list[PackageSummary]:
        needles = {cap.split()[0].lower() for cap in capabilities if cap.strip()}
        if not needles:
            return []
        matches: list[PackageSummary] = []
        seen: set[tuple[str, str]] = set()
        for (pkg_name, pkg_arch), detail in self._details_by_key.items():
            if (pkg_name, pkg_arch) in seen:
                continue
            dep_tokens = {
                dep.split()[0].lower()
                for dep in (*detail.requires, *detail.requires_pre, *detail.recommends)
            }
            if needles & dep_tokens:
                seen.add((pkg_name, pkg_arch))
                matches.append(
                    PackageSummary(
                        name=detail.name,
                        evr=detail.evr,
                        arch=detail.arch,
                        nevra=detail.nevra,
                        repo_id=detail.repo_id,
                        from_repo_id=detail.from_repo_id,
                        is_installed=detail.is_installed,
                        install_size=detail.install_size,
                        download_size=detail.download_size,
                        summary=detail.summary,
                    )
                )
        return matches

    async def list_repos(self, *, enable_disable: str = "all") -> list[RepoInfo]:
        if enable_disable == "enabled":
            return [r for r in self._repos if r.enabled]
        if enable_disable == "disabled":
            return [r for r in self._repos if not r.enabled]
        return list(self._repos)

    async def list_groups(self, *, scope: str = "all", with_hidden: bool = False) -> list[GroupInfo]:
        items = list(self._groups)
        if not with_hidden:
            items = [g for g in items if g.uservisible]
        if scope == "installed":
            return [g for g in items if g.installed]
        if scope == "available":
            return [g for g in items if not g.installed]
        return items

    async def list_environments(self, *, scope: str = "all") -> list[GroupInfo]:
        if scope == "installed":
            return [e for e in self._environments if e.installed]
        if scope == "available":
            return [e for e in self._environments if not e.installed]
        return list(self._environments)

    async def list_advisories(
        self,
        *,
        availability: str = "available",
        types: Sequence[str] = (),
        severities: Sequence[str] = (),
    ) -> list[AdvisoryInfo]:
        items = list(self._advisories)
        if types:
            t_set = {t.lower() for t in types}
            items = [a for a in items if a.type.lower() in t_set]
        if severities:
            s_set = {s.lower() for s in severities}
            items = [a for a in items if a.severity.lower() in s_set]
        return items

    async def list_history(self, *, limit: int = 100) -> list[HistoryTransaction]:
        return sorted(self._history, key=lambda t: t.id, reverse=True)[:limit]

    async def get_offline_status(self) -> OfflineStatus:
        return self._offline_status

    async def list_unneeded_nevras(self) -> set[str]:
        return set(self._unneeded_nevras)

    async def inspect_local_rpm(self, path: str) -> PackageSummary:
        return parse_rpm_filename(path)

    def _find_pkg(self, spec: str, *, installed: bool | None = None) -> PackageSummary | None:
        clean = spec.strip()
        target_name = clean
        target_arch = ""
        for suffix in (".x86_64", ".i686", ".noarch"):
            if clean.endswith(suffix):
                target_name = clean[: -len(suffix)]
                target_arch = suffix[1:]
                break

        candidates = [
            p
            for p in self._summaries
            if (p.nevra == clean or (p.name == target_name and (not target_arch or p.arch == target_arch)))
            and (installed is None or p.is_installed == installed)
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda p: (0 if p.arch == "x86_64" else 1, p.evr), reverse=False)
        return candidates[-1] if installed is False else candidates[0]

    @staticmethod
    def _to_tx_pkg_dict(pkg: PackageSummary, *, reason: str = "user") -> dict[str, Any]:
        return {
            "name": pkg.name,
            "epoch": pkg.epoch,
            "version": pkg.version,
            "release": pkg.release,
            "arch": pkg.arch,
            "repo_id": pkg.repo_id,
            "from_repo_id": pkg.from_repo_id,
            "package_size": pkg.download_size,
            "install_size": pkg.install_size,
            "evr": pkg.evr,
            "reason": reason,
        }

    async def resolve_transaction(
        self,
        *,
        install_specs: Sequence[str] = (),
        upgrade_specs: Sequence[str] = (),
        remove_specs: Sequence[str] = (),
        reinstall_specs: Sequence[str] = (),
        downgrade_specs: Sequence[str] = (),
        distro_sync_specs: Sequence[str] = (),
        allow_erasing: bool = False,
    ) -> ResolvedTransaction:
        if self._latency_s:
            await asyncio.sleep(self._latency_s)

        items: list[ResolvedItem] = []
        seen_keys: set[tuple[str, str, str]] = set()
        problems: list[str] = []

        def _add_item(action: str, reason: str, pkg: PackageSummary, extra_attrs: dict[str, Any] | None = None) -> None:
            k = (action, pkg.name, pkg.arch)
            if k in seen_keys:
                return
            seen_keys.add(k)
            items.append(
                ResolvedItem(
                    object_type="Package",
                    action=action,
                    reason=reason,
                    attrs=extra_attrs or {},
                    package=self._to_tx_pkg_dict(pkg, reason=reason),
                )
            )

        # 1. Instalar (incluye @grupos comps, .rpm locales y dependencias arrastradas)
        for spec in install_specs:
            if spec.startswith("@"):
                gid = spec[1:]
                grp = next((g for g in self._groups if g.groupid == gid), None)
                if grp is None:
                    problems.append(f"Comps group '{gid}' not found.")
                    continue
                items.append(
                    ResolvedItem(
                        object_type="Group",
                        action="Install",
                        reason="user",
                        attrs={},
                        package={"groupid": grp.groupid, "name": grp.name},
                    )
                )
                for pkg_name in grp.packages:
                    if self._find_pkg(pkg_name, installed=True) is None:
                        pkg = self._find_pkg(pkg_name, installed=False)
                        if pkg is not None:
                            _add_item("Install", "group", pkg)
                continue
            if spec.endswith(".rpm"):
                local_pkg = parse_rpm_filename(spec)
                _add_item("Install", "user", local_pkg, {"local_path": spec})
                continue
            pkg = self._find_pkg(spec, installed=False)
            if pkg is None:
                problems.append(f"Available package '{spec}' not found.")
                continue
            _add_item("Install", "user", pkg)
            if pkg.name == "wine-core":
                for dep_name, dep_arch in (("wine-core", "i686"), ("mesa-dri-drivers", "i686")):
                    dep = self._find_pkg(f"{dep_name}.{dep_arch}", installed=False)
                    if dep is not None and self._find_pkg(f"{dep_name}.{dep_arch}", installed=True) is None:
                        _add_item("Install", "dependency", dep)
            elif pkg.name == "vlc":
                dep = self._find_pkg("qt6-qtbase.x86_64", installed=False)
                if dep is not None and self._find_pkg("qt6-qtbase.x86_64", installed=True) is None:
                    _add_item("Install", "dependency", dep)

        # 2. Actualizar
        for spec in upgrade_specs:
            inst = self._find_pkg(spec, installed=True)
            avail = self._find_pkg(spec, installed=False)
            if inst is None or avail is None or compare_evr(avail.evr, inst.evr) <= 0:
                problems.append(f"No newer update available for '{spec}'.")
                continue
            _add_item("Upgrade", inst.reason or "user", avail, {"replaces": [inst.nevra]})

        # 3. Reinstalar
        for spec in reinstall_specs:
            inst = self._find_pkg(spec, installed=True)
            if inst is None:
                problems.append(f"Package '{spec}' is not installed for reinstall.")
                continue
            avail = self._find_pkg(spec, installed=False) or inst
            _add_item("Reinstall", inst.reason or "user", avail)

        # 4. Degradar (simula conflicto con curl cuando se degrada openssl-libs sin allow_erasing)
        for spec in downgrade_specs:
            inst = self._find_pkg(spec, installed=True)
            if inst is None:
                problems.append(f"Package '{spec}' is not installed for downgrade.")
                continue
            base_name = spec.split(".")[0]
            if base_name == "openssl-libs":
                if not allow_erasing:
                    problems.append(
                        "Conflict issue: curl requires openssl-libs >= 3.4; "
                        "enable --allowerasing to allow removing conflicting packages."
                    )
                    continue
                curl_inst = self._find_pkg("curl.x86_64", installed=True)
                if curl_inst is not None:
                    _add_item("Remove", "dependency", curl_inst)
            older = PackageSummary(
                name=inst.name,
                evr="3.2.0-1.fc45" if inst.name == "openssl-libs" else "1.0.0-1.fc45",
                arch=inst.arch,
                nevra=f"{inst.name}-3.2.0-1.fc45.{inst.arch}",
                repo_id="fedora",
                is_installed=False,
                install_size=inst.install_size,
                download_size=max(1, inst.install_size // 3),
                summary=inst.summary,
            )
            _add_item("Downgrade", inst.reason or "user", older, {"replaces": [inst.nevra]})

        # 5. Distro-sync
        for spec in distro_sync_specs:
            inst = self._find_pkg(spec, installed=True)
            avail = self._find_pkg(spec, installed=False) or inst
            if avail is None:
                problems.append(f"Package '{spec}' not found for distro-sync.")
                continue
            action = "Upgrade" if (inst and compare_evr(avail.evr, inst.evr) > 0) else "Reinstall"
            _add_item(action, inst.reason if inst else "user", avail)

        # 6. Quitar (cascada realista de dependencias inversas)
        cascade_map = {
            "kwin": ("plasma-desktop",),
            "qt6-qtbase": ("kwin", "plasma-desktop", "breeze", "python3-pyside6"),
        }
        for spec in remove_specs:
            if spec.startswith("@"):
                gid = spec[1:]
                grp = next((g for g in self._groups if g.groupid == gid), None)
                if grp is None:
                    problems.append(f"Comps group '{gid}' not found.")
                    continue
                items.append(
                    ResolvedItem(
                        object_type="Group",
                        action="Remove",
                        reason="user",
                        attrs={},
                        package={"groupid": grp.groupid, "name": grp.name},
                    )
                )
                for pkg_name in grp.packages:
                    inst_p = self._find_pkg(pkg_name, installed=True)
                    if inst_p is not None:
                        _add_item("Remove", "group", inst_p)
                continue
            inst = self._find_pkg(spec, installed=True)
            if inst is None:
                problems.append(f"Package '{spec}' is not installed.")
                continue
            _add_item("Remove", inst.reason or "user", inst)
            for dep_name in cascade_map.get(inst.name, ()):
                dep_inst = self._find_pkg(f"{dep_name}.x86_64", installed=True)
                if dep_inst is not None:
                    _add_item("Remove", "dependency", dep_inst)

        result_code = 2 if problems else 0
        resolved = ResolvedTransaction(
            result_code=result_code,
            items=tuple(items),
            problems=tuple({"spec": p} for p in problems),
            problem_strings=tuple(problems),
        )
        self._pending_resolved = resolved if result_code != 2 else None
        return resolved

    async def reset_goal(self) -> None:
        self._pending_resolved = None

    async def execute_transaction(
        self,
        *,
        comment: str = "",
        offline: bool = False,
        downloadonly: bool = False,
        on_progress: Callable[[TransactionProgressEvent], None] | None = None,
        on_gpg_key_request: Callable[[GpgKeyRequest], Awaitable[bool]] | None = None,
    ) -> bool:
        if self._pending_resolved is None or not self._pending_resolved.items:
            raise RuntimeError("No resolved transaction is ready to execute.")

        resolved = self._pending_resolved
        self._cancel_requested = False

        def _emit(ev: TransactionProgressEvent) -> None:
            if on_progress is not None:
                on_progress(ev)

        # Fase 1: Descarga (cancelable)
        download_items = [
            it for it in resolved.items if it.action in {"Install", "Upgrade", "Reinstall", "Downgrade"}
        ]
        self._in_download_phase = True
        try:
            total_dl = max(1, len(download_items))
            for idx, item in enumerate(download_items, start=1):
                if self._cancel_requested:
                    _emit(TransactionProgressEvent("cancelled", "Descarga cancelada por el usuario.", 0, "", False))
                    return False
                pkg_name = str(item.package.get("name", ""))
                pct = int(idx * 100 / total_dl)
                _emit(
                    TransactionProgressEvent(
                        "download",
                        f"Descargando {pkg_name} ({idx}/{total_dl})...",
                        pct,
                        pkg_name,
                        True,
                    )
                )
                await asyncio.sleep(self._latency_s or 0.01)
                if self._cancel_requested:
                    _emit(TransactionProgressEvent("cancelled", "Descarga cancelada por el usuario.", 0, "", False))
                    return False

            # Comprobación de clave GPG si algún paquete proviene de repo externo sin clave importada
            for item in download_items:
                repo_id = str(item.package.get("repo_id", ""))
                if (repo_id == "rpmfusion-free" or repo_id.startswith("copr:")) and repo_id not in self._imported_gpg_repos:
                    req = GpgKeyRequest(
                        key_id="RPMFUSION-F45-FREE" if repo_id == "rpmfusion-free" else "COPR-TIMLAU-KEY",
                        user_ids=(f"Repository signing key {repo_id} <security@rpmfusion.org>",),
                        fingerprint="9E4F 8B2A 11C0 7D5E 441A  F82B 9931 0A12 5C4E 8810",
                        url=f"https://keys.fedoraproject.org/{repo_id}.asc",
                        timestamp=1765000000,
                        repo_hint=repo_id,
                    )
                    confirmed = False
                    if on_gpg_key_request is not None:
                        confirmed = await on_gpg_key_request(req)
                    else:
                        self._gpg_event = asyncio.Event()
                        await self._gpg_event.wait()
                        confirmed = self._gpg_confirmed
                    if not confirmed:
                        _emit(
                            TransactionProgressEvent(
                                "error",
                                "GPG key import rejected by user.",
                                0,
                                repo_id,
                                False,
                            )
                        )
                        return False
                    self._imported_gpg_repos.add(repo_id)
        finally:
            self._in_download_phase = False

        if downloadonly or offline:
            if offline:
                self._offline_status = OfflineStatus(
                    is_pending=True,
                    status="ready",
                    details={
                        "system_releasever": "45",
                        "poweroff_after": False,
                        "items_count": len(resolved.items),
                        "comment": comment,
                    },
                )
            _emit(
                TransactionProgressEvent(
                    "complete",
                    "Offline transaction prepared for the next reboot."
                    if offline
                    else "Packages downloaded successfully.",
                    100,
                    "",
                    False,
                )
            )
            self._pending_resolved = None
            return True

        # Fases 2-4: Verificación, preparación y transacción RPM (no cancelables)
        _emit(TransactionProgressEvent("verify", "Verifying OpenPGP signatures and files...", 100, "", False))
        await asyncio.sleep(self._latency_s or 0.005)
        _emit(TransactionProgressEvent("prepare", "Preparing RPM transaction...", 100, "", False))
        await asyncio.sleep(self._latency_s or 0.005)

        total_items = max(1, len(resolved.items))
        for idx, item in enumerate(resolved.items, start=1):
            pkg_name = str(item.package.get("name", ""))
            pct = int(idx * 100 / total_items)
            _emit(
                TransactionProgressEvent(
                    "transaction",
                    f"{item.action}: {pkg_name} ({idx}/{total_items})",
                    pct,
                    pkg_name,
                    False,
                )
            )
            await asyncio.sleep(self._latency_s or 0.005)

        self._apply_resolved_to_state(resolved, comment=comment)
        self._pending_resolved = None
        _emit(TransactionProgressEvent("complete", "Transaction completed successfully.", 100, "", False))
        return True

    def _apply_resolved_to_state(self, resolved: ResolvedTransaction, *, comment: str = "") -> None:
        """Actualiza los resúmenes en memoria e historial tras completar una transacción mock."""
        hist_installed: list[dict[str, Any]] = []
        hist_upgraded: list[dict[str, Any]] = []
        hist_removed: list[dict[str, Any]] = []
        hist_downgraded: list[dict[str, Any]] = []
        for item in resolved.items:
            pkg = item.package
            if item.object_type == "Group":
                gid = str(pkg.get("groupid", ""))
                new_state = item.action == "Install"
                self._groups = [
                    replace(g, installed=new_state) if g.groupid == gid else g
                    for g in self._groups
                ]
                continue
            name = str(pkg.get("name", ""))
            arch = str(pkg.get("arch", ""))
            evr = str(pkg.get("evr", ""))
            if item.action == "Remove":
                self._summaries = [
                    s for s in self._summaries if not (s.name == name and s.arch == arch and s.is_installed)
                ]
                hist_removed.append({"name": name, "arch": arch, "evr": evr})
            elif item.action in {"Install", "Upgrade", "Downgrade", "Reinstall"}:
                if item.action == "Upgrade":
                    hist_upgraded.append({"name": name, "arch": arch, "evr": evr})
                elif item.action == "Downgrade":
                    hist_downgraded.append({"name": name, "arch": arch, "evr": evr})
                else:
                    hist_installed.append({"name": name, "arch": arch, "evr": evr})
                self._summaries = [
                    s for s in self._summaries if not (s.name == name and s.arch == arch and s.is_installed)
                ]
                new_inst = PackageSummary(
                    name=name,
                    evr=evr,
                    arch=arch,
                    nevra=f"{name}-{evr}.{arch}",
                    repo_id="@System",
                    from_repo_id=str(pkg.get("repo_id", "fedora")),
                    is_installed=True,
                    install_size=int(pkg.get("install_size", 0) or 1024),
                    download_size=0,
                    summary=f"Paquete {name} ({evr})",
                    reason=item.reason or "user",
                )
                # Conservar el resumen original si existía para preservar summary
                for existing in self._summaries:
                    if existing.name == name and existing.arch == arch:
                        new_inst = PackageSummary(
                            name=name,
                            evr=evr,
                            arch=arch,
                            nevra=f"{name}-{evr}.{arch}",
                            repo_id="@System",
                            from_repo_id=existing.repo_id,
                            is_installed=True,
                            install_size=existing.install_size,
                            download_size=0,
                            summary=existing.summary,
                            reason=item.reason or "user",
                            group=existing.group,
                        )
                        break
                self._summaries.append(new_inst)

        next_id = max((t.id for t in self._history), default=0) + 1
        now_ts = int(time.time())
        self._history.insert(
            0,
            HistoryTransaction(
                id=next_id,
                start=now_ts,
                end=now_ts + 2,
                user_id=1000,
                description=f"paquetero ({len(resolved.items)} elementos)",
                status="Ok",
                releasever="45",
                comment=comment,
                installed=tuple(hist_installed),
                upgraded=tuple(hist_upgraded),
                removed=tuple(hist_removed),
                downgraded=tuple(hist_downgraded),
            ),
        )

    async def cancel_transaction(self) -> tuple[bool, str]:
        if self._in_download_phase:
            self._cancel_requested = True
            return True, ""
        return False, "Cannot cancel after the RPM transaction has started."

    async def confirm_gpg_key(self, key_id: str, confirmed: bool) -> None:
        self._gpg_confirmed = bool(confirmed)
        if self._gpg_event is not None:
            self._gpg_event.set()

    async def set_repo_enabled(self, repo_id: str, enabled: bool) -> None:
        found = False
        updated: list[RepoInfo] = []
        for repo in self._repos:
            if repo.id == repo_id:
                updated.append(replace(repo, enabled=enabled))
                found = True
            else:
                updated.append(repo)
        if not found:
            raise ValueError(f"Unknown repository: {repo_id}")
        self._repos = updated

    async def clean_cache(self, cache_type: str = "metadata") -> tuple[bool, str]:
        if cache_type not in {"all", "packages", "metadata", "dbcache", "expire-cache"}:
            return False, f"Invalid cache type: {cache_type}"
        return True, ""

    async def refresh_repos(self) -> bool:
        return True

    async def list_copr_repos(self) -> list[CoprRepoEntry]:
        return list(self._copr_repos)

    async def copr_action(self, action: str, project: str, *, hub: str | None = None) -> tuple[bool, str]:
        if action not in {"enable", "disable", "remove"}:
            raise ValueError(f"Invalid COPR action: {action}")
        if "/" not in project:
            raise ValueError("COPR project must use owner/project format")
        owner, proj = project.split("/", 1)
        target_hub = hub or "copr.fedorainfracloud.org"
        repo_id = f"copr:{target_hub}:{owner}:{proj}"

        if action == "enable":
            self._copr_repos = [
                c for c in self._copr_repos if not (c.hub == target_hub and c.slug == project)
            ]
            self._copr_repos.append(CoprRepoEntry(hub=target_hub, owner=owner, project=proj, enabled=True))
            existing_ids = {r.id for r in self._repos}
            if repo_id in existing_ids:
                await self.set_repo_enabled(repo_id, True)
            else:
                self._repos.append(
                    RepoInfo(
                        id=repo_id,
                        name=f"Copr repo for {proj} owned by {owner}",
                        enabled=True,
                        baseurl=(f"https://download.copr.fedorainfracloud.org/results/{owner}/{proj}/fedora-45-x86_64/",),
                        gpgcheck=True,
                        is_copr=True,
                        priority=99,
                    )
                )
            return True, f"COPR repository {project} enabled."

        if action == "disable":
            self._copr_repos = [
                replace(c, enabled=False) if (c.hub == target_hub and c.slug == project) else c
                for c in self._copr_repos
            ]
            if any(r.id == repo_id for r in self._repos):
                await self.set_repo_enabled(repo_id, False)
            return True, f"COPR repository {project} disabled."

        # remove
        self._copr_repos = [
            c for c in self._copr_repos if not (c.hub == target_hub and c.slug == project)
        ]
        self._repos = [r for r in self._repos if r.id != repo_id]
        return True, f"COPR repository {project} removed."

    async def environment_action(self, action: str, env_id: str) -> tuple[bool, str]:
        if action not in {"install", "remove", "upgrade"}:
            raise ValueError(f"Invalid environment action: {action}")
        found = any(e.groupid == env_id for e in self._environments)
        if not found:
            return False, f"Environment '{env_id}' not found."
        if action in {"install", "remove"}:
            new_installed = action == "install"
            self._environments = [
                replace(e, installed=new_installed) if e.groupid == env_id else e
                for e in self._environments
            ]
        return True, f"Environment '{env_id}' ({action}) completed in simulation mode."

    async def history_action(self, action: str, tx_id: int, *, dry_run: bool = False) -> tuple[bool, str]:
        if action not in {"undo", "redo", "rollback"}:
            raise ValueError(f"Invalid history action: {action}")
        tx = next((t for t in self._history if t.id == tx_id), None)
        if tx is None:
            return False, f"Transaction #{tx_id} does not exist."
        if dry_run:
            lines = [
                f"Preview of 'dnf5 history {action} {tx_id}':",
                f"Original transaction: {tx.description}",
                f"  Installed: {len(tx.installed)} | Upgraded: {len(tx.upgraded)} | Removed: {len(tx.removed)}",
            ]
            return True, "\n".join(lines)

        next_id = max((t.id for t in self._history), default=0) + 1
        now_ts = int(time.time())
        self._history.insert(
            0,
            HistoryTransaction(
                id=next_id,
                start=now_ts,
                end=now_ts + 1,
                user_id=1000,
                description=f"dnf5 history {action} {tx_id}",
                status="Ok",
                releasever="45",
            ),
        )
        return True, f"History {action} #{tx_id} applied in simulation (new #{next_id})."

    async def offline_set_finish_action(self, action: str) -> tuple[bool, str]:
        if action not in {"reboot", "poweroff"}:
            return False, f"Invalid finish action: {action}"
        if not self._offline_status.is_pending:
            return False, "No offline transaction is pending."
        new_details = dict(self._offline_status.details)
        new_details["poweroff_after"] = action == "poweroff"
        self._offline_status = OfflineStatus(
            is_pending=True,
            status=self._offline_status.status or "ready",
            details=new_details,
        )
        return True, f"Post-reboot finish action set to '{action}'."

    async def offline_cancel(self) -> tuple[bool, str]:
        if not self._offline_status.is_pending:
            return True, "No offline transaction was pending."
        self._offline_status = OfflineStatus(is_pending=False, status="cancelled", details={})
        return True, "Offline transaction canceled (downloaded packages kept)."

    async def offline_clean(self) -> tuple[bool, str]:
        self._offline_status = OfflineStatus(is_pending=False, status="", details={})
        return True, "Offline transaction data and packages cleaned."

    async def list_versionlocks(self) -> list[VersionlockEntry]:
        return list(self._versionlocks)

    async def versionlock_action(self, action: str, specs: Sequence[str] = ()) -> tuple[bool, str]:
        if action not in {"add", "exclude", "delete", "clear"}:
            raise ValueError(f"Invalid versionlock action: {action}")
        if action == "clear":
            self._versionlocks.clear()
            return True, "All versionlock rules removed."
        if not specs:
            return False, "Specify at least one package."
        if action in {"add", "exclude"}:
            mode = "exclude" if action == "exclude" else "lock"
            for spec in specs:
                clean = spec.strip()
                if not clean:
                    continue
                self._versionlocks = [v for v in self._versionlocks if v.package_spec != clean]
                self._versionlocks.append(
                    VersionlockEntry(
                        package_spec=clean,
                        mode=mode,
                        raw_block=f"Package name: {clean}",
                    )
                )
            return True, f"Versionlock rule ({mode}) added for {', '.join(specs)}."
        # delete
        targets = {s.strip() for s in specs}
        self._versionlocks = [v for v in self._versionlocks if v.package_spec not in targets]
        return True, f"Rule removed for {', '.join(specs)}."

    async def mark_install_reason(self, reason: str, pkg_specs: Sequence[str]) -> tuple[bool, str]:
        if reason not in {"user", "dependency", "weak", "group"}:
            raise ValueError(f"Invalid reason: {reason}")
        target_names = {spec.split(".")[0] for spec in pkg_specs}
        changed = 0
        updated: list[PackageSummary] = []
        for s in self._summaries:
            if s.is_installed and s.name in target_names:
                updated.append(replace(s, reason=reason))
                changed += 1
            else:
                updated.append(s)
        self._summaries = updated
        if changed == 0:
            return False, "No matching installed packages found."
        return True, f"Reason updated to '{reason}' on {changed} package(s)."

    # --- Soporte Flatpak simulado ---

    def _build_flatpak_dataset(self) -> None:
        self._flatpak_remotes = [
            FlatpakRemoteInfo(
                name="flathub",
                title="Flathub",
                url="https://dl.flathub.org/repo/",
                scope=str(FlatpakScope.SYSTEM),
                enabled=True,
                priority=1,
                options=("system",),
            ),
            FlatpakRemoteInfo(
                name="fedora",
                title="Fedora Flatpaks",
                url="oci+https://registry.fedoraproject.org",
                scope=str(FlatpakScope.SYSTEM),
                enabled=True,
                priority=1,
                options=("system", "oci"),
                is_oci=True,
            ),
            FlatpakRemoteInfo(
                name="flathub-beta",
                title="Flathub Beta",
                url="https://flathub.org/beta-repo/",
                scope=str(FlatpakScope.USER),
                enabled=False,
                priority=1,
                options=("user", "disabled"),
            ),
        ]

        @dataclass(frozen=True)
        class _FpSeed:
            name: str
            app_id: str
            summary: str
            description: str
            remote: str
            scope: str
            branch: str
            installed_ver: str | None
            available_ver: str | None
            runtime: str
            sdk: str
            license_str: str
            install_size: int
            download_size: int
            is_runtime: bool = False
            permissions: tuple[tuple[str, tuple[str, ...]], ...] = ()

        seeds = (
            _FpSeed(
                name="Blender",
                app_id="org.blender.Blender",
                summary="Suite de creación 3D libre y de código abierto",
                description="Modelado 3D, esculpido, animación, simulación, renderizado Cycles/EEVEE y edición de vídeo.",
                remote="flathub",
                scope="system",
                branch="stable",
                installed_ver="5.2.0",
                available_ver="5.3.0",
                runtime="org.freedesktop.Platform/x86_64/25.08",
                sdk="org.freedesktop.Sdk/x86_64/25.08",
                license_str="GPL-3.0-or-later",
                install_size=1_250_000_000,
                download_size=412_000_000,
                permissions=(
                    ("shared", ("ipc", "network")),
                    ("sockets", ("fallback-x11", "pulseaudio", "wayland")),
                    ("devices", ("dri",)),
                    ("filesystems", ("host",)),
                ),
            ),
            _FpSeed(
                name="Bitwarden",
                app_id="com.bitwarden.desktop",
                summary="Gestor de contraseñas seguro y multiplataforma",
                description="Almacena de forma cifrada contraseñas, claves de paso y notas seguras sincronizadas.",
                remote="flathub",
                scope="system",
                branch="stable",
                installed_ver="2026.11.1",
                available_ver="2026.11.1",
                runtime="org.freedesktop.Platform/x86_64/25.08",
                sdk="org.freedesktop.Sdk/x86_64/25.08",
                license_str="GPL-3.0-only",
                install_size=556_900_000,
                download_size=148_000_000,
                permissions=(
                    ("shared", ("network", "ipc")),
                    ("sockets", ("x11", "wayland", "pulseaudio")),
                    ("devices", ("dri",)),
                ),
            ),
            _FpSeed(
                name="Obsidian",
                app_id="md.obsidian.Obsidian",
                summary="Base de conocimiento en Markdown y notas enlazadas",
                description="Organiza notas locales en Markdown con grafo de enlaces, complementos y vistas canvas.",
                remote="flathub",
                scope="user",
                branch="stable",
                installed_ver="1.8.9",
                available_ver="1.8.9",
                runtime="org.freedesktop.Platform/x86_64/25.08",
                sdk="org.freedesktop.Sdk/x86_64/25.08",
                license_str="LicenseRef-proprietary",
                install_size=420_000_000,
                download_size=135_000_000,
                permissions=(
                    ("shared", ("network", "ipc")),
                    ("sockets", ("x11", "wayland")),
                    ("filesystems", ("home",)),
                ),
            ),
            _FpSeed(
                name="OBS Studio",
                app_id="com.obsproject.Studio",
                summary="Grabación de pantalla y transmisión en vivo",
                description="Captura vídeo de alta calidad con escenas, mezclador de audio y aceleración por GPU.",
                remote="flathub",
                scope="system",
                branch="stable",
                installed_ver=None,
                available_ver="31.0.2",
                runtime="org.kde.Platform/x86_64/6.9",
                sdk="org.kde.Sdk/x86_64/6.9",
                license_str="GPL-2.0-or-later",
                install_size=395_000_000,
                download_size=128_000_000,
                permissions=(
                    ("shared", ("network", "ipc")),
                    ("sockets", ("x11", "wayland", "pulseaudio")),
                    ("devices", ("all",)),
                    ("filesystems", ("xdg-videos",)),
                ),
            ),
            _FpSeed(
                name="Inkscape",
                app_id="org.inkscape.Inkscape",
                summary="Editor profesional de gráficos vectoriales SVG",
                description="Ilustración vectorial con curvas Bézier, texto, filtros SVG y exportación precisa.",
                remote="flathub",
                scope="system",
                branch="stable",
                installed_ver=None,
                available_ver="1.4.0",
                runtime="org.freedesktop.Platform/x86_64/25.08",
                sdk="org.freedesktop.Sdk/x86_64/25.08",
                license_str="GPL-2.0-or-later",
                install_size=310_000_000,
                download_size=98_000_000,
                permissions=(
                    ("shared", ("ipc",)),
                    ("sockets", ("x11", "wayland")),
                    ("filesystems", ("xdg-documents", "xdg-pictures")),
                ),
            ),
            _FpSeed(
                name="Audacity",
                app_id="org.audacityteam.Audacity",
                summary="Editor y grabador multipista de audio digital",
                description="Edición de ondas de audio, efectos LADSPA/VST3 y exportación en FLAC, MP3 y Ogg.",
                remote="fedora",
                scope="system",
                branch="stable",
                installed_ver="3.7.8",
                available_ver="3.7.9",
                runtime="org.freedesktop.Platform/x86_64/25.08",
                sdk="org.freedesktop.Sdk/x86_64/25.08",
                license_str="GPL-3.0-or-later",
                install_size=76_000_000,
                download_size=26_400_000,
                permissions=(
                    ("shared", ("ipc",)),
                    ("sockets", ("fallback-x11", "wayland", "pulseaudio")),
                    ("filesystems", ("xdg-music",)),
                ),
            ),
            _FpSeed(
                name="Spotify",
                app_id="com.spotify.Client",
                summary="Reproductor de música y pódcast en streaming",
                description="Cliente oficial de escritorio para reproducir catálogos de música y listas locales.",
                remote="flathub",
                scope="system",
                branch="stable",
                installed_ver=None,
                available_ver="1.2.56",
                runtime="org.freedesktop.Platform/x86_64/25.08",
                sdk="org.freedesktop.Sdk/x86_64/25.08",
                license_str="LicenseRef-proprietary",
                install_size=360_000_000,
                download_size=118_000_000,
                permissions=(
                    ("shared", ("network", "ipc")),
                    ("sockets", ("x11", "wayland", "pulseaudio")),
                    ("filesystems", ("xdg-music:ro",)),
                ),
            ),
            _FpSeed(
                name="Freedesktop Platform",
                app_id="org.freedesktop.Platform",
                summary="Entorno de ejecución compartido Freedesktop 25.08",
                description="Runtime base con bibliotecas GLib, Mesa, Wayland, GTK y códecs multimedia.",
                remote="flathub",
                scope="system",
                branch="25.08",
                installed_ver="25.08.3",
                available_ver="25.08.3",
                runtime="",
                sdk="org.freedesktop.Sdk/x86_64/25.08",
                license_str="MIT",
                install_size=740_000_000,
                download_size=210_000_000,
                is_runtime=True,
                permissions=(),
            ),
            _FpSeed(
                name="KDE Application Platform",
                app_id="org.kde.Platform",
                summary="Entorno de ejecución compartido KDE Frameworks y Qt 6",
                description="Runtime compartido para aplicaciones Qt 6 y KDE Frameworks sobre Flatpak.",
                remote="flathub",
                scope="system",
                branch="6.9",
                installed_ver="6.9",
                available_ver="6.9",
                runtime="",
                sdk="org.kde.Sdk/x86_64/6.9",
                license_str="LGPL-2.1-or-later",
                install_size=920_000_000,
                download_size=280_000_000,
                is_runtime=True,
                permissions=(),
            ),
        )

        self._flatpak_summaries.clear()
        self._flatpak_details_by_key.clear()

        for seed in seeds:
            ref_prefix = "runtime" if seed.is_runtime else "app"
            ref = f"{ref_prefix}/{seed.app_id}/x86_64/{seed.branch}"
            if seed.installed_ver:
                has_up = bool(seed.available_ver and compare_evr(seed.available_ver, seed.installed_ver) > 0)
                self._flatpak_summaries.append(
                    PackageSummary(
                        name=seed.name,
                        version=seed.installed_ver,
                        evr=seed.installed_ver,
                        arch="x86_64",
                        nevra=ref,
                        repo_id=seed.remote,
                        from_repo_id=seed.remote,
                        is_installed=True,
                        install_size=seed.install_size,
                        download_size=0,
                        summary=seed.summary,
                        reason="runtime" if seed.is_runtime else "user",
                        source=str(PackageSource.FLATPAK),
                        app_id=seed.app_id,
                        branch=seed.branch,
                        installation=seed.scope,
                        is_runtime=seed.is_runtime,
                        ref=ref,
                        runtime=seed.runtime,
                        has_update=has_up,
                    )
                )
            if seed.available_ver:
                has_up = bool(seed.installed_ver and compare_evr(seed.available_ver, seed.installed_ver) > 0)
                self._flatpak_summaries.append(
                    PackageSummary(
                        name=seed.name,
                        version=seed.available_ver,
                        evr=seed.available_ver,
                        arch="x86_64",
                        nevra=ref,
                        repo_id=seed.remote,
                        from_repo_id="",
                        is_installed=False,
                        install_size=seed.install_size,
                        download_size=seed.download_size,
                        summary=seed.summary,
                        reason="runtime" if seed.is_runtime else "user",
                        source=str(PackageSource.FLATPAK),
                        app_id=seed.app_id,
                        branch=seed.branch,
                        installation=seed.scope,
                        is_runtime=seed.is_runtime,
                        ref=ref,
                        runtime=seed.runtime,
                        has_update=has_up,
                    )
                )

            reqs: tuple[str, ...] = tuple(r for r in (seed.runtime, seed.sdk) if r)
            active_ver = seed.installed_ver or seed.available_ver or seed.branch
            perms_dict = {k: v for k, v in seed.permissions}
            self._flatpak_details_by_key[(seed.app_id, seed.branch, seed.remote, seed.scope)] = PackageDetail(
                name=seed.name,
                version=active_ver,
                evr=active_ver,
                arch="x86_64",
                nevra=ref,
                repo_id=seed.remote,
                from_repo_id=seed.remote if seed.installed_ver else "",
                is_installed=bool(seed.installed_ver),
                install_size=seed.install_size,
                download_size=seed.download_size,
                summary=seed.summary,
                reason="runtime" if seed.is_runtime else "user",
                description=seed.description,
                license=seed.license_str,
                requires=reqs,
                source=str(PackageSource.FLATPAK),
                app_id=seed.app_id,
                branch=seed.branch,
                installation=seed.scope,
                is_runtime=seed.is_runtime,
                ref=ref,
                runtime=seed.runtime,
                sdk=seed.sdk,
                commit="3e510e35073011eaf3266b8eb7f88363df9e7630",
                parent_commit="f97247d9e87dca0bc28c6a01e51cd6425cf8b21c",
                collection="org.flathub.Stable" if seed.remote == "flathub" else "",
                permissions=perms_dict,
            )

    async def list_flatpak_packages(self) -> list[PackageSummary]:
        if self._latency_s:
            await asyncio.sleep(self._latency_s)
        enabled_remotes = {(r.name, r.scope) for r in self._flatpak_remotes if r.enabled}
        return [
            p
            for p in self._flatpak_summaries
            if p.is_installed or (p.repo_id, p.installation or str(FlatpakScope.SYSTEM)) in enabled_remotes
        ]

    async def get_flatpak_detail(
        self,
        app_id: str,
        *,
        arch: str = "",
        branch: str = "",
        remote: str = "",
        installation: str = "system",
        is_installed: bool = True,
    ) -> PackageDetail | None:
        if self._latency_s:
            await asyncio.sleep(self._latency_s)
        exact = self._flatpak_details_by_key.get((app_id, branch, remote, installation))
        if exact is not None:
            return exact
        for (aid, br, _rem, _sc), detail in self._flatpak_details_by_key.items():
            if aid == app_id and (not branch or br == branch):
                return detail
        return None

    async def list_flatpak_remotes(self) -> list[FlatpakRemoteInfo]:
        return list(self._flatpak_remotes)

    async def add_flatpak_remote(
        self,
        name: str,
        url: str,
        *,
        scope: str = "system",
    ) -> tuple[bool, str]:
        clean_name = name.strip()
        clean_url = url.strip()
        if not clean_name or not clean_url:
            return False, "Remote name and URL are required."
        norm_scope = str(FlatpakScope.USER) if scope == FlatpakScope.USER else str(FlatpakScope.SYSTEM)
        if any(r.name == clean_name and r.scope == norm_scope for r in self._flatpak_remotes):
            return True, f"Flatpak remote '{clean_name}' ({norm_scope}) already exists."
        self._flatpak_remotes.append(
            FlatpakRemoteInfo(
                name=clean_name,
                title=clean_name.capitalize(),
                url=clean_url,
                scope=norm_scope,
                enabled=True,
                priority=1,
                options=(norm_scope,),
            )
        )
        return True, f"Flatpak remote '{clean_name}' ({norm_scope}) added."

    async def set_flatpak_remote_enabled(
        self,
        name: str,
        enabled: bool,
        *,
        scope: str = "system",
    ) -> tuple[bool, str]:
        norm_scope = str(FlatpakScope.USER) if scope == FlatpakScope.USER else str(FlatpakScope.SYSTEM)
        found = False
        updated: list[FlatpakRemoteInfo] = []
        for rem in self._flatpak_remotes:
            if rem.name == name and rem.scope == norm_scope:
                updated.append(replace(rem, enabled=enabled))
                found = True
            else:
                updated.append(rem)
        if not found:
            return False, f"Unknown Flatpak remote: {name} ({norm_scope})"
        self._flatpak_remotes = updated
        return True, f"Flatpak remote '{name}' {'enabled' if enabled else 'disabled'}."

    async def remove_flatpak_remote(
        self,
        name: str,
        *,
        scope: str = "system",
    ) -> tuple[bool, str]:
        norm_scope = str(FlatpakScope.USER) if scope == FlatpakScope.USER else str(FlatpakScope.SYSTEM)
        before = len(self._flatpak_remotes)
        self._flatpak_remotes = [
            r for r in self._flatpak_remotes if not (r.name == name and r.scope == norm_scope)
        ]
        if len(self._flatpak_remotes) == before:
            return False, f"Unknown Flatpak remote: {name} ({norm_scope})"
        return True, f"Flatpak remote '{name}' ({norm_scope}) removed."

    async def inspect_local_flatpak(self, path: str) -> PackageSummary:
        return FlatpakCliAdapter.inspect_local_file(path)

    async def execute_flatpak_changes(
        self,
        changes: Sequence[QueuedChange],
        *,
        default_scope: str = "system",
        on_progress: Callable[[TransactionProgressEvent], None] | None = None,
    ) -> tuple[bool, str]:
        if not changes:
            return True, ""
        self._flatpak_cancel_requested = False

        def _emit(event: TransactionProgressEvent) -> None:
            if on_progress is not None:
                on_progress(event)

        total = len(changes)
        for idx, ch in enumerate(changes, start=1):
            if self._flatpak_cancel_requested:
                _emit(TransactionProgressEvent("cancelled", "Flatpak operation canceled.", 0, "", False))
                return False, "Flatpak operation canceled by user."

            pct = int(idx * 100 / max(1, total))
            label = ch.app_id or ch.name
            _emit(
                TransactionProgressEvent(
                    "transaction",
                    f"Flatpak {ch.action.value}: {label} ({idx}/{total}) {pct}%",
                    pct,
                    label,
                    True,
                )
            )
            await asyncio.sleep(self._latency_s or 0.01)
            if self._flatpak_cancel_requested:
                _emit(TransactionProgressEvent("cancelled", "Flatpak operation canceled.", 0, "", False))
                return False, "Flatpak operation canceled by user."

            scope = ch.installation or default_scope or str(FlatpakScope.SYSTEM)
            target_id = ch.app_id or ch.name
            if ch.action == PendingAction.REMOVE:
                self._flatpak_summaries = [
                    p
                    for p in self._flatpak_summaries
                    if not (
                        p.is_installed
                        and (p.app_id == target_id or p.name == target_id)
                        and (not ch.branch or p.branch == ch.branch)
                        and (not ch.installation or p.installation == ch.installation)
                    )
                ]
            elif ch.action in {PendingAction.INSTALL, PendingAction.UPGRADE, PendingAction.REINSTALL}:
                avail = next(
                    (
                        p
                        for p in self._flatpak_summaries
                        if not p.is_installed
                        and (p.app_id == target_id or p.name == target_id)
                        and (not ch.branch or p.branch == ch.branch)
                    ),
                    None,
                )
                self._flatpak_summaries = [
                    p
                    for p in self._flatpak_summaries
                    if not (
                        p.is_installed
                        and (p.app_id == target_id or p.name == target_id)
                        and (not ch.branch or p.branch == ch.branch)
                    )
                ]
                if avail is not None:
                    self._flatpak_summaries.append(
                        replace(
                            avail,
                            is_installed=True,
                            from_repo_id=avail.repo_id,
                            installation=scope,
                            download_size=0,
                            has_update=False,
                        )
                    )
                    # Also clear has_update on avail
                    self._flatpak_summaries = [
                        replace(p, has_update=False) if p is avail else p
                        for p in self._flatpak_summaries
                    ]
                    old_detail = self._flatpak_details_by_key.get((avail.app_id, avail.branch, avail.repo_id, avail.installation))
                    if old_detail is not None:
                        self._flatpak_details_by_key[(avail.app_id, avail.branch, avail.repo_id, scope)] = replace(
                            old_detail,
                            is_installed=True,
                            installation=scope,
                            evr=avail.evr,
                            version=avail.version,
                        )
            elif ch.action == PendingAction.INSTALL_LOCAL_FLATPAK:
                local_pkg = FlatpakCliAdapter.inspect_local_file(ch.local_path or ch.spec)
                self._flatpak_summaries = [
                    p
                    for p in self._flatpak_summaries
                    if not (p.is_installed and p.app_id == local_pkg.app_id)
                ]
                self._flatpak_summaries.append(
                    replace(
                        local_pkg,
                        is_installed=True,
                        installation=scope,
                        from_repo_id=local_pkg.repo_id,
                    )
                )
                self._flatpak_details_by_key[(local_pkg.app_id, local_pkg.branch, local_pkg.repo_id, scope)] = PackageDetail(
                    name=local_pkg.name,
                    version=local_pkg.evr,
                    evr=local_pkg.evr,
                    arch=local_pkg.arch,
                    nevra=local_pkg.nevra,
                    repo_id=local_pkg.repo_id,
                    from_repo_id=local_pkg.repo_id,
                    is_installed=True,
                    install_size=local_pkg.install_size,
                    summary=local_pkg.summary,
                    description=local_pkg.summary,
                    source=str(PackageSource.FLATPAK),
                    app_id=local_pkg.app_id,
                    branch=local_pkg.branch,
                    installation=scope,
                    ref=local_pkg.ref,
                )

        return True, "Flatpak operations completed successfully."

    async def cancel_flatpak_transaction(self) -> tuple[bool, str]:
        self._flatpak_cancel_requested = True
        return True, "Flatpak operation cancellation requested."

    async def refresh_session(self) -> None:
        self._refresh_count += 1
        self._connected = True

    async def request_system_reboot(self) -> tuple[bool, str]:
        self._reboot_requested = True
        return True, "System reboot requested (simulation mode)."

    async def notify_offline_scheduled(self, title: str, body: str) -> bool:
        self._sent_notifications.append((title, body))
        return True
