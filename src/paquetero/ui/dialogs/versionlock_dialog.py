"""Diálogo de gestión de reglas versionlock (bloqueo y exclusión de versiones)."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.backend.cli_adapter import VersionlockEntry
from paquetero.services.system_service import SystemService


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("VersionlockDialog", text)


class VersionlockDialog(QtWidgets.QDialog):
    """Permite listar, agregar bloqueos/exclusiones y eliminar reglas versionlock."""

    versionlocks_changed = QtCore.Signal()

    def __init__(self, system_service: SystemService, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = system_service
        self._entries: list[VersionlockEntry] = []

        self.setWindowTitle(_tr("Version Locks (versionlock)"))
        self.resize(680, 440)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        add_row = QtWidgets.QHBoxLayout()
        self._spec_edit = QtWidgets.QLineEdit()
        self._spec_edit.setPlaceholderText(_tr("Name or NEVRA (e.g. kernel-core or firefox-138.0-1.fc45)"))
        add_row.addWidget(self._spec_edit, 1)

        lock_btn = QtWidgets.QPushButton(_tr("Lock version"))
        lock_btn.setIcon(QtGui.QIcon.fromTheme("object-locked"))
        lock_btn.clicked.connect(lambda: self._add_rule("add"))
        add_row.addWidget(lock_btn)

        excl_btn = QtWidgets.QPushButton(_tr("Exclude package"))
        excl_btn.clicked.connect(lambda: self._add_rule("exclude"))
        add_row.addWidget(excl_btn)
        layout.addLayout(add_row)

        self._table = QtWidgets.QTableWidget(0, 2)
        self._table.setHorizontalHeaderLabels([_tr("Package / Spec"), _tr("Mode")])
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.currentCellChanged.connect(lambda *_: self._sync_buttons())
        layout.addWidget(self._table, 1)

        footer = QtWidgets.QHBoxLayout()
        self._del_btn = QtWidgets.QPushButton(_tr("Remove selected rule"))
        self._del_btn.setEnabled(False)
        self._del_btn.clicked.connect(self._delete_selected)
        footer.addWidget(self._del_btn)

        self._clear_btn = QtWidgets.QPushButton(_tr("Clear all"))
        self._clear_btn.clicked.connect(lambda: self._service.run_versionlock_action("clear"))
        footer.addWidget(self._clear_btn)

        footer.addStretch()
        self._status_label = QtWidgets.QLabel("")
        footer.addWidget(self._status_label)

        close_btn = QtWidgets.QPushButton(_tr("Close"))
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

        self._service.versionlocks_loaded.connect(self._on_loaded)
        self._service.operation_finished.connect(self._on_operation_finished)
        self.reload()

    def reload(self) -> None:
        self._service.load_versionlocks()

    def _on_loaded(self, entries: list[VersionlockEntry]) -> None:
        self._entries = entries
        self._table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            mode_lbl = _tr("Exclude") if entry.mode == "exclude" else _tr("Locked")
            self._table.setItem(row, 0, QtWidgets.QTableWidgetItem(entry.package_spec))
            self._table.setItem(row, 1, QtWidgets.QTableWidgetItem(mode_lbl))
        self._table.resizeColumnToContents(0)
        self._clear_btn.setEnabled(bool(entries))
        self._status_label.setText(_tr("{} rules").format(len(entries)))
        if entries:
            self._table.selectRow(0)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        self._del_btn.setEnabled(0 <= self._table.currentRow() < len(self._entries))

    def _add_rule(self, action: str) -> None:
        spec = self._spec_edit.text().strip()
        if not spec:
            return
        self._spec_edit.clear()
        self._service.run_versionlock_action(action, [spec])

    def _delete_selected(self) -> None:
        row = self._table.currentRow()
        if 0 <= row < len(self._entries):
            self._service.run_versionlock_action("delete", [self._entries[row].package_spec])

    def _on_operation_finished(self, ok: bool, message: str) -> None:
        self._status_label.setText(message)
        if ok:
            self.reload()
            self.versionlocks_changed.emit()
