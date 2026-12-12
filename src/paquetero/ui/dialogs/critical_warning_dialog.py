"""Reinforced confirmation dialog before removing critical system packages."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import ResolvedItem


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("CriticalRemovalWarningDialog", text)


class CriticalRemovalWarningDialog(QtWidgets.QDialog):
    """Exige confirmación explícita escrita antes de quitar kernel, Plasma, systemd o dnf5."""

    CONFIRM_WORD = "CONFIRM"

    def __init__(
        self,
        critical_items: Sequence[ResolvedItem],
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(_tr("Critical system warning"))
        self.setModal(True)
        self.resize(560, 380)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)

        banner = QtWidgets.QFrame()
        banner.setStyleSheet(
            "QFrame { background-color: rgba(192, 57, 43, 0.18); border: 1px solid #c0392b; border-radius: 4px; }"
        )
        b_layout = QtWidgets.QHBoxLayout(banner)
        icon_lbl = QtWidgets.QLabel()
        icon = QtGui.QIcon.fromTheme("dialog-warning")
        if not icon.isNull():
            icon_lbl.setPixmap(icon.pixmap(36, 36))
        b_layout.addWidget(icon_lbl)

        title_lbl = QtWidgets.QLabel(
            _tr(
                "This operation will remove critical packages required for booting, "
                "the desktop environment, or DNF5 itself. Your system may become unusable."
            )
        )
        title_lbl.setWordWrap(True)
        font = title_lbl.font()
        font.setBold(True)
        title_lbl.setFont(font)
        b_layout.addWidget(title_lbl, 1)
        layout.addWidget(banner)

        layout.addWidget(QtWidgets.QLabel(_tr("Critical packages to be removed:")))
        self._pkg_list = QtWidgets.QListWidget()
        for item in critical_items:
            pkg = item.package
            label = f"{pkg.get('name', '')}-{pkg.get('evr', '')}.{pkg.get('arch', '')}  [{item.reason}]"
            self._pkg_list.addItem(label)
        layout.addWidget(self._pkg_list, 1)

        layout.addWidget(
            QtWidgets.QLabel(_tr("To proceed at your own risk, type CONFIRM:"))
        )
        self._confirm_input = QtWidgets.QLineEdit()
        self._confirm_input.setPlaceholderText(_tr("CONFIRM"))
        self._confirm_input.textChanged.connect(self._on_text_changed)
        layout.addWidget(self._confirm_input)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()

        self._cancel_btn = QtWidgets.QPushButton(_tr("Cancel (recommended)"))
        self._cancel_btn.setDefault(True)
        self._cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self._cancel_btn)

        self._proceed_btn = QtWidgets.QPushButton(_tr("Proceed at my own risk"))
        self._proceed_btn.setEnabled(False)
        self._proceed_btn.clicked.connect(self.accept)
        btn_row.addWidget(self._proceed_btn)
        layout.addLayout(btn_row)

    def _on_text_changed(self, text: str) -> None:
        accepted = {self.CONFIRM_WORD, _tr("CONFIRM").strip().upper()}
        self._proceed_btn.setEnabled(text.strip().upper() in accepted)
