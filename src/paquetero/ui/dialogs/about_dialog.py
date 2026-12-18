"""About Paquetero dialog."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero import __app_id__, __version__
from paquetero.i18n_loader import find_app_icon


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("AboutDialog", text)


class AboutDialog(QtWidgets.QDialog):
    """Muestra información de versión, licencia, pila tecnológica y autoría."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_tr("About Paquetero"))
        self.setMinimumWidth(460)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(14)

        header = QtWidgets.QHBoxLayout()
        icon_label = QtWidgets.QLabel()
        icon = find_app_icon()
        pixmap = icon.pixmap(QtCore.QSize(72, 72))
        icon_label.setPixmap(pixmap)
        icon_label.setFixedSize(76, 76)
        icon_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        header.addWidget(icon_label)

        title_col = QtWidgets.QVBoxLayout()
        title_col.setSpacing(4)
        title_lbl = QtWidgets.QLabel("Paquetero")
        title_font = QtGui.QFont(title_lbl.font())
        title_font.setPointSize(title_font.pointSize() + 6)
        title_font.setBold(True)
        title_lbl.setFont(title_font)
        title_col.addWidget(title_lbl)

        ver_lbl = QtWidgets.QLabel(_tr("Version {}").format(__version__))
        ver_lbl.setStyleSheet("color: palette(placeholder-text);")
        title_col.addWidget(ver_lbl)

        desc_lbl = QtWidgets.QLabel(
            _tr(
                "Graphical RPM and Flatpak package manager for Fedora featuring a Synaptic-style "
                "transaction queue, multi-arch filtering, comps groups, COPR, Flatpak remotes, and CVE advisories."
            )
        )
        desc_lbl.setWordWrap(True)
        title_col.addWidget(desc_lbl)
        header.addLayout(title_col, 1)
        layout.addLayout(header)

        info_box = QtWidgets.QGroupBox(_tr("Technical details"))
        form = QtWidgets.QFormLayout(info_box)
        dev_lbl = QtWidgets.QLabel('<a href="mailto:icapoc@gmail.com">icapoc@gmail.com</a>')
        dev_lbl.setOpenExternalLinks(True)
        dev_lbl.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextBrowserInteraction)
        form.addRow(_tr("Developer:"), dev_lbl)
        form.addRow(_tr("App ID:"), QtWidgets.QLabel(__app_id__))
        form.addRow(_tr("License:"), QtWidgets.QLabel("GPL-3.0-or-later"))
        form.addRow(
            _tr("Stack:"),
            QtWidgets.QLabel("Python 3 · PySide6 (Qt 6) · dbus-fast · dnf5daemon-server · Flatpak"),
        )
        form.addRow(
            _tr("Translations:"),
            QtWidgets.QLabel(_tr("English (i18n ready via Qt Linguist .ts/.qm)")),
        )
        link_lbl = QtWidgets.QLabel(
            '<a href="https://github.com/icapoc/paquetero">https://github.com/icapoc/paquetero</a>'
        )
        link_lbl.setOpenExternalLinks(True)
        form.addRow(_tr("Project:"), link_lbl)
        layout.addWidget(info_box)

        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        close_btn = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Close)
        if close_btn is not None:
            close_btn.setText(_tr("Close"))
        layout.addWidget(buttons)
