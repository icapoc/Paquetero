"""Appearance and behavior preferences dialog."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from paquetero.ui.theme import detect_desktop_family, detect_system_color_scheme


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("PreferencesDialog", text)


class PreferencesDialog(QtWidgets.QDialog):
    """Permite seleccionar el tema de colores (Sistema, Claro u Oscuro)."""

    def __init__(
        self,
        current_theme: str = "system",
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(_tr("Preferences"))
        self.setMinimumWidth(440)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(14)

        appearance_box = QtWidgets.QGroupBox(_tr("Appearance and desktop integration"))
        box_layout = QtWidgets.QVBoxLayout(appearance_box)
        box_layout.setSpacing(10)

        detected = detect_system_color_scheme()
        desktop = detect_desktop_family()
        desktop_name = "GNOME / Adwaita" if desktop == "gnome" else ("KDE Plasma / Breeze" if desktop == "kde" else "XDG Desktop")
        detected_label = _tr("Dark") if detected == "dark" else _tr("Light")
        info_lbl = QtWidgets.QLabel(
            _tr("Detected desktop: <b>{}</b> · Current system scheme: <b>{}</b>").format(
                desktop_name,
                detected_label,
            )
        )
        info_lbl.setWordWrap(True)
        box_layout.addWidget(info_lbl)

        self._system_radio = QtWidgets.QRadioButton(
            _tr("Follow system theme (auto-detect light or dark)")
        )
        self._light_radio = QtWidgets.QRadioButton(_tr("Light theme"))
        self._dark_radio = QtWidgets.QRadioButton(_tr("Dark theme"))

        self._btn_group = QtWidgets.QButtonGroup(self)
        self._btn_group.addButton(self._system_radio)
        self._btn_group.addButton(self._light_radio)
        self._btn_group.addButton(self._dark_radio)

        if current_theme == "light":
            self._light_radio.setChecked(True)
        elif current_theme == "dark":
            self._dark_radio.setChecked(True)
        else:
            self._system_radio.setChecked(True)

        box_layout.addWidget(self._system_radio)
        box_layout.addWidget(self._light_radio)
        box_layout.addWidget(self._dark_radio)

        hint_lbl = QtWidgets.QLabel(
            _tr("Theme changes apply immediately and persist across sessions.")
        )
        hint_lbl.setWordWrap(True)
        hint_lbl.setStyleSheet("color: palette(placeholder-text);")
        box_layout.addWidget(hint_lbl)
        layout.addWidget(appearance_box)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        cancel_btn = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        if ok_btn is not None:
            ok_btn.setText(_tr("Apply and save"))
        if cancel_btn is not None:
            cancel_btn.setText(_tr("Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def selected_theme(self) -> str:
        """Devuelve 'system', 'light' o 'dark' según la opción elegida."""
        if self._light_radio.isChecked():
            return "light"
        if self._dark_radio.isChecked():
            return "dark"
        return "system"
