"""RPM repository, cache, and COPR repository management dialog."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.backend.cli_adapter import CoprRepoEntry
from paquetero.backend.flatpak_adapter import FLATHUB_REPO_URL
from paquetero.models.entities import FlatpakRemoteInfo, RepoInfo
from paquetero.services.command_preview import CommandPreviewService
from paquetero.services.repo_service import RepoService


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("RepoManagerDialog", text)


class RepoManagerDialog(QtWidgets.QDialog):
    """Permite habilitar/deshabilitar repositorios, limpiar caché y gestionar COPR."""

    repos_changed = QtCore.Signal()

    def __init__(
        self,
        repo_service: RepoService,
        parent: QtWidgets.QWidget | None = None,
        *,
        initial_tab: int = 0,
    ) -> None:
        super().__init__(parent)
        self._service = repo_service
        self._all_repos: list[RepoInfo] = []
        self._visible_repos: list[RepoInfo] = []
        self._coprs: list[CoprRepoEntry] = []
        self._flatpak_remotes: list[FlatpakRemoteInfo] = []

        self.setWindowTitle(_tr("Repositories, COPR & Flatpak Remotes"))
        self.resize(940, 610)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        self._tabs = QtWidgets.QTabWidget()
        layout.addWidget(self._tabs, 1)

        self._tabs.addTab(self._build_repos_tab(), _tr("RPM Repositories"))
        self._tabs.addTab(self._build_copr_tab(), _tr("COPR (Community)"))
        self._tabs.addTab(self._build_flatpak_tab(), _tr("Flatpak Remotes"))
        if 0 <= initial_tab < self._tabs.count():
            self._tabs.setCurrentIndex(initial_tab)

        # Command preview + status
        cmd_row = QtWidgets.QHBoxLayout()
        cmd_row.addWidget(QtWidgets.QLabel(_tr("Command:")))
        self._cmd_edit = QtWidgets.QLineEdit()
        self._cmd_edit.setReadOnly(True)
        self._cmd_edit.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        cmd_row.addWidget(self._cmd_edit, 1)
        layout.addLayout(cmd_row)

        footer = QtWidgets.QHBoxLayout()
        self._status_label = QtWidgets.QLabel(_tr("Loading repositories..."))
        footer.addWidget(self._status_label, 1)
        close_btn = QtWidgets.QPushButton(_tr("Close"))
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

        self._service.repos_loaded.connect(self._on_repos_loaded)
        self._service.flatpak_remotes_loaded.connect(self._on_flatpak_remotes_loaded)
        self._service.operation_finished.connect(self._on_operation_finished)
        self._service.log_emitted.connect(lambda _msg, cmd: self._cmd_edit.setText(cmd))
        self._service.error_occurred.connect(self._status_label.setText)

        self.reload()

    def _build_repos_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        # Barra de filtro
        filter_row = QtWidgets.QHBoxLayout()
        self._repo_search = QtWidgets.QLineEdit()
        self._repo_search.setPlaceholderText(_tr("Search repository by ID or name..."))
        self._repo_search.setClearButtonEnabled(True)
        self._repo_search.textChanged.connect(self._refresh_repo_table)
        filter_row.addWidget(self._repo_search, 1)

        self._repo_state_combo = QtWidgets.QComboBox()
        self._repo_state_combo.addItem(_tr("All"), "all")
        self._repo_state_combo.addItem(_tr("Enabled"), "enabled")
        self._repo_state_combo.addItem(_tr("Disabled"), "disabled")
        self._repo_state_combo.currentIndexChanged.connect(self._refresh_repo_table)
        filter_row.addWidget(self._repo_state_combo)
        layout.addLayout(filter_row)

        # Table
        self._repo_table = QtWidgets.QTableWidget(0, 6)
        self._repo_table.setHorizontalHeaderLabels(
            [_tr("Status"), _tr("ID"), _tr("Name"), _tr("Priority"), _tr("GPG"), _tr("Type")]
        )
        self._repo_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._repo_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._repo_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._repo_table.setAlternatingRowColors(True)
        self._repo_table.verticalHeader().setVisible(False)
        self._repo_table.horizontalHeader().setStretchLastSection(False)
        self._repo_table.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self._repo_table.currentCellChanged.connect(lambda *_: self._update_repo_detail())
        layout.addWidget(self._repo_table, 1)

        # Detalle del repo seleccionado
        self._repo_detail_box = QtWidgets.QGroupBox(_tr("Repository details"))
        form = QtWidgets.QFormLayout(self._repo_detail_box)
        self._repo_url_lbl = QtWidgets.QLabel("—")
        self._repo_url_lbl.setWordWrap(True)
        self._repo_url_lbl.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self._repo_gpg_lbl = QtWidgets.QLabel("—")
        form.addRow(_tr("Source / URL:"), self._repo_url_lbl)
        form.addRow(_tr("GPG check:"), self._repo_gpg_lbl)
        layout.addWidget(self._repo_detail_box)

        # Action buttons
        actions_row = QtWidgets.QHBoxLayout()
        self._toggle_repo_btn = QtWidgets.QPushButton(_tr("Enable"))
        self._toggle_repo_btn.setEnabled(False)
        self._toggle_repo_btn.clicked.connect(self._on_toggle_repo)
        actions_row.addWidget(self._toggle_repo_btn)

        actions_row.addStretch()

        actions_row.addWidget(QtWidgets.QLabel(_tr("Cache:")))
        self._cache_combo = QtWidgets.QComboBox()
        self._cache_combo.addItem(_tr("Metadata (metadata)"), "metadata")
        self._cache_combo.addItem(_tr("Expire cache (expire-cache)"), "expire-cache")
        self._cache_combo.addItem(_tr("Packages (packages)"), "packages")
        self._cache_combo.addItem(_tr("All cache (all)"), "all")
        actions_row.addWidget(self._cache_combo)

        self._clean_btn = QtWidgets.QPushButton(_tr("Clean cache and refresh"))
        self._clean_btn.setIcon(QtGui.QIcon.fromTheme("view-refresh"))
        self._clean_btn.clicked.connect(
            lambda: self._service.clean_and_refresh(str(self._cache_combo.currentData()))
        )
        actions_row.addWidget(self._clean_btn)
        layout.addLayout(actions_row)
        return tab

    def _build_copr_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        banner = QtWidgets.QFrame()
        banner.setStyleSheet(
            "QFrame { background-color: rgba(230, 126, 34, 0.16); border: 1px solid #d35400; border-radius: 4px; }"
        )
        b_layout = QtWidgets.QHBoxLayout(banner)
        b_layout.setContentsMargins(8, 6, 8, 6)
        warn_lbl = QtWidgets.QLabel(
            _tr(
                "COPR repositories are maintained by third-party community members and are not "
                "officially reviewed or supported by Fedora. Only enable trusted projects."
            )
        )
        warn_lbl.setWordWrap(True)
        b_layout.addWidget(warn_lbl)
        layout.addWidget(banner)

        add_row = QtWidgets.QHBoxLayout()
        self._copr_project_edit = QtWidgets.QLineEdit()
        self._copr_project_edit.setPlaceholderText(_tr("owner/project (e.g. timlau/yumex-ng)"))
        add_row.addWidget(self._copr_project_edit, 2)

        self._copr_hub_edit = QtWidgets.QLineEdit()
        self._copr_hub_edit.setPlaceholderText(_tr("Optional hub (copr.fedorainfracloud.org)"))
        add_row.addWidget(self._copr_hub_edit, 1)

        self._copr_add_btn = QtWidgets.QPushButton(_tr("Enable COPR..."))
        self._copr_add_btn.setIcon(QtGui.QIcon.fromTheme("list-add"))
        self._copr_add_btn.clicked.connect(self._on_add_copr)
        add_row.addWidget(self._copr_add_btn)
        layout.addLayout(add_row)

        self._copr_table = QtWidgets.QTableWidget(0, 3)
        self._copr_table.setHorizontalHeaderLabels([_tr("Project"), _tr("Hub"), _tr("Status")])
        self._copr_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._copr_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._copr_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._copr_table.setAlternatingRowColors(True)
        self._copr_table.verticalHeader().setVisible(False)
        self._copr_table.horizontalHeader().setStretchLastSection(True)
        self._copr_table.currentCellChanged.connect(lambda *_: self._sync_copr_buttons())
        layout.addWidget(self._copr_table, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        self._copr_toggle_btn = QtWidgets.QPushButton(_tr("Disable"))
        self._copr_toggle_btn.setEnabled(False)
        self._copr_toggle_btn.clicked.connect(self._on_toggle_copr)
        btn_row.addWidget(self._copr_toggle_btn)

        self._copr_remove_btn = QtWidgets.QPushButton(_tr("Remove COPR"))
        self._copr_remove_btn.setIcon(QtGui.QIcon.fromTheme("edit-delete"))
        self._copr_remove_btn.setEnabled(False)
        self._copr_remove_btn.clicked.connect(self._on_remove_copr)
        btn_row.addWidget(self._copr_remove_btn)
        layout.addLayout(btn_row)
        return tab

    def _build_flatpak_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        add_row = QtWidgets.QHBoxLayout()
        self._fp_name_edit = QtWidgets.QLineEdit()
        self._fp_name_edit.setPlaceholderText(_tr("Remote name (e.g. flathub)"))
        add_row.addWidget(self._fp_name_edit, 1)

        self._fp_url_edit = QtWidgets.QLineEdit()
        self._fp_url_edit.setPlaceholderText(_tr("URL or .flatpakrepo (e.g. https://dl.flathub.org/repo/flathub.flatpakrepo)"))
        add_row.addWidget(self._fp_url_edit, 3)

        self._fp_scope_combo = QtWidgets.QComboBox()
        self._fp_scope_combo.addItem(_tr("System (--system)"), "system")
        self._fp_scope_combo.addItem(_tr("User (--user)"), "user")
        add_row.addWidget(self._fp_scope_combo)

        self._fp_add_btn = QtWidgets.QPushButton(_tr("Add remote"))
        self._fp_add_btn.setIcon(QtGui.QIcon.fromTheme("list-add"))
        self._fp_add_btn.clicked.connect(self._on_add_flatpak_remote)
        add_row.addWidget(self._fp_add_btn)

        self._fp_flathub_btn = QtWidgets.QPushButton(_tr("Add Flathub"))
        self._fp_flathub_btn.setToolTip(_tr("Quickly configure the official Flathub remote in the selected scope"))
        self._fp_flathub_btn.clicked.connect(self._on_add_flathub)
        add_row.addWidget(self._fp_flathub_btn)
        layout.addLayout(add_row)

        self._flatpak_table = QtWidgets.QTableWidget(0, 6)
        self._flatpak_table.setHorizontalHeaderLabels(
            [_tr("Status"), _tr("Name"), _tr("Title"), _tr("Scope"), _tr("URL"), _tr("Priority")]
        )
        self._flatpak_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._flatpak_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._flatpak_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._flatpak_table.setAlternatingRowColors(True)
        self._flatpak_table.verticalHeader().setVisible(False)
        self._flatpak_table.horizontalHeader().setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self._flatpak_table.currentCellChanged.connect(lambda *_: self._sync_flatpak_buttons())
        layout.addWidget(self._flatpak_table, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        self._fp_toggle_btn = QtWidgets.QPushButton(_tr("Disable"))
        self._fp_toggle_btn.setEnabled(False)
        self._fp_toggle_btn.clicked.connect(self._on_toggle_flatpak_remote)
        btn_row.addWidget(self._fp_toggle_btn)

        self._fp_remove_btn = QtWidgets.QPushButton(_tr("Remove remote"))
        self._fp_remove_btn.setIcon(QtGui.QIcon.fromTheme("edit-delete"))
        self._fp_remove_btn.setEnabled(False)
        self._fp_remove_btn.clicked.connect(self._on_remove_flatpak_remote)
        btn_row.addWidget(self._fp_remove_btn)
        layout.addLayout(btn_row)
        return tab

    def reload(self) -> None:
        self._status_label.setText(_tr("Loading repositories, COPR, and Flatpak remotes..."))
        self._service.load_all()

    def _on_flatpak_remotes_loaded(self, remotes: list[FlatpakRemoteInfo]) -> None:
        self._flatpak_remotes = sorted(remotes, key=lambda r: (not r.enabled, r.scope, r.name))
        self._refresh_flatpak_table()

    def _on_repos_loaded(self, repos: list[RepoInfo], coprs: list[CoprRepoEntry]) -> None:
        self._all_repos = repos
        self._coprs = coprs
        self._refresh_repo_table()
        self._refresh_copr_table()
        enabled_n = sum(1 for r in repos if r.enabled)
        self._status_label.setText(
            _tr("{} repositories ({} enabled) · {} COPR · {} Flatpak remotes").format(
                len(repos),
                enabled_n,
                len(coprs),
                len(self._flatpak_remotes),
            )
        )

    def _refresh_repo_table(self) -> None:
        needle = self._repo_search.text().strip().lower()
        state_filter = str(self._repo_state_combo.currentData() or "all")

        filtered: list[RepoInfo] = []
        for repo in sorted(self._all_repos, key=lambda r: (not r.enabled, r.id)):
            if state_filter == "enabled" and not repo.enabled:
                continue
            if state_filter == "disabled" and repo.enabled:
                continue
            if needle and needle not in repo.id.lower() and needle not in repo.name.lower():
                continue
            filtered.append(repo)

        self._visible_repos = filtered
        self._repo_table.setRowCount(len(filtered))
        for row, repo in enumerate(filtered):
            state = _tr("Enabled") if repo.enabled else _tr("Disabled")
            gpg = _tr("Yes") if repo.gpgcheck else _tr("No")
            kind = "COPR" if repo.is_copr else _tr("Standard")
            for col, val in enumerate((state, repo.id, repo.name, str(repo.priority), gpg, kind)):
                item = QtWidgets.QTableWidgetItem(val)
                if col == 0:
                    item.setForeground(QtGui.QBrush(QtGui.QColor("#27ae60" if repo.enabled else "#7f8c8d")))
                self._repo_table.setItem(row, col, item)
        self._repo_table.resizeColumnToContents(0)
        self._repo_table.resizeColumnToContents(1)
        self._repo_table.resizeColumnToContents(3)
        self._repo_table.resizeColumnToContents(4)
        self._repo_table.resizeColumnToContents(5)
        if filtered:
            self._repo_table.selectRow(0)
        else:
            self._update_repo_detail()

    def _selected_repo(self) -> RepoInfo | None:
        row = self._repo_table.currentRow()
        if 0 <= row < len(self._visible_repos):
            return self._visible_repos[row]
        return None

    def _update_repo_detail(self) -> None:
        repo = self._selected_repo()
        if repo is None:
            self._repo_url_lbl.setText("—")
            self._repo_gpg_lbl.setText("—")
            self._toggle_repo_btn.setEnabled(False)
            return

        origin = repo.metalink or repo.mirrorlist or ", ".join(repo.baseurl) or "—"
        self._repo_url_lbl.setText(origin)
        self._repo_gpg_lbl.setText(
            _tr("Packages: {} · Metadata: {}").format(
                _tr("Yes") if repo.gpgcheck else _tr("No"),
                _tr("Yes") if repo.repo_gpgcheck else _tr("No"),
            )
        )
        self._toggle_repo_btn.setText(_tr("Disable") if repo.enabled else _tr("Enable"))
        self._toggle_repo_btn.setEnabled(True)

    def _on_toggle_repo(self) -> None:
        repo = self._selected_repo()
        if repo is None:
            return
        self._service.toggle_repo(repo.id, not repo.enabled)

    def _refresh_copr_table(self) -> None:
        self._copr_table.setRowCount(len(self._coprs))
        for row, entry in enumerate(self._coprs):
            state = _tr("Enabled") if entry.enabled else _tr("Disabled")
            for col, val in enumerate((entry.slug, entry.hub, state)):
                item = QtWidgets.QTableWidgetItem(val)
                if col == 2:
                    item.setForeground(QtGui.QBrush(QtGui.QColor("#27ae60" if entry.enabled else "#7f8c8d")))
                self._copr_table.setItem(row, col, item)
        self._copr_table.resizeColumnToContents(0)
        self._copr_table.resizeColumnToContents(1)
        if self._coprs:
            self._copr_table.selectRow(0)
        self._sync_copr_buttons()

    def _selected_copr(self) -> CoprRepoEntry | None:
        row = self._copr_table.currentRow()
        if 0 <= row < len(self._coprs):
            return self._coprs[row]
        return None

    def _sync_copr_buttons(self) -> None:
        entry = self._selected_copr()
        if entry is None:
            self._copr_toggle_btn.setEnabled(False)
            self._copr_remove_btn.setEnabled(False)
            return
        self._copr_toggle_btn.setEnabled(True)
        self._copr_toggle_btn.setText(_tr("Disable") if entry.enabled else _tr("Enable"))
        self._copr_remove_btn.setEnabled(True)

    def _on_add_copr(self) -> None:
        project = self._copr_project_edit.text().strip()
        hub = self._copr_hub_edit.text().strip() or None
        if "/" not in project or project.startswith("/") or project.endswith("/"):
            QtWidgets.QMessageBox.warning(
                self,
                _tr("Invalid COPR format"),
                _tr("Enter the repository in 'owner/project' format."),
            )
            return
        cmd = CommandPreviewService.copr_action("enable", project, hub=hub)
        reply = QtWidgets.QMessageBox.warning(
            self,
            _tr("Confirm third-party COPR repository"),
            _tr(
                "You are about to enable community COPR repository '{}'. "
                "These packages are not officially reviewed by Fedora.\n\nEquivalent command:\n{}"
            ).format(project, cmd),
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            self._copr_project_edit.clear()
            self._service.copr_action("enable", project, hub=hub)

    def _on_toggle_copr(self) -> None:
        entry = self._selected_copr()
        if entry is None:
            return
        action = "disable" if entry.enabled else "enable"
        self._service.copr_action(action, entry.slug, hub=entry.hub)

    def _on_remove_copr(self) -> None:
        entry = self._selected_copr()
        if entry is None:
            return
        self._service.copr_action("remove", entry.slug, hub=entry.hub)

    def _refresh_flatpak_table(self) -> None:
        self._flatpak_table.setRowCount(len(self._flatpak_remotes))
        for row, rem in enumerate(self._flatpak_remotes):
            state = _tr("Enabled") if rem.enabled else _tr("Disabled")
            scope_lbl = _tr("User") if rem.scope == "user" else _tr("System")
            vals = (state, rem.name, rem.title or rem.name, scope_lbl, rem.url or "—", str(rem.priority))
            for col, val in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(val)
                if col == 0:
                    item.setForeground(QtGui.QBrush(QtGui.QColor("#27ae60" if rem.enabled else "#7f8c8d")))
                self._flatpak_table.setItem(row, col, item)
        self._flatpak_table.resizeColumnToContents(0)
        self._flatpak_table.resizeColumnToContents(1)
        self._flatpak_table.resizeColumnToContents(3)
        self._flatpak_table.resizeColumnToContents(5)
        if self._flatpak_remotes:
            self._flatpak_table.selectRow(0)
        self._sync_flatpak_buttons()

    def _selected_flatpak_remote(self) -> FlatpakRemoteInfo | None:
        row = self._flatpak_table.currentRow()
        if 0 <= row < len(self._flatpak_remotes):
            return self._flatpak_remotes[row]
        return None

    def _sync_flatpak_buttons(self) -> None:
        rem = self._selected_flatpak_remote()
        if rem is None:
            self._fp_toggle_btn.setEnabled(False)
            self._fp_remove_btn.setEnabled(False)
            return
        self._fp_toggle_btn.setEnabled(True)
        self._fp_toggle_btn.setText(_tr("Disable") if rem.enabled else _tr("Enable"))
        self._fp_remove_btn.setEnabled(True)

    def _on_add_flatpak_remote(self) -> None:
        name = self._fp_name_edit.text().strip()
        url = self._fp_url_edit.text().strip()
        scope = str(self._fp_scope_combo.currentData() or "system")
        if not name or not url:
            QtWidgets.QMessageBox.warning(
                self,
                _tr("Incomplete Flatpak remote"),
                _tr("Enter both the remote name and its repository or .flatpakrepo URL."),
            )
            return
        self._fp_name_edit.clear()
        self._fp_url_edit.clear()
        self._service.add_flatpak_remote(name, url, scope=scope)

    def _on_add_flathub(self) -> None:
        scope = str(self._fp_scope_combo.currentData() or "system")
        self._service.add_flatpak_remote("flathub", FLATHUB_REPO_URL, scope=scope)

    def _on_toggle_flatpak_remote(self) -> None:
        rem = self._selected_flatpak_remote()
        if rem is None:
            return
        self._service.toggle_flatpak_remote(rem.name, not rem.enabled, scope=rem.scope)

    def _on_remove_flatpak_remote(self) -> None:
        rem = self._selected_flatpak_remote()
        if rem is None:
            return
        reply = QtWidgets.QMessageBox.question(
            self,
            _tr("Remove Flatpak remote"),
            _tr("Remove Flatpak remote '{}' ({})?").format(rem.name, rem.scope),
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            self._service.remove_flatpak_remote(rem.name, scope=rem.scope)

    def _on_operation_finished(self, ok: bool, message: str) -> None:
        self._status_label.setText(message)
        if ok:
            self.reload()
            self.repos_changed.emit()
        else:
            QtWidgets.QMessageBox.warning(self, _tr("Repository error"), message)
