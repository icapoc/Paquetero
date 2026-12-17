"""Generación determinista del comando dnf5 equivalente para la consola desplegable."""

from __future__ import annotations

import shlex
from collections.abc import Sequence

from paquetero.models.entities import FlatpakScope, PackageSource, PendingAction, QueuedChange


class CommandPreviewService:
    """Traduce consultas y acciones de la UI a comandos dnf5 reproducibles."""

    @staticmethod
    def catalog_load() -> str:
        return "dnf5 repoquery --all"

    @staticmethod
    def package_info(name: str, arch: str = "") -> str:
        spec = f"{name}.{arch}" if arch else name
        return f"dnf5 info {shlex.quote(spec)}"

    @staticmethod
    def search(query: str, mode: str) -> str:
        q = query.strip()
        if not q:
            return "dnf5 repoquery --all"
        if mode == "file":
            pattern = q if "*" in q else f"*{q}*"
            return f"dnf5 provides {shlex.quote(pattern)}"
        if mode == "provides":
            return f"dnf5 repoquery --whatprovides {shlex.quote(q)}"
        return f"dnf5 search {shlex.quote(q)}"

    @staticmethod
    def reverse_dependencies(name: str) -> str:
        return f"dnf5 repoquery --whatrequires {shlex.quote(name)}"

    @staticmethod
    def filter_query(
        *,
        status: str = "all",
        arch: str = "all",
        repo_id: str = "",
        group_id: str = "",
        source: str = "all",
    ) -> str:
        if source == PackageSource.FLATPAK or repo_id.startswith("flatpak:"):
            return CommandPreviewService.flatpak_filter_query(status=status, repo_id=repo_id)
        parts = ["dnf5", "repoquery"]
        if status == "installed":
            parts.append("--installed")
        elif status == "available":
            parts.append("--available")
        elif status == "upgradable":
            parts.append("--upgrades")
        elif status == "unneeded":
            parts.append("--unneeded")
        if arch and arch != "all":
            parts.append(f"--arch={shlex.quote(arch)}")
        if repo_id:
            parts.append(f"--repo={shlex.quote(repo_id)}")
        if group_id:
            parts.append(f"@{shlex.quote(group_id)}")
        return " ".join(parts)

    @staticmethod
    def flatpak_filter_query(*, status: str = "all", repo_id: str = "") -> str:
        if status == "upgradable":
            return "flatpak remote-ls --updates"
        if repo_id.startswith("flatpak:"):
            parts = repo_id.split(":", 2)
            if len(parts) == 3:
                scope, remote = parts[1], parts[2]
                return f"flatpak remote-ls --{shlex.quote(scope)} {shlex.quote(remote)}"
            return f"flatpak remote-ls {shlex.quote(parts[1])}"
        if status == "available":
            return "flatpak remote-ls --cached"
        return "flatpak list"

    @staticmethod
    def flatpak_info(
        app_id: str,
        *,
        remote: str = "",
        scope: str = "system",
        is_installed: bool = True,
    ) -> str:
        scope_flag = "--user" if scope == FlatpakScope.USER else "--system"
        if is_installed:
            return f"flatpak info {scope_flag} {shlex.quote(app_id)}"
        if remote:
            return f"flatpak remote-info {scope_flag} {shlex.quote(remote)} {shlex.quote(app_id)}"
        return f"flatpak info {scope_flag} {shlex.quote(app_id)}"

    @staticmethod
    def flatpak_remote_add(name: str, url: str, *, scope: str = "system") -> str:
        scope_flag = "--user" if scope == FlatpakScope.USER else "--system"
        return f"flatpak remote-add {scope_flag} --if-not-exists {shlex.quote(name)} {shlex.quote(url)}"

    @staticmethod
    def flatpak_remote_toggle(name: str, enabled: bool, *, scope: str = "system") -> str:
        scope_flag = "--user" if scope == FlatpakScope.USER else "--system"
        flag = "--enable" if enabled else "--disable"
        return f"flatpak remote-modify {scope_flag} {flag} {shlex.quote(name)}"

    @staticmethod
    def flatpak_remote_remove(name: str, *, scope: str = "system") -> str:
        scope_flag = "--user" if scope == FlatpakScope.USER else "--system"
        return f"flatpak remote-delete {scope_flag} --force {shlex.quote(name)}"

    @staticmethod
    def flatpak_transaction_commands(
        changes: Sequence[QueuedChange],
        *,
        default_scope: str = "system",
    ) -> list[str]:
        """Genera comandos flatpak equivalentes para los elementos Flatpak de la cola."""
        grouped: dict[tuple[PendingAction, str, str], list[QueuedChange]] = {}
        for ch in changes:
            scope = ch.installation or default_scope or str(FlatpakScope.SYSTEM)
            remote = ch.remote if ch.action in (PendingAction.INSTALL, PendingAction.REINSTALL) else ""
            grouped.setdefault((ch.action, scope, remote), []).append(ch)

        commands: list[str] = []
        for (action, scope, remote), batch in grouped.items():
            scope_flag = "--user" if scope == FlatpakScope.USER else "--system"
            if action == PendingAction.INSTALL_LOCAL_FLATPAK:
                for ch in batch:
                    target = ch.local_path or ch.spec
                    commands.append(f"flatpak install {scope_flag} -y {shlex.quote(target)}")
                continue
            refs = [shlex.quote(ch.spec or ch.app_id or ch.name) for ch in batch]
            if action == PendingAction.INSTALL:
                parts = ["flatpak", "install", scope_flag, "-y"]
                if remote:
                    parts.append(shlex.quote(remote))
                parts.extend(refs)
                commands.append(" ".join(parts))
            elif action == PendingAction.REINSTALL:
                parts = ["flatpak", "install", scope_flag, "-y", "--reinstall"]
                if remote:
                    parts.append(shlex.quote(remote))
                parts.extend(refs)
                commands.append(" ".join(parts))
            elif action == PendingAction.UPGRADE:
                commands.append(f"flatpak update {scope_flag} -y {' '.join(refs)}")
            elif action == PendingAction.REMOVE:
                commands.append(f"flatpak uninstall {scope_flag} -y {' '.join(refs)}")
        return commands

    @staticmethod
    def transaction_command(
        changes: Sequence[QueuedChange],
        *,
        allow_erasing: bool = False,
        offline: bool = False,
        default_scope: str = "system",
    ) -> str:
        """Traduce una cola Synaptic a los comandos dnf5 y/o flatpak equivalentes."""
        if not changes:
            return "dnf5"

        rpm_changes = [
            ch for ch in changes if ch.source != PackageSource.FLATPAK and ch.action != PendingAction.INSTALL_LOCAL_FLATPAK
        ]
        fp_changes = [
            ch for ch in changes if ch.source == PackageSource.FLATPAK or ch.action == PendingAction.INSTALL_LOCAL_FLATPAK
        ]

        commands: list[str] = []
        if rpm_changes:
            grouped: dict[PendingAction, list[str]] = {}
            for ch in rpm_changes:
                grouped.setdefault(ch.action, []).append(ch.local_path or ch.spec)

            sub_map = {
                PendingAction.INSTALL: "install",
                PendingAction.INSTALL_LOCAL_RPM: "install",
                PendingAction.UPGRADE: "upgrade",
                PendingAction.REMOVE: "remove",
                PendingAction.REINSTALL: "reinstall",
                PendingAction.DOWNGRADE: "downgrade",
                PendingAction.DISTRO_SYNC: "distro-sync",
            }
            order = (
                PendingAction.INSTALL,
                PendingAction.INSTALL_LOCAL_RPM,
                PendingAction.UPGRADE,
                PendingAction.REINSTALL,
                PendingAction.DOWNGRADE,
                PendingAction.DISTRO_SYNC,
                PendingAction.REMOVE,
            )
            for action in order:
                specs = grouped.get(action)
                if not specs:
                    continue
                parts = ["sudo", "dnf5", sub_map[action]]
                if allow_erasing:
                    parts.append("--allowerasing")
                if offline:
                    parts.append("--offline")
                parts.extend(shlex.quote(s) for s in specs)
                commands.append(" ".join(parts))

        if fp_changes:
            commands.extend(
                CommandPreviewService.flatpak_transaction_commands(fp_changes, default_scope=default_scope)
            )

        return " && ".join(commands) if commands else "dnf5"

    @staticmethod
    def repo_toggle(repo_id: str, enabled: bool) -> str:
        val = "1" if enabled else "0"
        return f"sudo dnf5 config-manager setopt {shlex.quote(repo_id)}.enabled={val}"

    @staticmethod
    def cache_clean(cache_type: str = "metadata") -> str:
        return f"sudo dnf5 clean {shlex.quote(cache_type)} && dnf5 makecache"

    @staticmethod
    def copr_action(action: str, project: str, hub: str | None = None) -> str:
        parts = ["sudo", "dnf5", "copr"]
        if hub:
            parts.append(f"--hub={shlex.quote(hub)}")
        parts.extend([shlex.quote(action), shlex.quote(project)])
        return " ".join(parts)

    @staticmethod
    def group_action(action: str, group_id: str) -> str:
        return f"sudo dnf5 group {shlex.quote(action)} {shlex.quote(group_id)}"

    @staticmethod
    def environment_action(action: str, env_id: str) -> str:
        return f"sudo dnf5 environment {shlex.quote(action)} {shlex.quote(env_id)}"

    @staticmethod
    def advisory_list(
        *,
        availability: str = "available",
        types: Sequence[str] = (),
        severities: Sequence[str] = (),
    ) -> str:
        parts = ["dnf5", "advisory", "list", f"--{shlex.quote(availability)}"]
        for t in types:
            parts.append(f"--{shlex.quote(t)}")
        if severities:
            parts.append(f"--advisory-severities={','.join(shlex.quote(s) for s in severities)}")
        return " ".join(parts)

    @staticmethod
    def history_action(action: str, tx_id: int, *, dry_run: bool = False) -> str:
        if dry_run:
            return f"dnf5 history {shlex.quote(action)} --assumeno {int(tx_id)}"
        return f"sudo dnf5 history {shlex.quote(action)} {int(tx_id)}"

    @staticmethod
    def offline_action(action: str, value: str = "") -> str:
        if action == "status":
            return "dnf5 offline status"
        if action == "set_finish_action":
            return f"sudo dnf5 offline status  # finish_action={shlex.quote(value)}"
        return f"sudo dnf5 offline {shlex.quote(action)}"

    @staticmethod
    def versionlock_action(action: str, specs: Sequence[str] = ()) -> str:
        if action == "list":
            return "dnf5 versionlock list"
        parts = ["sudo", "dnf5", "versionlock", shlex.quote(action)]
        parts.extend(shlex.quote(s) for s in specs)
        return " ".join(parts)

    @staticmethod
    def mark_reason(reason: str, specs: Sequence[str]) -> str:
        parts = ["sudo", "dnf5", "mark", shlex.quote(reason)]
        parts.extend(shlex.quote(s) for s in specs)
        return " ".join(parts)
