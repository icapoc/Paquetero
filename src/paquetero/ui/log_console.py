"""Expandable console showing live log output and equivalent dnf5 command."""

from __future__ import annotations

import datetime

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.ui.theme import get_theme_icon


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("LogConsole", text)


class LogConsole(QtWidgets.QWidget):
    """Panel inferior desplegable que muestra el comando dnf5 equivalente y el log."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._latest_command = ""

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 6)
        layout.setSpacing(4)

        cmd_row = QtWidgets.QHBoxLayout()
        cmd_row.setSpacing(6)

        lbl = QtWidgets.QLabel(_tr("Equivalent dnf5 command:"))
        font = lbl.font()
        font.setBold(True)
        lbl.setFont(font)
        cmd_row.addWidget(lbl)

        self._cmd_edit = QtWidgets.QLineEdit()
        self._cmd_edit.setReadOnly(True)
        self._cmd_edit.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        self._cmd_edit.setPlaceholderText("dnf5 ...")
        cmd_row.addWidget(self._cmd_edit, 1)

        self._copy_btn = QtWidgets.QPushButton(_tr("Copy"))
        self._copy_btn.setIcon(get_theme_icon(("edit-copy", "edit-copy-symbolic")))
        self._copy_btn.clicked.connect(self._copy_command)
        cmd_row.addWidget(self._copy_btn)

        self._clear_btn = QtWidgets.QPushButton(_tr("Clear"))
        self._clear_btn.setIcon(get_theme_icon(("edit-clear", "edit-clear-symbolic")))
        self._clear_btn.clicked.connect(self.clear_log)
        cmd_row.addWidget(self._clear_btn)

        layout.addLayout(cmd_row)

        self._log_view = QtWidgets.QPlainTextEdit()
        self._log_view.setReadOnly(True)
        self._log_view.setMaximumBlockCount(1000)
        self._log_view.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        self._log_view.setMinimumHeight(90)
        layout.addWidget(self._log_view, 1)

    @property
    def latest_command(self) -> str:
        return self._latest_command

    def append_log(self, message: str, dnf5_cmd: str = "") -> None:
        """Agrega una línea con marca temporal y actualiza el comando equivalente."""
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        if dnf5_cmd:
            self._latest_command = dnf5_cmd
            self._cmd_edit.setText(dnf5_cmd)
            self._log_view.appendPlainText(f"[{ts}] {message}  $ {dnf5_cmd}")
        else:
            self._log_view.appendPlainText(f"[{ts}] {message}")

    def clear_log(self) -> None:
        """Limpia el historial visible de la consola."""
        self._log_view.clear()

    def _copy_command(self) -> None:
        if self._latest_command:
            QtWidgets.QApplication.clipboard().setText(self._latest_command)
