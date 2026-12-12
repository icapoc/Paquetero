"""Quick command palette (Ctrl+K) for jumping to actions and filters."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6 import QtCore, QtGui, QtWidgets


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("CommandPaletteDialog", text)


@dataclass(frozen=True, slots=True)
class PaletteAction:
    """Acción registrable en la paleta de comandos."""

    id: str
    title: str
    category: str
    shortcut: str
    callback: Callable[[], None]


class CommandPaletteDialog(QtWidgets.QDialog):
    """Diálogo modal de búsqueda instantánea de comandos (Ctrl+K)."""

    def __init__(
        self,
        actions: Sequence[PaletteAction],
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(_tr("Command Palette"))
        self.setModal(True)
        self.resize(540, 360)

        self._all_actions = list(actions)
        self._filtered_actions: list[PaletteAction] = []

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self._search = QtWidgets.QLineEdit()
        self._search.setPlaceholderText(_tr("Type an action, filter, or shortcut..."))
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._apply_filter)
        self._search.installEventFilter(self)
        layout.addWidget(self._search)

        self._list = QtWidgets.QListWidget()
        self._list.itemActivated.connect(self._execute_selected)
        layout.addWidget(self._list, 1)

        hint = QtWidgets.QLabel(_tr("Enter to run · Esc to close"))
        hint.setEnabled(False)
        layout.addWidget(hint)

        self._apply_filter("")
        self._search.setFocus()

    def _apply_filter(self, text: str) -> None:
        needle = text.strip().lower()
        self._list.clear()
        self._filtered_actions.clear()
        for act in self._all_actions:
            haystack = f"{act.category} {act.title} {act.shortcut}".lower()
            if needle and needle not in haystack:
                continue
            self._filtered_actions.append(act)
            label = f"[{act.category}]  {act.title}"
            if act.shortcut:
                label = f"{label}   ({act.shortcut})"
            item = QtWidgets.QListWidgetItem(label)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, act.id)
            self._list.addItem(item)
        if self._list.count() > 0:
            self._list.setCurrentRow(0)

    def _execute_selected(self) -> None:
        row = self._list.currentRow()
        if 0 <= row < len(self._filtered_actions):
            action = self._filtered_actions[row]
            self.accept()
            action.callback()

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if watched is self._search and event.type() == QtCore.QEvent.Type.KeyPress:
            assert isinstance(event, QtGui.QKeyEvent)
            key = event.key()
            if key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
                self._execute_selected()
                return True
            if key == QtCore.Qt.Key.Key_Down and self._list.count() > 0:
                next_row = min(self._list.count() - 1, self._list.currentRow() + 1)
                self._list.setCurrentRow(next_row)
                return True
            if key == QtCore.Qt.Key.Key_Up and self._list.count() > 0:
                prev_row = max(0, self._list.currentRow() - 1)
                self._list.setCurrentRow(prev_row)
                return True
        return super().eventFilter(watched, event)
