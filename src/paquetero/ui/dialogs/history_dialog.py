"""Transaction history dialog with dry-run preview, undo, and redo."""

from __future__ import annotations

import datetime

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import HistoryTransaction
from paquetero.services.command_preview import CommandPreviewService
from paquetero.services.system_service import SystemService


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("HistoryDialog", text)


class HistoryDialog(QtWidgets.QDialog):
    """Muestra transacciones DNF5 históricas y permite previsualizar, deshacer o rehacer."""

    history_changed = QtCore.Signal()

    def __init__(self, system_service: SystemService, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = system_service
        self._transactions: list[HistoryTransaction] = []

        self.setWindowTitle(_tr("DNF5 Transaction History"))
        self.resize(940, 580)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)

        self._table = QtWidgets.QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(
            [_tr("ID"), _tr("Date"), _tr("Status"), _tr("Changes"), _tr("Description")]
        )
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.currentCellChanged.connect(lambda *_: self._update_detail())
        splitter.addWidget(self._table)

        right_widget = QtWidgets.QWidget()
        r_layout = QtWidgets.QVBoxLayout(right_widget)
        r_layout.setContentsMargins(4, 0, 0, 0)
        self._detail_view = QtWidgets.QPlainTextEdit()
        self._detail_view.setReadOnly(True)
        self._detail_view.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        r_layout.addWidget(self._detail_view, 1)

        action_row = QtWidgets.QHBoxLayout()
        self._preview_btn = QtWidgets.QPushButton(_tr("Preview undo"))
        self._preview_btn.setEnabled(False)
        self._preview_btn.clicked.connect(lambda: self._on_preview("undo"))
        action_row.addWidget(self._preview_btn)

        self._undo_btn = QtWidgets.QPushButton(_tr("Undo..."))
        self._undo_btn.setIcon(QtGui.QIcon.fromTheme("edit-undo"))
        self._undo_btn.setEnabled(False)
        self._undo_btn.clicked.connect(lambda: self._on_execute("undo"))
        action_row.addWidget(self._undo_btn)

        self._redo_btn = QtWidgets.QPushButton(_tr("Redo..."))
        self._redo_btn.setIcon(QtGui.QIcon.fromTheme("edit-redo"))
        self._redo_btn.setEnabled(False)
        self._redo_btn.clicked.connect(lambda: self._on_execute("redo"))
        action_row.addWidget(self._redo_btn)
        r_layout.addLayout(action_row)

        splitter.addWidget(right_widget)
        splitter.setSizes([500, 420])
        layout.addWidget(splitter, 1)

        footer = QtWidgets.QHBoxLayout()
        self._status_label = QtWidgets.QLabel(_tr("Loading history..."))
        footer.addWidget(self._status_label, 1)

        refresh_btn = QtWidgets.QPushButton(_tr("Reload"))
        refresh_btn.setIcon(QtGui.QIcon.fromTheme("view-refresh"))
        refresh_btn.clicked.connect(self.reload)
        footer.addWidget(refresh_btn)

        close_btn = QtWidgets.QPushButton(_tr("Close"))
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

        self._service.history_loaded.connect(self._on_history_loaded)
        self._service.history_preview_ready.connect(self._on_preview_ready)
        self._service.operation_finished.connect(self._on_operation_finished)
        self._service.error_occurred.connect(self._status_label.setText)

        self.reload()

    def reload(self) -> None:
        self._status_label.setText(_tr("Loading history..."))
        self._service.load_history(limit=100)

    def _on_history_loaded(self, txs: list[HistoryTransaction]) -> None:
        self._transactions = txs
        self._table.setRowCount(len(txs))
        for row, tx in enumerate(txs):
            dt = (
                datetime.datetime.fromtimestamp(tx.start, tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")
                if tx.start
                else "—"
            )
            changes_n = len(tx.installed) + len(tx.upgraded) + len(tx.removed) + len(tx.downgraded)
            for col, val in enumerate((f"#{tx.id}", dt, tx.status, str(changes_n), tx.description)):
                self._table.setItem(row, col, QtWidgets.QTableWidgetItem(val))
        self._table.resizeColumnToContents(0)
        self._table.resizeColumnToContents(1)
        self._table.resizeColumnToContents(2)
        self._table.resizeColumnToContents(3)
        self._status_label.setText(_tr("{} recorded transactions").format(len(txs)))
        if txs:
            self._table.selectRow(0)
        else:
            self._update_detail()

    def _selected_tx(self) -> HistoryTransaction | None:
        row = self._table.currentRow()
        if 0 <= row < len(self._transactions):
            return self._transactions[row]
        return None

    def _update_detail(self) -> None:
        tx = self._selected_tx()
        if tx is None:
            self._detail_view.setPlainText("")
            self._preview_btn.setEnabled(False)
            self._undo_btn.setEnabled(False)
            self._redo_btn.setEnabled(False)
            return

        lines = [
            f"{_tr('Transaction')} #{tx.id} — {_tr('Status')}: {tx.status}",
            f"{_tr('Command')}: {tx.description}",
        ]
        if tx.comment:
            lines.append(f"{_tr('Comment')}: {tx.comment}")
        lines.append("")
        for title, items in (
            (_tr("Installed"), tx.installed),
            (_tr("Upgraded"), tx.upgraded),
            (_tr("Downgraded"), tx.downgraded),
            (_tr("Removed"), tx.removed),
        ):
            if items:
                lines.append(f"{title} ({len(items)}):")
                for pkg in items:
                    lines.append(f"  - {pkg.get('name', '')} {pkg.get('evr', '')} ({pkg.get('arch', '')})")
        self._detail_view.setPlainText("\n".join(lines))
        self._preview_btn.setEnabled(True)
        self._undo_btn.setEnabled(True)
        self._redo_btn.setEnabled(True)

    def _on_preview(self, action: str) -> None:
        tx = self._selected_tx()
        if tx is not None:
            self._service.preview_history_action(action, tx.id)

    def _on_preview_ready(self, title: str, text: str) -> None:
        self._detail_view.appendPlainText(f"\n--- {title} ---\n{text}")

    def _on_execute(self, action: str) -> None:
        tx = self._selected_tx()
        if tx is None:
            return
        cmd = CommandPreviewService.history_action(action, tx.id, dry_run=False)
        verb = _tr("undo") if action == "undo" else _tr("redo")
        reply = QtWidgets.QMessageBox.question(
            self,
            _tr("Confirm history operation"),
            _tr("Confirm {} for transaction #{}?\n\nEquivalent command:\n{}").format(verb, tx.id, cmd),
        )
        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            self._service.run_history_action(action, tx.id)

    def _on_operation_finished(self, ok: bool, message: str) -> None:
        self._status_label.setText(message)
        if ok:
            self.reload()
            self.history_changed.emit()
