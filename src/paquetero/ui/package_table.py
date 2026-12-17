"""Vista de tabla virtualizada para el catálogo de paquetes."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import CatalogEntry, PackageStatus, PendingAction
from paquetero.models.package_table_model import ColumnId, PackageTableModel
from paquetero.services.command_preview import CommandPreviewService


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("PackageTableView", text)


class PackageTableView(QtWidgets.QTableView):
    """QTableView optimizado con filas uniformes, columnas configurables y menú contextual."""

    package_selected = QtCore.Signal(object)  # CatalogEntry | None
    filter_repo_requested = QtCore.Signal(str)
    command_copied = QtCore.Signal(str)
    mark_action_requested = QtCore.Signal(object, object)  # CatalogEntry, PendingAction
    mark_flatpak_action_requested = QtCore.Signal(object, object, str)  # CatalogEntry, PendingAction, scope_override
    unmark_requested = QtCore.Signal(object)  # CatalogEntry
    versionlock_toggle_requested = QtCore.Signal(object, bool)  # CatalogEntry, lock (True/False)
    mark_reason_requested = QtCore.Signal(object, str)  # CatalogEntry, reason

    def __init__(
        self,
        model: PackageTableModel,
        queue: ChangeQueueModel | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setModel(model)
        self._pkg_model = model
        self._queue = queue

        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setSortingEnabled(True)
        self.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)

        v_header = self.verticalHeader()
        v_header.setVisible(False)
        v_header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Fixed)
        v_header.setDefaultSectionSize(28)

        h_header = self.horizontalHeader()
        h_header.setStretchLastSection(True)
        h_header.setSectionsMovable(True)
        h_header.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        h_header.customContextMenuRequested.connect(self._show_header_menu)

        self._configure_default_columns()

        self.customContextMenuRequested.connect(self._show_row_menu)
        self.selectionModel().currentRowChanged.connect(self._on_current_row_changed)

    def _configure_default_columns(self) -> None:
        widths = {
            ColumnId.STATUS: 105,
            ColumnId.NAME: 185,
            ColumnId.SOURCE: 120,
            ColumnId.INSTALLED_VERSION: 115,
            ColumnId.AVAILABLE_VERSION: 115,
            ColumnId.ARCH: 65,
            ColumnId.REPO: 110,
            ColumnId.SIZE: 82,
            ColumnId.REASON: 95,
            ColumnId.SUMMARY: 320,
        }
        for col, width in widths.items():
            self.setColumnWidth(int(col), width)
        self.sortByColumn(int(ColumnId.NAME), QtCore.Qt.SortOrder.AscendingOrder)

    def build_columns_menu(self, parent: QtWidgets.QWidget | None = None) -> QtWidgets.QMenu:
        """Create a menu to toggle individual column visibility."""
        menu = QtWidgets.QMenu(_tr("Visible columns"), parent or self)
        for col in ColumnId:
            label = str(self._pkg_model.headerData(int(col), QtCore.Qt.Orientation.Horizontal))
            action = QtGui.QAction(label, menu)
            action.setCheckable(True)
            action.setChecked(not self.isColumnHidden(int(col)))
            if col == ColumnId.NAME:
                action.setEnabled(False)  # La columna Paquete siempre visible
            action.toggled.connect(
                lambda checked, c=int(col): self.setColumnHidden(c, not checked)
            )
            menu.addAction(action)
        return menu

    def toggle_column(self, col: ColumnId) -> bool:
        """Alterna la visibilidad de una columna y devuelve su nuevo estado visible."""
        if col == ColumnId.NAME:
            return True
        now_hidden = not self.isColumnHidden(int(col))
        self.setColumnHidden(int(col), now_hidden)
        return not now_hidden

    def select_package_key(self, name: str, arch: str | None = None) -> bool:
        """Selecciona la fila correspondiente a (name, arch) y hace scroll hasta ella."""
        row = self._pkg_model.row_for_key(name, arch)
        if row < 0:
            return False
        idx = self._pkg_model.index(row, int(ColumnId.NAME))
        self.selectionModel().setCurrentIndex(
            idx,
            QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QtCore.QItemSelectionModel.SelectionFlag.Rows,
        )
        self.scrollTo(idx, QtWidgets.QAbstractItemView.ScrollHint.PositionAtCenter)
        return True

    def _on_current_row_changed(
        self,
        current: QtCore.QModelIndex,
        _previous: QtCore.QModelIndex,
    ) -> None:
        entry = self._pkg_model.entry_at(current.row()) if current.isValid() else None
        self.package_selected.emit(entry)

    def _show_header_menu(self, pos: QtCore.QPoint) -> None:
        menu = self.build_columns_menu(self)
        menu.exec(self.horizontalHeader().mapToGlobal(pos))

    def set_queue_model(self, queue: ChangeQueueModel | None) -> None:
        self._queue = queue

    def _show_row_menu(self, pos: QtCore.QPoint) -> None:
        idx = self.indexAt(pos)
        if not idx.isValid():
            return
        entry: CatalogEntry | None = self._pkg_model.entry_at(idx.row())
        if entry is None:
            return

        menu = QtWidgets.QMenu(self)
        if entry.is_flatpak:
            self._show_flatpak_row_menu(menu, entry, pos)
            return

        action_map: dict[QtGui.QAction, PendingAction] = {}
        if entry.status == PackageStatus.AVAILABLE:
            act = menu.addAction(QtGui.QIcon.fromTheme("list-add"), _tr("Mark for installation"))
            action_map[act] = PendingAction.INSTALL
        if entry.status == PackageStatus.UPGRADABLE:
            act = menu.addAction(QtGui.QIcon.fromTheme("software-update-available"), _tr("Mark for upgrade"))
            action_map[act] = PendingAction.UPGRADE
        if entry.status in (PackageStatus.INSTALLED, PackageStatus.UPGRADABLE):
            act_rm = menu.addAction(QtGui.QIcon.fromTheme("edit-delete"), _tr("Mark for removal"))
            action_map[act_rm] = PendingAction.REMOVE
            act_re = menu.addAction(QtGui.QIcon.fromTheme("view-refresh"), _tr("Mark for reinstall"))
            action_map[act_re] = PendingAction.REINSTALL
            act_dg = menu.addAction(QtGui.QIcon.fromTheme("go-down"), _tr("Mark for downgrade"))
            action_map[act_dg] = PendingAction.DOWNGRADE
            act_ds = menu.addAction(QtGui.QIcon.fromTheme("emblem-synchronizing"), _tr("Mark for distro-sync"))
            action_map[act_ds] = PendingAction.DISTRO_SYNC

        unmark_act: QtGui.QAction | None = None
        if self._queue is not None and self._queue.action_for(entry.name, entry.arch) is not None:
            unmark_act = menu.addAction(QtGui.QIcon.fromTheme("edit-undo"), _tr("Remove mark from queue"))

        lock_act: QtGui.QAction | None = None
        reason_actions: dict[QtGui.QAction, str] = {}
        if entry.status in (PackageStatus.INSTALLED, PackageStatus.UPGRADABLE):
            menu.addSeparator()
            is_locked = entry.name in self._pkg_model._locked_names
            lock_act = menu.addAction(
                QtGui.QIcon.fromTheme("object-unlocked" if is_locked else "object-locked"),
                _tr("Unlock version (versionlock)") if is_locked else _tr("Lock version (versionlock)"),
            )
            reason_menu = menu.addMenu(_tr("Install reason"))
            for r_key, r_label in (
                ("user", _tr("Installed by user")),
                ("dependency", _tr("Installed as dependency")),
                ("weak", _tr("Weak dependency")),
            ):
                r_act = reason_menu.addAction(r_label)
                reason_actions[r_act] = r_key

        menu.addSeparator()
        copy_name = menu.addAction(_tr("Copy name"))
        copy_nevra = menu.addAction(_tr("Copy NEVRA"))
        copy_cmd = menu.addAction(_tr("Copy dnf5 info command"))
        menu.addSeparator()
        filter_repo = menu.addAction(_tr("Filter by repository '{}'").format(entry.repo_id))
        filter_repo.setEnabled(bool(entry.repo_id))

        chosen = menu.exec(self.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen in action_map:
            self.mark_action_requested.emit(entry, action_map[chosen])
            return
        if chosen == unmark_act:
            self.unmark_requested.emit(entry)
            return
        if chosen == lock_act:
            self.versionlock_toggle_requested.emit(entry, entry.name not in self._pkg_model._locked_names)
            return
        if chosen in reason_actions:
            self.mark_reason_requested.emit(entry, reason_actions[chosen])
            return

        clipboard = QtWidgets.QApplication.clipboard()
        if chosen == copy_name:
            clipboard.setText(entry.name)
        elif chosen == copy_nevra:
            evr = entry.installed_evr or entry.available_evr
            clipboard.setText(entry.nevra or f"{entry.name}-{evr}.{entry.arch}")
        elif chosen == copy_cmd:
            cmd = CommandPreviewService.package_info(entry.name, entry.arch)
            clipboard.setText(cmd)
            self.command_copied.emit(cmd)
        elif chosen == filter_repo and entry.repo_id:
            self.filter_repo_requested.emit(entry.repo_id)

    def _show_flatpak_row_menu(
        self,
        menu: QtWidgets.QMenu,
        entry: CatalogEntry,
        pos: QtCore.QPoint,
    ) -> None:
        fp_actions: dict[QtGui.QAction, tuple[PendingAction, str]] = {}
        if entry.status == PackageStatus.AVAILABLE:
            act_def = menu.addAction(QtGui.QIcon.fromTheme("list-add"), _tr("Mark for installation"))
            fp_actions[act_def] = (PendingAction.INSTALL, "")
            scope_menu = menu.addMenu(_tr("Install with scope..."))
            act_sys = scope_menu.addAction(_tr("System-wide (--system)"))
            act_usr = scope_menu.addAction(_tr("Current user (--user)"))
            fp_actions[act_sys] = (PendingAction.INSTALL, "system")
            fp_actions[act_usr] = (PendingAction.INSTALL, "user")
        if entry.status == PackageStatus.UPGRADABLE:
            act_up = menu.addAction(QtGui.QIcon.fromTheme("software-update-available"), _tr("Mark for upgrade"))
            fp_actions[act_up] = (PendingAction.UPGRADE, "")
        if entry.status in (PackageStatus.INSTALLED, PackageStatus.UPGRADABLE):
            act_rm = menu.addAction(QtGui.QIcon.fromTheme("edit-delete"), _tr("Mark for removal"))
            fp_actions[act_rm] = (PendingAction.REMOVE, "")
            act_re = menu.addAction(QtGui.QIcon.fromTheme("view-refresh"), _tr("Mark for reinstall"))
            fp_actions[act_re] = (PendingAction.REINSTALL, "")

        unmark_act: QtGui.QAction | None = None
        if self._queue is not None and self._queue.action_for(*entry.key) is not None:
            unmark_act = menu.addAction(QtGui.QIcon.fromTheme("edit-undo"), _tr("Remove mark from queue"))

        menu.addSeparator()
        copy_name = menu.addAction(_tr("Copy name"))
        copy_app_id = menu.addAction(_tr("Copy App ID"))
        copy_cmd = menu.addAction(_tr("Copy flatpak info command"))
        menu.addSeparator()
        filter_remote = menu.addAction(_tr("Filter by remote '{}'").format(entry.repo_id))
        filter_remote.setEnabled(bool(entry.repo_id))

        chosen = menu.exec(self.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen in fp_actions:
            action, scope_override = fp_actions[chosen]
            self.mark_flatpak_action_requested.emit(entry, action, scope_override)
            return
        if chosen == unmark_act:
            self.unmark_requested.emit(entry)
            return

        clipboard = QtWidgets.QApplication.clipboard()
        if chosen == copy_name:
            clipboard.setText(entry.name)
        elif chosen == copy_app_id:
            clipboard.setText(entry.app_id or entry.name)
        elif chosen == copy_cmd:
            cmd = CommandPreviewService.flatpak_info(
                entry.app_id or entry.name,
                remote=entry.repo_id,
                scope=entry.installation or "system",
                is_installed=entry.status != PackageStatus.AVAILABLE,
            )
            clipboard.setText(cmd)
            self.command_copied.emit(cmd)
        elif chosen == filter_remote and entry.repo_id:
            scope = entry.installation or "system"
            self.filter_repo_requested.emit(f"flatpak:{scope}:{entry.repo_id}")
