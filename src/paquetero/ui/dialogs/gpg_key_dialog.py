"""Explicit confirmation dialog before importing repository GPG keys."""

from __future__ import annotations

import datetime

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import GpgKeyRequest


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("GpgKeyConfirmDialog", text)


class GpgKeyConfirmDialog(QtWidgets.QDialog):
    """Muestra huella digital, ID y origen de una clave OpenPGP antes de importarla."""

    def __init__(self, req: GpgKeyRequest, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_tr("Confirm GPG Key Import"))
        self.setModal(True)
        self.resize(560, 320)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)

        intro = QtWidgets.QLabel(
            _tr(
                "The repository requests importing the following OpenPGP key to verify "
                "package signatures. Verify the fingerprint against a trusted source."
            )
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QtWidgets.QFormLayout()
        form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignRight)

        ts_text = (
            datetime.datetime.fromtimestamp(req.timestamp, tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            if req.timestamp
            else "—"
        )
        users_text = ", ".join(req.user_ids) if req.user_ids else "—"

        fp_label = QtWidgets.QLabel(req.fingerprint or "—")
        fp_label.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        fp_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        fp_label.setWordWrap(True)

        form.addRow(_tr("Key ID:"), QtWidgets.QLabel(req.key_id or "—"))
        form.addRow(_tr("User ID(s):"), QtWidgets.QLabel(users_text))
        form.addRow(_tr("Fingerprint:"), fp_label)
        form.addRow(_tr("Source URL:"), QtWidgets.QLabel(req.url or "—"))
        form.addRow(_tr("Created:"), QtWidgets.QLabel(ts_text))
        if req.repo_hint:
            form.addRow(_tr("Repository:"), QtWidgets.QLabel(req.repo_hint))
        layout.addLayout(form)

        layout.addStretch()

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()

        self._reject_btn = QtWidgets.QPushButton(_tr("Reject"))
        self._reject_btn.setDefault(True)
        self._reject_btn.clicked.connect(self.reject)
        btn_row.addWidget(self._reject_btn)

        self._accept_btn = QtWidgets.QPushButton(_tr("Import GPG key"))
        self._accept_btn.setIcon(QtGui.QIcon.fromTheme("security-high"))
        self._accept_btn.clicked.connect(self.accept)
        btn_row.addWidget(self._accept_btn)
        layout.addLayout(btn_row)
