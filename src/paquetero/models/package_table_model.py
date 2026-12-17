"""Virtualized QAbstractTableModel for 70,000+ RPM packages."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import IntEnum
from typing import Any

from PySide6 import QtCore, QtGui

from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import CatalogEntry, FilterCriteria, PackageStatus, PendingAction


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("PackageTableModel", text)


class ColumnId(IntEnum):
    """Columnas de la tabla de paquetes."""

    STATUS = 0
    NAME = 1
    SOURCE = 2
    INSTALLED_VERSION = 3
    AVAILABLE_VERSION = 4
    ARCH = 5
    REPO = 6
    SIZE = 7
    REASON = 8
    SUMMARY = 9


def format_size(num_bytes: int) -> str:
    """Formatea bytes en unidades legibles (B, KiB, MiB, GiB)."""
    if num_bytes <= 0:
        return "—"
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    value = float(num_bytes)
    for unit in units[:-1]:
        if value < 1024.0:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} {units[-1]}"


def translate_reason(reason: str) -> str:
    """Translate a dnf5 install reason into a readable label."""
    mapping = {
        "user": _tr("User"),
        "dependency": _tr("Dependency"),
        "weak dependency": _tr("Weak dep"),
        "weak": _tr("Weak dep"),
        "group": _tr("Group"),
        "external user": _tr("External"),
    }
    key = reason.strip().lower()
    if not key:
        return "—"
    return mapping.get(key, reason)


def translate_status(status: PackageStatus) -> str:
    """Translate the aggregated package status."""
    if status == PackageStatus.UPGRADABLE:
        return _tr("Upgradable")
    if status == PackageStatus.INSTALLED:
        return _tr("Installed")
    return _tr("Available")


class PackageTableModel(QtCore.QAbstractTableModel):
    """Modelo de alto rendimiento para filtrar, ordenar y mostrar >70.000 paquetes."""

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._entries: list[CatalogEntry] = []
        self._group_members: dict[str, frozenset[str]] = {}
        self._visible_indices: list[int] = []
        self._key_to_entry_idx: dict[tuple[str, str], int] = {}
        self._criteria = FilterCriteria()
        self._sort_column: int = int(ColumnId.NAME)
        self._sort_order = QtCore.Qt.SortOrder.AscendingOrder
        self._status_icons: dict[PackageStatus, QtGui.QIcon] = {}
        self._queue: ChangeQueueModel | None = None
        self._locked_names: frozenset[str] = frozenset()

    def set_locked_packages(self, names: Sequence[str] | set[str] | frozenset[str]) -> None:
        """Actualiza la lista de nombres bloqueados por versionlock para mostrar candado."""
        self._locked_names = frozenset(names)
        if self._visible_indices:
            top = self.index(0, int(ColumnId.NAME))
            bottom = self.index(len(self._visible_indices) - 1, int(ColumnId.NAME))
            self.dataChanged.emit(
                top,
                bottom,
                [QtCore.Qt.ItemDataRole.DisplayRole, QtCore.Qt.ItemDataRole.ToolTipRole],
            )

    def bind_queue(self, queue: ChangeQueueModel | None) -> None:
        """Vincula una cola de cambios para mostrar marcas estilo Synaptic en tiempo real."""
        if self._queue is not None:
            try:
                self._queue.queue_changed.disconnect(self._on_queue_changed)
            except RuntimeError:
                pass
        self._queue = queue
        if self._queue is not None:
            self._queue.queue_changed.connect(self._on_queue_changed)
        self._on_queue_changed()

    def _on_queue_changed(self) -> None:
        if self._visible_indices:
            top = self.index(0, int(ColumnId.STATUS))
            bottom = self.index(len(self._visible_indices) - 1, int(ColumnId.NAME))
            self.dataChanged.emit(
                top,
                bottom,
                [
                    QtCore.Qt.ItemDataRole.DisplayRole,
                    QtCore.Qt.ItemDataRole.ForegroundRole,
                    QtCore.Qt.ItemDataRole.FontRole,
                ],
            )

    @property
    def total_count(self) -> int:
        return len(self._entries)

    @property
    def visible_count(self) -> int:
        return len(self._visible_indices)

    @property
    def criteria(self) -> FilterCriteria:
        return self._criteria

    def all_entries(self) -> Sequence[CatalogEntry]:
        """Devuelve la colección completa actual."""
        return self._entries

    def invalidate_icon_cache(self) -> None:
        """Limpia la caché de iconos cuando cambia el tema de Plasma."""
        self._status_icons.clear()
        if self._visible_indices:
            top = self.index(0, int(ColumnId.STATUS))
            bottom = self.index(len(self._visible_indices) - 1, int(ColumnId.STATUS))
            self.dataChanged.emit(top, bottom, [QtCore.Qt.ItemDataRole.DecorationRole])

    def set_entries(
        self,
        entries: Sequence[CatalogEntry],
        group_members: Mapping[str, Sequence[str]] | None = None,
    ) -> None:
        """Reemplaza el catálogo maestro y aplica los filtros y el orden vigentes."""
        self.beginResetModel()
        self._entries = list(entries)
        self._group_members = {
            gid: frozenset(pkgs) for gid, pkgs in (group_members or {}).items()
        }
        self._key_to_entry_idx = {entry.key: idx for idx, entry in enumerate(self._entries)}
        self._rebuild_visible_indices()
        self.endResetModel()

    def set_filter(self, criteria: FilterCriteria) -> None:
        """Actualiza criterios de filtrado y recalcula filas visibles sin proxy."""
        if criteria == self._criteria:
            return
        self.beginResetModel()
        self._criteria = criteria
        self._rebuild_visible_indices()
        self.endResetModel()

    def entry_at(self, row: int) -> CatalogEntry | None:
        """Devuelve el CatalogEntry correspondiente a una fila visible."""
        if 0 <= row < len(self._visible_indices):
            return self._entries[self._visible_indices[row]]
        return None

    def row_for_key(self, name: str, arch: str | None = None) -> int:
        """Busca la fila visible para (name, arch) o la mejor coincidencia por nombre."""
        target_name = name.strip()
        if arch:
            idx = self._key_to_entry_idx.get((target_name, arch))
            if idx is not None:
                try:
                    return self._visible_indices.index(idx)
                except ValueError:
                    pass
        for row, entry_idx in enumerate(self._visible_indices):
            entry = self._entries[entry_idx]
            if (
                entry.key[0] == target_name
                or entry.name == target_name
                or (entry.app_id and entry.app_id == target_name)
            ):
                if not arch or entry.arch == arch:
                    return row
        return -1

    def rowCount(self, parent: QtCore.QModelIndex = QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._visible_indices)

    def columnCount(self, parent: QtCore.QModelIndex = QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(ColumnId)

    def headerData(
        self,
        section: int,
        orientation: QtCore.Qt.Orientation,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation != QtCore.Qt.Orientation.Horizontal or role != QtCore.Qt.ItemDataRole.DisplayRole:
            return None
        headers = {
            ColumnId.STATUS: _tr("Status"),
            ColumnId.NAME: _tr("Package"),
            ColumnId.SOURCE: _tr("Source"),
            ColumnId.INSTALLED_VERSION: _tr("Installed"),
            ColumnId.AVAILABLE_VERSION: _tr("Available"),
            ColumnId.ARCH: _tr("Arch"),
            ColumnId.REPO: _tr("Repository"),
            ColumnId.SIZE: _tr("Size"),
            ColumnId.REASON: _tr("Reason"),
            ColumnId.SUMMARY: _tr("Summary"),
        }
        return headers.get(ColumnId(section), "")

    def data(self, index: QtCore.QModelIndex, role: int = QtCore.Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._visible_indices):
            return None
        entry = self._entries[self._visible_indices[row]]
        col = index.column()

        if role == QtCore.Qt.ItemDataRole.UserRole:
            return entry

        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if col == ColumnId.STATUS:
                pending = self._queue.action_for(*entry.key) if self._queue else None
                if pending is not None:
                    badges = {
                        PendingAction.INSTALL: _tr("★ Install"),
                        PendingAction.UPGRADE: _tr("★ Upgrade"),
                        PendingAction.REMOVE: _tr("✕ Remove"),
                        PendingAction.REINSTALL: _tr("↻ Reinstall"),
                        PendingAction.DOWNGRADE: _tr("↓ Downgrade"),
                        PendingAction.DISTRO_SYNC: _tr("⇄ Distro-sync"),
                        PendingAction.INSTALL_LOCAL_FLATPAK: _tr("★ Install Flatpak"),
                    }
                    return badges.get(pending, translate_status(entry.status))
                return translate_status(entry.status)
            if col == ColumnId.NAME:
                if not entry.is_flatpak and entry.name in self._locked_names:
                    return f"🔒 {entry.name}"
                return entry.name
            if col == ColumnId.SOURCE:
                if entry.is_flatpak:
                    scope_label = _tr("user") if entry.installation == "user" else _tr("system")
                    return _tr("Flatpak ({})").format(scope_label)
                return "RPM"
            if col == ColumnId.INSTALLED_VERSION:
                return entry.installed_evr or "—"
            if col == ColumnId.AVAILABLE_VERSION:
                return entry.available_evr or "—"
            if col == ColumnId.ARCH:
                return entry.arch
            if col == ColumnId.REPO:
                return entry.repo_id or "—"
            if col == ColumnId.SIZE:
                return format_size(entry.display_size)
            if col == ColumnId.REASON:
                if entry.is_flatpak:
                    return _tr("Runtime") if entry.is_runtime else _tr("App")
                return translate_reason(entry.reason)
            if col == ColumnId.SUMMARY:
                return entry.summary
            return None

        if role == QtCore.Qt.ItemDataRole.DecorationRole and col == ColumnId.STATUS:
            return self._icon_for_status(entry.status)

        if role == QtCore.Qt.ItemDataRole.TextAlignmentRole:
            if col == ColumnId.SIZE:
                return int(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            return int(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)

        if role == QtCore.Qt.ItemDataRole.FontRole and col in (ColumnId.STATUS, ColumnId.NAME):
            pending = self._queue.action_for(*entry.key) if self._queue else None
            if pending is not None:
                font = QtGui.QFont()
                font.setBold(True)
                return font

        if role == QtCore.Qt.ItemDataRole.ForegroundRole:
            if col == ColumnId.SOURCE and entry.is_flatpak:
                return QtGui.QBrush(QtGui.QColor("#16a085"))
            if col == ColumnId.STATUS:
                pending = self._queue.action_for(*entry.key) if self._queue else None
                if pending is not None:
                    pending_colors = {
                        PendingAction.INSTALL: "#2980b9",
                        PendingAction.UPGRADE: "#d35400",
                        PendingAction.REMOVE: "#c0392b",
                        PendingAction.REINSTALL: "#8e44ad",
                        PendingAction.DOWNGRADE: "#8e44ad",
                        PendingAction.DISTRO_SYNC: "#16a085",
                        PendingAction.INSTALL_LOCAL_FLATPAK: "#16a085",
                    }
                    return QtGui.QBrush(QtGui.QColor(pending_colors.get(pending, "#2980b9")))
                if entry.status == PackageStatus.UPGRADABLE:
                    return QtGui.QBrush(QtGui.QColor("#e67e22"))
                if entry.status == PackageStatus.INSTALLED:
                    return QtGui.QBrush(QtGui.QColor("#27ae60"))

        if role == QtCore.Qt.ItemDataRole.ToolTipRole:
            if col == ColumnId.SUMMARY:
                return entry.summary
            if col == ColumnId.NAME:
                if entry.is_flatpak:
                    scope = entry.installation or "system"
                    return f"{entry.name} ({entry.app_id} · {entry.branch} · {scope})\n{entry.summary}"
                tip = f"{entry.name} ({entry.arch})\n{entry.summary}"
                if entry.name in self._locked_names:
                    tip = f"{tip}\n[{_tr('Locked by versionlock')}]"
                return tip
        return None

    def sort(
        self,
        column: int,
        order: QtCore.Qt.SortOrder = QtCore.Qt.SortOrder.AscendingOrder,
    ) -> None:
        self.layoutAboutToBeChanged.emit()
        self._sort_column = column
        self._sort_order = order
        self._sort_visible_indices()
        self.layoutChanged.emit()

    def _icon_for_status(self, status: PackageStatus) -> QtGui.QIcon:
        icon = self._status_icons.get(status)
        if icon is not None:
            return icon

        theme_candidates = {
            PackageStatus.UPGRADABLE: ("software-update-available", "view-refresh", "emblem-synchronizing"),
            PackageStatus.INSTALLED: ("emblem-default", "dialog-ok-apply", "package-x-generic"),
            PackageStatus.AVAILABLE: ("package-x-generic", "application-x-rpm", "list-add"),
        }
        chosen = QtGui.QIcon()
        for icon_name in theme_candidates[status]:
            candidate = QtGui.QIcon.fromTheme(icon_name)
            if not candidate.isNull():
                chosen = candidate
                break

        if chosen.isNull():
            # Fallback vectorial minimalista si no hay tema de iconos en offscreen
            pixmap = QtGui.QPixmap(16, 16)
            pixmap.fill(QtCore.Qt.GlobalColor.transparent)
            painter = QtGui.QPainter(pixmap)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            color_map = {
                PackageStatus.UPGRADABLE: QtGui.QColor("#e67e22"),
                PackageStatus.INSTALLED: QtGui.QColor("#27ae60"),
                PackageStatus.AVAILABLE: QtGui.QColor("#7f8c8d"),
            }
            painter.setBrush(color_map[status])
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.drawEllipse(3, 3, 10, 10)
            painter.end()
            chosen = QtGui.QIcon(pixmap)

        self._status_icons[status] = chosen
        return chosen

    def _rebuild_visible_indices(self) -> None:
        criteria = self._criteria
        status_filter = criteria.status
        arch_filter = criteria.arch
        repo_filter = criteria.repo_id
        source_filter = criteria.source
        show_runtimes = criteria.show_runtimes
        group_pkgs = self._group_members.get(criteria.group_id) if criteria.group_id else None
        restricted = criteria.restricted_keys
        needle = criteria.text.strip().lower() if criteria.search_mode == "name_summary" else ""

        fp_scope_filter = ""
        fp_remote_filter = ""
        if repo_filter.startswith("flatpak:"):
            parts = repo_filter.split(":", 2)
            if len(parts) == 3:
                fp_scope_filter, fp_remote_filter = parts[1], parts[2]
            else:
                fp_remote_filter = parts[1]

        entries = self._entries
        visible: list[int] = []
        for idx, entry in enumerate(entries):
            if source_filter == "rpm" and entry.is_flatpak:
                continue
            if source_filter == "flatpak" and not entry.is_flatpak:
                continue

            if not show_runtimes and entry.is_flatpak and entry.is_runtime:
                continue

            if status_filter == "installed" and entry.status not in (
                PackageStatus.INSTALLED,
                PackageStatus.UPGRADABLE,
            ):
                continue
            if status_filter == "available" and entry.status != PackageStatus.AVAILABLE:
                continue
            if status_filter == "upgradable" and entry.status != PackageStatus.UPGRADABLE:
                continue
            if status_filter == "unneeded" and not entry.is_unneeded:
                continue

            if arch_filter != "all" and entry.arch != arch_filter:
                continue

            if repo_filter:
                if repo_filter.startswith("flatpak:"):
                    if not entry.is_flatpak:
                        continue
                    if fp_scope_filter and (entry.installation or "system") != fp_scope_filter:
                        continue
                    if fp_remote_filter and entry.repo_id != fp_remote_filter and entry.from_repo_id != fp_remote_filter:
                        continue
                else:
                    if entry.is_flatpak:
                        continue
                    if entry.repo_id != repo_filter and entry.from_repo_id != repo_filter:
                        continue

            if group_pkgs is not None and (entry.is_flatpak or entry.name not in group_pkgs):
                continue

            if restricted is not None and entry.key not in restricted:
                continue

            if needle:
                if (
                    needle not in entry.name.lower()
                    and needle not in entry.summary.lower()
                    and needle not in entry.app_id.lower()
                ):
                    continue

            visible.append(idx)

        self._visible_indices = visible
        self._sort_visible_indices()

    def _sort_visible_indices(self) -> None:
        if not self._visible_indices:
            return
        entries = self._entries
        col = self._sort_column
        reverse = self._sort_order == QtCore.Qt.SortOrder.DescendingOrder

        if col == ColumnId.STATUS:
            order_rank = {
                PackageStatus.UPGRADABLE: 0,
                PackageStatus.INSTALLED: 1,
                PackageStatus.AVAILABLE: 2,
            }
            key_fn = lambda idx: (order_rank[entries[idx].status], entries[idx].name.lower())
        elif col == ColumnId.NAME:
            key_fn = lambda idx: (entries[idx].name.lower(), entries[idx].arch)
        elif col == ColumnId.SOURCE:
            key_fn = lambda idx: (entries[idx].source, entries[idx].installation, entries[idx].name.lower())
        elif col == ColumnId.INSTALLED_VERSION:
            key_fn = lambda idx: (entries[idx].installed_evr, entries[idx].name.lower())
        elif col == ColumnId.AVAILABLE_VERSION:
            key_fn = lambda idx: (entries[idx].available_evr, entries[idx].name.lower())
        elif col == ColumnId.ARCH:
            key_fn = lambda idx: (entries[idx].arch, entries[idx].name.lower())
        elif col == ColumnId.REPO:
            key_fn = lambda idx: (entries[idx].repo_id, entries[idx].name.lower())
        elif col == ColumnId.SIZE:
            key_fn = lambda idx: (entries[idx].display_size, entries[idx].name.lower())
        elif col == ColumnId.REASON:
            key_fn = lambda idx: (entries[idx].reason, entries[idx].name.lower())
        elif col == ColumnId.SUMMARY:
            key_fn = lambda idx: (entries[idx].summary.lower(), entries[idx].name.lower())
        else:
            key_fn = lambda idx: entries[idx].name.lower()

        self._visible_indices.sort(key=key_fn, reverse=reverse)
