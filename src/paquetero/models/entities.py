"""Entidades de dominio inmutables para Paquetero."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

try:
    import rpm as _rpm  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - fallback puro Python
    _rpm = None


def _as_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def _as_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "sí", "si", "enabled"}
    return bool(value)


def _as_str_tuple(value: Any) -> tuple[str, ...]:
    if not value:
        return ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value)
    return (str(value),)


def _build_evr(raw: Mapping[str, Any]) -> str:
    evr = _as_str(raw.get("evr"))
    if evr:
        return evr
    epoch = _as_str(raw.get("epoch"))
    version = _as_str(raw.get("version"))
    release = _as_str(raw.get("release"))
    vr = f"{version}-{release}" if release else version
    if epoch and epoch != "0" and vr:
        return f"{epoch}:{vr}"
    return vr


def _build_nevra(raw: Mapping[str, Any]) -> str:
    nevra = _as_str(raw.get("nevra") or raw.get("full_nevra"))
    if nevra:
        return nevra
    name = _as_str(raw.get("name"))
    evr = _build_evr(raw)
    arch = _as_str(raw.get("arch"))
    if name and evr and arch:
        return f"{name}-{evr}.{arch}"
    return name


@dataclass(frozen=True, slots=True)
class FlatpakRemoteInfo:
    """Información de un repositorio remoto Flatpak configurado."""

    name: str
    title: str = ""
    url: str = ""
    scope: str = "system"  # system | user
    enabled: bool = True
    priority: int = 1
    options: tuple[str, ...] = ()
    is_oci: bool = False
    no_enumerate: bool = False

    @property
    def key(self) -> tuple[str, str]:
        return (self.name, self.scope)


@dataclass(frozen=True, slots=True)
class PackageSummary:
    """Representación ligera de un paquete RPM o Flatpak para tablas de >70.000 filas."""

    name: str
    epoch: str = "0"
    version: str = ""
    release: str = ""
    evr: str = ""
    arch: str = ""
    nevra: str = ""
    repo_id: str = ""
    from_repo_id: str = ""
    is_installed: bool = False
    install_size: int = 0
    download_size: int = 0
    summary: str = ""
    reason: str = ""
    group: str = ""
    source: str = "rpm"  # rpm | flatpak
    app_id: str = ""
    branch: str = ""
    installation: str = ""  # system | user
    is_runtime: bool = False
    ref: str = ""
    runtime: str = ""
    has_update: bool = False

    @classmethod
    def from_dbus_dict(cls, raw: Mapping[str, Any]) -> PackageSummary:
        """Construye un PackageSummary desde un diccionario D-Bus/JSON de dnf5daemon."""
        return cls(
            name=_as_str(raw.get("name")),
            epoch=_as_str(raw.get("epoch"), "0"),
            version=_as_str(raw.get("version")),
            release=_as_str(raw.get("release")),
            evr=_build_evr(raw),
            arch=_as_str(raw.get("arch")),
            nevra=_build_nevra(raw),
            repo_id=_as_str(raw.get("repo_id")),
            from_repo_id=_as_str(raw.get("from_repo_id")),
            is_installed=_as_bool(raw.get("is_installed")),
            install_size=_as_int(raw.get("install_size")),
            download_size=_as_int(raw.get("download_size")),
            summary=_as_str(raw.get("summary")),
            reason=_as_str(raw.get("reason")),
            group=_as_str(raw.get("group")),
        )


@dataclass(frozen=True, slots=True)
class PackageDetail:
    """Detalle completo de un paquete RPM cargado bajo demanda."""

    name: str
    epoch: str = "0"
    version: str = ""
    release: str = ""
    evr: str = ""
    arch: str = ""
    nevra: str = ""
    repo_id: str = ""
    from_repo_id: str = ""
    is_installed: bool = False
    install_size: int = 0
    download_size: int = 0
    summary: str = ""
    reason: str = ""
    group: str = ""
    description: str = ""
    url: str = ""
    license: str = ""
    vendor: str = ""
    sourcerpm: str = ""
    buildtime: int = 0
    install_time: int = 0
    files: tuple[str, ...] = ()
    changelogs: tuple[dict[str, Any], ...] = ()
    provides: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()
    requires_pre: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    obsoletes: tuple[str, ...] = ()
    recommends: tuple[str, ...] = ()
    suggests: tuple[str, ...] = ()
    enhances: tuple[str, ...] = ()
    supplements: tuple[str, ...] = ()
    source: str = "rpm"
    app_id: str = ""
    branch: str = ""
    installation: str = ""
    is_runtime: bool = False
    ref: str = ""
    runtime: str = ""
    sdk: str = ""
    commit: str = ""
    parent_commit: str = ""
    collection: str = ""
    permissions: dict[str, tuple[str, ...]] = field(default_factory=dict)
    raw_permissions: str = ""

    @classmethod
    def from_dbus_dict(cls, raw: Mapping[str, Any]) -> PackageDetail:
        """Construye un PackageDetail desde un diccionario D-Bus de dnf5daemon."""
        changelogs_raw = raw.get("changelogs") or ()
        changelogs: tuple[dict[str, Any], ...] = tuple(
            dict(entry) if isinstance(entry, Mapping) else {"text": str(entry)}
            for entry in changelogs_raw
        )
        return cls(
            name=_as_str(raw.get("name")),
            epoch=_as_str(raw.get("epoch"), "0"),
            version=_as_str(raw.get("version")),
            release=_as_str(raw.get("release")),
            evr=_build_evr(raw),
            arch=_as_str(raw.get("arch")),
            nevra=_build_nevra(raw),
            repo_id=_as_str(raw.get("repo_id")),
            from_repo_id=_as_str(raw.get("from_repo_id")),
            is_installed=_as_bool(raw.get("is_installed")),
            install_size=_as_int(raw.get("install_size")),
            download_size=_as_int(raw.get("download_size")),
            summary=_as_str(raw.get("summary")),
            reason=_as_str(raw.get("reason")),
            group=_as_str(raw.get("group")),
            description=_as_str(raw.get("description")),
            url=_as_str(raw.get("url")),
            license=_as_str(raw.get("license")),
            vendor=_as_str(raw.get("vendor")),
            sourcerpm=_as_str(raw.get("sourcerpm")),
            buildtime=_as_int(raw.get("buildtime")),
            install_time=_as_int(raw.get("install_time")),
            files=_as_str_tuple(raw.get("files")),
            changelogs=changelogs,
            provides=_as_str_tuple(raw.get("provides")),
            requires=_as_str_tuple(raw.get("requires")),
            requires_pre=_as_str_tuple(raw.get("requires_pre")),
            conflicts=_as_str_tuple(raw.get("conflicts")),
            obsoletes=_as_str_tuple(raw.get("obsoletes")),
            recommends=_as_str_tuple(raw.get("recommends")),
            suggests=_as_str_tuple(raw.get("suggests")),
            enhances=_as_str_tuple(raw.get("enhances")),
            supplements=_as_str_tuple(raw.get("supplements")),
        )


@dataclass(frozen=True, slots=True)
class RepoInfo:
    """Información de un repositorio RPM configurado."""

    id: str
    name: str = ""
    enabled: bool = False
    baseurl: tuple[str, ...] = ()
    metalink: str = ""
    mirrorlist: str = ""
    gpgcheck: bool = True
    repo_gpgcheck: bool = False
    priority: int = 99
    metadata_expire: str = ""
    is_copr: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dbus_dict(cls, raw: Mapping[str, Any]) -> RepoInfo:
        """Construye un RepoInfo desde la respuesta de org.rpm.dnf.v0.rpm.Repo.list."""
        repo_id = _as_str(raw.get("id") or raw.get("repo_id"))
        baseurl = _as_str_tuple(raw.get("baseurl"))
        metalink = _as_str(raw.get("metalink"))
        mirrorlist = _as_str(raw.get("mirrorlist"))
        is_copr = (
            "copr:" in repo_id.lower()
            or "copr.fedorainfracloud.org" in " ".join(baseurl).lower()
            or "copr.fedorainfracloud.org" in metalink.lower()
        )
        return cls(
            id=repo_id,
            name=_as_str(raw.get("name"), repo_id),
            enabled=_as_bool(raw.get("enabled"), False),
            baseurl=baseurl,
            metalink=metalink,
            mirrorlist=mirrorlist,
            gpgcheck=_as_bool(raw.get("gpgcheck"), True),
            repo_gpgcheck=_as_bool(raw.get("repo_gpgcheck"), False),
            priority=_as_int(raw.get("priority"), 99),
            metadata_expire=_as_str(raw.get("metadata_expire")),
            is_copr=is_copr,
            raw=dict(raw),
        )


@dataclass(frozen=True, slots=True)
class GroupInfo:
    """Grupo o entorno de paquetes (comps)."""

    groupid: str
    name: str = ""
    description: str = ""
    installed: bool = False
    uservisible: bool = True
    packages: tuple[str, ...] = ()
    is_environment: bool = False

    @classmethod
    def from_dbus_dict(cls, raw: Mapping[str, Any]) -> GroupInfo:
        """Construye un GroupInfo desde org.rpm.dnf.v0.comps.Group.list."""
        groupid = _as_str(raw.get("groupid") or raw.get("id"))
        name = _as_str(raw.get("translated_name") or raw.get("name"), groupid)
        description = _as_str(raw.get("translated_description") or raw.get("description"))
        pkgs_raw = raw.get("packages") or ()
        packages: list[str] = []
        for entry in pkgs_raw:
            if isinstance(entry, Mapping):
                pkg_name = _as_str(entry.get("name"))
                if pkg_name:
                    packages.append(pkg_name)
            else:
                packages.append(str(entry))
        return cls(
            groupid=groupid,
            name=name,
            description=description,
            installed=_as_bool(raw.get("installed"), False),
            uservisible=_as_bool(raw.get("uservisible"), True),
            packages=tuple(packages),
            is_environment=False,
        )


@dataclass(frozen=True, slots=True)
class AdvisoryInfo:
    """Aviso de seguridad, corrección o mejora (errata)."""

    advisoryid: str
    name: str = ""
    title: str = ""
    type: str = ""
    severity: str = ""
    status: str = ""
    vendor: str = ""
    description: str = ""
    buildtime: int = 0
    references: tuple[dict[str, Any], ...] = ()
    collections: tuple[dict[str, Any], ...] = ()

    @classmethod
    def from_dbus_dict(cls, raw: Mapping[str, Any]) -> AdvisoryInfo:
        """Construye un AdvisoryInfo desde org.rpm.dnf.v0.Advisory.list."""
        refs = tuple(
            dict(ref) if isinstance(ref, Mapping) else {"id": str(ref)}
            for ref in (raw.get("references") or ())
        )
        cols = tuple(
            dict(col) if isinstance(col, Mapping) else {"raw": col}
            for col in (raw.get("collections") or ())
        )
        name = _as_str(raw.get("name"))
        return cls(
            advisoryid=_as_str(raw.get("advisoryid"), name),
            name=name,
            title=_as_str(raw.get("title")),
            type=_as_str(raw.get("type")),
            severity=_as_str(raw.get("severity")),
            status=_as_str(raw.get("status")),
            vendor=_as_str(raw.get("vendor")),
            description=_as_str(raw.get("description")),
            buildtime=_as_int(raw.get("buildtime")),
            references=refs,
            collections=cols,
        )


@dataclass(frozen=True, slots=True)
class HistoryTransaction:
    """Registro de transacción histórica de dnf5."""

    id: int
    start: int = 0
    end: int = 0
    user_id: int = 0
    description: str = ""
    status: str = ""
    releasever: str = ""
    comment: str = ""
    installed: tuple[dict[str, Any], ...] = ()
    removed: tuple[dict[str, Any], ...] = ()
    upgraded: tuple[dict[str, Any], ...] = ()
    downgraded: tuple[dict[str, Any], ...] = ()

    @classmethod
    def from_dbus_dict(cls, raw: Mapping[str, Any]) -> HistoryTransaction:
        """Construye un HistoryTransaction desde org.rpm.dnf.v0.History.list."""
        def _pkg_tuple(key: str) -> tuple[dict[str, Any], ...]:
            items = raw.get(key) or ()
            return tuple(dict(item) for item in items if isinstance(item, Mapping))

        return cls(
            id=_as_int(raw.get("id")),
            start=_as_int(raw.get("start")),
            end=_as_int(raw.get("end")),
            user_id=_as_int(raw.get("user_id")),
            description=_as_str(raw.get("description")),
            status=_as_str(raw.get("status")),
            releasever=_as_str(raw.get("releasever")),
            comment=_as_str(raw.get("comment")),
            installed=_pkg_tuple("installed"),
            removed=_pkg_tuple("removed"),
            upgraded=_pkg_tuple("upgraded"),
            downgraded=_pkg_tuple("downgraded"),
        )


@dataclass(frozen=True, slots=True)
class OfflineStatus:
    """Estado de la transacción offline programada para el próximo reinicio."""

    is_pending: bool = False
    status: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dbus_tuple(cls, is_pending: bool, details: Mapping[str, Any]) -> OfflineStatus:
        """Construye un OfflineStatus desde org.rpm.dnf.v0.Offline.get_status."""
        details_dict = dict(details)
        return cls(
            is_pending=bool(is_pending),
            status=_as_str(details_dict.get("status")),
            details=details_dict,
        )


@dataclass(frozen=True, slots=True)
class ResolvedItem:
    """Elemento individual de una transacción resuelta por Goal.resolve."""

    object_type: str
    action: str
    reason: str
    attrs: dict[str, Any]
    package: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ResolvedTransaction:
    """Resultado completo de Goal.resolve antes de confirmar la ejecución."""

    result_code: int
    items: tuple[ResolvedItem, ...] = ()
    problems: tuple[dict[str, Any], ...] = ()
    problem_strings: tuple[str, ...] = ()


class PackageSource(StrEnum):
    """Origen del paquete en el catálogo unificado."""

    RPM = "rpm"
    FLATPAK = "flatpak"


class FlatpakScope(StrEnum):
    """Ámbito de instalación Flatpak."""

    SYSTEM = "system"
    USER = "user"


class PackageStatus(StrEnum):
    """Estado consolidado de un paquete (nombre + arquitectura) en el catálogo."""

    INSTALLED = "installed"
    AVAILABLE = "available"
    UPGRADABLE = "upgradable"


class PendingAction(StrEnum):
    """Acción marcada en la cola de cambios tipo Synaptic."""

    INSTALL = "install"
    UPGRADE = "upgrade"
    REMOVE = "remove"
    REINSTALL = "reinstall"
    DOWNGRADE = "downgrade"
    DISTRO_SYNC = "distro_sync"
    INSTALL_LOCAL_RPM = "install_local_rpm"
    INSTALL_LOCAL_FLATPAK = "install_local_flatpak"


@dataclass(frozen=True, slots=True)
class QueuedChange:
    """Elemento encolado pendiente de resolución y aplicación."""

    action: PendingAction
    name: str
    arch: str
    spec: str
    summary: str = ""
    local_path: str = ""
    source: str = "rpm"
    app_id: str = ""
    branch: str = ""
    remote: str = ""
    installation: str = ""
    entry_key: str = ""
    install_size: int = 0
    download_size: int = 0

    @property
    def key(self) -> tuple[str, str]:
        return (self.entry_key or self.local_path or self.name, self.arch)


@dataclass(frozen=True, slots=True)
class GpgKeyRequest:
    """Solicitud de importación de clave OpenPGP emitida por el backend."""

    key_id: str
    user_ids: tuple[str, ...]
    fingerprint: str
    url: str
    timestamp: int
    repo_hint: str = ""


@dataclass(frozen=True, slots=True)
class TransactionProgressEvent:
    """Evento unificado de progreso durante descarga, verificación y transacción RPM."""

    phase: str  # download | verify | prepare | transaction | script | complete | cancelled | error
    message: str
    percent: int = -1
    current_item: str = ""
    cancellable: bool = False


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    """Fila consolidada (name/key, arch) optimizada para la tabla virtualizada."""

    name: str
    arch: str
    installed_evr: str = ""
    available_evr: str = ""
    status: PackageStatus = PackageStatus.AVAILABLE
    repo_id: str = ""
    from_repo_id: str = ""
    install_size: int = 0
    download_size: int = 0
    summary: str = ""
    reason: str = ""
    group: str = ""
    nevra: str = ""
    is_unneeded: bool = False
    source: str = "rpm"
    app_id: str = ""
    branch: str = ""
    installation: str = ""
    is_runtime: bool = False
    ref: str = ""
    runtime: str = ""

    @property
    def is_flatpak(self) -> bool:
        """Indica si la entrada proviene de Flatpak."""
        return self.source == PackageSource.FLATPAK

    @property
    def key(self) -> tuple[str, str]:
        """Identificador único (nombre/clave Flatpak, arquitectura) para la tabla y cola."""
        if self.source == PackageSource.FLATPAK:
            scope = self.installation or FlatpakScope.SYSTEM
            remote = self.repo_id or self.from_repo_id
            ident = self.app_id or self.name
            return (f"flatpak:{scope}:{remote}:{ident}/{self.branch}", self.arch)
        return (self.name, self.arch)

    @property
    def display_size(self) -> int:
        """Tamaño relevante a mostrar (instalado si ya existe, sino descarga/instalación)."""
        return self.install_size or self.download_size


@dataclass(frozen=True, slots=True)
class FilterCriteria:
    """Criterios activos de filtrado y búsqueda en el catálogo."""

    status: str = "all"  # all | installed | available | upgradable | unneeded
    arch: str = "all"  # all | x86_64 | i686 | noarch
    repo_id: str = ""
    group_id: str = ""
    text: str = ""
    search_mode: str = "name_summary"  # name_summary | file | provides
    restricted_keys: frozenset[tuple[str, str]] | None = None
    source: str = "all"  # all | rpm | flatpak
    show_runtimes: bool = False


_EVR_SEGMENT_RE = re.compile(r"~|\^|[0-9]+|[A-Za-z]+")


def _split_evr(evr: str) -> tuple[str, str, str]:
    text = evr.strip()
    epoch = "0"
    if ":" in text:
        epoch_part, text = text.split(":", 1)
        epoch = epoch_part or "0"
    if "-" in text:
        version, release = text.rsplit("-", 1)
    else:
        version, release = text, ""
    return epoch, version, release


def _rpmvercmp_pure(a: str, b: str) -> int:
    if a == b:
        return 0
    segs_a = _EVR_SEGMENT_RE.findall(a)
    segs_b = _EVR_SEGMENT_RE.findall(b)
    for sa, sb in zip(segs_a, segs_b):
        if sa == sb:
            continue
        # '~' ordena antes que cualquier otro carácter (incluso fin de cadena)
        if sa == "~":
            return -1
        if sb == "~":
            return 1
        # '^' ordena después de fin de cadena pero antes de otros caracteres
        if sa == "^":
            return -1
        if sb == "^":
            return 1
        sa_num = sa.isdigit()
        sb_num = sb.isdigit()
        if sa_num != sb_num:
            return 1 if sa_num else -1
        if sa_num:
            ia, ib = int(sa), int(sb)
            if ia != ib:
                return 1 if ia > ib else -1
        else:
            if sa != sb:
                return 1 if sa > sb else -1
    if len(segs_a) == len(segs_b):
        return 0
    rem = segs_a[len(segs_b)] if len(segs_a) > len(segs_b) else segs_b[len(segs_a)]
    if rem == "~":
        return -1 if len(segs_a) > len(segs_b) else 1
    return 1 if len(segs_a) > len(segs_b) else -1


def compare_evr(evr_a: str, evr_b: str) -> int:
    """Compara dos cadenas EVR RPM devolviendo -1, 0 o 1."""
    if evr_a == evr_b:
        return 0
    ea, va, ra = _split_evr(evr_a)
    eb, vb, rb = _split_evr(evr_b)
    if _rpm is not None:
        return int(_rpm.labelCompare((ea, va, ra), (eb, vb, rb)))
    epoch_cmp = (int(ea) > int(eb)) - (int(ea) < int(eb)) if ea.isdigit() and eb.isdigit() else _rpmvercmp_pure(ea, eb)
    if epoch_cmp != 0:
        return epoch_cmp
    ver_cmp = _rpmvercmp_pure(va, vb)
    if ver_cmp != 0:
        return ver_cmp
    return _rpmvercmp_pure(ra, rb)


def aggregate_catalog_entries(
    packages: Sequence[PackageSummary],
    unneeded_nevras: set[str] | frozenset[str] | None = None,
) -> list[CatalogEntry]:
    """Agrupa PackageSummary RPM y Flatpak calculando estado instalado/actualizable."""
    unneeded = unneeded_nevras or frozenset()
    rpm_grouped: dict[tuple[str, str], list[PackageSummary | None]] = {}
    flatpak_grouped: dict[tuple[str, str, str, str, str], list[PackageSummary | None]] = {}
    # [best_installed, best_available]
    for pkg in packages:
        if pkg.source == PackageSource.FLATPAK:
            scope = pkg.installation or str(FlatpakScope.SYSTEM)
            remote = pkg.from_repo_id or pkg.repo_id
            ident = pkg.app_id or pkg.name
            fp_key = (scope, remote, ident, pkg.branch, pkg.arch)
            slot = flatpak_grouped.get(fp_key)
            if slot is None:
                slot = [None, None]
                flatpak_grouped[fp_key] = slot
            if pkg.is_installed:
                cur = slot[0]
                if cur is None or (pkg.has_update and not cur.has_update) or compare_evr(pkg.evr, cur.evr) > 0:
                    slot[0] = pkg
            else:
                cur = slot[1]
                if cur is None or (pkg.has_update and not cur.has_update) or compare_evr(pkg.evr, cur.evr) > 0:
                    slot[1] = pkg
            continue

        key = (pkg.name, pkg.arch)
        slot = rpm_grouped.get(key)
        if slot is None:
            slot = [None, None]
            rpm_grouped[key] = slot
        if pkg.is_installed:
            cur = slot[0]
            if cur is None or compare_evr(pkg.evr, cur.evr) > 0:
                slot[0] = pkg
        else:
            cur = slot[1]
            if cur is None or compare_evr(pkg.evr, cur.evr) > 0:
                slot[1] = pkg

    entries: list[CatalogEntry] = []
    for (name, arch), (inst, avail) in rpm_grouped.items():
        if inst is not None and avail is not None:
            is_up = compare_evr(avail.evr, inst.evr) > 0
            status = PackageStatus.UPGRADABLE if is_up else PackageStatus.INSTALLED
            repo_id = avail.repo_id or inst.from_repo_id or inst.repo_id
            from_repo_id = inst.from_repo_id or inst.repo_id
            entries.append(
                CatalogEntry(
                    name=name,
                    arch=arch,
                    installed_evr=inst.evr,
                    available_evr=avail.evr,
                    status=status,
                    repo_id=repo_id,
                    from_repo_id=from_repo_id,
                    install_size=avail.install_size if is_up else inst.install_size,
                    download_size=avail.download_size if is_up else 0,
                    summary=avail.summary or inst.summary,
                    reason=inst.reason,
                    group=inst.group or avail.group,
                    nevra=inst.nevra,
                    is_unneeded=inst.nevra in unneeded,
                )
            )
        elif inst is not None:
            entries.append(
                CatalogEntry(
                    name=name,
                    arch=arch,
                    installed_evr=inst.evr,
                    available_evr="",
                    status=PackageStatus.INSTALLED,
                    repo_id=inst.from_repo_id or inst.repo_id,
                    from_repo_id=inst.from_repo_id or inst.repo_id,
                    install_size=inst.install_size,
                    download_size=0,
                    summary=inst.summary,
                    reason=inst.reason,
                    group=inst.group,
                    nevra=inst.nevra,
                    is_unneeded=inst.nevra in unneeded,
                )
            )
        elif avail is not None:
            entries.append(
                CatalogEntry(
                    name=name,
                    arch=arch,
                    installed_evr="",
                    available_evr=avail.evr,
                    status=PackageStatus.AVAILABLE,
                    repo_id=avail.repo_id,
                    from_repo_id="",
                    install_size=avail.install_size,
                    download_size=avail.download_size,
                    summary=avail.summary,
                    reason="",
                    group=avail.group,
                    nevra=avail.nevra,
                    is_unneeded=False,
                )
            )

    for (scope, remote, ident, branch, arch), (inst, avail) in flatpak_grouped.items():
        primary = inst or avail
        if primary is None:
            continue
        is_runtime = bool((inst and inst.is_runtime) or (avail and avail.is_runtime))
        reason = "runtime" if is_runtime else "user"
        ref = (inst.ref if inst and inst.ref else "") or (avail.ref if avail and avail.ref else "")
        runtime = (inst.runtime if inst and inst.runtime else "") or (avail.runtime if avail and avail.runtime else "")
        name = (inst.name if inst and inst.name else "") or (avail.name if avail and avail.name else ident)
        summary = (avail.summary if avail and avail.summary else "") or (inst.summary if inst else "")

        if inst is not None and avail is not None:
            is_up = bool(
                avail.has_update
                or inst.has_update
                or (bool(avail.evr) and bool(inst.evr) and compare_evr(avail.evr, inst.evr) > 0)
            )
            status = PackageStatus.UPGRADABLE if is_up else PackageStatus.INSTALLED
            repo_id = avail.repo_id or inst.from_repo_id or inst.repo_id or remote
            from_repo_id = inst.from_repo_id or inst.repo_id or remote
            entries.append(
                CatalogEntry(
                    name=name,
                    arch=arch,
                    installed_evr=inst.evr,
                    available_evr=avail.evr,
                    status=status,
                    repo_id=repo_id,
                    from_repo_id=from_repo_id,
                    install_size=avail.install_size if (is_up and avail.install_size) else inst.install_size,
                    download_size=avail.download_size if is_up else 0,
                    summary=summary,
                    reason=reason,
                    group="",
                    nevra=ref or ident,
                    is_unneeded=False,
                    source=str(PackageSource.FLATPAK),
                    app_id=ident,
                    branch=branch,
                    installation=scope,
                    is_runtime=is_runtime,
                    ref=ref,
                    runtime=runtime,
                )
            )
        elif inst is not None:
            status = PackageStatus.UPGRADABLE if inst.has_update else PackageStatus.INSTALLED
            repo_id = inst.from_repo_id or inst.repo_id or remote
            entries.append(
                CatalogEntry(
                    name=name,
                    arch=arch,
                    installed_evr=inst.evr,
                    available_evr=inst.evr if inst.has_update else "",
                    status=status,
                    repo_id=repo_id,
                    from_repo_id=repo_id,
                    install_size=inst.install_size,
                    download_size=inst.download_size if inst.has_update else 0,
                    summary=summary,
                    reason=reason,
                    group="",
                    nevra=ref or ident,
                    is_unneeded=False,
                    source=str(PackageSource.FLATPAK),
                    app_id=ident,
                    branch=branch,
                    installation=scope,
                    is_runtime=is_runtime,
                    ref=ref,
                    runtime=runtime,
                )
            )
        elif avail is not None:
            entries.append(
                CatalogEntry(
                    name=name,
                    arch=arch,
                    installed_evr="",
                    available_evr=avail.evr,
                    status=PackageStatus.AVAILABLE,
                    repo_id=avail.repo_id or remote,
                    from_repo_id="",
                    install_size=avail.install_size,
                    download_size=avail.download_size,
                    summary=summary,
                    reason=reason,
                    group="",
                    nevra=ref or ident,
                    is_unneeded=False,
                    source=str(PackageSource.FLATPAK),
                    app_id=ident,
                    branch=branch,
                    installation=scope,
                    is_runtime=is_runtime,
                    ref=ref,
                    runtime=runtime,
                )
            )
    return entries
