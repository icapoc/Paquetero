"""Left sidebar for combinable package filters (Status, Arch, Repositories, Groups)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import (
    CatalogEntry,
    FlatpakRemoteInfo,
    GroupInfo,
    PackageStatus,
    RepoInfo,
)


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("FilterSidebar", text)


class FilterSidebar(QtWidgets.QWidget):
    """Panel lateral izquierdo con facetas combinables y contadores en vivo."""

    filters_changed = QtCore.Signal(str, str, str, str)  # status, arch, repo_id, group_id

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._source = "all"
        self._show_runtimes = False
        self._status = "all"
        self._arch = "all"
        self._repo_id = ""
        self._group_id = ""
        self._entries: Sequence[CatalogEntry] = ()
        self._repos: Sequence[RepoInfo] = ()
        self._groups: Sequence[GroupInfo] = ()
        self._flatpak_remotes: Sequence[FlatpakRemoteInfo] = ()
        self._items_by_facet: dict[tuple[str, str], QtWidgets.QTreeWidgetItem] = {}
        self._suppress_click = False

        self.setObjectName("FilterSidebar")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(225)
        self.setMaximumWidth(340)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        header_row = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel(_tr("Filters"))
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        header_row.addWidget(title)
        header_row.addStretch()

        self._reset_btn = QtWidgets.QToolButton()
        self._reset_btn.setText(_tr("Clear"))
        self._reset_btn.setToolTip(_tr("Reset all filters"))
        self._reset_btn.setAutoRaise(True)
        self._reset_btn.clicked.connect(self.reset_filters)
        header_row.addWidget(self._reset_btn)
        layout.addLayout(header_row)

        self._tree = QtWidgets.QTreeWidget()
        self._tree.setObjectName("SidebarTree")
        self._tree.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self._tree.setHeaderHidden(True)
        self._tree.setIndentation(14)
        self._tree.setAnimated(True)
        self._tree.setRootIsDecorated(True)
        self._tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self._tree.itemClicked.connect(self._on_item_clicked)
        layout.addWidget(self._tree, 1)

        self._runtimes_cb = QtWidgets.QCheckBox(_tr("Show Flatpak runtimes"))
        self._runtimes_cb.setChecked(False)
        self._runtimes_cb.toggled.connect(self._on_runtimes_toggled)
        layout.addWidget(self._runtimes_cb)

        self._rebuild_tree()

    @property
    def source_filter(self) -> str:
        return self._source

    @property
    def show_runtimes(self) -> bool:
        return self._show_runtimes

    def set_data(
        self,
        entries: Sequence[CatalogEntry],
        repos: Sequence[RepoInfo],
        groups: Sequence[GroupInfo],
        flatpak_remotes: Sequence[FlatpakRemoteInfo] = (),
    ) -> None:
        """Actualiza contadores y secciones tras cargar el catálogo."""
        self._entries = entries
        self._repos = repos
        self._groups = groups
        self._flatpak_remotes = flatpak_remotes
        self._rebuild_tree()

    def _on_runtimes_toggled(self, checked: bool) -> None:
        self._show_runtimes = bool(checked)
        self._rebuild_tree()
        self.filters_changed.emit(self._status, self._arch, self._repo_id, self._group_id)

    def select_facet(self, facet: str, value: str) -> None:
        """Selecciona programáticamente una faceta y emite filters_changed."""
        if facet == "source":
            self._source = value
        elif facet == "show_runtimes":
            want = value.strip().lower() in {"1", "true", "yes"}
            self._show_runtimes = want
            self._runtimes_cb.blockSignals(True)
            self._runtimes_cb.setChecked(want)
            self._runtimes_cb.blockSignals(False)
            self._rebuild_tree()
        elif facet == "status":
            self._status = value
        elif facet == "arch":
            self._arch = value
        elif facet == "repo":
            self._repo_id = value
        elif facet == "group":
            self._group_id = value
        self._update_active_markers()
        self.filters_changed.emit(self._status, self._arch, self._repo_id, self._group_id)

    def reset_filters(self) -> None:
        """Restablece todos los filtros al estado inicial."""
        changed = (
            self._source != "all"
            or self._show_runtimes
            or self._status != "all"
            or self._arch != "all"
            or self._repo_id != ""
            or self._group_id != ""
        )
        self._source = "all"
        self._show_runtimes = False
        self._runtimes_cb.blockSignals(True)
        self._runtimes_cb.setChecked(False)
        self._runtimes_cb.blockSignals(False)
        self._status = "all"
        self._arch = "all"
        self._repo_id = ""
        self._group_id = ""
        self._rebuild_tree()
        if changed:
            self.filters_changed.emit(self._status, self._arch, self._repo_id, self._group_id)

    def _add_section(self, title: str, *, expanded: bool = True) -> QtWidgets.QTreeWidgetItem:
        section = QtWidgets.QTreeWidgetItem([title])
        font = section.font(0)
        font.setBold(True)
        section.setFont(0, font)
        section.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
        self._tree.addTopLevelItem(section)
        section.setExpanded(expanded)
        return section

    def _add_option(
        self,
        parent: QtWidgets.QTreeWidgetItem,
        facet: str,
        value: str,
        label: str,
        count: int | None = None,
        icon_name: str = "",
    ) -> QtWidgets.QTreeWidgetItem:
        text = f"{label} ({count:,})" if count is not None else label
        item = QtWidgets.QTreeWidgetItem([text])
        item.setData(0, QtCore.Qt.ItemDataRole.UserRole, (facet, value, text))
        if icon_name:
            icon = QtGui.QIcon.fromTheme(icon_name)
            if not icon.isNull():
                item.setIcon(0, icon)
        parent.addChild(item)
        self._items_by_facet[(facet, value)] = item
        return item

    def _rebuild_tree(self) -> None:
        self._tree.clear()
        self._items_by_facet.clear()

        visible_entries = [
            e
            for e in self._entries
            if self._show_runtimes or not (e.is_flatpak and e.is_runtime)
        ]

        total = len(visible_entries)
        rpm_count = sum(1 for e in visible_entries if not e.is_flatpak)
        flatpak_count = sum(1 for e in visible_entries if e.is_flatpak)

        sec_source = self._add_section(_tr("Source"), expanded=True)
        self._add_option(sec_source, "source", "all", _tr("All sources"), total, "view-list-details")
        self._add_option(sec_source, "source", "rpm", "RPM (dnf5)", rpm_count, "application-x-rpm")
        self._add_option(sec_source, "source", "flatpak", "Flatpak", flatpak_count, "system-software-install")

        installed_count = sum(
            1
            for e in visible_entries
            if e.status in (PackageStatus.INSTALLED, PackageStatus.UPGRADABLE)
        )
        available_count = sum(1 for e in visible_entries if e.status == PackageStatus.AVAILABLE)
        upgradable_count = sum(1 for e in visible_entries if e.status == PackageStatus.UPGRADABLE)
        unneeded_count = sum(1 for e in visible_entries if e.is_unneeded)

        sec_status = self._add_section(_tr("Status"), expanded=True)
        self._add_option(sec_status, "status", "all", _tr("All"), total, "view-list-details")
        self._add_option(sec_status, "status", "installed", _tr("Installed"), installed_count, "emblem-default")
        self._add_option(sec_status, "status", "upgradable", _tr("Upgradable"), upgradable_count, "software-update-available")
        self._add_option(sec_status, "status", "available", _tr("Available"), available_count, "package-x-generic")
        self._add_option(sec_status, "status", "unneeded", _tr("Unneeded"), unneeded_count, "edit-clear-history")

        arch_counts = Counter(e.arch for e in visible_entries)
        sec_arch = self._add_section(_tr("Architecture"), expanded=True)
        self._add_option(sec_arch, "arch", "all", _tr("All"), total)
        for arch_name in ("x86_64", "i686", "noarch"):
            self._add_option(sec_arch, "arch", arch_name, arch_name, arch_counts.get(arch_name, 0))

        rpm_repo_counts: Counter[str] = Counter()
        fp_remote_counts: Counter[tuple[str, str]] = Counter()
        for entry in visible_entries:
            if entry.is_flatpak:
                scope = entry.installation or "system"
                if entry.repo_id:
                    fp_remote_counts[(scope, entry.repo_id)] += 1
                if entry.from_repo_id and entry.from_repo_id != entry.repo_id:
                    fp_remote_counts[(scope, entry.from_repo_id)] += 1
            else:
                if entry.repo_id:
                    rpm_repo_counts[entry.repo_id] += 1
                if entry.from_repo_id and entry.from_repo_id != entry.repo_id:
                    rpm_repo_counts[entry.from_repo_id] += 1

        sec_repo = self._add_section(_tr("Repositories"), expanded=True)
        self._add_option(sec_repo, "repo", "", _tr("All repositories"), total, "folder-remote")
        for repo in sorted(self._repos, key=lambda r: (not r.enabled, r.id)):
            suffix = " [COPR]" if repo.is_copr else ("" if repo.enabled else " [disabled]")
            self._add_option(
                sec_repo,
                "repo",
                repo.id,
                f"{repo.id}{suffix}",
                rpm_repo_counts.get(repo.id, 0),
            )

        if self._flatpak_remotes or flatpak_count > 0:
            sec_fp_remotes = self._add_section(_tr("Flatpak Remotes"), expanded=True)
            for remote in sorted(self._flatpak_remotes, key=lambda r: (not r.enabled, r.scope, r.name)):
                suffix = "" if remote.enabled else " [disabled]"
                self._add_option(
                    sec_fp_remotes,
                    "repo",
                    f"flatpak:{remote.scope}:{remote.name}",
                    f"{remote.name} ({remote.scope}){suffix}",
                    fp_remote_counts.get((remote.scope, remote.name), 0),
                )

        sec_groups = self._add_section(_tr("Groups (comps)"), expanded=False)
        self._add_option(sec_groups, "group", "", _tr("All groups"))
        for grp in sorted(self._groups, key=lambda g: g.name.lower()):
            if grp.uservisible:
                self._add_option(
                    sec_groups,
                    "group",
                    grp.groupid,
                    grp.name,
                    len(grp.packages) if grp.packages else None,
                )

        self._update_active_markers()

    def _update_active_markers(self) -> None:
        active_map = {
            "source": self._source,
            "status": self._status,
            "arch": self._arch,
            "repo": self._repo_id,
            "group": self._group_id,
        }
        app_pal = QtWidgets.QApplication.palette()
        accent = app_pal.color(QtGui.QPalette.ColorRole.Highlight)

        for (facet, value), item in self._items_by_facet.items():
            data = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
            base_text = data[2] if data else item.text(0)
            is_active = active_map.get(facet) == value
            font = item.font(0)
            font.setBold(is_active)
            item.setFont(0, font)
            if is_active:
                item.setText(0, f"▸ {base_text}")
                item.setForeground(0, QtGui.QBrush(accent))
            else:
                item.setText(0, base_text)
                item.setData(0, QtCore.Qt.ItemDataRole.ForegroundRole, None)

    def _on_item_clicked(self, item: QtWidgets.QTreeWidgetItem, _column: int) -> None:
        if self._suppress_click:
            return
        data = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if not data:
            return
        facet, value, _base_text = data
        self.select_facet(facet, value)
