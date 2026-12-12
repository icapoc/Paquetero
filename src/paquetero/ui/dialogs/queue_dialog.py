"""Editable pending change queue dialog."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.change_queue import ChangeQueueModel


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("QueueDialog", text)


class QueueDialog(QtWidgets.QDialog):
    """Permite inspeccionar y quitar marcas individuales de la cola Synaptic."""

    apply_requested = QtCore.Signal()

    def __init__(self, queue: ChangeQueueModel, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._queue = queue
        self.setWindowTitle(_tr("Pending Change Queue"))
        self.resize(720, 420)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        self._table = QtWidgets.QTableView()
        self._table.setModel(queue)
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table, 1)

        btn_row = QtWidgets.QHBoxLayout()
        self._remove_btn = QtWidgets.QPushButton(_tr("Remove selected mark"))
        self._remove_btn.setIcon(QtGui.QIcon.fromTheme("list-remove"))
        self._remove_btn.clicked.connect(self._remove_selected)
        btn_row.addWidget(self._remove_btn)

        self._clear_btn = QtWidgets.QPushButton(_tr("Clear queue"))
        self._clear_btn.setIcon(QtGui.QIcon.fromTheme("edit-clear"))
        self._clear_btn.clicked.connect(self._queue.clear)
        btn_row.addWidget(self._clear_btn)

        btn_row.addStretch()

        close_btn = QtWidgets.QPushButton(_tr("Close"))
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(close_btn)

        self._apply_btn = QtWidgets.QPushButton(_tr("Resolve and apply..."))
        self._apply_btn.setIcon(QtGui.QIcon.fromTheme("dialog-ok-apply"))
        self._apply_btn.setDefault(True)
        self._apply_btn.clicked.connect(self._on_apply)
        btn_row.addWidget(self._apply_btn)

        layout.addLayout(btn_row)
        self._queue.queue_changed.connect(self._sync_buttons)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        has_items = not self._queue.is_empty
        self._remove_btn.setEnabled(has_items)
        self._clear_btn.setEnabled(has_items)
        self._apply_btn.setEnabled(has_items)

    def _remove_selected(self) -> None:
        idx = self._table.currentIndex()
        if not idx.isValid():
            return
        item = self._queue.change_at(idx.row())
        if item is not None:
            self._queue.unmark(item.key)

    def _on_apply(self) -> None:
        self.accept()
        self.apply_requested.emit()
