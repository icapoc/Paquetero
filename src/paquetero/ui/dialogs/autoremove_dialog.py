"""Dialog for reviewing and queuing unneeded package removals (autoremove)."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import CatalogEntry
from paquetero.models.package_table_model import format_size


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("AutoremoveDialog", text)


class AutoremoveDialog(QtWidgets.QDialog):
    """Lista dependencias huérfanas y permite encolar su eliminación en la cola Synaptic."""

    autoremove_queue_requested = QtCore.Signal(object)  # list[CatalogEntry]

    def __init__(
        self,
        candidates: Sequence[CatalogEntry],
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._candidates = list(candidates)
        self.setWindowTitle(_tr("Unneeded Packages (Autoremove)"))
        self.resize(720, 420)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        total_bytes = sum(c.display_size for c in self._candidates)
        intro = QtWidgets.QLabel(
            _tr(
                "These packages were installed as dependencies and are no longer required by any other package. "
                "Estimated reclaimable space: {}."
            ).format(format_size(total_bytes))
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self._table = QtWidgets.QTableWidget(len(self._candidates), 4)
        self._table.setHorizontalHeaderLabels(
            [_tr("Package"), _tr("Version"), _tr("Arch"), _tr("Size")]
        )
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setStretchLastSection(True)

        for row, entry in enumerate(self._candidates):
            self._table.setItem(row, 0, QtWidgets.QTableWidgetItem(entry.name))
            self._table.setItem(row, 1, QtWidgets.QTableWidgetItem(entry.installed_evr))
            self._table.setItem(row, 2, QtWidgets.QTableWidgetItem(entry.arch))
            self._table.setItem(row, 3, QtWidgets.QTableWidgetItem(format_size(entry.display_size)))
        self._table.resizeColumnToContents(0)
        layout.addWidget(self._table, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QtWidgets.QPushButton(_tr("Close"))
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self._queue_btn = QtWidgets.QPushButton(
            _tr("Queue removal ({})").format(len(self._candidates))
        )
        self._queue_btn.setIcon(QtGui.QIcon.fromTheme("edit-delete"))
        self._queue_btn.setEnabled(bool(self._candidates))
        self._queue_btn.clicked.connect(self._on_queue)
        btn_row.addWidget(self._queue_btn)
        layout.addLayout(btn_row)

    def _on_queue(self) -> None:
        self.autoremove_queue_requested.emit(self._candidates)
        self.accept()
