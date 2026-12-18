"""Diálogo de progreso en vivo de la transacción con cancelación en fase de descarga."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import TransactionProgressEvent


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("TransactionProgressDialog", text)


class TransactionProgressDialog(QtWidgets.QDialog):
    """Muestra progreso por fases, log en vivo y permite cancelar solo durante la descarga."""

    cancel_requested = QtCore.Signal()
    reboot_requested = QtCore.Signal()
    offline_deferred = QtCore.Signal()

    def __init__(
        self,
        parent: QtWidgets.QWidget | None = None,
        *,
        offline_mode: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(_tr("Applying Transaction"))
        self.setModal(True)
        self.setMinimumSize(540, 380)
        screen = self.screen()
        max_w = min(820, max(620, screen.availableGeometry().width() - 80)) if screen is not None else 820
        self.setMaximumWidth(max_w)
        self.resize(620, 420)
        self._finished = False
        self._succeeded = False
        self._offline_mode = offline_mode
        self._reboot_chosen = False
        self._offline_notified = False
        self._raw_detail_text = ""

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        self._result_banner = QtWidgets.QFrame()
        self._result_banner.setVisible(False)
        banner_layout = QtWidgets.QHBoxLayout(self._result_banner)
        banner_layout.setContentsMargins(10, 8, 10, 8)
        banner_layout.setSpacing(10)

        self._result_icon_lbl = QtWidgets.QLabel()
        self._result_icon_lbl.setFixedSize(28, 28)
        banner_layout.addWidget(self._result_icon_lbl)

        banner_text_col = QtWidgets.QVBoxLayout()
        banner_text_col.setSpacing(2)
        self._result_title_lbl = QtWidgets.QLabel("")
        self._result_title_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        res_font = self._result_title_lbl.font()
        res_font.setBold(True)
        res_font.setPointSize(res_font.pointSize() + 1)
        self._result_title_lbl.setFont(res_font)
        banner_text_col.addWidget(self._result_title_lbl)

        self._result_sub_lbl = QtWidgets.QLabel("")
        self._result_sub_lbl.setWordWrap(True)
        self._result_sub_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        banner_text_col.addWidget(self._result_sub_lbl)
        banner_layout.addLayout(banner_text_col, 1)
        layout.addWidget(self._result_banner)

        self._phase_label = QtWidgets.QLabel(_tr("Starting transaction..."))
        self._phase_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        font = self._phase_label.font()
        font.setBold(True)
        self._phase_label.setFont(font)
        layout.addWidget(self._phase_label)

        self._detail_label = QtWidgets.QLabel("")
        self._detail_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        layout.addWidget(self._detail_label)

        self._progress = QtWidgets.QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        layout.addWidget(self._progress)

        self._log_edit = QtWidgets.QPlainTextEdit()
        self._log_edit.setReadOnly(True)
        self._log_edit.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth)
        self._log_edit.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self._log_edit, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()

        self._cancel_btn = QtWidgets.QPushButton(_tr("Cancel download"))
        self._cancel_btn.setIcon(QtGui.QIcon.fromTheme("process-stop"))
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._on_cancel_clicked)
        btn_row.addWidget(self._cancel_btn)

        self._reboot_btn = QtWidgets.QPushButton(_tr("Reboot and apply now"))
        self._reboot_btn.setIcon(QtGui.QIcon.fromTheme("system-reboot"))
        self._reboot_btn.setStyleSheet(
            "QPushButton { background-color: #2980b9; color: #ffffff; font-weight: bold; "
            "padding: 6px 14px; border-radius: 4px; border: 1px solid #1f618d; } "
            "QPushButton:hover { background-color: #3498db; }"
        )
        self._reboot_btn.setVisible(False)
        self._reboot_btn.clicked.connect(self._on_reboot_clicked)
        btn_row.addWidget(self._reboot_btn)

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
        self._raw_detail_text = event.message
        self._detail_label.setToolTip(event.message)
        self._update_detail_label_elided()
        self._log_edit.appendPlainText(event.message)

        if event.percent < 0:
            self._progress.setRange(0, 0)
        else:
            self._progress.setRange(0, 100)
            self._progress.setValue(max(0, min(100, event.percent)))

        if event.phase in {"complete", "cancelled", "error"}:
            self._finished = True
            self._succeeded = event.phase == "complete"
            self._cancel_btn.setEnabled(False)
            self._cancel_btn.setVisible(False)
            self._close_btn.setEnabled(True)
            self._show_terminal_banner(event.phase, event.message)
            if event.phase == "complete":
                self._apply_success_button_highlight()
                if self._offline_mode:
                    self._reboot_btn.setVisible(True)
                    self._reboot_btn.setEnabled(True)
            self._close_btn.setDefault(True)
            self._close_btn.setFocus()
        else:
            self._cancel_btn.setEnabled(event.cancellable)
            if not event.cancellable:
                self._cancel_btn.setToolTip(
                    _tr("Cannot cancel once verification or the RPM transaction has started")
                )
            else:
                self._cancel_btn.setToolTip(_tr("Cancel package download"))

    def _show_terminal_banner(self, phase: str, message: str) -> None:
        if phase == "complete":
            self.setWindowTitle(
                _tr("Offline Update Ready") if self._offline_mode else _tr("Transaction Completed")
            )
            self._result_banner.setStyleSheet(
                "QFrame { background-color: rgba(39, 174, 96, 0.18); "
                "border: 1px solid #27ae60; border-radius: 6px; }"
            )
            icon = QtGui.QIcon.fromTheme("dialog-ok-apply")
            if icon.isNull():
                icon = QtGui.QIcon.fromTheme("emblem-ok-symbolic")
            if not icon.isNull():
                self._result_icon_lbl.setPixmap(icon.pixmap(24, 24))
            if self._offline_mode:
                self._result_title_lbl.setText(_tr("Offline update ready for next reboot"))
                self._result_sub_lbl.setText(
                    _tr(
                        "Updates were downloaded and scheduled. You can reboot now to apply them, "
                        "or close this dialog to apply them on the next reboot."
                    )
                )
            else:
                self._result_title_lbl.setText(_tr("Transaction applied successfully"))
                self._result_sub_lbl.setText(
                    _tr("All changes completed without errors. You can safely close this window.")
                )
        elif phase == "cancelled":
            self.setWindowTitle(_tr("Transaction Canceled"))
            self._result_banner.setStyleSheet(
                "QFrame { background-color: rgba(230, 126, 34, 0.18); "
                "border: 1px solid #e67e22; border-radius: 6px; }"
            )
            icon = QtGui.QIcon.fromTheme("dialog-warning")
            if not icon.isNull():
                self._result_icon_lbl.setPixmap(icon.pixmap(24, 24))
            self._result_title_lbl.setText(_tr("Transaction canceled"))
            self._result_sub_lbl.setText(message)
        else:
            self.setWindowTitle(_tr("Transaction Error"))
            self._result_banner.setStyleSheet(
                "QFrame { background-color: rgba(192, 57, 43, 0.18); "
                "border: 1px solid #c0392b; border-radius: 6px; }"
            )
            icon = QtGui.QIcon.fromTheme("dialog-error")
            if not icon.isNull():
                self._result_icon_lbl.setPixmap(icon.pixmap(24, 24))
            self._result_title_lbl.setText(_tr("Transaction finished with errors"))
            self._result_sub_lbl.setText(message)
        self._result_banner.setVisible(True)

    def _apply_success_button_highlight(self) -> None:
        ok_icon = QtGui.QIcon.fromTheme("dialog-ok-apply")
        if ok_icon.isNull():
            ok_icon = QtGui.QIcon.fromTheme("emblem-ok-symbolic")
        if not ok_icon.isNull():
            self._close_btn.setIcon(ok_icon)
        self._close_btn.setText(
            _tr("Apply on next reboot (Close)") if self._offline_mode else _tr("Done — Close")
        )
        self._close_btn.setStyleSheet(
            "QPushButton { background-color: #27ae60; color: #ffffff; font-weight: bold; "
            "padding: 6px 18px; border-radius: 4px; border: 1px solid #1e8449; } "
            "QPushButton:hover { background-color: #2ecc71; }"
        )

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

    def _on_reboot_clicked(self) -> None:
        reply = QtWidgets.QMessageBox.question(
            self,
            _tr("Reboot and apply offline update"),
            _tr("Your computer will restart immediately to apply the scheduled updates. Continue?"),
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            self._reboot_chosen = True
            self.reboot_requested.emit()
            self.accept()

    def _update_detail_label_elided(self) -> None:
        avail_w = self._detail_label.width()
        if avail_w <= 20:
            avail_w = max(200, self.width() - 40)
        elided = self._detail_label.fontMetrics().elidedText(
            self._raw_detail_text,
            QtCore.Qt.TextElideMode.ElideRight,
            avail_w,
        )
        self._detail_label.setText(elided)

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._raw_detail_text:
            self._update_detail_label_elided()

    def done(self, result: int) -> None:
        if self._offline_mode and self._succeeded and not self._reboot_chosen and not self._offline_notified:
            self._offline_notified = True
            self.offline_deferred.emit()
        super().done(result)
