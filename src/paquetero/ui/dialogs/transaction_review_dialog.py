"""Resolved transaction preview dialog before execution."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6 import QtCore, QtGui, QtWidgets

from paquetero.models.entities import ResolvedItem, ResolvedTransaction
from paquetero.models.package_table_model import format_size


def _tr(text: str) -> str:
    return QtCore.QCoreApplication.translate("TransactionReviewDialog", text)


def _action_label(action: str) -> str:
    labels = {
        "Install": _tr("Install"),
        "Upgrade": _tr("Upgrade"),
        "Remove": _tr("Remove"),
        "Reinstall": _tr("Reinstall"),
        "Downgrade": _tr("Downgrade"),
        "Obsoleted": _tr("Obsolete (replaced)"),
        "ReasonChange": _tr("Reason change"),
    }
    return labels.get(action, action)


class TransactionReviewDialog(QtWidgets.QDialog):
    """Displays resolved packages, dragged dependencies, sizes, conflicts, and command."""

    re_resolve_requested = QtCore.Signal(bool)  # allow_erasing

    def __init__(
        self,
        resolved: ResolvedTransaction,
        critical_removals: Sequence[ResolvedItem],
        dnf5_command: str,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(_tr("Review Resolved Transaction"))
        self.resize(840, 580)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        # Banner de advertencia crítica
        self._critical_banner = QtWidgets.QFrame()
        self._critical_banner.setStyleSheet(
            "QFrame { background-color: rgba(192, 57, 43, 0.16); border: 1px solid #c0392b; border-radius: 4px; }"
        )
        crit_layout = QtWidgets.QHBoxLayout(self._critical_banner)
        crit_layout.setContentsMargins(8, 6, 8, 6)
        self._critical_label = QtWidgets.QLabel("")
        self._critical_label.setWordWrap(True)
        crit_font = self._critical_label.font()
        crit_font.setBold(True)
        self._critical_label.setFont(crit_font)
        crit_layout.addWidget(self._critical_label)
        layout.addWidget(self._critical_banner)

        # Banner de problemas / conflictos
        self._problem_box = QtWidgets.QFrame()
        self._problem_box.setStyleSheet(
            "QFrame { background-color: rgba(230, 126, 34, 0.16); border: 1px solid #d35400; border-radius: 4px; }"
        )
        prob_layout = QtWidgets.QVBoxLayout(self._problem_box)
        prob_layout.setContentsMargins(8, 6, 8, 6)
        self._problem_label = QtWidgets.QLabel("")
        self._problem_label.setWordWrap(True)
        prob_layout.addWidget(self._problem_label)
        layout.addWidget(self._problem_box)

        # Árbol de elementos agrupados por acción
        self._tree = QtWidgets.QTreeWidget()
        self._tree.setHeaderLabels(
            [_tr("Package / Action"), _tr("Version (EVR)"), _tr("Arch"), _tr("Source"), _tr("Reason"), _tr("Size")]
        )
        self._tree.setAlternatingRowColors(True)
        self._tree.setRootIsDecorated(True)
        self._tree.header().setStretchLastSection(True)
        layout.addWidget(self._tree, 1)

        # Options and sizes
        opts_row = QtWidgets.QHBoxLayout()
        checks_col = QtWidgets.QVBoxLayout()
        checks_col.setSpacing(2)
        self._allow_erasing_cb = QtWidgets.QCheckBox(
            _tr("Allow removal of conflicting packages (--allowerasing)")
        )
        self._allow_erasing_cb.toggled.connect(self.re_resolve_requested.emit)
        checks_col.addWidget(self._allow_erasing_cb)

        self._offline_cb = QtWidgets.QCheckBox(
            _tr("Prepare as offline update (apply on next reboot)")
        )
        self._offline_cb.toggled.connect(self._update_offline_command)
        checks_col.addWidget(self._offline_cb)
        opts_row.addLayout(checks_col)

        opts_row.addStretch()
        self._totals_label = QtWidgets.QLabel("")
        tot_font = self._totals_label.font()
        tot_font.setBold(True)
        self._totals_label.setFont(tot_font)
        opts_row.addWidget(self._totals_label)
        layout.addLayout(opts_row)
        self._base_command = dnf5_command

        # Comentario opcional
        comment_row = QtWidgets.QHBoxLayout()
        comment_row.addWidget(QtWidgets.QLabel(_tr("History comment:")))
        self._comment_edit = QtWidgets.QLineEdit()
        self._comment_edit.setPlaceholderText(_tr("Optional (e.g. Desktop environment upgrade)"))
        comment_row.addWidget(self._comment_edit, 1)
        layout.addLayout(comment_row)

        # Equivalent command
        cmd_row = QtWidgets.QHBoxLayout()
        self._cmd_label = QtWidgets.QLabel(_tr("dnf5 command:"))
        cmd_row.addWidget(self._cmd_label)
        self._cmd_edit = QtWidgets.QLineEdit()
        self._cmd_edit.setReadOnly(True)
        self._cmd_edit.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        cmd_row.addWidget(self._cmd_edit, 1)
        copy_btn = QtWidgets.QPushButton(_tr("Copy"))
        copy_btn.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(self._cmd_edit.text()))
        cmd_row.addWidget(copy_btn)
        layout.addLayout(cmd_row)

        # Buttons
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QtWidgets.QPushButton(_tr("Cancel"))
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self._apply_btn = QtWidgets.QPushButton(_tr("Confirm and apply"))
        self._apply_btn.setIcon(QtGui.QIcon.fromTheme("dialog-ok-apply"))
        self._apply_btn.setDefault(True)
        self._apply_btn.clicked.connect(self.accept)
        btn_row.addWidget(self._apply_btn)
        layout.addLayout(btn_row)

        self.set_resolved(resolved, critical_removals, dnf5_command)

    @property
    def comment(self) -> str:
        return self._comment_edit.text().strip()

    @property
    def allow_erasing(self) -> bool:
        return self._allow_erasing_cb.isChecked()

    @property
    def offline_mode(self) -> bool:
        return self._offline_cb.isChecked()

    def _update_offline_command(self) -> None:
        cmd = self._base_command
        if self._offline_cb.isChecked() and "--offline" not in cmd:
            cmd = cmd.replace("dnf5 ", "dnf5 --offline ", 1) if "dnf5 " in cmd else f"{cmd} --offline"
        self._cmd_edit.setText(cmd)

    def set_resolved(
        self,
        resolved: ResolvedTransaction,
        critical_removals: Sequence[ResolvedItem],
        dnf5_command: str,
    ) -> None:
        """Actualiza el diálogo tras una resolución inicial o con --allowerasing."""
        self._base_command = dnf5_command
        self._update_offline_command()

        if critical_removals:
            names = ", ".join(str(i.package.get("name", "")) for i in critical_removals)
            self._critical_label.setText(
                _tr("WARNING! This transaction will remove critical system packages: {}").format(names)
            )
            self._critical_banner.setVisible(True)
        else:
            self._critical_banner.setVisible(False)

        if resolved.problem_strings:
            self._problem_label.setText("\n".join(resolved.problem_strings))
            self._problem_box.setVisible(True)
        else:
            self._problem_box.setVisible(False)

        has_rpm = any(item.object_type != "Flatpak" for item in resolved.items)
        self._allow_erasing_cb.setVisible(has_rpm)
        self._allow_erasing_cb.setEnabled(has_rpm)
        self._offline_cb.setVisible(has_rpm)
        self._offline_cb.setEnabled(has_rpm)
        if not has_rpm:
            self._offline_cb.setChecked(False)
            self._cmd_label.setText(_tr("Command:"))
        else:
            self._cmd_label.setText(_tr("dnf5 command:"))

        self._tree.clear()
        grouped: dict[str, list[ResolvedItem]] = {}
        dl_bytes = 0
        install_delta = 0

        for item in resolved.items:
            grouped.setdefault(item.action, []).append(item)
            pkg_size = int(item.package.get("package_size", 0) or 0)
            inst_size = int(item.package.get("install_size", 0) or 0)
            if item.action in {"Install", "Upgrade", "Reinstall", "Downgrade"}:
                dl_bytes += pkg_size
                install_delta += inst_size
            elif item.action in {"Remove", "Obsoleted"}:
                install_delta -= inst_size

        for action, items in grouped.items():
            group_label = _action_label(action)
            root_item = QtWidgets.QTreeWidgetItem([f"{group_label} ({len(items)})"])
            font = root_item.font(0)
            font.setBold(True)
            root_item.setFont(0, font)
            self._tree.addTopLevelItem(root_item)

            for item in items:
                pkg = item.package
                if item.object_type == "Group":
                    gid = str(pkg.get("groupid", ""))
                    gname = str(pkg.get("name", ""))
                    name = f"@{gid} ({gname})" if gname else f"@{gid}"
                    repo = str(pkg.get("repo_id") or pkg.get("from_repo_id") or "")
                elif item.object_type == "Flatpak":
                    pname = str(pkg.get("name") or "")
                    app_id = str(pkg.get("app_id") or "")
                    name = f"{pname} ({app_id})" if app_id and app_id != pname else (pname or app_id)
                    remote = str(pkg.get("repo_id") or "")
                    scope = str(pkg.get("installation") or "system")
                    repo = f"{remote} (Flatpak · {scope})" if remote else f"Flatpak · {scope}"
                else:
                    name = str(pkg.get("name") or pkg.get("groupid") or "")
                    repo = str(pkg.get("repo_id") or pkg.get("from_repo_id") or "")
                evr = str(pkg.get("evr", ""))
                arch = str(pkg.get("arch", "")) or ("group" if item.object_type == "Group" else "")
                reason = (
                    _tr("Dragged dependency")
                    if item.reason == "dependency"
                    else (_tr("By group") if item.reason == "group" else _tr("Requested"))
                )
                size_bytes = int(pkg.get("install_size", 0) or pkg.get("package_size", 0) or 0)
                child = QtWidgets.QTreeWidgetItem(
                    [name, evr, arch, repo, reason, format_size(size_bytes)]
                )
                if item.reason == "dependency":
                    child.setForeground(4, QtGui.QBrush(QtGui.QColor("#d35400")))
                root_item.addChild(child)
            root_item.setExpanded(True)

        for col in range(5):
            self._tree.resizeColumnToContents(col)

        sign = "+" if install_delta >= 0 else "-"
        self._totals_label.setText(
            _tr("Items: {} · Download: {} · Disk change: {}{}").format(
                len(resolved.items),
                format_size(dl_bytes),
                sign,
                format_size(abs(install_delta)),
            )
        )
        can_apply = resolved.result_code != 2 and len(resolved.items) > 0
        self._apply_btn.setEnabled(can_apply)
