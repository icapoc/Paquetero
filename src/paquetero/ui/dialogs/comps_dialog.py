"""Comps package groups and desktop environments manager dialog."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import GroupInfo, PendingAction
from paquetero.services.command_preview import CommandPreviewService
from paquetero.services.comps_service import CompsService


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("CompsManagerDialog", text)


class CompsManagerDialog(QtWidgets.QDialog):
    """Permite explorar grupos y entornos comps, filtrarlos o encolar cambios."""

    group_queue_requested = QtCore.Signal(object, object)  # GroupInfo, PendingAction
    group_filter_requested = QtCore.Signal(str)  # group_id

    def __init__(self, comps_service: CompsService, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = comps_service
        self._all_groups: list[GroupInfo] = []
        self._visible_groups: list[GroupInfo] = []
        self._all_envs: list[GroupInfo] = []
        self._visible_envs: list[GroupInfo] = []

        self.setWindowTitle(_tr("Package Groups and Environments (comps)"))
        self.resize(900, 560)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        # Top filter row
        top_row = QtWidgets.QHBoxLayout()
        self._filter_edit = QtWidgets.QLineEdit()
        self._filter_edit.setPlaceholderText(_tr("Filter groups or environments by name or ID..."))
        self._filter_edit.setClearButtonEnabled(True)
        self._filter_edit.textChanged.connect(self._refresh_tables)
        top_row.addWidget(self._filter_edit, 1)

        self._hidden_cb = QtWidgets.QCheckBox(_tr("Show hidden groups"))
        self._hidden_cb.toggled.connect(self.reload)
        top_row.addWidget(self._hidden_cb)

        refresh_btn = QtWidgets.QPushButton(_tr("Reload"))
        refresh_btn.setIcon(QtGui.QIcon.fromTheme("view-refresh"))
        refresh_btn.clicked.connect(self.reload)
        top_row.addWidget(refresh_btn)
        layout.addLayout(top_row)

        # Tabs: Groups / Environments
        self._tabs = QtWidgets.QTabWidget()
        layout.addWidget(self._tabs, 1)

        self._tabs.addTab(self._build_groups_tab(), _tr("Package Groups"))
        self._tabs.addTab(self._build_envs_tab(), _tr("Desktop Environments"))

        # Footer
        footer = QtWidgets.QHBoxLayout()
        self._status_label = QtWidgets.QLabel(_tr("Loading..."))
        footer.addWidget(self._status_label, 1)
        close_btn = QtWidgets.QPushButton(_tr("Close"))
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

        self._service.comps_loaded.connect(self._on_comps_loaded)
        self._service.environment_action_finished.connect(self._on_env_action_finished)
        self._service.error_occurred.connect(self._status_label.setText)

        self.reload()

    def _build_groups_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, tab)

        self._groups_table = QtWidgets.QTableWidget(0, 4)
        self._groups_table.setHorizontalHeaderLabels(
            [_tr("Name"), _tr("ID"), _tr("Status"), _tr("Packages")]
        )
        self._groups_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._groups_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._groups_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._groups_table.setAlternatingRowColors(True)
        self._groups_table.verticalHeader().setVisible(False)
        self._groups_table.horizontalHeader().setStretchLastSection(True)
        self._groups_table.currentCellChanged.connect(lambda *_: self._update_group_detail())
        splitter.addWidget(self._groups_table)

        detail_box = QtWidgets.QWidget()
        d_layout = QtWidgets.QVBoxLayout(detail_box)
        self._group_title = QtWidgets.QLabel(_tr("Select a group"))
        font = self._group_title.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 1)
        self._group_title.setFont(font)
        d_layout.addWidget(self._group_title)

        self._group_desc = QtWidgets.QLabel("")
        self._group_desc.setWordWrap(True)
        d_layout.addWidget(self._group_desc)

        d_layout.addWidget(QtWidgets.QLabel(_tr("Included packages:")))
        self._group_pkgs_list = QtWidgets.QListWidget()
        d_layout.addWidget(self._group_pkgs_list, 1)

        btn_row = QtWidgets.QHBoxLayout()
        self._group_queue_btn = QtWidgets.QPushButton(_tr("Queue installation"))
        self._group_queue_btn.setIcon(QtGui.QIcon.fromTheme("list-add"))
        self._group_queue_btn.setEnabled(False)
        self._group_queue_btn.clicked.connect(self._on_queue_group)
        btn_row.addWidget(self._group_queue_btn)

        self._group_filter_btn = QtWidgets.QPushButton(_tr("View packages in catalog"))
        self._group_filter_btn.setIcon(QtGui.QIcon.fromTheme("view-filter"))
        self._group_filter_btn.setEnabled(False)
        self._group_filter_btn.clicked.connect(self._on_filter_group)
        btn_row.addWidget(self._group_filter_btn)
        d_layout.addLayout(btn_row)

        splitter.addWidget(detail_box)
        splitter.setSizes([470, 410])

        outer = QtWidgets.QVBoxLayout(tab)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.addWidget(splitter)
        return tab

    def _build_envs_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self._envs_table = QtWidgets.QTableWidget(0, 3)
        self._envs_table.setHorizontalHeaderLabels([_tr("Name"), _tr("ID"), _tr("Status")])
        self._envs_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._envs_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._envs_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._envs_table.setAlternatingRowColors(True)
        self._envs_table.verticalHeader().setVisible(False)
        self._envs_table.horizontalHeader().setStretchLastSection(True)
        self._envs_table.currentCellChanged.connect(lambda *_: self._update_env_detail())
        layout.addWidget(self._envs_table, 1)

        self._env_desc = QtWidgets.QLabel("")
        self._env_desc.setWordWrap(True)
        layout.addWidget(self._env_desc)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        self._env_install_btn = QtWidgets.QPushButton(_tr("Install environment..."))
        self._env_install_btn.setIcon(QtGui.QIcon.fromTheme("list-add"))
        self._env_install_btn.setEnabled(False)
        self._env_install_btn.clicked.connect(lambda: self._trigger_env_action("install"))
        btn_row.addWidget(self._env_install_btn)

        self._env_remove_btn = QtWidgets.QPushButton(_tr("Remove environment..."))
        self._env_remove_btn.setIcon(QtGui.QIcon.fromTheme("edit-delete"))
        self._env_remove_btn.setEnabled(False)
        self._env_remove_btn.clicked.connect(lambda: self._trigger_env_action("remove"))
        btn_row.addWidget(self._env_remove_btn)
        layout.addLayout(btn_row)
        return tab

    def reload(self) -> None:
        self._status_label.setText(_tr("Querying groups and environments..."))
        self._service.load_comps(with_hidden=self._hidden_cb.isChecked())

    def _on_comps_loaded(self, groups: list[GroupInfo], envs: list[GroupInfo]) -> None:
        self._all_groups = groups
        self._all_envs = envs
        self._refresh_tables()
        self._status_label.setText(
            _tr("{} groups · {} environments").format(len(groups), len(envs))
        )

    def _refresh_tables(self) -> None:
        needle = self._filter_edit.text().strip().lower()

        self._visible_groups = [
            g
            for g in sorted(self._all_groups, key=lambda x: x.name.lower())
            if not needle or needle in g.name.lower() or needle in g.groupid.lower()
        ]
        self._groups_table.setRowCount(len(self._visible_groups))
        for row, grp in enumerate(self._visible_groups):
            state = _tr("Installed") if grp.installed else _tr("Available")
            if not grp.uservisible:
                state = f"{state} ({_tr('hidden')})"
            vals = (grp.name, grp.groupid, state, str(len(grp.packages)))
            for col, val in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(val)
                if col == 2:
                    item.setForeground(QtGui.QBrush(QtGui.QColor("#27ae60" if grp.installed else "#7f8c8d")))
                self._groups_table.setItem(row, col, item)
        self._groups_table.resizeColumnToContents(0)
        self._groups_table.resizeColumnToContents(1)
        if self._visible_groups:
            self._groups_table.selectRow(0)
        else:
            self._update_group_detail()

        self._visible_envs = [
            e
            for e in sorted(self._all_envs, key=lambda x: x.name.lower())
            if not needle or needle in e.name.lower() or needle in e.groupid.lower()
        ]
        self._envs_table.setRowCount(len(self._visible_envs))
        for row, env in enumerate(self._visible_envs):
            state = _tr("Installed") if env.installed else _tr("Available")
            for col, val in enumerate((env.name, env.groupid, state)):
                item = QtWidgets.QTableWidgetItem(val)
                if col == 2:
                    item.setForeground(QtGui.QBrush(QtGui.QColor("#27ae60" if env.installed else "#7f8c8d")))
                self._envs_table.setItem(row, col, item)
        self._envs_table.resizeColumnToContents(0)
        self._envs_table.resizeColumnToContents(1)
        if self._visible_envs:
            self._envs_table.selectRow(0)
        else:
            self._update_env_detail()

    def _selected_group(self) -> GroupInfo | None:
        row = self._groups_table.currentRow()
        if 0 <= row < len(self._visible_groups):
            return self._visible_groups[row]
        return None

    def _selected_env(self) -> GroupInfo | None:
        row = self._envs_table.currentRow()
        if 0 <= row < len(self._visible_envs):
            return self._visible_envs[row]
        return None

    def _update_group_detail(self) -> None:
        grp = self._selected_group()
        self._group_pkgs_list.clear()
        if grp is None:
            self._group_title.setText(_tr("Select a group"))
            self._group_desc.setText("")
            self._group_queue_btn.setEnabled(False)
            self._group_filter_btn.setEnabled(False)
            return

        self._group_title.setText(f"{grp.name} (@{grp.groupid})")
        self._group_desc.setText(grp.description or "—")
        for pkg in grp.packages:
            self._group_pkgs_list.addItem(pkg)

        if grp.installed:
            self._group_queue_btn.setText(_tr("Queue removal (@{})").format(grp.groupid))
            self._group_queue_btn.setIcon(QtGui.QIcon.fromTheme("edit-delete"))
        else:
            self._group_queue_btn.setText(_tr("Queue installation (@{})").format(grp.groupid))
            self._group_queue_btn.setIcon(QtGui.QIcon.fromTheme("list-add"))
        self._group_queue_btn.setEnabled(True)
        self._group_filter_btn.setEnabled(bool(grp.packages))

    def _update_env_detail(self) -> None:
        env = self._selected_env()
        if env is None:
            self._env_desc.setText("")
            self._env_install_btn.setEnabled(False)
            self._env_remove_btn.setEnabled(False)
            return
        self._env_desc.setText(env.description or f"{env.name} ({env.groupid})")
        self._env_install_btn.setEnabled(not env.installed)
        self._env_remove_btn.setEnabled(env.installed)

    def _on_queue_group(self) -> None:
        grp = self._selected_group()
        if grp is None:
            return
        action = PendingAction.REMOVE if grp.installed else PendingAction.INSTALL
        self.group_queue_requested.emit(grp, action)
        self._status_label.setText(
            _tr("Group '@{}' queued ({}).").format(grp.groupid, action.value)
        )

    def _on_filter_group(self) -> None:
        grp = self._selected_group()
        if grp is None:
            return
        self.group_filter_requested.emit(grp.groupid)
        self.accept()

    def _trigger_env_action(self, action: str) -> None:
        env = self._selected_env()
        if env is None:
            return
        cmd = CommandPreviewService.environment_action(action, env.groupid)
        verb = _tr("install") if action == "install" else _tr("remove")
        reply = QtWidgets.QMessageBox.question(
            self,
            _tr("Confirm environment operation"),
            _tr("Confirm {} for environment '{}' ({})?\n\nEquivalent command:\n{}").format(
                verb, env.name, env.groupid, cmd
            ),
        )
        if reply != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self._status_label.setText(_tr("Running environment action..."))
        self._service.run_environment_action(action, env.groupid)

    def _on_env_action_finished(self, ok: bool, message: str) -> None:
        self._status_label.setText(message)
        if ok:
            self.reload()
        else:
            QtWidgets.QMessageBox.warning(self, _tr("Environment error"), message)
