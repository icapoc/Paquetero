"""Qt model for the Synaptic-style pending change queue."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

from PySide6 import QtCore, QtGui

from paquetero.models.entities import (
    CatalogEntry,
    FlatpakScope,
    PackageStatus,
    PendingAction,
    QueuedChange,
)


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("ChangeQueueModel", text)


def translate_pending_action(action: PendingAction) -> str:
    """Return a human-readable label for each queued action."""
    labels = {
        PendingAction.INSTALL: _tr("Install"),
        PendingAction.UPGRADE: _tr("Upgrade"),
        PendingAction.REMOVE: _tr("Remove"),
        PendingAction.REINSTALL: _tr("Reinstall"),
        PendingAction.DOWNGRADE: _tr("Downgrade"),
        PendingAction.DISTRO_SYNC: _tr("Distro-sync"),
        PendingAction.INSTALL_LOCAL_RPM: _tr("Install .rpm"),
        PendingAction.INSTALL_LOCAL_FLATPAK: _tr("Install Flatpak"),
    }
    return labels.get(action, str(action))


class ChangeQueueModel(QtCore.QAbstractTableModel):
    """Holds pending package/group changes with O(1) lookup by key."""

    queue_changed = QtCore.Signal()

    HEADERS = (
        "Action",
        "Package / File",
        "Arch",
        "Spec",
        "Summary",
    )

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[QueuedChange] = []
        self._by_key: dict[tuple[str, str], QueuedChange] = {}

    @property
    def count(self) -> int:
        return len(self._items)

    @property
    def is_empty(self) -> bool:
        return not self._items

    def all_changes(self) -> list[QueuedChange]:
        return list(self._items)

    def action_for(self, name: str, arch: str) -> PendingAction | None:
        item = self._by_key.get((name, arch))
        return item.action if item is not None else None

    def change_at(self, row: int) -> QueuedChange | None:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def mark(self, change: QueuedChange) -> None:
        """Agrega o reemplaza la marca para (nombre/ruta, arquitectura)."""
        self.beginResetModel()
        key = change.key
        if key in self._by_key:
            self._items = [c for c in self._items if c.key != key]
        self._items.append(change)
        self._by_key[key] = change
        self.endResetModel()
        self.queue_changed.emit()

    def unmark(self, key: tuple[str, str]) -> bool:
        """Elimina una marca por su clave."""
        if key not in self._by_key:
            return False
        self.beginResetModel()
        self._by_key.pop(key, None)
        self._items = [c for c in self._items if c.key != key]
        self.endResetModel()
        self.queue_changed.emit()
        return True

    def clear(self) -> None:
        """Vacía por completo la cola de cambios."""
        if not self._items:
            return
        self.beginResetModel()
        self._items.clear()
        self._by_key.clear()
        self.endResetModel()
        self.queue_changed.emit()

    def mark_all_upgradable(self, entries: Sequence[CatalogEntry]) -> int:
        """Encola todos los paquetes con actualización disponible."""
        to_add: list[QueuedChange] = []
        for entry in entries:
            if entry.status != PackageStatus.UPGRADABLE:
                continue
            existing = self._by_key.get(entry.key)
            if existing is not None and existing.action == PendingAction.UPGRADE:
                continue
            if entry.is_flatpak:
                to_add.append(
                    QueuedChange(
                        action=PendingAction.UPGRADE,
                        name=entry.name,
                        arch=entry.arch,
                        spec=entry.ref or entry.app_id or entry.name,
                        summary=entry.summary,
                        source="flatpak",
                        app_id=entry.app_id,
                        branch=entry.branch,
                        remote=entry.repo_id or entry.from_repo_id,
                        installation=entry.installation or str(FlatpakScope.SYSTEM),
                        entry_key=entry.key[0],
                        install_size=entry.install_size,
                        download_size=entry.download_size,
                    )
                )
            else:
                spec = f"{entry.name}.{entry.arch}" if entry.arch else entry.name
                to_add.append(
                    QueuedChange(
                        action=PendingAction.UPGRADE,
                        name=entry.name,
                        arch=entry.arch,
                        spec=spec,
                        summary=entry.summary,
                    )
                )
        if not to_add:
            return 0
        self.beginResetModel()
        for ch in to_add:
            key = ch.key
            if key in self._by_key:
                self._items = [c for c in self._items if c.key != key]
            self._items.append(ch)
            self._by_key[key] = ch
        self.endResetModel()
        self.queue_changed.emit()
        return len(to_add)

    def counts_by_action(self) -> dict[PendingAction, int]:
        return dict(Counter(item.action for item in self._items))

    def rowCount(self, parent: QtCore.QModelIndex = QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def columnCount(self, parent: QtCore.QModelIndex = QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self.HEADERS)

    def headerData(
        self,
        section: int,
        orientation: QtCore.Qt.Orientation,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation != QtCore.Qt.Orientation.Horizontal or role != QtCore.Qt.ItemDataRole.DisplayRole:
            return None
        translated = (
            _tr("Action"),
            _tr("Package / File"),
            _tr("Arch"),
            _tr("Spec"),
            _tr("Summary"),
        )
        if 0 <= section < len(translated):
            return translated[section]
        return None

    def data(self, index: QtCore.QModelIndex, role: int = QtCore.Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        item = self.change_at(index.row())
        if item is None:
            return None
        col = index.column()
        if role == QtCore.Qt.ItemDataRole.UserRole:
            return item
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return translate_pending_action(item.action)
            if col == 1:
                return item.name
            if col == 2:
                return item.arch
            if col == 3:
                return item.spec
            if col == 4:
                return item.summary
        if role == QtCore.Qt.ItemDataRole.ForegroundRole and col == 0:
            colors = {
                PendingAction.INSTALL: "#2980b9",
                PendingAction.INSTALL_LOCAL_RPM: "#2980b9",
                PendingAction.INSTALL_LOCAL_FLATPAK: "#16a085",
                PendingAction.UPGRADE: "#d35400",
                PendingAction.REMOVE: "#c0392b",
                PendingAction.REINSTALL: "#8e44ad",
                PendingAction.DOWNGRADE: "#8e44ad",
                PendingAction.DISTRO_SYNC: "#16a085",
            }
            return QtGui.QBrush(QtGui.QColor(colors.get(item.action, "#2980b9")))
        return None
