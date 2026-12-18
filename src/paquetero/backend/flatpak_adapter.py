"""Adaptador CLI asíncrono para gestionar aplicaciones y remotos Flatpak."""

from __future__ import annotations

import asyncio
import configparser
import os
import re
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path

from paquetero.backend.cli_adapter import (
    CliCommandResult,
    CliCommandSpec,
    PrivilegedOperationBlockedError,
)
from paquetero.models.entities import (
    FlatpakRemoteInfo,
    FlatpakScope,
    PackageDetail,
    PackageSource,
    PackageSummary,
    TransactionProgressEvent,
)

FLATHUB_REPO_URL = "https://dl.flathub.org/repo/flathub.flatpakrepo"

_LIST_COLUMNS = (
    "name:f,description:f,application:f,version:f,branch:f,arch:f,"
    "runtime:f,origin:f,installation:f,ref:f,size:f,options:f"
)
_REMOTE_LS_COLUMNS = (
    "name:f,description:f,application:f,version:f,branch:f,arch:f,"
    "runtime:f,origin:f,ref:f,download-size:f,installed-size:f,options:f"
)
_REMOTES_COLUMNS = "name:f,title:f,url:f,options:f,priority:f"

_SIZE_RE = re.compile(r"^\s*([0-9]+(?:[.,][0-9]+)?)\s*([A-Za-z]+)?\s*$")
_PERCENT_RE = re.compile(r"(\d{1,3})%")

_SIZE_UNITS: dict[str, int] = {
    "b": 1,
    "byte": 1,
    "bytes": 1,
    "kb": 1_000,
    "kib": 1_024,
    "mb": 1_000**2,
    "mib": 1_024**2,
    "gb": 1_000**3,
    "gib": 1_024**3,
    "tb": 1_000**4,
    "tib": 1_024**4,
}


def parse_flatpak_size(text: str) -> int:
    """Convierte tamaños de salida Flatpak (incluyendo NBSP) a bytes."""
    clean = text.replace("\xa0", " ").replace(",", ".").strip()
    if not clean or clean in {"?", "-", "—", "unknown"}:
        return 0
    match = _SIZE_RE.match(clean)
    if not match:
        return 0
    try:
        value = float(match.group(1))
    except ValueError:
        return 0
    unit = (match.group(2) or "b").lower()
    multiplier = _SIZE_UNITS.get(unit, 1)
    return int(value * multiplier)


def parse_permissions_ini(text: str) -> dict[str, tuple[str, ...]]:
    """Parsea la salida INI de `flatpak info --show-permissions`."""
    permissions: dict[str, list[str]] = {}
    section = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key or not val:
            continue
        label = f"{section} · {key}" if section and section != "Context" else key
        bucket = permissions.setdefault(label, [])
        if section in {"Context", ""}:
            for item in val.split(";"):
                token = item.strip()
                if token and token not in bucket:
                    bucket.append(token)
        else:
            bucket.append(val)
    return {k: tuple(v) for k, v in permissions.items() if v}


def _scope_flag(scope: str | None) -> list[str]:
    if scope == FlatpakScope.USER:
        return ["--user"]
    if scope == FlatpakScope.SYSTEM:
        return ["--system"]
    return []


def _split_tsv(line: str, expected: int) -> list[str]:
    parts = line.rstrip("\r\n").split("\t")
    if len(parts) < expected:
        parts.extend([""] * (expected - len(parts)))
    return [p.strip() for p in parts[:expected]]


def _summarize_refs(refs: Sequence[str], max_items: int = 3) -> str:
    if len(refs) <= max_items:
        return ", ".join(refs)
    head = ", ".join(refs[:max_items])
    return f"{len(refs)} items ({head}, ...)"


