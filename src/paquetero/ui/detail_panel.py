"""Panel de detalle de paquete con 6 pestañas y dependencias navegables."""

from __future__ import annotations

import datetime
import html
import urllib.parse
from collections.abc import Sequence

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import CatalogEntry, PackageDetail, PackageStatus, PackageSummary
from paquetero.models.package_table_model import format_size, translate_reason, translate_status
from paquetero.ui.theme import get_theme_icon


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("DetailPanel", text)


class DetailPanel(QtWidgets.QWidget):
    """Muestra descripción, dependencias clicables, inversas, archivos, changelog y versiones."""

    dependency_clicked = QtCore.Signal(str)  # capability string
    package_link_clicked = QtCore.Signal(str, str)  # name, arch
    navigate_back_requested = QtCore.Signal()
    navigate_forward_requested = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._all_files: tuple[str, ...] = ()
        self._current_entry: CatalogEntry | None = None

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        # Cabecera de paquete seleccionado + botones Atrás/Adelante
        header = QtWidgets.QHBoxLayout()
        header.setSpacing(6)

        self._back_btn = QtWidgets.QToolButton()
        self._back_btn.setText("←")
        self._back_btn.setToolTip(_tr("Previous package (Alt+Left)"))
        back_icon = get_theme_icon(("go-previous", "go-previous-symbolic"))
        if not back_icon.isNull():
            self._back_btn.setIcon(back_icon)
            self._back_btn.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly)
        self._back_btn.setEnabled(False)
        self._back_btn.clicked.connect(self.navigate_back_requested.emit)
        header.addWidget(self._back_btn)

        self._fwd_btn = QtWidgets.QToolButton()
        self._fwd_btn.setText("→")
        self._fwd_btn.setToolTip(_tr("Next package (Alt+Right)"))
        fwd_icon = get_theme_icon(("go-next", "go-next-symbolic"))
        if not fwd_icon.isNull():
            self._fwd_btn.setIcon(fwd_icon)
            self._fwd_btn.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly)
        self._fwd_btn.setEnabled(False)
        self._fwd_btn.clicked.connect(self.navigate_forward_requested.emit)
        header.addWidget(self._fwd_btn)

        self._title_label = QtWidgets.QLabel(_tr("Select a package to inspect its details"))
        title_font = self._title_label.font()
        title_font.setPointSize(title_font.pointSize() + 2)
        title_font.setBold(True)
        self._title_label.setFont(title_font)
        self._title_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        header.addWidget(self._title_label, 1)

        self._badge_label = QtWidgets.QLabel("")
        self._badge_label.setObjectName("DetailBadge")
        header.addWidget(self._badge_label)
        layout.addLayout(header)

        # Pestañas
        self._tabs = QtWidgets.QTabWidget()
        layout.addWidget(self._tabs, 1)

        # 1. Descripción
        self._desc_view = QtWidgets.QTextBrowser()
        self._desc_view.setOpenExternalLinks(True)
        self._tabs.addTab(self._desc_view, _tr("Description"))

        # 2. Dependencies (clickable links)
        self._deps_view = QtWidgets.QTextBrowser()
        self._deps_view.setOpenLinks(False)
        self._deps_view.anchorClicked.connect(self._on_dep_anchor_clicked)
        self._tabs.addTab(self._deps_view, _tr("Dependencies"))

        # 3. Reverse dependencies
        self._rev_deps_view = QtWidgets.QTextBrowser()
        self._rev_deps_view.setOpenLinks(False)
        self._rev_deps_view.anchorClicked.connect(self._on_rev_anchor_clicked)
        self._tabs.addTab(self._rev_deps_view, _tr("Reverse Dependencies"))

        # 4. Files
        files_tab = QtWidgets.QWidget()
        files_layout = QtWidgets.QVBoxLayout(files_tab)
        files_layout.setContentsMargins(4, 4, 4, 4)
        files_top = QtWidgets.QHBoxLayout()
        self._files_filter = QtWidgets.QLineEdit()
        self._files_filter.setPlaceholderText(_tr("Filter file paths..."))
        self._files_filter.setClearButtonEnabled(True)
        self._files_filter.textChanged.connect(self._refresh_files_list)
        files_top.addWidget(self._files_filter, 1)
        self._files_count_label = QtWidgets.QLabel("0")
        files_top.addWidget(self._files_count_label)
        files_layout.addLayout(files_top)

        self._files_view = QtWidgets.QPlainTextEdit()
        self._files_view.setReadOnly(True)
        self._files_view.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        files_layout.addWidget(self._files_view, 1)
        self._tabs.addTab(files_tab, _tr("Files"))

        # 5. Changelog
        self._changelog_view = QtWidgets.QPlainTextEdit()
        self._changelog_view.setReadOnly(True)
        self._tabs.addTab(self._changelog_view, _tr("Changelog"))

        # 6. Versions
        self._versions_table = QtWidgets.QTableWidget(0, 5)
        self._versions_table.setHorizontalHeaderLabels(
            [_tr("Version (EVR)"), _tr("Arch"), _tr("Repository"), _tr("Status"), _tr("Size")]
        )
        self._versions_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._versions_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._versions_table.setAlternatingRowColors(True)
        self._versions_table.verticalHeader().setVisible(False)
        self._versions_table.horizontalHeader().setStretchLastSection(True)
        self._tabs.addTab(self._versions_table, _tr("Versions"))

        # 7. Permissions (Flatpak sandbox)
        self._permissions_view = QtWidgets.QTextBrowser()
        self._permissions_view.setOpenLinks(False)
        self._tabs.addTab(self._permissions_view, _tr("Permissions"))
        self._tabs.setTabVisible(6, False)

        self.clear()

    def set_navigation_state(self, *, can_back: bool, can_forward: bool) -> None:
        self._back_btn.setEnabled(can_back)
        self._fwd_btn.setEnabled(can_forward)

    def clear(self) -> None:
        self._current_entry = None
        self._all_files = ()
        self._title_label.setText(_tr("Select a package to inspect its details"))
        self._badge_label.setText("")
        self._desc_view.setPlainText("")
        self._deps_view.setPlainText("")
        self._rev_deps_view.setPlainText("")
        self._files_view.setPlainText("")
        self._files_count_label.setText("0")
        self._changelog_view.setPlainText("")
        self._versions_table.setRowCount(0)
        self._permissions_view.setPlainText("")
        self._tabs.setTabVisible(6, False)
        for idx in range(6):
            self._tabs.setTabVisible(idx, True)

    def show_loading(self, entry: CatalogEntry) -> None:
        """Muestra cabecera inmediata mientras se cargan los detalles pesados."""
        self._current_entry = entry
        evr = entry.installed_evr or entry.available_evr
        if entry.is_flatpak:
            self._title_label.setText(f"{entry.name}  ({entry.app_id} · {entry.branch})")
            scope_lbl = entry.installation or "system"
            self._badge_label.setText(f"Flatpak ({scope_lbl}) · {translate_status(entry.status)} · {evr}")
        else:
            self._title_label.setText(f"{entry.name}  ({entry.arch})")
            self._badge_label.setText(f"{translate_status(entry.status)} · {evr}")
        self._desc_view.setHtml(
            f"<p><b>{html.escape(entry.summary)}</b></p><p><i>{_tr('Loading full details...')}</i></p>"
        )

    def update_detail(
        self,
        detail: PackageDetail | None,
        versions: Sequence[PackageSummary],
        reverse_deps: Sequence[PackageSummary],
    ) -> None:
        """Populate detail tabs from backend data (RPM or Flatpak)."""
        if detail is None:
            self._desc_view.setPlainText(_tr("Detailed information was not found for this package."))
            return

        if detail.source == "flatpak":
            self._update_flatpak_detail(detail)
            return

        for idx in range(6):
            self._tabs.setTabVisible(idx, True)
        self._tabs.setTabVisible(6, False)
        if self._tabs.currentIndex() == 6:
            self._tabs.setCurrentIndex(0)

        evr = detail.evr
        self._title_label.setText(f"{detail.name}  ({detail.arch})")
        status_label = (
            translate_status(self._current_entry.status)
            if self._current_entry and self._current_entry.name == detail.name
            else (_tr("Installed") if detail.is_installed else _tr("Available"))
        )
        self._badge_label.setText(f"{status_label} · {evr}")

        self._render_description(detail)
        self._render_dependencies(detail)
        self._render_reverse_dependencies(reverse_deps)

        self._all_files = detail.files
        self._refresh_files_list()

        self._render_changelogs(detail)
        self._render_versions(versions)

    def _update_flatpak_detail(self, detail: PackageDetail) -> None:
        self._tabs.setTabVisible(0, True)
        self._tabs.setTabVisible(1, True)
        for idx in (2, 3, 4, 5):
            self._tabs.setTabVisible(idx, False)
        self._tabs.setTabVisible(6, True)
        if self._tabs.currentIndex() in {2, 3, 4, 5}:
            self._tabs.setCurrentIndex(0)

        entry = self._current_entry if self._current_entry and self._current_entry.is_flatpak else None
        evr = detail.evr or detail.branch
        self._title_label.setText(f"{detail.name}  ({detail.app_id or detail.name} · {detail.branch})")
        status_label = (
            translate_status(entry.status)
            if entry is not None and entry.app_id == detail.app_id
            else (_tr("Installed") if detail.is_installed else _tr("Available"))
        )
        scope_lbl = detail.installation or "system"
        self._badge_label.setText(f"Flatpak ({scope_lbl}) · {status_label} · {evr}")

        self._render_flatpak_description(detail, entry)
        self._render_flatpak_dependencies(detail)
        self._render_flatpak_permissions(detail)

    def _render_flatpak_description(self, detail: PackageDetail, entry: CatalogEntry | None) -> None:
        inst_ver = entry.installed_evr if entry and entry.installed_evr else (detail.evr if detail.is_installed else "—")
        avail_ver = entry.available_evr if entry and entry.available_evr else (detail.evr if not detail.is_installed else "—")
        desc_html = "<br/>".join(html.escape(line) for line in detail.description.splitlines()) or "—"
        kind_lbl = _tr("Runtime") if detail.is_runtime else _tr("Application")
        scope_lbl = _tr("Current user (--user)") if detail.installation == "user" else _tr("System-wide (--system)")
        rows = [
            (_tr("Summary"), html.escape(detail.summary or "—")),
            (_tr("App ID"), f"<code>{html.escape(detail.app_id or detail.name)}</code>"),
            (_tr("Branch"), html.escape(detail.branch or "—")),
            (_tr("Type"), html.escape(kind_lbl)),
            (_tr("Scope"), html.escape(scope_lbl)),
            (_tr("Installed version"), html.escape(inst_ver)),
            (_tr("Available version"), html.escape(avail_ver)),
            (_tr("Architecture"), html.escape(detail.arch or "—")),
            (_tr("Remote"), html.escape((entry.repo_id if entry else detail.repo_id) or "—")),
            (_tr("Runtime"), f"<code>{html.escape(detail.runtime or '—')}</code>"),
            (_tr("SDK"), f"<code>{html.escape(detail.sdk or '—')}</code>"),
            (_tr("Installed size"), html.escape(format_size(detail.install_size))),
            (_tr("Download size"), html.escape(format_size(detail.download_size))),
            (_tr("License"), html.escape(detail.license or "—")),
            (_tr("Ref"), f"<code>{html.escape(detail.ref or '—')}</code>"),
            (_tr("Commit"), f"<code>{html.escape(detail.commit[:16] if detail.commit else '—')}</code>"),
            (_tr("Collection"), html.escape(detail.collection or "—")),
        ]
        table_rows = "".join(
            f"<tr><td style='padding:3px 10px 3px 0; opacity:0.75;'><b>{html.escape(k)}</b></td>"
            f"<td style='padding:3px 0;'>{v}</td></tr>"
            for k, v in rows
        )
        self._desc_view.setHtml(
            f"""
            <div style="font-family: '{html.escape(self.font().family())}', sans-serif;">
              <p style="font-size: 11pt;"><b>{html.escape(detail.summary or detail.name)}</b></p>
              <p style="line-height: 1.4;">{desc_html}</p>
              <hr style="border: none; border-top: 1px solid rgba(128,128,128,0.3);"/>
              <table>{table_rows}</table>
            </div>
            """
        )

    def _render_flatpak_dependencies(self, detail: PackageDetail) -> None:
        items = [x for x in (detail.runtime, detail.sdk) if x]
        if not items:
            self._deps_view.setHtml(f"<p><i>{_tr('No runtime or SDK dependencies declared.')}</i></p>")
            return
        links = "".join(
            f"<li><a href='dep:{urllib.parse.quote(item, safe='')}'>{html.escape(item)}</a></li>"
            for item in items
        )
        self._deps_view.setHtml(
            f"<h4>{_tr('Flatpak Runtime & SDK')} ({len(items)})</h4><ul style='margin-top:4px;'>{links}</ul>"
        )

    def _render_flatpak_permissions(self, detail: PackageDetail) -> None:
        if not detail.permissions:
            msg = (
                _tr("Permissions are only available for installed applications or when declared in metadata.")
                if not detail.is_installed
                else _tr("No sandbox permissions declared.")
            )
            self._permissions_view.setHtml(f"<p><i>{html.escape(msg)}</i></p>")
            return

        broad_tokens = {"host", "home", "all", "x11"}
        blocks: list[str] = []
        for category, values in detail.permissions.items():
            lis: list[str] = []
            for val in values:
                is_broad = val.split(":")[0].lower() in broad_tokens
                badge = (
                    f" <span style='color:#d35400; font-weight:bold;'>[{_tr('broad access')}]</span>"
                    if is_broad
                    else ""
                )
                lis.append(f"<li><code>{html.escape(val)}</code>{badge}</li>")
            blocks.append(
                f"<h4>{html.escape(category)} ({len(values)})</h4><ul style='margin-top:2px;'>{''.join(lis)}</ul>"
            )
        self._permissions_view.setHtml("".join(blocks))

    def _render_description(self, detail: PackageDetail) -> None:
        entry = self._current_entry if self._current_entry and self._current_entry.name == detail.name else None
        inst_ver = entry.installed_evr if entry and entry.installed_evr else (detail.evr if detail.is_installed else "—")
        avail_ver = entry.available_evr if entry and entry.available_evr else (detail.evr if not detail.is_installed else "—")
        url_html = (
            f'<a href="{html.escape(detail.url)}">{html.escape(detail.url)}</a>'
            if detail.url
            else "—"
        )
        desc_html = "<br/>".join(html.escape(line) for line in detail.description.splitlines()) or "—"

        rows = [
            (_tr("Summary"), html.escape(detail.summary or "—")),
            (_tr("Installed version"), html.escape(inst_ver)),
            (_tr("Available version"), html.escape(avail_ver)),
            (_tr("Architecture"), html.escape(detail.arch or "—")),
            (_tr("Repository"), html.escape(entry.repo_id if entry else detail.repo_id or "—")),
            (_tr("Installed size"), html.escape(format_size(detail.install_size))),
            (_tr("Download size"), html.escape(format_size(detail.download_size))),
            (_tr("License"), html.escape(detail.license or "—")),
            (_tr("Reason"), html.escape(translate_reason(entry.reason if entry else detail.reason))),
            (_tr("Group"), html.escape(detail.group or "—")),
            (_tr("Vendor"), html.escape(detail.vendor or "—")),
            (_tr("SRPM"), html.escape(detail.sourcerpm or "—")),
            (_tr("Website"), url_html),
        ]
        table_rows = "".join(
            f"<tr><td style='padding:3px 10px 3px 0; opacity:0.75;'><b>{html.escape(k)}</b></td>"
            f"<td style='padding:3px 0;'>{v}</td></tr>"
            for k, v in rows
        )
        self._desc_view.setHtml(
            f"""
            <div style="font-family: '{html.escape(self.font().family())}', sans-serif;">
              <p style="font-size: 11pt;"><b>{html.escape(detail.summary)}</b></p>
              <p style="line-height: 1.4;">{desc_html}</p>
              <hr style="border: none; border-top: 1px solid rgba(128,128,128,0.3);"/>
              <table>{table_rows}</table>
            </div>
            """
        )

    def _render_dependencies(self, detail: PackageDetail) -> None:
        sections = [
            (_tr("Requires"), detail.requires),
            (_tr("Pre-requires"), detail.requires_pre),
            (_tr("Recommends"), detail.recommends),
            (_tr("Suggests"), detail.suggests),
            (_tr("Provides"), detail.provides),
            (_tr("Conflicts"), detail.conflicts),
            (_tr("Obsoletes"), detail.obsoletes),
            (_tr("Enhances"), detail.enhances),
            (_tr("Supplements"), detail.supplements),
        ]
        blocks: list[str] = []
        for title, items in sections:
            if not items:
                continue
            links = "".join(
                f"<li><a href='dep:{urllib.parse.quote(item, safe='')}'>{html.escape(item)}</a></li>"
                for item in items
            )
            blocks.append(f"<h4>{html.escape(title)} ({len(items)})</h4><ul style='margin-top:2px;'>{links}</ul>")

        if not blocks:
            self._deps_view.setHtml(f"<p><i>{_tr('No declared dependencies.')}</i></p>")
            return
        self._deps_view.setHtml("".join(blocks))

    def _render_reverse_dependencies(self, reverse_deps: Sequence[PackageSummary]) -> None:
        if not reverse_deps:
            self._rev_deps_view.setHtml(
                f"<p><i>{_tr('No indexed package depends on this package.')}</i></p>"
            )
            return
        items_html = "".join(
            f"<li><a href='pkg:{urllib.parse.quote(p.name, safe='')}|{urllib.parse.quote(p.arch, safe='')}'>"
            f"{html.escape(p.name)} ({html.escape(p.arch)})</a> — {html.escape(p.summary)}</li>"
            for p in sorted(reverse_deps, key=lambda x: (x.name.lower(), x.arch))
        )
        self._rev_deps_view.setHtml(
            f"<h4>{_tr('Packages that require or recommend this package')} ({len(reverse_deps)})</h4>"
            f"<ul>{items_html}</ul>"
        )

    def _refresh_files_list(self) -> None:
        needle = self._files_filter.text().strip().lower()
        filtered = [f for f in self._all_files if needle in f.lower()] if needle else list(self._all_files)
        self._files_count_label.setText(f"{len(filtered)} / {len(self._all_files)}")
        self._files_view.setPlainText("\n".join(filtered))

    def _render_changelogs(self, detail: PackageDetail) -> None:
        if not detail.changelogs:
            self._changelog_view.setPlainText(_tr("No changelog entries available."))
            return
        parts: list[str] = []
        for entry in detail.changelogs:
            ts = entry.get("timestamp", 0)
            date_str = (
                datetime.datetime.fromtimestamp(int(ts), tz=datetime.timezone.utc).strftime("%Y-%m-%d")
                if ts
                else ""
            )
            author = str(entry.get("author", ""))
            text = str(entry.get("text", ""))
            header = f"* {date_str} {author}".strip()
            parts.append(f"{header}\n{text}")
        self._changelog_view.setPlainText("\n\n".join(parts))

    def _render_versions(self, versions: Sequence[PackageSummary]) -> None:
        self._versions_table.setRowCount(len(versions))
        for row, pkg in enumerate(versions):
            vals = (
                pkg.evr or "—",
                pkg.arch or "—",
                pkg.repo_id or "—",
                _tr("Installed") if pkg.is_installed else _tr("Available"),
                format_size(pkg.install_size or pkg.download_size),
            )
            for col, val in enumerate(vals):
                self._versions_table.setItem(row, col, QtWidgets.QTableWidgetItem(val))
        self._versions_table.resizeColumnsToContents()

    def _on_dep_anchor_clicked(self, url: QtCore.QUrl) -> None:
        raw = url.toString()
        if raw.startswith("dep:"):
            self.dependency_clicked.emit(urllib.parse.unquote(raw[4:]))

    def _on_rev_anchor_clicked(self, url: QtCore.QUrl) -> None:
        raw = url.toString()
        if raw.startswith("pkg:"):
            rest = urllib.parse.unquote(raw[4:])
            if "|" in rest:
                name, arch = rest.split("|", 1)
            else:
                name, arch = rest, ""
            self.package_link_clicked.emit(name, arch)
