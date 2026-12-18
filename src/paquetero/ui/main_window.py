"""Main three-zone window for Paquetero (filters, virtualized table, details, queue, console)."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.change_queue import ChangeQueueModel
from paquetero.models.entities import (
    CatalogEntry,
    FilterCriteria,
    FlatpakRemoteInfo,
    FlatpakScope,
    GpgKeyRequest,
    GroupInfo,
    OfflineStatus,
    PackageDetail,
    PackageStatus,
    PackageSummary,
    PendingAction,
    QueuedChange,
    RepoInfo,
    ResolvedItem,
    ResolvedTransaction,
    TransactionProgressEvent,
)
from paquetero.models.package_table_model import ColumnId, PackageTableModel
from paquetero.services.catalog_service import CatalogService
from paquetero.services.command_preview import CommandPreviewService
from paquetero.services.comps_service import CompsService
from paquetero.services.repo_service import RepoService
from paquetero.services.system_service import SystemService
from paquetero.services.transaction_service import TransactionService
from paquetero.ui.command_palette import CommandPaletteDialog, PaletteAction
from paquetero.ui.detail_panel import DetailPanel
from paquetero.ui.dialogs import (
    AboutDialog,
    AdvisoriesDialog,
    AutoremoveDialog,
    CompsManagerDialog,
    CriticalRemovalWarningDialog,
    GpgKeyConfirmDialog,
    HistoryDialog,
    OfflineManagerDialog,
    PreferencesDialog,
    QueueDialog,
    RepoManagerDialog,
    TransactionProgressDialog,
    TransactionReviewDialog,
    VersionlockDialog,
)
from paquetero.ui.log_console import LogConsole
from paquetero.ui.package_table import PackageTableView
from paquetero.ui.queue_bar import QueueBar
from paquetero.ui.sidebar import FilterSidebar
from paquetero.ui.theme import VALID_THEMES, apply_theme, get_theme_icon


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("MainWindow", text)


class MainWindow(QtWidgets.QMainWindow):
    """Ventana principal con filtros, tabla virtualizada, detalle, cola Synaptic y consola."""

    def __init__(
        self,
        catalog_service: CatalogService,
        *,
        queue: ChangeQueueModel | None = None,
        tx_service: TransactionService | None = None,
        comps_service: CompsService | None = None,
        repo_service: RepoService | None = None,
        system_service: SystemService | None = None,
        mode_label: str = "Mock",
        settings: QtCore.QSettings | None = None,
        persist_settings: bool = False,
        style_override: str | None = None,
        theme_override: str | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = catalog_service
        self._settings = settings
        self._persist_settings = persist_settings
        self._style_override = style_override
        self._theme_override = theme_override
        self._theme_preference = theme_override if theme_override in VALID_THEMES else "system"
        self.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.NoContextMenu)
        self._queue = queue or ChangeQueueModel(self)
        self._tx_service = tx_service or TransactionService(
            bridge=catalog_service._bridge,
            backend=catalog_service._backend,
            queue=self._queue,
            parent=self,
        )
        self._comps_service = comps_service or CompsService(
            bridge=catalog_service._bridge,
            backend=catalog_service._backend,
            parent=self,
        )
        self._repo_service = repo_service or RepoService(
            bridge=catalog_service._bridge,
            backend=catalog_service._backend,
            parent=self,
        )
        self._system_service = system_service or SystemService(
            bridge=catalog_service._bridge,
            backend=catalog_service._backend,
            parent=self,
        )
        self._mode_label = mode_label
        self._entries: list[CatalogEntry] = []
        self._flatpak_remotes: list[FlatpakRemoteInfo] = []
        self._active_search_req_id = 0
        self._restricted_keys: frozenset[tuple[str, str]] | None = None

        self._source_filter = "all"
        self._show_runtimes = False
        self._status_filter = "all"
        self._arch_filter = "all"
        self._repo_filter = ""
        self._group_filter = ""
        self._flatpak_scope_preference = str(FlatpakScope.SYSTEM)
        self._tx_service.default_flatpak_scope = self._flatpak_scope_preference

        self._nav_history: list[tuple[str, str]] = []
        self._nav_index = -1
        self._navigating_history = False
        self._last_selected_key: tuple[str, str] | None = None
        self._last_tx_offline = False

        self._review_dialog: TransactionReviewDialog | None = None
        self._progress_dialog: TransactionProgressDialog | None = None

        self.setWindowTitle(_tr("Paquetero — RPM & Flatpak Package Manager"))
        self.resize(1340, 860)
        self.setAcceptDrops(True)

        self._model = PackageTableModel(self)
        self._model.bind_queue(self._queue)

        self._search_timer = QtCore.QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self._apply_search_now)

        self._build_toolbar()
        self._build_central_ui()
        self._build_status_bar()
        self._build_shortcuts()
        self._connect_signals()

    @property
    def queue(self) -> ChangeQueueModel:
        return self._queue

    def _build_toolbar(self) -> None:
        toolbar = QtWidgets.QToolBar(_tr("Main Toolbar"), self)
        toolbar.setObjectName("MainToolBar")
        toolbar.setAutoFillBackground(True)
        toolbar.setBackgroundRole(QtGui.QPalette.ColorRole.Window)
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setIconSize(QtCore.QSize(18, 18))
        toolbar.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toolbar.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.PreventContextMenu)
        toggle_act = toolbar.toggleViewAction()
        toggle_act.setVisible(False)
        toggle_act.setEnabled(False)
        self._main_toolbar = toolbar

        self._search_edit = QtWidgets.QLineEdit()
        self._search_edit.setPlaceholderText(_tr("Search packages... (Ctrl+F)"))
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setMinimumWidth(190)
        self._search_edit.textChanged.connect(self._on_search_text_changed)
        self._search_edit.returnPressed.connect(self._apply_search_now)
        toolbar.addWidget(self._search_edit)

        self._search_mode_combo = QtWidgets.QComboBox()
        self._search_mode_combo.addItem(_tr("Name & summary"), "name_summary")
        self._search_mode_combo.addItem(_tr("File"), "file")
        self._search_mode_combo.addItem(_tr("Provides"), "provides")
        self._search_mode_combo.currentIndexChanged.connect(self._on_search_mode_changed)
        toolbar.addWidget(self._search_mode_combo)

        toolbar.addSeparator()

        self._upgrade_all_action = QtGui.QAction(
            get_theme_icon(("software-update-available", "system-software-update", "view-refresh")),
            _tr("Upgrade all"),
            self,
        )
        self._upgrade_all_action.setToolTip(_tr("Mark all available package upgrades (Ctrl+Shift+U)"))
        self._upgrade_all_action.setVisible(False)
        self._upgrade_all_action.triggered.connect(self.mark_all_upgrades)
        toolbar.addAction(self._upgrade_all_action)

        self._install_rpm_action = QtGui.QAction(
            get_theme_icon(("application-x-rpm", "package-x-generic", "document-open")),
            _tr("Install file..."),
            self,
        )
        self._install_rpm_action.setToolTip(_tr("Select a local .rpm, .flatpak, or .flatpakref file to install (Ctrl+O)"))
        self._install_rpm_action.triggered.connect(self.prompt_local_rpm)
        toolbar.addAction(self._install_rpm_action)

        self._tools_btn = QtWidgets.QToolButton()
        self._tools_btn.setText(_tr("Tools"))
        self._tools_btn.setIcon(get_theme_icon(("preferences-system", "configure", "emblem-system")))
        self._tools_btn.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self._tools_btn.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._tools_menu = QtWidgets.QMenu(self._tools_btn)

        self._comps_action = QtGui.QAction(
            get_theme_icon(("view-group", "applications-other", "view-grid-symbolic")),
            f"{_tr('Groups')} (Ctrl+G)",
            self,
        )
        self._comps_action.setToolTip(_tr("Manage comps groups and environments (Ctrl+G)"))
        self._comps_action.triggered.connect(self.open_comps_dialog)
        self._tools_menu.addAction(self._comps_action)

        self._repos_action = QtGui.QAction(
            get_theme_icon(("folder-remote", "network-server")),
            f"{_tr('Repositories')} (Ctrl+R)",
            self,
        )
        self._repos_action.setToolTip(_tr("Manage RPM repositories, cache, and COPR (Ctrl+R)"))
        self._repos_action.triggered.connect(self.open_repos_dialog)
        self._tools_menu.addAction(self._repos_action)

        self._tools_menu.addSeparator()
        self._tools_menu.addAction(
            get_theme_icon(("security-high", "security-high-symbolic", "dialog-warning")),
            _tr("Security Advisories and Errata (Ctrl+E)"),
            self.open_advisories_dialog,
        )
        self._tools_menu.addAction(
            get_theme_icon(("view-history", "document-open-recent", "edit-undo")),
            _tr("Transaction History (Ctrl+H)"),
            self.open_history_dialog,
        )
        self._tools_menu.addAction(
            get_theme_icon(("system-reboot", "system-restart", "view-refresh")),
            _tr("Offline Updates..."),
            self.open_offline_dialog,
        )
        self._tools_menu.addSeparator()
        self._tools_menu.addAction(
            get_theme_icon(("edit-clear-history", "edit-clear-all", "edit-clear")),
            _tr("Clean Unneeded Packages (Autoremove)..."),
            self.open_autoremove_dialog,
        )
        self._tools_menu.addAction(
            get_theme_icon(("object-locked", "changes-prevent", "system-lock-screen")),
            _tr("Version Locks (versionlock)..."),
            self.open_versionlock_dialog,
        )
        self._tools_menu.addSeparator()

        self._palette_action = QtGui.QAction(
            get_theme_icon(("edit-find", "edit-find-symbolic")),
            _tr("Command palette (Ctrl+K)"),
            self,
        )
        self._palette_action.setToolTip(_tr("Command palette (Ctrl+K)"))
        self._palette_action.triggered.connect(self.open_command_palette)
        self._tools_menu.addAction(self._palette_action)

        self._tools_menu.addSeparator()
        self._tools_menu.addAction(
            get_theme_icon(("preferences-system", "configure", "applications-system")),
            _tr("Preferences... (Ctrl+,)"),
            self.open_preferences_dialog,
        )
        self._tools_menu.addAction(
            get_theme_icon(("help-about", "help-about-symbolic", "dialog-information")),
            _tr("About Paquetero..."),
            self.open_about_dialog,
        )
        self._columns_menu: QtWidgets.QMenu | None = None
        self._tools_btn.setMenu(self._tools_menu)
        toolbar.addWidget(self._tools_btn)

        toolbar.addSeparator()

        self._reload_action = QtGui.QAction(
            get_theme_icon(("view-refresh", "view-refresh-symbolic")),
            _tr("Reload"),
            self,
        )
        self._reload_action.setToolTip(_tr("Reload package catalog (F5)"))
        self._reload_action.triggered.connect(lambda: self.reload_catalog(force_refresh=True))
        toolbar.addAction(self._reload_action)

        self._console_action = QtGui.QAction(
            get_theme_icon(("utilities-terminal", "utilities-terminal-symbolic")),
            _tr("Console"),
            self,
        )
        self._console_action.setToolTip(_tr("Show or hide dnf5 console (Ctrl+L)"))
        self._console_action.setCheckable(True)
        self._console_action.toggled.connect(self.set_console_visible)
        toolbar.addAction(self._console_action)

        spacer = QtWidgets.QWidget()
        spacer.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        toolbar.addWidget(spacer)

        self._mode_badge = QtWidgets.QLabel(f" {self._mode_label} ")
        self._mode_badge.setObjectName("ModeBadge")
        toolbar.addWidget(self._mode_badge)

    def createPopupMenu(self) -> QtWidgets.QMenu | None:
        """Evita que el menú contextual oculte la barra de herramientas principal."""
        return None

    def _build_central_ui(self) -> None:
        central = QtWidgets.QWidget()
        root_layout = QtWidgets.QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        root_layout.addWidget(self._main_toolbar)

        self.offline_banner = QtWidgets.QFrame()
        self.offline_banner.setStyleSheet(
            "QFrame { background-color: rgba(61, 174, 233, 0.16); border-bottom: 1px solid #3daee9; }"
        )
        ob_layout = QtWidgets.QHBoxLayout(self.offline_banner)
        ob_layout.setContentsMargins(10, 4, 10, 4)
        self._offline_banner_label = QtWidgets.QLabel(
            _tr("An offline update is scheduled to apply on the next reboot.")
        )
        ob_font = self._offline_banner_label.font()
        ob_font.setBold(True)
        self._offline_banner_label.setFont(ob_font)
        ob_layout.addWidget(self._offline_banner_label, 1)
        ob_btn = QtWidgets.QPushButton(_tr("Manage offline..."))
        ob_btn.clicked.connect(self.open_offline_dialog)
        ob_layout.addWidget(ob_btn)
        self.offline_banner.setVisible(False)
        root_layout.addWidget(self.offline_banner)

        self._outer_v_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self._main_h_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)

        self.sidebar = FilterSidebar()
        self._main_h_splitter.addWidget(self.sidebar)

        self._right_v_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.package_table = PackageTableView(self._model, queue=self._queue)
        self.detail_panel = DetailPanel()
        self._right_v_splitter.addWidget(self.package_table)
        self._right_v_splitter.addWidget(self.detail_panel)
        self._right_v_splitter.setStretchFactor(0, 3)
        self._right_v_splitter.setStretchFactor(1, 2)
        self._right_v_splitter.setSizes([420, 290])

        self._main_h_splitter.addWidget(self._right_v_splitter)
        self._main_h_splitter.setStretchFactor(0, 0)
        self._main_h_splitter.setStretchFactor(1, 1)
        self._main_h_splitter.setSizes([255, 1085])

        self._columns_menu = self.package_table.build_columns_menu(self._tools_menu)
        self._columns_menu.setTitle(_tr("Columns"))
        self._columns_menu.setIcon(
            get_theme_icon(("view-column", "view-list-details", "view-list-symbolic"))
        )
        self._tools_menu.insertMenu(self._palette_action, self._columns_menu)

        self.log_console = LogConsole()
        self.log_console.setVisible(False)

        self._outer_v_splitter.addWidget(self._main_h_splitter)
        self._outer_v_splitter.addWidget(self.log_console)
        self._outer_v_splitter.setStretchFactor(0, 4)
        self._outer_v_splitter.setStretchFactor(1, 1)
        self._outer_v_splitter.setSizes([700, 140])

        root_layout.addWidget(self._outer_v_splitter, 1)

        self.queue_bar = QueueBar(self._queue)
        root_layout.addWidget(self.queue_bar)

        self.setCentralWidget(central)

    def _build_status_bar(self) -> None:
        status = QtWidgets.QStatusBar(self)
        self.setStatusBar(status)

        self._status_label = QtWidgets.QLabel(_tr("Ready"))
        status.addWidget(self._status_label, 1)

        self._progress_bar = QtWidgets.QProgressBar()
        self._progress_bar.setMaximumWidth(180)
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setVisible(False)
        status.addPermanentWidget(self._progress_bar)

    def _build_shortcuts(self) -> None:
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+F"), self, self._focus_search)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+K"), self, self.open_command_palette)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+L"), self, self._toggle_console)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+O"), self, self.prompt_local_rpm)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+G"), self, self.open_comps_dialog)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+R"), self, self.open_repos_dialog)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+E"), self, self.open_advisories_dialog)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+H"), self, self.open_history_dialog)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Shift+U"), self, self.mark_all_upgrades)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Return"), self, self.apply_queue)
        QtGui.QShortcut(QtGui.QKeySequence("F5"), self, lambda: self.reload_catalog(force_refresh=True))
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+,"), self, self.open_preferences_dialog)
        QtGui.QShortcut(QtGui.QKeySequence("Alt+Left"), self, self.navigate_back)
        QtGui.QShortcut(QtGui.QKeySequence("Alt+Right"), self, self.navigate_forward)

    def _connect_signals(self) -> None:
        self.sidebar.filters_changed.connect(self._on_sidebar_filters_changed)
        self.package_table.package_selected.connect(self._on_package_selected)
        self.package_table.filter_repo_requested.connect(self._on_filter_repo_requested)
        self.package_table.command_copied.connect(
            lambda cmd: self.log_console.append_log(_tr("Command copied to clipboard"), cmd)
        )
        self.package_table.mark_action_requested.connect(self.mark_entry_for)
        self.package_table.mark_flatpak_action_requested.connect(self.mark_entry_for)
        self.package_table.unmark_requested.connect(self.unmark_entry)
        self.package_table.versionlock_toggle_requested.connect(self._on_versionlock_toggle)
        self.package_table.mark_reason_requested.connect(self._on_mark_reason)

        self.detail_panel.dependency_clicked.connect(self._on_dependency_clicked)
        self.detail_panel.package_link_clicked.connect(self._on_package_link_clicked)
        self.detail_panel.navigate_back_requested.connect(self.navigate_back)
        self.detail_panel.navigate_forward_requested.connect(self.navigate_forward)

        self.queue_bar.apply_requested.connect(self.apply_queue)
        self.queue_bar.clear_requested.connect(self._queue.clear)
        self.queue_bar.inspect_queue_requested.connect(self.open_queue_dialog)

        self._service.loading_started.connect(self._on_loading_started)
        self._service.loading_progress.connect(self._on_loading_progress)
        self._service.flatpak_remotes_ready.connect(self._on_flatpak_remotes_ready)
        self._service.catalog_ready.connect(self._on_catalog_ready)
        self._service.detail_ready.connect(self._on_detail_ready)
        self._service.search_ready.connect(self._on_search_ready)
        self._service.dependency_resolved.connect(self._on_dependency_resolved)
        self._service.log_emitted.connect(self.log_console.append_log)
        self._service.error_occurred.connect(self._on_service_error)

        self._tx_service.resolve_started.connect(self._on_resolve_started)
        self._tx_service.resolve_ready.connect(self._on_resolve_ready)
        self._tx_service.resolve_failed.connect(self._on_resolve_failed)
        self._tx_service.progress_updated.connect(self._on_tx_progress)
        self._tx_service.gpg_key_requested.connect(self._on_gpg_key_requested)
        self._tx_service.transaction_finished.connect(self._on_tx_finished)
        self._tx_service.log_emitted.connect(self.log_console.append_log)
        self._comps_service.log_emitted.connect(self.log_console.append_log)
        self._repo_service.log_emitted.connect(self.log_console.append_log)
        self._system_service.log_emitted.connect(self.log_console.append_log)
        self._system_service.versionlocks_loaded.connect(self._on_versionlocks_loaded)
        self._system_service.offline_status_loaded.connect(self._on_offline_status_loaded)
        self._system_service.operation_finished.connect(self._on_system_op_finished)

    # --- Acciones Synaptic y .rpm local ---

    def mark_entry_for(
        self,
        entry: CatalogEntry,
        action: PendingAction,
        scope_override: str = "",
    ) -> None:
        if entry.is_flatpak:
            scope = scope_override or entry.installation or self._flatpak_scope_preference
            spec = entry.ref or entry.app_id or entry.name
            self._queue.mark(
                QueuedChange(
                    action=action,
                    name=entry.name,
                    arch=entry.arch,
                    spec=spec,
                    summary=entry.summary,
                    source="flatpak",
                    app_id=entry.app_id,
                    branch=entry.branch,
                    remote=entry.repo_id or entry.from_repo_id,
                    installation=scope,
                    entry_key=entry.key[0],
                    install_size=entry.install_size,
                    download_size=entry.download_size,
                )
            )
            cmd = CommandPreviewService.transaction_command(
                self._queue.all_changes(),
                default_scope=self._flatpak_scope_preference,
            )
            self.log_console.append_log(
                _tr("Marked Flatpak '{}' ({}) for {}").format(entry.app_id or entry.name, scope, action.value),
                cmd,
            )
            return

        spec = f"{entry.name}.{entry.arch}" if entry.arch else entry.name
        self._queue.mark(
            QueuedChange(
                action=action,
                name=entry.name,
                arch=entry.arch,
                spec=spec,
                summary=entry.summary,
            )
        )
        cmd = CommandPreviewService.transaction_command(
            self._queue.all_changes(),
            default_scope=self._flatpak_scope_preference,
        )
        self.log_console.append_log(_tr("Marked '{}' for {}").format(spec, action.value), cmd)

    def unmark_entry(self, entry: CatalogEntry) -> None:
        self._queue.unmark(entry.key)

    def mark_all_upgrades(self) -> None:
        added = self._queue.mark_all_upgradable(self._entries)
        if added > 0:
            cmd = CommandPreviewService.transaction_command(
                self._queue.all_changes(),
                default_scope=self._flatpak_scope_preference,
            )
            self.log_console.append_log(
                _tr("Marked {} upgradable packages.").format(added),
                cmd,
            )
        else:
            self._status_label.setText(_tr("No pending upgradable packages to mark."))

    def prompt_local_rpm(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            _tr("Select Local Package File"),
            "",
            _tr("Package files (*.rpm *.flatpak *.flatpakref);;RPM packages (*.rpm);;Flatpak files (*.flatpak *.flatpakref)"),
        )
        if not path:
            return
        lower = path.lower()
        if lower.endswith((".flatpak", ".flatpakref")):
            self.queue_local_flatpak(path)
        else:
            self.queue_local_rpm(path)

    def queue_local_rpm(self, path: str) -> None:
        def _on_inspected(pkg: PackageSummary) -> None:
            self._queue.mark(
                QueuedChange(
                    action=PendingAction.INSTALL_LOCAL_RPM,
                    name=pkg.name,
                    arch=pkg.arch,
                    spec=path,
                    summary=pkg.summary,
                    local_path=path,
                )
            )
            cmd = CommandPreviewService.transaction_command(
                self._queue.all_changes(),
                default_scope=self._flatpak_scope_preference,
            )
            self.log_console.append_log(_tr("Queued local package: {}").format(path), cmd)

        self._tx_service.inspect_local_rpm(path, _on_inspected)

    def queue_local_flatpak(self, path: str) -> None:
        def _on_inspected(pkg: PackageSummary) -> None:
            scope = self._flatpak_scope_preference
            self._queue.mark(
                QueuedChange(
                    action=PendingAction.INSTALL_LOCAL_FLATPAK,
                    name=pkg.name,
                    arch=pkg.arch,
                    spec=path,
                    summary=pkg.summary,
                    local_path=path,
                    source="flatpak",
                    app_id=pkg.app_id,
                    branch=pkg.branch,
                    remote=pkg.repo_id,
                    installation=scope,
                    entry_key=path,
                    install_size=pkg.install_size,
                    download_size=pkg.download_size,
                )
            )
            cmd = CommandPreviewService.transaction_command(
                self._queue.all_changes(),
                default_scope=self._flatpak_scope_preference,
            )
            self.log_console.append_log(_tr("Queued local Flatpak: {}").format(path), cmd)

        self._tx_service.inspect_local_flatpak(path, _on_inspected)

    def open_queue_dialog(self) -> None:
        dlg = QueueDialog(self._queue, self)
        dlg.apply_requested.connect(self.apply_queue)
        dlg.exec()

    def apply_queue(self) -> None:
        if self._queue.is_empty:
            return
        self._tx_service.resolve_queue(allow_erasing=False)

    def _on_resolve_started(self) -> None:
        self._progress_bar.setVisible(True)
        self._status_label.setText(_tr("Resolving transaction dependencies..."))

    def _on_resolve_failed(self, message: str) -> None:
        self._progress_bar.setVisible(False)
        self._status_label.setText(message)
        QtWidgets.QMessageBox.warning(self, _tr("Resolution error"), message)

    def _on_resolve_ready(
        self,
        resolved: ResolvedTransaction,
        critical_items: list[ResolvedItem],
        dnf5_cmd: str,
    ) -> None:
        self._progress_bar.setVisible(False)
        self._update_status_summary()

        # Si el diálogo de revisión ya está abierto (re-resolución por --allowerasing), actualizarlo
        if self._review_dialog is not None and self._review_dialog.isVisible():
            self._review_dialog.set_resolved(resolved, critical_items, dnf5_cmd)
            return

        dlg = TransactionReviewDialog(resolved, critical_items, dnf5_cmd, self)
        self._review_dialog = dlg
        dlg.re_resolve_requested.connect(lambda allow: self._tx_service.resolve_queue(allow_erasing=allow))
        try:
            accepted = dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted
            comment = dlg.comment
            offline_mode = dlg.offline_mode
        finally:
            self._review_dialog = None

        if not accepted:
            self._tx_service.reset_goal()
            return

        if critical_items:
            warn_dlg = CriticalRemovalWarningDialog(critical_items, self)
            if warn_dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                self._tx_service.reset_goal()
                return

        self._last_tx_offline = offline_mode
        prog_dlg = TransactionProgressDialog(self, offline_mode=offline_mode)
        self._progress_dialog = prog_dlg
        prog_dlg.cancel_requested.connect(self._tx_service.cancel_running)
        prog_dlg.reboot_requested.connect(self._on_offline_reboot_requested)
        prog_dlg.offline_deferred.connect(self._on_offline_deferred)
        self._tx_service.execute_resolved(comment=comment, offline=offline_mode)
        prog_dlg.exec()
        self._progress_dialog = None

    def _on_offline_reboot_requested(self) -> None:
        self._system_service.reboot_for_offline_update()

    def _on_offline_deferred(self) -> None:
        self._system_service.notify_offline_scheduled(
            _tr("Paquetero — Offline Update Scheduled"),
            _tr("Updates have been downloaded and scheduled. They will be applied on the next reboot."),
        )
        self._status_label.setText(
            _tr("Offline update scheduled: updates will be applied on the next reboot.")
        )

    def _on_tx_progress(self, event: TransactionProgressEvent) -> None:
        if self._progress_dialog is not None:
            self._progress_dialog.handle_event(event)

    def _on_gpg_key_requested(self, req: GpgKeyRequest) -> None:
        dlg = GpgKeyConfirmDialog(req, self._progress_dialog or self)
        confirmed = dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted
        self._tx_service.submit_gpg_decision(req.key_id, confirmed)

    def _on_tx_finished(self, success: bool, message: str) -> None:
        if self._progress_dialog is not None:
            self._progress_dialog.mark_finished(success, message)
        if success:
            self._queue.clear()
            self.reload_catalog(force_refresh=True)
            self._system_service.load_offline_status()
        self._status_label.setText(message)

    # --- Acciones de catálogo y vista ---

    def open_advisories_dialog(self) -> None:
        dlg = AdvisoriesDialog(self._system_service, self)
        dlg.packages_upgrade_requested.connect(self._on_advisory_packages_requested)
        dlg.exec()

    def open_history_dialog(self) -> None:
        dlg = HistoryDialog(self._system_service, self)
        dlg.history_changed.connect(self.reload_catalog)
        dlg.exec()

    def open_offline_dialog(self) -> None:
        dlg = OfflineManagerDialog(self._system_service, self)
        dlg.offline_changed.connect(self._system_service.load_offline_status)
        dlg.exec()

    def open_versionlock_dialog(self) -> None:
        dlg = VersionlockDialog(self._system_service, self)
        dlg.versionlocks_changed.connect(self._system_service.load_versionlocks)
        dlg.exec()

    def open_autoremove_dialog(self) -> None:
        candidates = [e for e in self._entries if e.is_unneeded]
        dlg = AutoremoveDialog(candidates, self)
        dlg.autoremove_queue_requested.connect(self._on_autoremove_requested)
        dlg.exec()

    def _on_advisory_packages_requested(self, pkg_names: list[str]) -> None:
        name_set = set(pkg_names)
        for entry in self._entries:
            if entry.name in name_set:
                if entry.status == PackageStatus.UPGRADABLE:
                    self.mark_entry_for(entry, PendingAction.UPGRADE)
                elif entry.status == PackageStatus.AVAILABLE:
                    self.mark_entry_for(entry, PendingAction.INSTALL)

    def _on_autoremove_requested(self, candidates: list[CatalogEntry]) -> None:
        for entry in candidates:
            self.mark_entry_for(entry, PendingAction.REMOVE)

    def _on_versionlock_toggle(self, entry: CatalogEntry, lock: bool) -> None:
        self._system_service.run_versionlock_action("add" if lock else "delete", [entry.name])

    def _on_mark_reason(self, entry: CatalogEntry, reason: str) -> None:
        self._system_service.change_install_reason(reason, [entry.name])

    def _on_versionlocks_loaded(self, entries: list[object]) -> None:
        names = {
            getattr(item, "package_spec", "").split("-")[0]
            if "-" in getattr(item, "package_spec", "") and any(ch.isdigit() for ch in getattr(item, "package_spec", ""))
            else getattr(item, "package_spec", "")
            for item in entries
        }
        # Conservar coincidencia exacta también (p. ej. "kernel-core")
        exact = {getattr(item, "package_spec", "") for item in entries}
        self._model.set_locked_packages(exact | names)

    def _on_offline_status_loaded(self, status: OfflineStatus) -> None:
        self.offline_banner.setVisible(status.is_pending)

    def _on_system_op_finished(self, ok: bool, message: str) -> None:
        self._status_label.setText(message)
        if ok:
            self._system_service.load_versionlocks()
            self._system_service.load_offline_status()
            if "Reason updated" in message or "Motivo actualizado" in message or "history" in message.lower():
                self.reload_catalog()

    def open_comps_dialog(self) -> None:
        dlg = CompsManagerDialog(self._comps_service, self)
        dlg.group_queue_requested.connect(self.mark_group_for)
        dlg.group_filter_requested.connect(lambda gid: self.sidebar.select_facet("group", gid))
        dlg.exec()

    def open_repos_dialog(self, *, initial_tab: int = 0) -> None:
        dlg = RepoManagerDialog(self._repo_service, self, initial_tab=initial_tab)
        dlg.repos_changed.connect(self.reload_catalog)
        dlg.exec()

    def mark_group_for(self, group: GroupInfo, action: PendingAction) -> None:
        spec = f"@{group.groupid}"
        self._queue.mark(
            QueuedChange(
                action=action,
                name=spec,
                arch="group",
                spec=spec,
                summary=group.name,
            )
        )
        cmd = CommandPreviewService.transaction_command(self._queue.all_changes())
        self.log_console.append_log(_tr("Group '{}' marked for {}").format(spec, action.value), cmd)

    def reload_catalog(self, _checked: bool = False, *, force_refresh: bool = False) -> None:
        self._service.load_catalog(force_refresh=force_refresh)

    def set_console_visible(self, visible: bool) -> None:
        self.log_console.setVisible(visible)
        if self._console_action.isChecked() != visible:
            self._console_action.setChecked(visible)

    def _toggle_console(self) -> None:
        self.set_console_visible(not self.log_console.isVisible())

    def _focus_search(self) -> None:
        self._search_edit.setFocus()
        self._search_edit.selectAll()

    def open_command_palette(self) -> None:
        actions = [
            PaletteAction("apply_queue", _tr("Apply pending changes"), _tr("Queue"), "Ctrl+Enter", self.apply_queue),
            PaletteAction("upgrade_all", _tr("Mark all upgrades"), _tr("Queue"), "Ctrl+Shift+U", self.mark_all_upgrades),
            PaletteAction("install_rpm", _tr("Install local .rpm / .flatpak file..."), _tr("Queue"), "Ctrl+O", self.prompt_local_rpm),
            PaletteAction("comps_mgr", _tr("Manage groups and environments (comps)"), _tr("System"), "Ctrl+G", self.open_comps_dialog),
            PaletteAction("repos_mgr", _tr("Manage repositories, COPR and Flatpak remotes"), _tr("System"), "Ctrl+R", self.open_repos_dialog),
            PaletteAction(
                "flatpak_remotes_mgr",
                _tr("Manage Flatpak remotes (Flathub, user/system)"),
                _tr("System"),
                "",
                lambda: self.open_repos_dialog(initial_tab=2),
            ),
            PaletteAction("errata_mgr", _tr("View security advisories & errata (CVE)"), _tr("System"), "Ctrl+E", self.open_advisories_dialog),
            PaletteAction("history_mgr", _tr("Transaction history (undo/redo)"), _tr("System"), "Ctrl+H", self.open_history_dialog),
            PaletteAction("offline_mgr", _tr("Manage offline updates"), _tr("System"), "", self.open_offline_dialog),
            PaletteAction("autoremove_mgr", _tr("Clean unneeded packages (Autoremove)"), _tr("System"), "", self.open_autoremove_dialog),
            PaletteAction("versionlock_mgr", _tr("Version locks (versionlock)"), _tr("System"), "", self.open_versionlock_dialog),
            PaletteAction("inspect_queue", _tr("Inspect change queue"), _tr("Queue"), "", self.open_queue_dialog),
            PaletteAction("preferences", _tr("Preferences (light/dark theme)"), _tr("System"), "Ctrl+,", self.open_preferences_dialog),
            PaletteAction("about", _tr("About Paquetero"), _tr("Help"), "", self.open_about_dialog),
            PaletteAction("reload", _tr("Reload catalog"), _tr("Catalog"), "F5", self.reload_catalog),
            PaletteAction("focus_search", _tr("Search packages"), _tr("Search"), "Ctrl+F", self._focus_search),
            PaletteAction(
                "search_file",
                _tr("Switch search mode to: File"),
                _tr("Search"),
                "",
                lambda: self._set_search_mode("file"),
            ),
            PaletteAction(
                "search_provides",
                _tr("Switch search mode to: Provides"),
                _tr("Search"),
                "",
                lambda: self._set_search_mode("provides"),
            ),
            PaletteAction(
                "search_name",
                _tr("Switch search mode to: Name & summary"),
                _tr("Search"),
                "",
                lambda: self._set_search_mode("name_summary"),
            ),
            PaletteAction(
                "filter_upgradable",
                _tr("Show only upgradable packages"),
                _tr("Filters"),
                "",
                lambda: self.sidebar.select_facet("status", "upgradable"),
            ),
            PaletteAction(
                "filter_rpm",
                _tr("Filter source: RPM packages only"),
                _tr("Filters"),
                "",
                lambda: self.sidebar.select_facet("source", "rpm"),
            ),
            PaletteAction(
                "filter_flatpak",
                _tr("Filter source: Flatpak apps only"),
                _tr("Filters"),
                "",
                lambda: self.sidebar.select_facet("source", "flatpak"),
            ),
            PaletteAction(
                "toggle_flatpak_runtimes",
                _tr("Toggle Flatpak runtimes visibility"),
                _tr("Filters"),
                "",
                lambda: self.sidebar.select_facet(
                    "show_runtimes",
                    "false" if self.sidebar.show_runtimes else "true",
                ),
            ),
            PaletteAction(
                "filter_installed",
                _tr("Show only installed packages"),
                _tr("Filters"),
                "",
                lambda: self.sidebar.select_facet("status", "installed"),
            ),
            PaletteAction(
                "filter_i686",
                _tr("Filter architecture i686 (32-bit)"),
                _tr("Architecture"),
                "",
                lambda: self.sidebar.select_facet("arch", "i686"),
            ),
            PaletteAction(
                "filter_x86_64",
                _tr("Filter architecture x86_64"),
                _tr("Architecture"),
                "",
                lambda: self.sidebar.select_facet("arch", "x86_64"),
            ),
            PaletteAction(
                "reset_filters",
                _tr("Reset all filters"),
                _tr("Filters"),
                "",
                self._reset_all_filters,
            ),
            PaletteAction(
                "toggle_console",
                _tr("Show or hide dnf5 console"),
                _tr("View"),
                "Ctrl+L",
                self._toggle_console,
            ),
            PaletteAction(
                "nav_back",
                _tr("Go back to previous package"),
                _tr("Navigation"),
                "Alt+Left",
                self.navigate_back,
            ),
        ]
        dialog = CommandPaletteDialog(actions, self)
        dialog.exec()

    def _set_search_mode(self, mode: str) -> None:
        idx = self._search_mode_combo.findData(mode)
        if idx >= 0:
            self._search_mode_combo.setCurrentIndex(idx)
            self._focus_search()

    def _reset_all_filters(self) -> None:
        self._search_edit.clear()
        self._restricted_keys = None
        self.sidebar.reset_filters()
        self._apply_model_filter()

    def _on_loading_started(self) -> None:
        self._progress_bar.setVisible(True)
        self._status_label.setText(_tr("Loading catalog..."))

    def _on_loading_progress(self, count: int) -> None:
        self._status_label.setText(_tr("Reading packages: {}...").format(f"{count:,}"))

    def _on_flatpak_remotes_ready(self, remotes: list[FlatpakRemoteInfo]) -> None:
        self._flatpak_remotes = list(remotes)

    def _on_catalog_ready(
        self,
        entries: list[CatalogEntry],
        repos: list[RepoInfo],
        groups: list[GroupInfo],
    ) -> None:
        self._progress_bar.setVisible(False)
        prev_key = self._last_selected_key
        self._entries = entries
        group_members = {g.groupid: g.packages for g in groups if g.packages}
        self._model.set_entries(entries, group_members=group_members)
        self.sidebar.set_data(entries, repos, groups, flatpak_remotes=self._flatpak_remotes)
        self._update_status_summary()

        mode = str(self._search_mode_combo.currentData() or "name_summary")
        if self._restricted_keys is not None and self._search_edit.text().strip() and mode != "name_summary":
            self._apply_search_now()

        restored = False
        if prev_key is not None:
            restored = self.package_table.select_package_key(prev_key[0], prev_key[1])
        if not restored:
            if self._model.visible_count > 0:
                first_idx = self._model.index(0, int(ColumnId.NAME))
                self.package_table.setCurrentIndex(first_idx)
            else:
                self.detail_panel.clear()

        self._system_service.load_versionlocks()
        self._system_service.load_offline_status()

    def _on_sidebar_filters_changed(
        self,
        status: str,
        arch: str,
        repo_id: str,
        group_id: str,
    ) -> None:
        self._source_filter = self.sidebar.source_filter
        self._show_runtimes = self.sidebar.show_runtimes
        self._status_filter = status
        self._arch_filter = arch
        self._repo_filter = repo_id
        self._group_filter = group_id
        self._apply_model_filter()
        cmd = CommandPreviewService.filter_query(
            status=status,
            arch=arch,
            repo_id=repo_id,
            group_id=group_id,
            source=self._source_filter,
        )
        self.log_console.append_log(_tr("Filter updated"), cmd)

    def _on_filter_repo_requested(self, repo_id: str) -> None:
        self.sidebar.select_facet("repo", repo_id)

    def _on_search_text_changed(self, _text: str) -> None:
        self._search_timer.start()

    def _on_search_mode_changed(self, _index: int) -> None:
        self._restricted_keys = None
        self._apply_search_now()

    def _apply_search_now(self) -> None:
        self._search_timer.stop()
        text = self._search_edit.text().strip()
        mode = str(self._search_mode_combo.currentData() or "name_summary")
        if mode == "name_summary" or not text:
            self._restricted_keys = None
            self._apply_model_filter()
            if text:
                self.log_console.append_log(
                    _tr("Local search: '{}'").format(text),
                    CommandPreviewService.search(text, mode),
                )
            return

        self._progress_bar.setVisible(True)
        self._status_label.setText(_tr("Searching in backend..."))
        self._active_search_req_id = self._service.search_backend(text, mode)

    def _on_search_ready(self, req_id: int, keys: frozenset[tuple[str, str]]) -> None:
        if req_id != self._active_search_req_id:
            return
        self._progress_bar.setVisible(False)
        self._restricted_keys = keys
        self._apply_model_filter()

    def _apply_model_filter(self) -> None:
        mode = str(self._search_mode_combo.currentData() or "name_summary")
        criteria = FilterCriteria(
            status=self._status_filter,
            arch=self._arch_filter,
            repo_id=self._repo_filter,
            group_id=self._group_filter,
            text=self._search_edit.text().strip(),
            search_mode=mode,
            restricted_keys=self._restricted_keys,
            source=self._source_filter,
            show_runtimes=self._show_runtimes,
        )
        self._model.set_filter(criteria)
        self._update_status_summary()

    def _update_status_summary(self) -> None:
        total = self._model.total_count
        visible = self._model.visible_count
        installed = sum(
            1
            for e in self._entries
            if e.status in (PackageStatus.INSTALLED, PackageStatus.UPGRADABLE)
        )
        upgradable = sum(1 for e in self._entries if e.status == PackageStatus.UPGRADABLE)
        self._upgrade_all_action.setVisible(upgradable > 0)
        if visible == 0 and total > 0:
            self._status_label.setText(
                _tr(
                    "No packages match the current filters ({} in catalog) — "
                    "try 'All' or clear the search box"
                ).format(f"{total:,}")
            )
            return
        self._status_label.setText(
            _tr("Showing {} of {} packages · Installed: {} · Upgradable: {}").format(
                f"{visible:,}",
                f"{total:,}",
                f"{installed:,}",
                f"{upgradable:,}",
            )
        )

    def _on_package_selected(self, entry: CatalogEntry | None) -> None:
        if entry is None:
            self._last_selected_key = None
            self.detail_panel.clear()
            return
        self._last_selected_key = entry.key
        if not self._navigating_history:
            key = entry.key
            if self._nav_index < 0 or self._nav_history[self._nav_index] != key:
                self._nav_history = self._nav_history[: self._nav_index + 1]
                self._nav_history.append(key)
                self._nav_index = len(self._nav_history) - 1
        self._update_nav_buttons()
        self.detail_panel.show_loading(entry)
        self._service.load_package_detail(entry.name, entry.arch, entry=entry)

    def _on_detail_ready(
        self,
        detail: PackageDetail | None,
        versions: list[PackageSummary],
        reverse_deps: list[PackageSummary],
    ) -> None:
        self.detail_panel.update_detail(detail, versions, reverse_deps)

    def _on_dependency_clicked(self, capability: str) -> None:
        self._service.resolve_dependency_provider(capability, self._entries)

    def _on_package_link_clicked(self, name: str, arch: str) -> None:
        self._navigate_to_package(name, arch or None)

    def _on_dependency_resolved(self, capability: str, key: tuple[str, str] | None) -> None:
        if key is None:
            self.log_console.append_log(
                _tr("No package found providing '{}'").format(capability),
                CommandPreviewService.search(capability, "provides"),
            )
            self._status_label.setText(_tr("No provider found for '{}'").format(capability))
            return
        name, arch = key
        self._navigate_to_package(name, arch)

    def _navigate_to_package(self, name: str, arch: str | None) -> None:
        if self.package_table.select_package_key(name, arch):
            return
        if not self._show_runtimes and any(
            e.is_flatpak and e.is_runtime and (e.key[0] == name or e.app_id == name or e.name == name)
            for e in self._entries
        ):
            self.sidebar.select_facet("show_runtimes", "true")
            if self.package_table.select_package_key(name, arch):
                return
        self._reset_all_filters()
        if not self.package_table.select_package_key(name, arch):
            self._status_label.setText(_tr("Package '{}' is not present in catalog").format(name))

    def navigate_back(self) -> None:
        if self._nav_index <= 0:
            return
        self._nav_index -= 1
        name, arch = self._nav_history[self._nav_index]
        self._navigating_history = True
        try:
            self._navigate_to_package(name, arch)
        finally:
            self._navigating_history = False
            self._update_nav_buttons()

    def navigate_forward(self) -> None:
        if self._nav_index < 0 or self._nav_index >= len(self._nav_history) - 1:
            return
        self._nav_index += 1
        name, arch = self._nav_history[self._nav_index]
        self._navigating_history = True
        try:
            self._navigate_to_package(name, arch)
        finally:
            self._navigating_history = False
            self._update_nav_buttons()

    def _update_nav_buttons(self) -> None:
        self.detail_panel.set_navigation_state(
            can_back=self._nav_index > 0,
            can_forward=0 <= self._nav_index < len(self._nav_history) - 1,
        )

    def _on_service_error(self, message: str) -> None:
        self._progress_bar.setVisible(False)
        self._status_label.setText(message)

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith((".rpm", ".flatpak", ".flatpakref")):
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        if event.mimeData().hasUrls():
            queued = False
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    local_path = url.toLocalFile()
                    lower = local_path.lower()
                    if lower.endswith(".rpm"):
                        self.queue_local_rpm(local_path)
                        queued = True
                    elif lower.endswith((".flatpak", ".flatpakref")):
                        self.queue_local_flatpak(local_path)
                        queued = True
            if queued:
                event.acceptProposedAction()
                return
        super().dropEvent(event)

    def changeEvent(self, event: QtCore.QEvent) -> None:
        if event.type() == QtCore.QEvent.Type.ApplicationPaletteChange:
            self._model.invalidate_icon_cache()
            self.sidebar._update_active_markers()
        super().changeEvent(event)

    @property
    def theme_preference(self) -> str:
        return self._theme_preference

    def _refresh_theme_icons(self) -> None:
        self._upgrade_all_action.setIcon(
            get_theme_icon(("software-update-available", "system-software-update", "view-refresh"))
        )
        self._install_rpm_action.setIcon(
            get_theme_icon(("application-x-rpm", "package-x-generic", "document-open"))
        )
        self._comps_action.setIcon(
            get_theme_icon(("view-group", "applications-other", "view-grid-symbolic"))
        )
        self._repos_action.setIcon(get_theme_icon(("folder-remote", "network-server")))
        self._tools_btn.setIcon(get_theme_icon(("preferences-system", "configure", "emblem-system")))
        self._reload_action.setIcon(get_theme_icon(("view-refresh", "view-refresh-symbolic")))
        if self._columns_menu is not None:
            self._columns_menu.setIcon(
                get_theme_icon(("view-column", "view-list-details", "view-list-symbolic"))
            )
        self._palette_action.setIcon(get_theme_icon(("edit-find", "edit-find-symbolic")))
        self._console_action.setIcon(get_theme_icon(("utilities-terminal", "utilities-terminal-symbolic")))

    def set_theme_preference(self, theme: str, *, save: bool = True) -> None:
        """Aplica 'system', 'light' o 'dark' al instante y lo persiste en QSettings."""
        normalized = theme if theme in VALID_THEMES else "system"
        self._theme_preference = normalized
        app = QtWidgets.QApplication.instance()
        if isinstance(app, QtWidgets.QApplication):
            apply_theme(app, style=self._style_override, theme=normalized)
            self._main_toolbar.setPalette(app.palette())
            tb_style = self._main_toolbar.style()
            if tb_style is not None:
                tb_style.unpolish(self._main_toolbar)
                tb_style.polish(self._main_toolbar)
        self._model.invalidate_icon_cache()
        self.sidebar._update_active_markers()
        self._refresh_theme_icons()
        self._main_toolbar.update()
        if save:
            target = self._resolve_settings()
            if target is not None:
                target.setValue("appearance/theme", normalized)
                target.sync()

    @property
    def flatpak_scope_preference(self) -> str:
        return self._flatpak_scope_preference

    def set_flatpak_scope_preference(self, scope: str, *, save: bool = True) -> None:
        """Define el ámbito Flatpak por defecto ('system' o 'user')."""
        normalized = str(FlatpakScope.USER) if scope == FlatpakScope.USER else str(FlatpakScope.SYSTEM)
        self._flatpak_scope_preference = normalized
        self._tx_service.default_flatpak_scope = normalized
        if save:
            target = self._resolve_settings()
            if target is not None:
                target.setValue("flatpak/default_scope", normalized)
                target.sync()

    def open_preferences_dialog(self) -> None:
        dlg = PreferencesDialog(
            current_theme=self._theme_preference,
            current_flatpak_scope=self._flatpak_scope_preference,
            parent=self,
        )
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.set_theme_preference(dlg.selected_theme, save=True)
            self.set_flatpak_scope_preference(dlg.selected_flatpak_scope, save=True)

    def open_about_dialog(self) -> None:
        dlg = AboutDialog(self)
        dlg.exec()

    def _resolve_settings(
        self,
        settings: QtCore.QSettings | None = None,
    ) -> QtCore.QSettings | None:
        if settings is not None:
            return settings
        if self._settings is not None:
            return self._settings
        if self._persist_settings:
            self._settings = QtCore.QSettings("paquetero", "Paquetero")
            return self._settings
        return None

    def save_ui_state(self, settings: QtCore.QSettings | None = None) -> None:
        """Guarda geometría, splitters, columnas y visibilidad de la consola."""
        target = self._resolve_settings(settings)
        if target is None:
            return
        target.setValue("window/geometry", self.saveGeometry())
        target.remove("window/state")
        target.setValue("splitters/outer_v", self._outer_v_splitter.saveState())
        target.setValue("splitters/main_h", self._main_h_splitter.saveState())
        target.setValue("splitters/right_v", self._right_v_splitter.saveState())
        target.setValue("console/visible", self.log_console.isVisible())
        target.setValue("appearance/theme", self._theme_preference)
        target.setValue("flatpak/default_scope", self._flatpak_scope_preference)

        header = self.package_table.horizontalHeader()
        target.setValue("table/header_state", header.saveState())
        hidden_cols = [
            col
            for col in range(self._model.columnCount())
            if self.package_table.isColumnHidden(col)
        ]
        target.setValue("table/hidden_columns", hidden_cols)
        target.sync()

    def restore_ui_state(self, settings: QtCore.QSettings | None = None) -> None:
        """Restaura el diseño guardado de ventana, splitters y columnas."""
        source = self._resolve_settings(settings)
        if source is None:
            return
        geometry = source.value("window/geometry")
        if isinstance(geometry, QtCore.QByteArray) and not geometry.isEmpty():
            self.restoreGeometry(geometry)
        self._main_toolbar.setVisible(True)

        if self._theme_override not in VALID_THEMES:
            saved_theme = str(source.value("appearance/theme", "system") or "system")
            if saved_theme in VALID_THEMES:
                self.set_theme_preference(saved_theme, save=False)
        saved_fp_scope = str(source.value("flatpak/default_scope", "system") or "system")
        self.set_flatpak_scope_preference(saved_fp_scope, save=False)
        for key, splitter in (
            ("splitters/outer_v", self._outer_v_splitter),
            ("splitters/main_h", self._main_h_splitter),
            ("splitters/right_v", self._right_v_splitter),
        ):
            raw = source.value(key)
            if isinstance(raw, QtCore.QByteArray) and not raw.isEmpty():
                splitter.restoreState(raw)

        console_raw = source.value("console/visible", False)
        if isinstance(console_raw, str):
            console_visible = console_raw.lower() in ("1", "true", "yes")
        else:
            console_visible = bool(console_raw)
        self.set_console_visible(console_visible)

        header_raw = source.value("table/header_state")
        if isinstance(header_raw, QtCore.QByteArray) and not header_raw.isEmpty():
            self.package_table.horizontalHeader().restoreState(header_raw)

        hidden_raw = source.value("table/hidden_columns")
        if isinstance(hidden_raw, list):
            hidden_set: set[int] = set()
            for item in hidden_raw:
                try:
                    hidden_set.add(int(item))
                except (TypeError, ValueError):
                    continue
            for col in range(self._model.columnCount()):
                if col == int(ColumnId.NAME):  # La columna Paquete siempre visible
                    self.package_table.setColumnHidden(col, False)
                else:
                    self.package_table.setColumnHidden(col, col in hidden_set)
            menu = self._columns_menu
            if menu is not None:
                for col, action in enumerate(menu.actions()):
                    action.blockSignals(True)
                    action.setChecked(not self.package_table.isColumnHidden(col))
                    action.blockSignals(False)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self.save_ui_state()
        super().closeEvent(event)
