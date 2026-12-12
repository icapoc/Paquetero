"""Generación determinista del comando dnf5 equivalente para la consola desplegable."""

from __future__ import annotations

import shlex
from collections.abc import Sequence

from paquetero.models.entities import PendingAction, QueuedChange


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
    ) -> str:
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
    def transaction_command(
        changes: Sequence[QueuedChange],
        *,
        allow_erasing: bool = False,
        offline: bool = False,
    ) -> str:
        """Traduce una cola Synaptic a los comandos dnf5 equivalentes."""
        if not changes:
            return "dnf5"

        grouped: dict[PendingAction, list[str]] = {}
        for ch in changes:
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
        commands: list[str] = []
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
        return " && ".join(commands)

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
