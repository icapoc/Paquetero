"""Diálogo de gestión de actualizaciones offline (aplicación al reiniciar)."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import OfflineStatus
from paquetero.services.system_service import SystemService


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("OfflineManagerDialog", text)


class OfflineManagerDialog(QtWidgets.QDialog):
    """Consulta, configura la acción post-reinicio o cancela transacciones offline."""

    offline_changed = QtCore.Signal()

    def __init__(self, system_service: SystemService, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = system_service
        self.setWindowTitle(_tr("Offline Updates (on reboot)"))
        self.resize(580, 340)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)

        self._banner = QtWidgets.QFrame()
        self._banner.setStyleSheet(
            "QFrame { background-color: rgba(61, 174, 233, 0.16); border: 1px solid #3daee9; border-radius: 4px; }"
        )
        b_layout = QtWidgets.QHBoxLayout(self._banner)
        self._banner_label = QtWidgets.QLabel(_tr("Querying offline status..."))
        self._banner_label.setWordWrap(True)
        font = self._banner_label.font()
        font.setBold(True)
        self._banner_label.setFont(font)
        b_layout.addWidget(self._banner_label)
        layout.addWidget(self._banner)

        form = QtWidgets.QFormLayout()
        self._state_lbl = QtWidgets.QLabel("—")
        self._details_lbl = QtWidgets.QLabel("—")
        self._details_lbl.setWordWrap(True)
        form.addRow(_tr("Status:"), self._state_lbl)
        form.addRow(_tr("Details:"), self._details_lbl)

        self._finish_combo = QtWidgets.QComboBox()
        self._finish_combo.addItem(_tr("Reboot after completion"), "reboot")
        self._finish_combo.addItem(_tr("Power off after completion"), "poweroff")
        form.addRow(_tr("Post-apply action:"), self._finish_combo)
        layout.addLayout(form)

        note = QtWidgets.QLabel(
            _tr(
                "Note: The prepared transaction is scheduled via /system-update for systemd, GNOME, "
                "and KDE Plasma. It will apply automatically on the next reboot, or you can reboot immediately below."
            )
        )
        note.setWordWrap(True)
        note.setEnabled(False)
        layout.addWidget(note)

        layout.addStretch()

        btn_row = QtWidgets.QHBoxLayout()
        self._apply_finish_btn = QtWidgets.QPushButton(_tr("Save action"))
        self._apply_finish_btn.clicked.connect(
            lambda: self._service.set_offline_finish_action(str(self._finish_combo.currentData()))
        )
        btn_row.addWidget(self._apply_finish_btn)

        self._cancel_btn = QtWidgets.QPushButton(_tr("Cancel schedule"))
        self._cancel_btn.clicked.connect(self._service.cancel_offline)
        btn_row.addWidget(self._cancel_btn)

        self._clean_btn = QtWidgets.QPushButton(_tr("Clean offline data"))
        self._clean_btn.setIcon(QtGui.QIcon.fromTheme("edit-clear"))
        self._clean_btn.clicked.connect(self._service.clean_offline)
        btn_row.addWidget(self._clean_btn)

        self._reboot_btn = QtWidgets.QPushButton(_tr("Reboot and apply now"))
        self._reboot_btn.setIcon(QtGui.QIcon.fromTheme("system-reboot"))
        self._reboot_btn.setEnabled(False)
        self._reboot_btn.clicked.connect(self._on_reboot_clicked)
        btn_row.addWidget(self._reboot_btn)

        btn_row.addStretch()
        close_btn = QtWidgets.QPushButton(_tr("Close"))
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._service.offline_status_loaded.connect(self._on_status_loaded)
        self._service.operation_finished.connect(self._on_operation_finished)
        self.reload()

    def reload(self) -> None:
        self._service.load_offline_status()

    def _on_status_loaded(self, status: OfflineStatus) -> None:
        if status.is_pending:
            self._banner_label.setText(
                _tr("An offline transaction is prepared to be applied on the next reboot.")
            )
            self._state_lbl.setText(status.status or _tr("Pending"))
            details_text = ", ".join(f"{k}: {v}" for k, v in status.details.items()) or "—"
            self._details_lbl.setText(details_text)
            poweroff = bool(status.details.get("poweroff_after"))
            idx = self._finish_combo.findData("poweroff" if poweroff else "reboot")
            if idx >= 0:
                self._finish_combo.setCurrentIndex(idx)
        else:
            self._banner_label.setText(_tr("No offline transactions are currently pending."))
            self._state_lbl.setText(_tr("Idle"))
            self._details_lbl.setText("—")

        self._apply_finish_btn.setEnabled(status.is_pending)
        self._cancel_btn.setEnabled(status.is_pending)
        self._clean_btn.setEnabled(status.is_pending)
        self._reboot_btn.setEnabled(status.is_pending)

    def _on_reboot_clicked(self) -> None:
        reply = QtWidgets.QMessageBox.question(
            self,
            _tr("Reboot and apply offline update"),
            _tr("Your computer will restart immediately to apply the scheduled updates. Continue?"),
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            self._service.reboot_for_offline_update()

    def _on_operation_finished(self, ok: bool, message: str) -> None:
        self._state_lbl.setText(message)
        if ok:
            self.reload()
            self.offline_changed.emit()
