"""Diálogo de progreso en vivo de la transacción con cancelación en fase de descarga."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import TransactionProgressEvent


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("TransactionProgressDialog", text)


class TransactionProgressDialog(QtWidgets.QDialog):
    """Muestra progreso por fases, log en vivo y permite cancelar solo durante la descarga."""

    cancel_requested = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_tr("Applying Transaction"))
        self.setModal(True)
        self.resize(600, 380)
        self._finished = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        self._phase_label = QtWidgets.QLabel(_tr("Starting transaction..."))
        font = self._phase_label.font()
        font.setBold(True)
        self._phase_label.setFont(font)
        layout.addWidget(self._phase_label)

        self._detail_label = QtWidgets.QLabel("")
        layout.addWidget(self._detail_label)

        self._progress = QtWidgets.QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        layout.addWidget(self._progress)

        self._log_edit = QtWidgets.QPlainTextEdit()
        self._log_edit.setReadOnly(True)
        self._log_edit.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self._log_edit, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()

        self._cancel_btn = QtWidgets.QPushButton(_tr("Cancel download"))
        self._cancel_btn.setIcon(QtGui.QIcon.fromTheme("process-stop"))
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._on_cancel_clicked)
        btn_row.addWidget(self._cancel_btn)

        self._close_btn = QtWidgets.QPushButton(_tr("Close"))
        self._close_btn.setEnabled(False)
        self._close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self._close_btn)
        layout.addLayout(btn_row)

    def handle_event(self, event: TransactionProgressEvent) -> None:
        """Actualiza barra, mensajes y habilitación de cancelación según la fase."""
        phase_titles = {
            "download": _tr("Phase 1/4: Downloading packages"),
            "verify": _tr("Phase 2/4: Verifying signatures and files"),
            "prepare": _tr("Phase 3/4: Preparing RPM transaction"),
            "transaction": _tr("Phase 4/4: Running RPM transaction"),
            "script": _tr("Running scriptlets"),
            "complete": _tr("Transaction completed"),
            "cancelled": _tr("Transaction canceled"),
            "error": _tr("Transaction error"),
        }
        self._phase_label.setText(phase_titles.get(event.phase, event.phase))
        self._detail_label.setText(event.message)
        self._log_edit.appendPlainText(event.message)

        if event.percent < 0:
            self._progress.setRange(0, 0)
        else:
            self._progress.setRange(0, 100)
            self._progress.setValue(max(0, min(100, event.percent)))

        if event.phase in {"complete", "cancelled", "error"}:
            self._finished = True
            self._cancel_btn.setEnabled(False)
            self._close_btn.setEnabled(True)
            self._close_btn.setDefault(True)
        else:
            self._cancel_btn.setEnabled(event.cancellable)
            if not event.cancellable:
                self._cancel_btn.setToolTip(
                    _tr("Cannot cancel once verification or the RPM transaction has started")
                )
            else:
                self._cancel_btn.setToolTip(_tr("Cancel package download"))

    def mark_finished(self, success: bool, message: str) -> None:
        if not self._finished:
            self.handle_event(
                TransactionProgressEvent(
                    phase="complete" if success else "error",
                    message=message,
                    percent=100 if success else 0,
                    cancellable=False,
                )
            )

    def _on_cancel_clicked(self) -> None:
        self._cancel_btn.setEnabled(False)
        self._log_edit.appendPlainText(_tr("Requesting download cancellation..."))
        self.cancel_requested.emit()