class FlatpakCliAdapter:
    """Construye, parsea y ejecuta comandos `flatpak` de forma segura."""

    def __init__(self, *, read_only: bool = False) -> None:
        self._read_only = read_only
        self._active_proc: asyncio.subprocess.Process | None = None
        self._cancelled = False

    @property
    def is_available(self) -> bool:
        """Devuelve True si el binario `flatpak` está disponible en PATH."""
        return shutil.which("flatpak") is not None

    @staticmethod
    def _plain(args: Sequence[str]) -> tuple[str, ...]:
        return ("flatpak", *args)

    # --- Constructores de comandos ---

    def build_list_installed_cmd(self, scope: str | None = None) -> CliCommandSpec:
        args = ["list", *_scope_flag(scope), f"--columns={_LIST_COLUMNS}"]
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=False,
            description="Listar aplicaciones y runtimes Flatpak instalados",
        )

    def build_list_remotes_cmd(self, scope: str | None = None) -> CliCommandSpec:
        args = ["remotes", *_scope_flag(scope), "--show-disabled", f"--columns={_REMOTES_COLUMNS}"]
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=False,
            description="Listar repositorios remotos Flatpak",
        )

    def build_remote_ls_cmd(
        self,
        remote: str = "",
        *,
        scope: str = "system",
        updates_only: bool = False,
        cached: bool = True,
    ) -> CliCommandSpec:
        args = ["remote-ls", *_scope_flag(scope)]
        if updates_only:
            args.append("--updates")
        elif cached:
            args.append("--cached")
        args.append(f"--columns={_REMOTE_LS_COLUMNS}")
        if remote.strip():
            args.append(remote.strip())
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=False,
            description=f"Listar catálogo remoto Flatpak ({remote or 'updates'})",
        )

    def build_info_cmd(self, ref_or_id: str, *, scope: str = "system") -> CliCommandSpec:
        return CliCommandSpec(
            argv=self._plain(["info", *_scope_flag(scope), ref_or_id]),
            requires_root=False,
            description=f"Consultar información de Flatpak {ref_or_id}",
        )

    def build_info_permissions_cmd(self, ref_or_id: str, *, scope: str = "system") -> CliCommandSpec:
        return CliCommandSpec(
            argv=self._plain(["info", "--show-permissions", *_scope_flag(scope), ref_or_id]),
            requires_root=False,
            description=f"Consultar permisos de Flatpak {ref_or_id}",
        )

    def build_remote_info_cmd(
        self,
        remote: str,
        ref_or_id: str,
        *,
        scope: str = "system",
        cached: bool = True,
    ) -> CliCommandSpec:
        args = ["remote-info", *_scope_flag(scope)]
        if cached:
            args.append("--cached")
        args.extend([remote, ref_or_id])
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=False,
            description=f"Consultar metadatos remotos Flatpak {ref_or_id} ({remote})",
        )

    def build_install_cmd(
        self,
        refs: Sequence[str],
        *,
        remote: str = "",
        scope: str = "system",
        reinstall: bool = False,
    ) -> CliCommandSpec:
        if not refs:
            raise ValueError("At least one Flatpak ref or app ID is required")
        args = ["install", *_scope_flag(scope), "-y", "--noninteractive"]
        if reinstall:
            args.append("--reinstall")
        if remote.strip():
            args.append(remote.strip())
        args.extend(refs)
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=True,
            description=f"Install Flatpak ({scope}): {_summarize_refs(refs)}",
        )

    def build_install_local_cmd(self, path: str, *, scope: str = "system") -> CliCommandSpec:
        if not path.strip():
            raise ValueError("A .flatpak or .flatpakref file path is required")
        return CliCommandSpec(
            argv=self._plain(["install", *_scope_flag(scope), "-y", "--noninteractive", path]),
            requires_root=True,
            description=f"Install local Flatpak ({scope}): {path}",
        )

    def build_update_cmd(
        self,
        refs: Sequence[str] = (),
        *,
        scope: str = "system",
    ) -> CliCommandSpec:
        args = ["update", *_scope_flag(scope), "-y", "--noninteractive", *refs]
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=True,
            description=f"Update Flatpak ({scope}): {_summarize_refs(refs) if refs else 'all'}",
        )

    def build_uninstall_cmd(
        self,
        refs: Sequence[str],
        *,
        scope: str = "system",
        delete_data: bool = False,
    ) -> CliCommandSpec:
        if not refs:
            raise ValueError("At least one Flatpak ref or app ID is required")
        args = ["uninstall", *_scope_flag(scope), "-y", "--noninteractive"]
        if delete_data:
            args.append("--delete-data")
        args.extend(refs)
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=True,
            description=f"Uninstall Flatpak ({scope}): {_summarize_refs(refs)}",
        )

    def build_remote_add_cmd(
        self,
        name: str,
        url: str,
        *,
        scope: str = "system",
        if_not_exists: bool = True,
    ) -> CliCommandSpec:
        if not name.strip() or not url.strip():
            raise ValueError("Remote name and URL are required")
        args = ["remote-add", *_scope_flag(scope)]
        if if_not_exists:
            args.append("--if-not-exists")
        args.extend([name.strip(), url.strip()])
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=True,
            description=f"Add Flatpak remote {name} ({scope})",
        )

    def build_remote_modify_cmd(
        self,
        name: str,
        *,
        enabled: bool,
        scope: str = "system",
    ) -> CliCommandSpec:
        if not name.strip():
            raise ValueError("Remote name is required")
        flag = "--enable" if enabled else "--disable"
        return CliCommandSpec(
            argv=self._plain(["remote-modify", *_scope_flag(scope), flag, name.strip()]),
            requires_root=True,
            description=f"{'Enable' if enabled else 'Disable'} Flatpak remote {name} ({scope})",
        )

    def build_remote_delete_cmd(
        self,
        name: str,
        *,
        scope: str = "system",
        force: bool = True,
    ) -> CliCommandSpec:
        if not name.strip():
            raise ValueError("Remote name is required")
        args = ["remote-delete", *_scope_flag(scope)]
        if force:
            args.append("--force")
        args.append(name.strip())
        return CliCommandSpec(
            argv=self._plain(args),
            requires_root=True,
            description=f"Remove Flatpak remote {name} ({scope})",
        )

    # --- Parsers de salida ---

    @staticmethod
    def parse_installed_list(stdout: str) -> list[PackageSummary]:
        """Parsea la salida TSV de `flatpak list --columns=...`."""
        packages: list[PackageSummary] = []
        for raw_line in stdout.splitlines():
            if not raw_line.strip():
                continue
            name, desc, app_id, version, branch, arch, runtime, origin, install_col, ref, size_str, opts = _split_tsv(
                raw_line, 12
            )
            if not app_id and not name:
                continue
            opt_tokens = {t.strip().lower() for t in opts.split(",") if t.strip()}
            is_runtime = ref.startswith("runtime/") or "runtime" in opt_tokens
            scope = str(FlatpakScope.USER) if "user" in install_col.lower() else str(FlatpakScope.SYSTEM)
            evr = version or branch
            packages.append(
                PackageSummary(
                    name=name or app_id,
                    version=version,
                    evr=evr,
                    arch=arch or "x86_64",
                    nevra=ref or f"{app_id}/{arch or 'x86_64'}/{branch}",
                    repo_id=origin,
                    from_repo_id=origin,
                    is_installed=True,
                    install_size=parse_flatpak_size(size_str),
                    download_size=0,
                    summary=desc,
                    reason="runtime" if is_runtime else "user",
                    source=str(PackageSource.FLATPAK),
                    app_id=app_id or name,
                    branch=branch,
                    installation=scope,
                    is_runtime=is_runtime,
                    ref=ref,
                    runtime=runtime,
                )
            )
        return packages

    @staticmethod
    def parse_remote_ls(
        stdout: str,
        *,
        scope: str = "system",
        remote_fallback: str = "",
        updates_only: bool = False,
    ) -> list[PackageSummary]:
        """Parsea la salida TSV de `flatpak remote-ls --columns=...`."""
        packages: list[PackageSummary] = []
        norm_scope = str(FlatpakScope.USER) if scope == FlatpakScope.USER else str(FlatpakScope.SYSTEM)
        for raw_line in stdout.splitlines():
            if not raw_line.strip():
                continue
            name, desc, app_id, version, branch, arch, runtime, origin, ref, dl_str, inst_str, opts = _split_tsv(
                raw_line, 12
            )
            if not app_id and not name:
                continue
            opt_tokens = {t.strip().lower() for t in opts.split(",") if t.strip()}
            is_runtime = ref.startswith("runtime/") or "runtime" in opt_tokens
            remote = origin or remote_fallback
            evr = version or branch
            packages.append(
                PackageSummary(
                    name=name or app_id,
                    version=version,
                    evr=evr,
                    arch=arch or "x86_64",
                    nevra=ref or f"{app_id}/{arch or 'x86_64'}/{branch}",
                    repo_id=remote,
                    from_repo_id="",
                    is_installed=False,
                    install_size=parse_flatpak_size(inst_str),
                    download_size=parse_flatpak_size(dl_str),
                    summary=desc,
                    reason="runtime" if is_runtime else "user",
                    source=str(PackageSource.FLATPAK),
                    app_id=app_id or name,
                    branch=branch,
                    installation=norm_scope,
                    is_runtime=is_runtime,
                    ref=ref,
                    runtime=runtime,
                    has_update=updates_only,
                )
            )
        return packages

    @staticmethod
    def parse_remotes_list(stdout: str) -> list[FlatpakRemoteInfo]:
        """Parsea la salida TSV de `flatpak remotes --show-disabled --columns=...`."""
        remotes: list[FlatpakRemoteInfo] = []
        for raw_line in stdout.splitlines():
            if not raw_line.strip():
                continue
            name, title, url, opts, priority_str = _split_tsv(raw_line, 5)
            if not name:
                continue
            opt_tokens = tuple(t.strip().lower() for t in opts.split(",") if t.strip())
            opt_set = set(opt_tokens)
            scope = str(FlatpakScope.USER) if "user" in opt_set else str(FlatpakScope.SYSTEM)
            try:
                priority = int(priority_str) if priority_str else 1
            except ValueError:
                priority = 1
            remotes.append(
                FlatpakRemoteInfo(
                    name=name,
                    title=title or name,
                    url=url,
                    scope=scope,
                    enabled="disabled" not in opt_set,
                    priority=priority,
                    options=opt_tokens,
                    is_oci="oci" in opt_set,
                    no_enumerate="no-enumerate" in opt_set,
                )
            )
        return remotes

    @staticmethod
    def parse_info_output(
        stdout: str,
        *,
        permissions_text: str = "",
        is_installed: bool = True,
        scope: str = "system",
        fallback_name: str = "",
    ) -> PackageDetail:
        """Parsea `flatpak info` / `flatpak remote-info` y permisos opcionales."""
        name = fallback_name
        summary = ""
        fields: dict[str, str] = {}
        description_lines: list[str] = []
        found_header = False

        for raw_line in stdout.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if ":" in line:
                key, val = line.split(":", 1)
                clean_key = key.strip()
                if clean_key in {
                    "ID",
                    "Ref",
                    "Arch",
                    "Branch",
                    "Version",
                    "License",
                    "Origin",
                    "Collection",
                    "Installation",
                    "Installed",
                    "Installed Size",
                    "Download",
                    "Download Size",
                    "Runtime",
                    "Sdk",
                    "Commit",
                    "Parent",
                    "Subject",
                    "Date",
                }:
                    fields[clean_key] = val.strip()
                    continue
            if not found_header:
                found_header = True
                if " - " in line:
                    hdr_name, hdr_summary = line.split(" - ", 1)
                    name = hdr_name.strip() or name
                    summary = hdr_summary.strip()
                else:
                    name = line
            else:
                description_lines.append(line)

        app_id = fields.get("ID", fallback_name)
        ref = fields.get("Ref", "")
        branch = fields.get("Branch", "")
        arch = fields.get("Arch", "x86_64")
        version = fields.get("Version", "") or branch
        origin = fields.get("Origin", "")
        inst_scope = fields.get("Installation", scope).lower()
        if inst_scope not in {FlatpakScope.SYSTEM, FlatpakScope.USER}:
            inst_scope = scope
        is_runtime = ref.startswith("runtime/")
        install_size = parse_flatpak_size(fields.get("Installed Size") or fields.get("Installed", ""))
        download_size = parse_flatpak_size(fields.get("Download Size") or fields.get("Download", ""))
        runtime = fields.get("Runtime", "")
        sdk = fields.get("Sdk", "")
        requires: list[str] = []
        if runtime:
            requires.append(runtime)
        if sdk and sdk != runtime:
            requires.append(sdk)

        description = "\n".join(description_lines) or fields.get("Subject", "") or summary
        perms = parse_permissions_ini(permissions_text) if permissions_text.strip() else {}

        return PackageDetail(
            name=name or app_id,
            version=version,
            evr=version,
            arch=arch,
            nevra=ref or app_id,
            repo_id=origin,
            from_repo_id=origin if is_installed else "",
            is_installed=is_installed,
            install_size=install_size,
            download_size=download_size,
            summary=summary,
            reason="runtime" if is_runtime else "user",
            description=description,
            license=fields.get("License", ""),
            requires=tuple(requires),
            source=str(PackageSource.FLATPAK),
            app_id=app_id,
            branch=branch,
            installation=inst_scope,
            is_runtime=is_runtime,
            ref=ref,
            runtime=runtime,
            sdk=sdk,
            commit=fields.get("Commit", ""),
            parent_commit=fields.get("Parent", ""),
            collection=fields.get("Collection", ""),
            permissions=perms,
            raw_permissions=permissions_text.strip(),
        )

    @staticmethod
    def inspect_local_file(path: str) -> PackageSummary:
        """Inspecciona un archivo `.flatpakref` o `.flatpak` local."""
        p = Path(path)
        size = p.stat().st_size if p.exists() else 0
        if p.suffix.lower() == ".flatpakref" and p.is_file():
            cp = configparser.ConfigParser(interpolation=None)
            cp.read(p, encoding="utf-8")
            section = cp["Flatpak Ref"] if cp.has_section("Flatpak Ref") else {}
            app_id = str(section.get("Name", "")).strip() or p.stem
            title = str(section.get("Title", "")).strip() or app_id
            comment = str(section.get("Comment", "")).strip() or f"Flatpak ref: {p.name}"
            branch = str(section.get("Branch", "")).strip() or "stable"
            remote = str(section.get("SuggestRemoteName", "")).strip()
            is_runtime = str(section.get("IsRuntime", "")).strip().lower() == "true"
            return PackageSummary(
                name=title,
                version=branch,
                evr=branch,
                arch="x86_64",
                nevra=app_id,
                repo_id=remote or "@flatpakref",
                is_installed=False,
                install_size=size,
                download_size=0,
                summary=comment,
                reason="runtime" if is_runtime else "user",
                source=str(PackageSource.FLATPAK),
                app_id=app_id,
                branch=branch,
                is_runtime=is_runtime,
                ref=f"{'runtime' if is_runtime else 'app'}/{app_id}/x86_64/{branch}",
            )

        stem = p.stem
        app_id = stem
        return PackageSummary(
            name=stem,
            version="",
            evr="local",
            arch="x86_64",
            nevra=p.name,
            repo_id="@flatpak-bundle",
            is_installed=False,
            install_size=size,
            download_size=0,
            summary=f"Flatpak bundle: {p.name}",
            reason="user",
            source=str(PackageSource.FLATPAK),
            app_id=app_id,
            branch="stable",
            is_runtime=False,
        )

    # --- Ejecución asíncrona ---

    async def run(self, spec: CliCommandSpec, *, timeout: float = 60.0) -> CliCommandResult:
        """Ejecuta un comando flatpak con LC_ALL=C.UTF-8 respetando modo solo lectura."""
        if spec.requires_root and self._read_only:
            raise PrivilegedOperationBlockedError(
                f"Mutating Flatpak operation blocked in read-only mode: {spec.display_command()}"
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

    async def run_streaming(
        self,
        spec: CliCommandSpec,
        *,
        on_progress: Callable[[TransactionProgressEvent], None] | None = None,
        timeout: float = 1800.0,
    ) -> CliCommandResult:
        """Ejecuta un comando flatpak de larga duración emitiendo progreso en vivo."""
        if spec.requires_root and self._read_only:
            raise PrivilegedOperationBlockedError(
                f"Mutating Flatpak operation blocked in read-only mode: {spec.display_command()}"
            )

        self._cancelled = False
        env = os.environ.copy()
        env["LC_ALL"] = "C.UTF-8"
        proc = await asyncio.create_subprocess_exec(
            *spec.argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
        self._active_proc = proc
        lines: list[str] = []

        async def _read_output() -> None:
            assert proc.stdout is not None
            buf = ""
            while True:
                chunk = await proc.stdout.read(512)
                if not chunk:
                    break
                buf += chunk.decode("utf-8", errors="replace")
                while "\n" in buf or "\r" in buf:
                    idx_n = buf.find("\n")
                    idx_r = buf.find("\r")
                    split_idx = min(i for i in (idx_n, idx_r) if i >= 0)
                    line = buf[:split_idx].strip()
                    buf = buf[split_idx + 1 :]
                    if line:
                        lines.append(line)
                        if on_progress is not None:
                            pct = -1
                            m = _PERCENT_RE.search(line)
                            if m:
                                pct = min(100, int(m.group(1)))
                            on_progress(
                                TransactionProgressEvent(
                                    phase="transaction",
                                    message=line,
                                    percent=pct,
                                    current_item=spec.description,
                                    cancellable=True,
                                )
                            )
            rem = buf.strip()
            if rem:
                lines.append(rem)
                if on_progress is not None:
                    on_progress(
                        TransactionProgressEvent(
                            phase="transaction",
                            message=rem,
                            percent=-1,
                            current_item=spec.description,
                            cancellable=True,
                        )
                    )

        try:
            await asyncio.wait_for(_read_output(), timeout=timeout)
            rc = await proc.wait()
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise
        finally:
            self._active_proc = None

        output = "\n".join(lines)
        return CliCommandResult(
            returncode=rc,
            stdout=output,
            stderr="" if rc == 0 else output,
            command=spec,
        )

    async def cancel(self) -> tuple[bool, str]:
        """Cancela la operación Flatpak en curso si existe."""
        proc = self._active_proc
        self._cancelled = True
        if proc is None or proc.returncode is not None:
            return False, "No active Flatpak operation to cancel."
        proc.terminate()
        return True, "Flatpak operation cancellation requested."
