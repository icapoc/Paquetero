"""Adaptador aislado para subcomandos de dnf5 CLI ausentes en dnf5daemon-server."""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from paquetero.models.entities import GroupInfo, PackageSummary


class PrivilegedOperationBlockedError(PermissionError):
    """Se lanza cuando se intenta ejecutar un comando privilegiado con bloqueo de seguridad."""


@dataclass(frozen=True, slots=True)
class CliCommandSpec:
    """Especificación declarativa de un comando dnf5 CLI."""

    argv: tuple[str, ...]
    requires_root: bool
    description: str

    def display_command(self) -> str:
        """Devuelve el comando legible para la consola desplegable."""
        return " ".join(self.argv)


@dataclass(frozen=True, slots=True)
class CliCommandResult:
    """Resultado de ejecutar un CliCommandSpec."""

    returncode: int
    stdout: str
    stderr: str
    command: CliCommandSpec


@dataclass(frozen=True, slots=True)
class CoprRepoEntry:
    """Entrada de repositorio COPR parseada desde `dnf5 copr list`."""

    hub: str
    owner: str
    project: str
    enabled: bool

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.project}"


@dataclass(frozen=True, slots=True)
class VersionlockEntry:
    """Regla parseada desde `dnf5 versionlock list`."""

    package_spec: str
    mode: str  # "lock" | "exclude" | "unknown"
    raw_block: str


