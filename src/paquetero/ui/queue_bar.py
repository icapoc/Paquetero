"""Bottom Synaptic-style bar for inspecting and applying pending changes."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.change_queue import ChangeQueueModel, translate_pending_action
from paquetero.models.entities import PendingAction
from paquetero.ui.theme import get_theme_icon


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("QueueBar", text)


class QueueBar(QtWidgets.QFrame):
    """Muestra el resumen de cambios pendientes y los botones Ver cola, Limpiar y Aplicar."""

    apply_requested = QtCore.Signal()
    clear_requested = QtCore.Signal()
    inspect_queue_requested = QtCore.Signal()

    def __init__(self, queue: ChangeQueueModel, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._queue = queue
        self.setObjectName("QueueBar")
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        icon_lbl = QtWidgets.QLabel()
        icon = get_theme_icon(("view-task", "view-list-details", "view-list-symbolic"))
        if not icon.isNull():
            icon_lbl.setPixmap(icon.pixmap(18, 18))
        layout.addWidget(icon_lbl)

        self._summary_label = QtWidgets.QLabel("")
        font = self._summary_label.font()
        font.setBold(True)
        self._summary_label.setFont(font)
        layout.addWidget(self._summary_label, 1)

        self._inspect_btn = QtWidgets.QPushButton(_tr("View queue"))
        self._inspect_btn.setIcon(get_theme_icon(("view-list-details", "view-list-symbolic")))
        self._inspect_btn.clicked.connect(self.inspect_queue_requested.emit)
        layout.addWidget(self._inspect_btn)

        self._clear_btn = QtWidgets.QPushButton(_tr("Clear"))
        self._clear_btn.setIcon(get_theme_icon(("edit-clear", "edit-clear-symbolic")))
        self._clear_btn.clicked.connect(self.clear_requested.emit)
        layout.addWidget(self._clear_btn)

        self._apply_btn = QtWidgets.QPushButton(_tr("Apply changes"))
        self._apply_btn.setObjectName("PrimaryApplyButton")
        self._apply_btn.setIcon(get_theme_icon(("dialog-ok-apply", "emblem-ok-symbolic", "object-select-symbolic")))
        self._apply_btn.setDefault(True)
        self._apply_btn.clicked.connect(self.apply_requested.emit)
        layout.addWidget(self._apply_btn)

        self._queue.queue_changed.connect(self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        if self._queue.is_empty:
            self.setVisible(False)
            return

        counts = self._queue.counts_by_action()
        order = (
            PendingAction.INSTALL,
            PendingAction.INSTALL_LOCAL_RPM,
            PendingAction.INSTALL_LOCAL_FLATPAK,
            PendingAction.UPGRADE,
            PendingAction.REMOVE,
            PendingAction.REINSTALL,
            PendingAction.DOWNGRADE,
            PendingAction.DISTRO_SYNC,
        )
        parts = [
            f"{translate_pending_action(act)}: {counts[act]}"
            for act in order
            if counts.get(act, 0) > 0
        ]
        self._summary_label.setText(
            _tr("Pending queue ({}) — {}").format(self._queue.count, " · ".join(parts))
        )
        self._inspect_btn.setText(_tr("View queue ({})").format(self._queue.count))
        self.setVisible(True)
