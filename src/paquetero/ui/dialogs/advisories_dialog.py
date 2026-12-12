"""Security advisories, errata, and CVE viewer dialog."""

from __future__ import annotations

import datetime
import html

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import AdvisoryInfo
from paquetero.services.system_service import SystemService


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("AdvisoriesDialog", text)


_SEVERITY_COLORS = {
    "critical": "#c0392b",
    "important": "#e67e22",
    "moderate": "#d4ac0d",
    "low": "#7f8c8d",
}


class AdvisoriesDialog(QtWidgets.QDialog):
    """Muestra errata, severidad, CVE/Bugzilla y permite encolar paquetes afectados."""

    packages_upgrade_requested = QtCore.Signal(object)  # list[str]

    def __init__(self, system_service: SystemService, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = system_service
        self._all_advisories: list[AdvisoryInfo] = []
        self._visible_advisories: list[AdvisoryInfo] = []

        self.setWindowTitle(_tr("Security Advisories & Errata"))
        self.resize(940, 580)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        # Filter bar
        filter_row = QtWidgets.QHBoxLayout()
        self._search_edit = QtWidgets.QLineEdit()
        self._search_edit.setPlaceholderText(_tr("Search by ID, CVE, title, or package..."))
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._refresh_table)
        filter_row.addWidget(self._search_edit, 2)

        self._type_combo = QtWidgets.QComboBox()
        self._type_combo.addItem(_tr("All types"), "all")
        self._type_combo.addItem(_tr("Security"), "security")
        self._type_combo.addItem(_tr("Bugfix"), "bugfix")
        self._type_combo.addItem(_tr("Enhancement"), "enhancement")
        self._type_combo.addItem(_tr("New package"), "newpackage")
        self._type_combo.currentIndexChanged.connect(self._refresh_table)
        filter_row.addWidget(self._type_combo)

        self._sev_combo = QtWidgets.QComboBox()
        self._sev_combo.addItem(_tr("All severities"), "all")
        self._sev_combo.addItem(_tr("Critical"), "critical")
        self._sev_combo.addItem(_tr("Important"), "important")
        self._sev_combo.addItem(_tr("Moderate"), "moderate")
        self._sev_combo.addItem(_tr("Low"), "low")
        self._sev_combo.currentIndexChanged.connect(self._refresh_table)
        filter_row.addWidget(self._sev_combo)

        refresh_btn = QtWidgets.QPushButton(_tr("Reload"))
        refresh_btn.setIcon(QtGui.QIcon.fromTheme("view-refresh"))
        refresh_btn.clicked.connect(self.reload)
        filter_row.addWidget(refresh_btn)
        layout.addLayout(filter_row)

        # Table + detail
        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self._table = QtWidgets.QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(
            [_tr("ID"), _tr("Type"), _tr("Severity"), _tr("CVE / Refs"), _tr("Title")]
        )
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.currentCellChanged.connect(lambda *_: self._update_detail())
        splitter.addWidget(self._table)

        self._detail_view = QtWidgets.QTextBrowser()
        self._detail_view.setOpenExternalLinks(True)
        splitter.addWidget(self._detail_view)
        splitter.setSizes([280, 220])
        layout.addWidget(splitter, 1)

        footer = QtWidgets.QHBoxLayout()
        self._status_label = QtWidgets.QLabel(_tr("Loading advisories..."))
        footer.addWidget(self._status_label, 1)

        self._upgrade_btn = QtWidgets.QPushButton(_tr("Queue upgrades for affected packages"))
        self._upgrade_btn.setIcon(QtGui.QIcon.fromTheme("software-update-available"))
        self._upgrade_btn.setEnabled(False)
        self._upgrade_btn.clicked.connect(self._on_upgrade_affected)
        footer.addWidget(self._upgrade_btn)

        close_btn = QtWidgets.QPushButton(_tr("Close"))
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

        self._service.advisories_loaded.connect(self._on_advisories_loaded)
        self._service.error_occurred.connect(self._status_label.setText)
        self.reload()

    def reload(self) -> None:
        self._status_label.setText(_tr("Querying advisories..."))
        self._service.load_advisories(availability="available")

    @staticmethod
    def _extract_cves(adv: AdvisoryInfo) -> list[str]:
        return [
            str(ref.get("id"))
            for ref in adv.references
            if ref.get("id") and (str(ref.get("type", "")).lower() == "cve" or str(ref.get("id", "")).startswith("CVE-"))
        ]

    @staticmethod
    def _extract_packages(adv: AdvisoryInfo) -> list[str]:
        names: list[str] = []
        for col in adv.collections:
            for pkg in col.get("packages") or ():
                if isinstance(pkg, dict) and pkg.get("name"):
                    name = str(pkg["name"])
                    if name not in names:
                        names.append(name)
        return names

    def _on_advisories_loaded(self, advisories: list[AdvisoryInfo]) -> None:
        self._all_advisories = advisories
        self._refresh_table()

    def _refresh_table(self) -> None:
        needle = self._search_edit.text().strip().lower()
        t_filter = str(self._type_combo.currentData() or "all")
        s_filter = str(self._sev_combo.currentData() or "all")

        filtered: list[AdvisoryInfo] = []
        for adv in self._all_advisories:
            if t_filter != "all" and adv.type.lower() != t_filter:
                continue
            if s_filter != "all" and adv.severity.lower() != s_filter:
                continue
            if needle:
                cves = " ".join(self._extract_cves(adv))
                pkgs = " ".join(self._extract_packages(adv))
                hay = f"{adv.advisoryid} {adv.name} {adv.title} {cves} {pkgs}".lower()
                if needle not in hay:
                    continue
            filtered.append(adv)

        self._visible_advisories = filtered
        self._table.setRowCount(len(filtered))
        for row, adv in enumerate(filtered):
            cves = ", ".join(self._extract_cves(adv)) or "—"
            vals = (adv.advisoryid or adv.name, adv.type, adv.severity or "None", cves, adv.title)
            for col, val in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(val)
                if col == 2:
                    color = _SEVERITY_COLORS.get(adv.severity.lower())
                    if color:
                        item.setForeground(QtGui.QBrush(QtGui.QColor(color)))
                        f = item.font()
                        f.setBold(True)
                        item.setFont(f)
                self._table.setItem(row, col, item)
        self._table.resizeColumnToContents(0)
        self._table.resizeColumnToContents(1)
        self._table.resizeColumnToContents(2)
        self._table.resizeColumnToContents(3)
        self._status_label.setText(_tr("Showing {} of {} advisories").format(len(filtered), len(self._all_advisories)))
        if filtered:
            self._table.selectRow(0)
        else:
            self._update_detail()

    def _selected_advisory(self) -> AdvisoryInfo | None:
        row = self._table.currentRow()
        if 0 <= row < len(self._visible_advisories):
            return self._visible_advisories[row]
        return None

    def _update_detail(self) -> None:
        adv = self._selected_advisory()
        if adv is None:
            self._detail_view.setPlainText("")
            self._upgrade_btn.setEnabled(False)
            return

        date_str = (
            datetime.datetime.fromtimestamp(adv.buildtime, tz=datetime.timezone.utc).strftime("%Y-%m-%d")
            if adv.buildtime
            else "—"
        )
        refs_html = ", ".join(
            f"<a href='{html.escape(str(r.get('url', '')))}'>{html.escape(str(r.get('id', '')))}</a>"
            if r.get("url")
            else html.escape(str(r.get("id", "")))
            for r in adv.references
        ) or "—"
        pkgs = self._extract_packages(adv)
        pkgs_html = ", ".join(f"<code>{html.escape(p)}</code>" for p in pkgs) or "—"

        self._detail_view.setHtml(
            f"<h3>{html.escape(adv.title or adv.advisoryid)}</h3>"
            f"<p><b>ID:</b> {html.escape(adv.advisoryid)} · <b>{_tr('Type')}:</b> {html.escape(adv.type)} · "
            f"<b>{_tr('Severity')}:</b> {html.escape(adv.severity or 'None')} · <b>{_tr('Date')}:</b> {date_str}</p>"
            f"<p>{html.escape(adv.description)}</p>"
            f"<p><b>{_tr('References')}:</b> {refs_html}</p>"
            f"<p><b>{_tr('Affected packages')}:</b> {pkgs_html}</p>"
        )
        self._upgrade_btn.setEnabled(bool(pkgs))

    def _on_upgrade_affected(self) -> None:
        adv = self._selected_advisory()
        if adv is None:
            return
        pkgs = self._extract_packages(adv)
        if pkgs:
            self.packages_upgrade_requested.emit(pkgs)
            self._status_label.setText(
                _tr("Queued upgrades for: {}").format(", ".join(pkgs))
            )
