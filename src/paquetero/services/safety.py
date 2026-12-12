"""Detección de paquetes críticos del sistema para advertencia reforzada."""

from __future__ import annotations

from paquetero.models.entities import ResolvedItem, ResolvedTransaction

CRITICAL_PACKAGE_NAMES: frozenset[str] = frozenset(
    {
        "kernel",
        "kernel-core",
        "kernel-modules",
        "kernel-modules-core",
        "kernel-modules-extra",
        "plasma-desktop",
        "plasma-workspace",
        "kwin",
        "kwin-wayland",
        "kwin-x11",
        "sddm",
        "systemd",
        "systemd-libs",
        "systemd-udev",
        "dnf5",
        "dnf5daemon-server",
        "rpm",
        "rpm-libs",
        "glibc",
        "dbus-broker",
    }
)

CRITICAL_PREFIXES: tuple[str, ...] = ("kernel-", "plasma-", "kwin", "systemd")


def is_critical_package(name: str) -> bool:
    """Devuelve True si el paquete es esencial para arranque, escritorio o gestor RPM."""
    clean = name.strip().lower()
    if clean in CRITICAL_PACKAGE_NAMES:
        return True
    return clean.startswith(CRITICAL_PREFIXES)


def detect_critical_removals(resolved: ResolvedTransaction) -> list[ResolvedItem]:
    """Devuelve los elementos de la transacción resuelta que eliminan paquetes críticos."""
    critical: list[ResolvedItem] = []
    for item in resolved.items:
        if item.action not in {"Remove", "Obsoleted"}:
            continue
        pkg_name = str(item.package.get("name", ""))
        if pkg_name and is_critical_package(pkg_name):
            critical.append(item)
    return critical