class Dnf5CliAdapter:
    """Construye, parsea y ejecuta únicamente operaciones sin soporte D-Bus nativo."""

    def __init__(self, *, allow_privileged: bool = False) -> None:
        self.allow_privileged = allow_privileged

    @staticmethod
    def _wrap_pkexec(args: Sequence[str]) -> tuple[str, ...]:
        return ("pkexec", "dnf5", *args)

    @staticmethod
    def _plain(args: Sequence[str]) -> tuple[str, ...]:
        return ("dnf5", *args)

    # --- Constructores de comandos (puros y testeables) ---

    def build_environment_list_cmd(self, scope: str = "all") -> CliCommandSpec:
        args = ["environment", "list"]
        if scope == "installed":
            args.append("--installed")
        elif scope == "available":
            args.append("--available")
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=False,
            description="Listar entornos comps",
        )

    def build_environment_info_cmd(self, env_id: str) -> CliCommandSpec:
        return CliCommandSpec(
            argv=self._plain(["environment", "info", env_id]),
            requires_root=False,
            description=f"Consultar detalle del entorno {env_id}",
        )

    def build_environment_action_cmd(self, action: str, env_ids: Sequence[str]) -> CliCommandSpec:
        if action not in {"install", "remove", "upgrade"}:
            raise ValueError(f"Invalid environment action: {action}")
        if not env_ids:
            raise ValueError("At least one environment ID is required")
        return CliCommandSpec(
            argv=self._wrap_pkexec(["-y", "environment", action, *env_ids]),
            requires_root=True,
            description=f"Run environment {action} on {', '.join(env_ids)}",
        )

    def build_group_action_cmd(
        self,
        action: str,
        group_ids: Sequence[str],
        *,
        with_optional: bool = False,
    ) -> CliCommandSpec:
        if action not in {"install", "remove", "upgrade"}:
            raise ValueError(f"Invalid group action: {action}")
        if not group_ids:
            raise ValueError("At least one group ID is required")
        args = ["-y", "group", action]
        if with_optional and action == "install":
            args.append("--with-optional")
        args.extend(group_ids)
        return CliCommandSpec(
            argv=self._wrap_pkexec(args),
            requires_root=True,
            description=f"Run group {action} on {', '.join(group_ids)}",
        )

    def build_copr_list_cmd(self) -> CliCommandSpec:
        return CliCommandSpec(
            argv=self._plain(["copr", "list"]),
            requires_root=False,
            description="Listar repositorios COPR configurados",
        )

    def build_copr_action_cmd(
        self,
        action: str,
        project: str,
        *,
        hub: str | None = None,
    ) -> CliCommandSpec:
        if action not in {"enable", "disable", "remove"}:
            raise ValueError(f"Invalid COPR action: {action}")
        if "/" not in project:
            raise ValueError(f"Invalid COPR project (expected owner/project): {project}")
        args = ["-y", "copr"]
        if hub:
            args.append(f"--hub={hub}")
        args.extend([action, project])
        return CliCommandSpec(
            argv=self._wrap_pkexec(args),
            requires_root=True,
            description=f"COPR {action}: {project}",
        )

    def build_history_info_json_cmd(self, tx_ids: Sequence[int] = ()) -> CliCommandSpec:
        args = ["history", "info", "--json", *(str(tx_id) for tx_id in tx_ids)]
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=False,
            description="Consultar historial detallado en JSON",
        )

    def build_history_action_cmd(
        self,
        action: str,
        tx_id: int,
        *,
        dry_run: bool = False,
    ) -> CliCommandSpec:
        if action not in {"undo", "redo", "rollback"}:
            raise ValueError(f"Invalid history action: {action}")
        if dry_run:
            return CliCommandSpec(
                argv=self._plain(["history", action, "--assumeno", str(tx_id)]),
                requires_root=False,
                description=f"Preview history {action} #{tx_id}",
            )
        return CliCommandSpec(
            argv=self._wrap_pkexec(["-y", "history", action, str(tx_id)]),
            requires_root=True,
            description=f"Run history {action} #{tx_id}",
        )

    def build_unneeded_query_cmd(self) -> CliCommandSpec:
        return CliCommandSpec(
            argv=self._plain(
                [
                    "-C",
                    "repoquery",
                    "--unneeded",
                    "--qf=%{full_nevra}\t%{name}\t%{arch}\t%{evr}\t%{installsize}\n",
                ]
            ),
            requires_root=False,
            description="Consultar paquetes instalados no necesarios (autoremove)",
        )

    def build_versionlock_list_cmd(self) -> CliCommandSpec:
        return CliCommandSpec(
            argv=self._plain(["versionlock", "list"]),
            requires_root=False,
            description="Listar reglas de versionlock",
        )

    def build_versionlock_action_cmd(
        self,
        action: str,
        specs: Sequence[str] = (),
    ) -> CliCommandSpec:
        if action not in {"add", "exclude", "delete", "clear"}:
            raise ValueError(f"Invalid versionlock action: {action}")
        if action != "clear" and not specs:
            raise ValueError(f"Versionlock action '{action}' requires at least one package/pattern")
        args = ["versionlock", action, *specs]
        return CliCommandSpec(
            argv=self._wrap_pkexec(args),
            requires_root=True,
            description=f"Run versionlock {action}",
        )

    def build_mark_reason_cmd(self, reason: str, pkg_specs: Sequence[str]) -> CliCommandSpec:
        if reason not in {"user", "dependency", "weak", "group"}:
            raise ValueError(f"Invalid install reason: {reason}")
        if not pkg_specs:
            raise ValueError("At least one package spec is required to change install reason")
        return CliCommandSpec(
            argv=self._wrap_pkexec(["mark", reason, *pkg_specs]),
            requires_root=True,
            description=f"Mark reason '{reason}' for {', '.join(pkg_specs)}",
        )

    def build_addrepo_cmd(self, from_repofile: str) -> CliCommandSpec:
        if not from_repofile.strip():
            raise ValueError("A .repo file path or URL is required")
        return CliCommandSpec(
            argv=self._wrap_pkexec(["config-manager", "addrepo", f"--from-repofile={from_repofile}"]),
            requires_root=True,
            description=f"Add repository from {from_repofile}",
        )

    # --- Parsers de salida ---

    @staticmethod
    def parse_environment_list(stdout: str) -> list[GroupInfo]:
        """Parsea la tabla de `LC_ALL=C.UTF-8 dnf5 environment list` deduplicando por ID."""
        by_id: dict[str, GroupInfo] = {}
        line_re = re.compile(r"^(?P<id>\S+)\s+(?P<name>.+?)\s+(?P<installed>yes|no)\s*$", re.IGNORECASE)
        for raw_line in stdout.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(("Updating", "Last metadata", "Repositories", "ID ")):
                continue
            match = line_re.match(line)
            if not match:
                continue
            env_id = match.group("id")
            name = match.group("name").strip()
            installed = match.group("installed").lower() == "yes"
            existing = by_id.get(env_id)
            if existing is None or (installed and not existing.installed):
                by_id[env_id] = GroupInfo(
                    groupid=env_id,
                    name=name,
                    description="",
                    installed=installed,
                    uservisible=True,
                    packages=(),
                    is_environment=True,
                )
        return list(by_id.values())

    @staticmethod
    def parse_copr_list(stdout: str) -> list[CoprRepoEntry]:
        """Parsea la salida de `dnf5 copr list`."""
        entries: list[CoprRepoEntry] = []
        for raw_line in stdout.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            enabled = True
            if line.endswith("(disabled)"):
                enabled = False
                line = line[: -len("(disabled)")].strip()
            parts = line.split("/")
            if len(parts) < 3:
                continue
            hub, owner, project = parts[0], parts[1], "/".join(parts[2:])
            entries.append(CoprRepoEntry(hub=hub, owner=owner, project=project, enabled=enabled))
        return entries

    @staticmethod
    def parse_versionlock_list(stdout: str) -> list[VersionlockEntry]:
        """Parsea bloques TOML/texto emitidos por `dnf5 versionlock list`."""
        entries: list[VersionlockEntry] = []
        blocks = [blk.strip() for blk in re.split(r"\n\s*\n", stdout.strip()) if blk.strip()]
        for block in blocks:
            pkg_match = re.search(r"Package name:\s*(.+)", block)
            if not pkg_match:
                continue
            pkg_spec = pkg_match.group(1).strip()
            mode = "exclude" if "exclude" in block.lower() else "lock"
            entries.append(VersionlockEntry(package_spec=pkg_spec, mode=mode, raw_block=block))
        return entries

    @staticmethod
    def parse_unneeded_packages(stdout: str) -> list[PackageSummary]:
        """Parsea la salida tabulada de `dnf5 repoquery --unneeded --qf=...`."""
        packages: list[PackageSummary] = []
        for raw_line in stdout.splitlines():
            line = raw_line.strip()
            if not line or "\t" not in line:
                continue
            parts = line.split("\t")
            if len(parts) < 5:
                continue
            nevra, name, arch, evr, install_size = parts[:5]
            try:
                size_int = int(install_size)
            except ValueError:
                size_int = 0
            packages.append(
                PackageSummary(
                    name=name,
                    evr=evr,
                    arch=arch,
                    nevra=nevra,
                    repo_id="@System",
                    is_installed=True,
                    install_size=size_int,
                    reason="dependency",
                )
            )
        return packages

    @staticmethod
    def parse_history_json(stdout: str) -> list[dict[str, Any]]:
        """Parsea la salida JSON de `dnf5 history list/info --json`."""
        text = stdout.strip()
        if not text:
            return []
        data = json.loads(text)
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            return [data]
        raise ValueError("Formato JSON inesperado en dnf5 history")

    # --- Ejecución asíncrona controlada ---

    async def run(self, spec: CliCommandSpec, *, timeout: float = 120.0) -> CliCommandResult:
        """Ejecuta un CliCommandSpec forzando LC_ALL=C.UTF-8 y protegiendo operaciones root."""
        if spec.requires_root and not self.allow_privileged:
            raise PrivilegedOperationBlockedError(
                f"Privileged operation blocked in safe mode: {spec.display_command()}"
            )

        env = os.environ.copy()
        env["LC_ALL"] = "C.UTF-8"
        proc = await asyncio.create_subprocess_exec(
            *spec.argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        try:
            stdout_bytes, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise

        return CliCommandResult(
            returncode=proc.returncode or 0,
            stdout=stdout_bytes.decode("utf-8", errors="replace"),
            stderr=stderr_bytes.decode("utf-8", errors="replace"),
            command=spec,
        )
