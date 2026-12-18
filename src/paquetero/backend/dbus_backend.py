"""Backend real de solo lectura (Fase 1) sobre dnf5daemon-server y Dnf5CliAdapter."""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from paquetero.backend.cli_adapter import CoprRepoEntry, Dnf5CliAdapter, VersionlockEntry
from paquetero.backend.dbus_client import Dnf5DbusClient
from paquetero.backend.desktop_integration import (
    request_desktop_reboot,
    send_desktop_notification,
)
from paquetero.backend.flatpak_adapter import FlatpakCliAdapter
from paquetero.models.entities import (
    AdvisoryInfo,
    FlatpakRemoteInfo,
    FlatpakScope,
    GpgKeyRequest,
    GroupInfo,
    HistoryTransaction,
    OfflineStatus,
    PackageDetail,
    PackageSummary,
    PendingAction,
    QueuedChange,
    RepoInfo,
    ResolvedTransaction,
    TransactionProgressEvent,
)

LIGHTWEIGHT_PKG_ATTRS: tuple[str, ...] = (
    "name",
    "epoch",
    "version",
    "release",
    "evr",
    "arch",
    "nevra",
    "repo_id",
    "from_repo_id",
    "is_installed",
    "install_size",
    "download_size",
    "summary",
    "reason",
    "group",
)

DETAIL_PKG_ATTRS: tuple[str, ...] = (
    *LIGHTWEIGHT_PKG_ATTRS,
    "description",
    "url",
    "license",
    "vendor",
    "sourcerpm",
    "buildtime",
    "install_time",
    "files",
    "changelogs",
    "provides",
    "requires",
    "requires_pre",
    "conflicts",
    "obsoletes",
    "recommends",
    "suggests",
    "enhances",
    "supplements",
)


_RPM_FILE_RE = re.compile(r"^(?P<name>.+)-(?P<ver>[^-]+)-(?P<rel>[^-]+)\.(?P<arch>[^.]+)\.rpm$")


def parse_rpm_filename(path: str) -> PackageSummary:
    """Extrae metadatos básicos desde el nombre de un archivo .rpm local."""
    p = Path(path)
    match = _RPM_FILE_RE.match(p.name)
    if match:
        name = match.group("name")
        evr = f"{match.group('ver')}-{match.group('rel')}"
        arch = match.group("arch")
    else:
        name = p.stem
        evr = "1.0-1"
        arch = "x86_64"
    size = p.stat().st_size if p.exists() else 0
    return PackageSummary(
        name=name,
        evr=evr,
        arch=arch,
        nevra=f"{name}-{evr}.{arch}",
        repo_id="@commandline",
        is_installed=False,
        install_size=size,
        download_size=0,
        summary=f"Paquete local: {p.name}",
    )


class DbusBackend:
    """Adaptador de alto nivel sobre Dnf5DbusClient (solo lectura por defecto)."""

    def __init__(
        self,
        dbus_client: Dnf5DbusClient | None = None,
        cli_adapter: Dnf5CliAdapter | None = None,
        flatpak_adapter: FlatpakCliAdapter | None = None,
        *,
        read_only: bool = True,
    ) -> None:
        self._client = dbus_client or Dnf5DbusClient()
        self._cli = cli_adapter or Dnf5CliAdapter(allow_privileged=not read_only)
        self._flatpak = flatpak_adapter or FlatpakCliAdapter(read_only=read_only)
        self._read_only = read_only
        self._session_dirty = False

    @property
    def read_only(self) -> bool:
        return self._read_only

    async def connect(self) -> None:
        await self._client.connect()
        if self._session_dirty and self._client.session_path is not None:
            await self.refresh_session()
        elif self._client.session_path is None:
            await self._client.open_session(load_system_repo=True, load_available_repos=True)

    async def refresh_session(self) -> None:
        """Reabre la sesión D-Bus para reflejar cambios reales en @System y repositorios."""
        self._session_dirty = False
        await self._client.connect()
        await self._client.reopen_session()

    async def disconnect(self) -> None:
        await self._client.disconnect()

    async def list_packages(
        self,
        *,
        scope: str = "all",
        patterns: Sequence[str] = (),
        arches: Sequence[str] = (),
        repos: Sequence[str] = (),
        with_filenames: bool = False,
        with_provides: bool = False,
        whatprovides: Sequence[str] = (),
        whatrequires: Sequence[str] = (),
        on_chunk: Callable[[list[PackageSummary]], None] | None = None,
    ) -> list[PackageSummary]:
        opts: dict[str, Any] = {
            "scope": scope,
            "package_attrs": list(LIGHTWEIGHT_PKG_ATTRS),
            "with_src": False,
            "with_nevra": True,
            "with_filenames": with_filenames,
            "with_binaries": with_filenames,
            "with_provides": with_provides,
            "icase": True,
        }
        if patterns:
            opts["patterns"] = list(patterns)
        if arches:
            opts["arch"] = list(arches)
        if repos:
            opts["repo"] = list(repos)
        if whatprovides:
            opts["whatprovides"] = list(whatprovides)
        if whatrequires:
            opts["whatrequires"] = list(whatrequires)

        if not patterns and not whatprovides and not whatrequires:
            items, _transfer_id = await self._client.list_package_summaries_fd(
                opts,
                on_chunk=on_chunk,
                chunk_size=5000,
            )
            return items

        raw = await self._client.list_packages(opts)
        summaries = [PackageSummary.from_dbus_dict(item) for item in raw]
        if on_chunk is not None and summaries:
            on_chunk(summaries)
        return summaries

    async def get_package_detail(
        self,
        name: str,
        *,
        arch: str | None = None,
        evr: str | None = None,
    ) -> PackageDetail | None:
        opts: dict[str, Any] = {
            "scope": "all",
            "patterns": [name],
            "package_attrs": list(DETAIL_PKG_ATTRS),
            "with_nevra": True,
            "with_provides": False,
            "with_filenames": False,
            "with_binaries": False,
            "with_src": False,
            "icase": False,
        }
        if arch:
            opts["arch"] = [arch]
        raw = await self._client.list_packages(opts)
        candidates = [PackageDetail.from_dbus_dict(item) for item in raw if item.get("name") == name]
        if not candidates:
            return None
        if evr:
            for item in candidates:
                if item.evr == evr:
                    return item
        for item in candidates:
            if item.is_installed:
                return item
        return candidates[0]

    async def list_package_versions(self, name: str) -> list[PackageSummary]:
        opts: dict[str, Any] = {
            "scope": "all",
            "patterns": [name],
            "package_attrs": list(LIGHTWEIGHT_PKG_ATTRS),
            "with_nevra": True,
            "with_provides": False,
            "with_filenames": False,
            "with_binaries": False,
            "with_src": False,
            "icase": False,
        }
        raw = await self._client.list_packages(opts)
        return [PackageSummary.from_dbus_dict(item) for item in raw if item.get("name") == name]

    async def list_reverse_dependencies(self, capabilities: Sequence[str]) -> list[PackageSummary]:
        clean_caps = [cap.split()[0] for cap in capabilities if cap.strip()]
        if not clean_caps:
            return []
        opts: dict[str, Any] = {
            "scope": "all",
            "whatrequires": clean_caps[:8],
            "package_attrs": list(LIGHTWEIGHT_PKG_ATTRS),
            "with_src": False,
            "latest-limit": 1,
        }
        raw = await self._client.list_packages(opts)
        return [PackageSummary.from_dbus_dict(item) for item in raw]

    async def list_repos(self, *, enable_disable: str = "all") -> list[RepoInfo]:
        return await self._client.list_repos({"enable_disable": enable_disable})

    async def list_groups(self, *, scope: str = "all", with_hidden: bool = False) -> list[GroupInfo]:
        return await self._client.list_groups({"scope": scope, "with_hidden": with_hidden})

    async def list_environments(self, *, scope: str = "all") -> list[GroupInfo]:
        with contextlib.suppress(Exception):
            res = await self._cli.run(self._cli.build_environment_list_cmd(scope=scope), timeout=15.0)
            if res.returncode == 0:
                return self._cli.parse_environment_list(res.stdout)
        return []

    async def list_advisories(
        self,
        *,
        availability: str = "available",
        types: Sequence[str] = (),
        severities: Sequence[str] = (),
    ) -> list[AdvisoryInfo]:
        opts: dict[str, Any] = {"availability": availability}
        if types:
            opts["types"] = list(types)
        if severities:
            opts["severities"] = [s.lower() for s in severities]
        return await self._client.list_advisories(opts)

    async def list_history(self, *, limit: int = 100) -> list[HistoryTransaction]:
        return await self._client.list_history({"limit": limit})

    async def get_offline_status(self) -> OfflineStatus:
        return await self._client.get_offline_status()

    async def list_unneeded_nevras(self) -> set[str]:
        with contextlib.suppress(Exception):
            res = await self._cli.run(self._cli.build_unneeded_query_cmd(), timeout=15.0)
            if res.returncode == 0:
                return {pkg.nevra for pkg in self._cli.parse_unneeded_packages(res.stdout) if pkg.nevra}
        return set()

    async def inspect_local_rpm(self, path: str) -> PackageSummary:
        if not self._read_only:
            with contextlib.suppress(Exception):
                raw = await self._client.list_packages(
                    {
                        "patterns": [path],
                        "package_attrs": list(LIGHTWEIGHT_PKG_ATTRS),
                        "interactive": True,
                    }
                )
                if raw:
                    return PackageSummary.from_dbus_dict(raw[0])
        return parse_rpm_filename(path)

    async def resolve_transaction(
        self,
        *,
        install_specs: Sequence[str] = (),
        upgrade_specs: Sequence[str] = (),
        remove_specs: Sequence[str] = (),
        reinstall_specs: Sequence[str] = (),
        downgrade_specs: Sequence[str] = (),
        distro_sync_specs: Sequence[str] = (),
        allow_erasing: bool = False,
    ) -> ResolvedTransaction:
        await self._client.reset_goal()
        interactive = not self._read_only
        if install_specs:
            await self._client.rpm_install(install_specs, interactive=interactive)
        if upgrade_specs:
            await self._client.rpm_upgrade(upgrade_specs, interactive=interactive)
        if remove_specs:
            await self._client.rpm_remove(remove_specs)
        if reinstall_specs:
            await self._client.rpm_reinstall(reinstall_specs, interactive=interactive)
        if downgrade_specs:
            await self._client.rpm_downgrade(downgrade_specs, interactive=interactive)
        if distro_sync_specs:
            await self._client.rpm_distro_sync(distro_sync_specs)
        return await self._client.goal_resolve(allow_erasing=allow_erasing, interactive=interactive)

    async def reset_goal(self) -> None:
        await self._client.reset_goal()

    async def execute_transaction(
        self,
        *,
        comment: str = "",
        offline: bool = False,
        downloadonly: bool = False,
        on_progress: Callable[[TransactionProgressEvent], None] | None = None,
        on_gpg_key_request: Callable[[GpgKeyRequest], Awaitable[bool]] | None = None,
    ) -> bool:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: execution blocked.")

        loop = asyncio.get_running_loop()
        download_totals: dict[str, int] = {}
        download_done: dict[str, int] = {}
        tx_success = True

        def _emit(event: TransactionProgressEvent) -> None:
            if on_progress is not None:
                on_progress(event)

        async def _handle_gpg(req: GpgKeyRequest) -> None:
            confirmed = False
            if on_gpg_key_request is not None:
                confirmed = await on_gpg_key_request(req)
            await self._client.repo_confirm_key(req.key_id, confirmed, interactive=True)

        def _on_signal(_iface: str, member: str, args: list[Any]) -> None:
            nonlocal tx_success
            if member == "download_add_new" and len(args) >= 4:
                dl_id, desc, total = str(args[1]), str(args[2]), int(args[3])
                download_totals[dl_id] = max(0, total)
                download_done[dl_id] = 0
                _emit(TransactionProgressEvent("download", f"Downloading {desc}...", 0, desc, True))
            elif member == "download_progress" and len(args) >= 4:
                dl_id, total, downloaded = str(args[1]), int(args[2]), int(args[3])
                download_totals[dl_id] = max(1, total)
                download_done[dl_id] = downloaded
                tot_sum = max(1, sum(download_totals.values()))
                done_sum = sum(download_done.values())
                pct = min(100, int(done_sum * 100 / tot_sum))
                _emit(TransactionProgressEvent("download", f"Downloading packages ({pct}%)...", pct, dl_id, True))
            elif member == "repo_key_import_request" and len(args) >= 6:
                req = GpgKeyRequest(
                    key_id=str(args[1]),
                    user_ids=tuple(str(u) for u in args[2]),
                    fingerprint=str(args[3]),
                    url=str(args[4]),
                    timestamp=int(args[5]),
                )
                loop.create_task(_handle_gpg(req))
            elif member == "transaction_verify_progress" and len(args) >= 3:
                proc, tot = int(args[1]), max(1, int(args[2]))
                _emit(TransactionProgressEvent("verify", "Verifying signatures and files...", int(proc * 100 / tot), "", False))
            elif member == "transaction_transaction_progress" and len(args) >= 3:
                proc, tot = int(args[1]), max(1, int(args[2]))
                _emit(TransactionProgressEvent("prepare", "Preparing RPM transaction...", int(proc * 100 / tot), "", False))
            elif member == "transaction_action_start" and len(args) >= 4:
                nevra = str(args[1])
                _emit(TransactionProgressEvent("transaction", f"Processing {nevra}...", -1, nevra, False))
            elif member == "transaction_elem_progress" and len(args) >= 4:
                nevra, proc, tot = str(args[1]), int(args[2]), max(1, int(args[3]))
                _emit(TransactionProgressEvent("transaction", f"Applying {nevra}...", int(proc * 100 / tot), nevra, False))
            elif member == "transaction_after_complete" and len(args) >= 2:
                tx_success = bool(args[1])

        await self._client.goal_do_transaction(
            comment=comment,
            offline=offline,
            downloadonly=downloadonly,
            interactive=True,
            on_signal=_on_signal,
        )

        final_msg = "Transaction completed successfully." if tx_success else "Transaction finished with errors."
        if tx_success and offline:
            with contextlib.suppress(Exception):
                off_status = await self._client.get_offline_status()
                if not off_status.is_pending or off_status.status != "ready":
                    sched_ok, sched_msg = await self._client.offline_schedule_for_next_boot(interactive=True)
                    if not sched_ok and sched_msg:
                        final_msg = f"Offline update downloaded ({sched_msg})."
            if final_msg == "Transaction completed successfully.":
                final_msg = "Offline update downloaded and scheduled for next reboot."
        elif tx_success and not downloadonly:
            self._session_dirty = True
            with contextlib.suppress(Exception):
                await self.refresh_session()

        _emit(
            TransactionProgressEvent(
                "complete" if tx_success else "error",
                final_msg,
                100 if tx_success else 0,
                "",
                False,
            )
        )
        return tx_success

    async def cancel_transaction(self) -> tuple[bool, str]:
        return await self._client.goal_cancel()

    async def confirm_gpg_key(self, key_id: str, confirmed: bool) -> None:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: GPG confirmation blocked.")
        await self._client.repo_confirm_key(key_id, confirmed, interactive=True)

    async def set_repo_enabled(self, repo_id: str, enabled: bool) -> None:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: repository change blocked.")
        if enabled:
            await self._client.repo_enable([repo_id], interactive=True)
        else:
            await self._client.repo_disable([repo_id], interactive=True)
        self._session_dirty = True

    async def clean_cache(self, cache_type: str = "metadata") -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: cache cleanup blocked.")
        return await self._client.base_clean(cache_type, interactive=True)

    async def refresh_repos(self) -> bool:
        return await self._client.base_read_all_repos()

    async def list_copr_repos(self) -> list[CoprRepoEntry]:
        with contextlib.suppress(Exception):
            res = await self._cli.run(self._cli.build_copr_list_cmd(), timeout=15.0)
            if res.returncode == 0:
                return self._cli.parse_copr_list(res.stdout)
        return []

    async def copr_action(self, action: str, project: str, *, hub: str | None = None) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: COPR change blocked.")
        spec = self._cli.build_copr_action_cmd(action, project, hub=hub)
        res = await self._cli.run(spec, timeout=60.0)
        ok = res.returncode == 0
        if ok:
            self._session_dirty = True
        msg = res.stdout.strip() or res.stderr.strip() or ("Completed" if ok else "COPR command failed")
        return ok, msg

    async def environment_action(self, action: str, env_id: str) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: environment change blocked.")
        spec = self._cli.build_environment_action_cmd(action, [env_id])
        res = await self._cli.run(spec, timeout=300.0)
        ok = res.returncode == 0
        if ok:
            self._session_dirty = True
        msg = res.stdout.strip() or res.stderr.strip() or ("Completed" if ok else "Environment command failed")
        return ok, msg

    async def history_action(self, action: str, tx_id: int, *, dry_run: bool = False) -> tuple[bool, str]:
        if not dry_run and self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: history undo/redo blocked.")
        spec = self._cli.build_history_action_cmd(action, tx_id, dry_run=dry_run)
        res = await self._cli.run(spec, timeout=120.0)
        ok = res.returncode == 0 or dry_run
        if ok and not dry_run:
            self._session_dirty = True
        output = res.stdout.strip() or res.stderr.strip() or ("Completed" if ok else "History command failed")
        return ok, output

    async def offline_set_finish_action(self, action: str) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: offline configuration blocked.")
        return await self._client.offline_set_finish_action(action, interactive=True)

    async def offline_cancel(self) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: offline cancel blocked.")
        return await self._client.offline_cancel(interactive=True)

    async def offline_clean(self) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: offline clean blocked.")
        return await self._client.offline_clean(interactive=True)

    async def list_versionlocks(self) -> list[VersionlockEntry]:
        with contextlib.suppress(Exception):
            res = await self._cli.run(self._cli.build_versionlock_list_cmd(), timeout=15.0)
            if res.returncode == 0:
                return self._cli.parse_versionlock_list(res.stdout)
        return []

    async def versionlock_action(self, action: str, specs: Sequence[str] = ()) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: versionlock blocked.")
        spec = self._cli.build_versionlock_action_cmd(action, specs)
        res = await self._cli.run(spec, timeout=30.0)
        ok = res.returncode == 0
        msg = res.stdout.strip() or res.stderr.strip() or ("Completed" if ok else "Versionlock command failed")
        return ok, msg

    async def mark_install_reason(self, reason: str, pkg_specs: Sequence[str]) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: install reason change blocked.")
        spec = self._cli.build_mark_reason_cmd(reason, pkg_specs)
        res = await self._cli.run(spec, timeout=30.0)
        ok = res.returncode == 0
        if ok:
            self._session_dirty = True
        msg = res.stdout.strip() or res.stderr.strip() or ("Completed" if ok else "dnf5 mark command failed")
        return ok, msg

    async def request_system_reboot(self) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: system reboot blocked.")
        return await request_desktop_reboot()

    async def notify_offline_scheduled(self, title: str, body: str) -> bool:
        return await send_desktop_notification(title, body)

    # --- Soporte Flatpak ---

    async def list_flatpak_packages(self) -> list[PackageSummary]:
        if not self._flatpak.is_available:
            return []

        installed: list[PackageSummary] = []
        with contextlib.suppress(Exception):
            res_inst = await self._flatpak.run(self._flatpak.build_list_installed_cmd(), timeout=20.0)
            if res_inst.returncode == 0:
                installed = self._flatpak.parse_installed_list(res_inst.stdout)

        remotes = await self.list_flatpak_remotes()
        enabled_remotes = [r for r in remotes if r.enabled and not r.no_enumerate]

        async def _fetch_remote(remote: FlatpakRemoteInfo) -> list[PackageSummary]:
            with contextlib.suppress(Exception):
                res = await self._flatpak.run(
                    self._flatpak.build_remote_ls_cmd(remote.name, scope=remote.scope, cached=True),
                    timeout=20.0,
                )
                if res.returncode == 0:
                    return self._flatpak.parse_remote_ls(
                        res.stdout, scope=remote.scope, remote_fallback=remote.name
                    )
            return []

        async def _fetch_updates(scope: str) -> list[PackageSummary]:
            with contextlib.suppress(Exception):
                res = await self._flatpak.run(
                    self._flatpak.build_remote_ls_cmd("", scope=scope, updates_only=True),
                    timeout=10.0,
                )
                if res.returncode == 0:
                    return self._flatpak.parse_remote_ls(
                        res.stdout, scope=scope, updates_only=True
                    )
            return []

        tasks: list[Awaitable[list[PackageSummary]]] = [
            *(_fetch_remote(r) for r in enabled_remotes),
            _fetch_updates(str(FlatpakScope.SYSTEM)),
            _fetch_updates(str(FlatpakScope.USER)),
        ]
        batches = await asyncio.gather(*tasks, return_exceptions=True) if tasks else []
        remote_batches = batches[: len(enabled_remotes)]
        update_batches = batches[len(enabled_remotes) :]

        available: list[PackageSummary] = []
        for batch in remote_batches:
            if isinstance(batch, list):
                available.extend(batch)

        updates: list[PackageSummary] = []
        for batch in update_batches:
            if isinstance(batch, list):
                updates.extend(batch)

        update_by_key: dict[tuple[str, str, str, str], PackageSummary] = {
            (u.installation or str(FlatpakScope.SYSTEM), u.app_id or u.name, u.branch, u.arch): u
            for u in updates
        }

        if update_by_key:
            installed = [
                replace(p, has_update=True, download_size=upd.download_size)
                if (upd := update_by_key.get((p.installation or str(FlatpakScope.SYSTEM), p.app_id or p.name, p.branch, p.arch)))
                else p
                for p in installed
            ]
            seen_avail = {(p.installation or str(FlatpakScope.SYSTEM), p.app_id or p.name, p.branch, p.arch) for p in available}
            available = [
                replace(p, has_update=True)
                if (p.installation or str(FlatpakScope.SYSTEM), p.app_id or p.name, p.branch, p.arch) in update_by_key
                else p
                for p in available
            ]
            for u_key, u in update_by_key.items():
                if u_key not in seen_avail:
                    available.append(u)

        return [*installed, *available]

    async def get_flatpak_detail(
        self,
        app_id: str,
        *,
        arch: str = "",
        branch: str = "",
        remote: str = "",
        installation: str = "system",
        is_installed: bool = True,
    ) -> PackageDetail | None:
        if not self._flatpak.is_available:
            return None
        scope = str(FlatpakScope.USER) if installation == FlatpakScope.USER else str(FlatpakScope.SYSTEM)
        target = f"{app_id}/{arch}/{branch}" if (arch and branch) else app_id

        if is_installed:
            info_res, perm_res = await asyncio.gather(
                self._flatpak.run(self._flatpak.build_info_cmd(target, scope=scope), timeout=15.0),
                self._flatpak.run(self._flatpak.build_info_permissions_cmd(target, scope=scope), timeout=15.0),
                return_exceptions=True,
            )
            if isinstance(info_res, BaseException) or info_res.returncode != 0:
                if target != app_id:
                    info_res = await self._flatpak.run(self._flatpak.build_info_cmd(app_id, scope=scope), timeout=15.0)
                    perm_res = await self._flatpak.run(
                        self._flatpak.build_info_permissions_cmd(app_id, scope=scope), timeout=15.0
                    )
                else:
                    return None
            if info_res.returncode != 0:
                return None
            perm_text = perm_res.stdout if not isinstance(perm_res, BaseException) and perm_res.returncode == 0 else ""
            return self._flatpak.parse_info_output(
                info_res.stdout,
                permissions_text=perm_text,
                is_installed=True,
                scope=scope,
                fallback_name=app_id,
            )

        if not remote:
            return None
        res = await self._flatpak.run(
            self._flatpak.build_remote_info_cmd(remote, target, scope=scope, cached=True),
            timeout=15.0,
        )
        if res.returncode != 0:
            res = await self._flatpak.run(
                self._flatpak.build_remote_info_cmd(remote, target, scope=scope, cached=False),
                timeout=20.0,
            )
        if res.returncode != 0:
            return None
        return self._flatpak.parse_info_output(
            res.stdout,
            permissions_text="",
            is_installed=False,
            scope=scope,
            fallback_name=app_id,
        )

    async def list_flatpak_remotes(self) -> list[FlatpakRemoteInfo]:
        if not self._flatpak.is_available:
            return []
        with contextlib.suppress(Exception):
            res = await self._flatpak.run(self._flatpak.build_list_remotes_cmd(), timeout=15.0)
            if res.returncode == 0:
                return self._flatpak.parse_remotes_list(res.stdout)
        return []

    async def add_flatpak_remote(
        self,
        name: str,
        url: str,
        *,
        scope: str = "system",
    ) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: Flatpak remote add blocked.")
        spec = self._flatpak.build_remote_add_cmd(name, url, scope=scope)
        res = await self._flatpak.run(spec, timeout=60.0)
        ok = res.returncode == 0
        msg = res.stdout.strip() or res.stderr.strip() or (
            f"Flatpak remote '{name}' added." if ok else "Could not add Flatpak remote."
        )
        return ok, msg

    async def set_flatpak_remote_enabled(
        self,
        name: str,
        enabled: bool,
        *,
        scope: str = "system",
    ) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: Flatpak remote change blocked.")
        spec = self._flatpak.build_remote_modify_cmd(name, enabled=enabled, scope=scope)
        res = await self._flatpak.run(spec, timeout=30.0)
        ok = res.returncode == 0
        msg = res.stdout.strip() or res.stderr.strip() or (
            f"Flatpak remote '{name}' {'enabled' if enabled else 'disabled'}."
            if ok
            else "Could not modify Flatpak remote."
        )
        return ok, msg

    async def remove_flatpak_remote(
        self,
        name: str,
        *,
        scope: str = "system",
    ) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: Flatpak remote removal blocked.")
        spec = self._flatpak.build_remote_delete_cmd(name, scope=scope)
        res = await self._flatpak.run(spec, timeout=30.0)
        ok = res.returncode == 0
        msg = res.stdout.strip() or res.stderr.strip() or (
            f"Flatpak remote '{name}' removed." if ok else "Could not remove Flatpak remote."
        )
        return ok, msg

    async def inspect_local_flatpak(self, path: str) -> PackageSummary:
        return self._flatpak.inspect_local_file(path)

    async def execute_flatpak_changes(
        self,
        changes: Sequence[QueuedChange],
        *,
        default_scope: str = "system",
        on_progress: Callable[[TransactionProgressEvent], None] | None = None,
    ) -> tuple[bool, str]:
        if self._read_only:
            raise PermissionError("D-Bus backend is in read-only mode: Flatpak execution blocked.")
        if not changes:
            return True, ""

        def _emit(event: TransactionProgressEvent) -> None:
            if on_progress is not None:
                on_progress(event)

        grouped: dict[tuple[PendingAction, str, str], list[QueuedChange]] = {}
        for ch in changes:
            scope = ch.installation or default_scope or str(FlatpakScope.SYSTEM)
            remote = ch.remote if ch.action in {PendingAction.INSTALL, PendingAction.REINSTALL} else ""
            grouped.setdefault((ch.action, scope, remote), []).append(ch)

        specs = []
        for (action, scope, remote), batch in grouped.items():
            if action == PendingAction.INSTALL_LOCAL_FLATPAK:
                for ch in batch:
                    specs.append(self._flatpak.build_install_local_cmd(ch.local_path or ch.spec, scope=scope))
                continue
            refs = [ch.spec or ch.app_id or ch.name for ch in batch]
            if action == PendingAction.INSTALL:
                specs.append(self._flatpak.build_install_cmd(refs, remote=remote, scope=scope))
            elif action == PendingAction.REINSTALL:
                specs.append(self._flatpak.build_install_cmd(refs, remote=remote, scope=scope, reinstall=True))
            elif action == PendingAction.UPGRADE:
                specs.append(self._flatpak.build_update_cmd(refs, scope=scope))
            elif action == PendingAction.REMOVE:
                specs.append(self._flatpak.build_uninstall_cmd(refs, scope=scope))

        for idx, spec in enumerate(specs, start=1):
            _emit(
                TransactionProgressEvent(
                    phase="transaction",
                    message=f"Flatpak ({idx}/{len(specs)}): {spec.description}",
                    percent=int((idx - 1) * 100 / max(1, len(specs))),
                    current_item=spec.description,
                    cancellable=True,
                )
            )
            res = await self._flatpak.run_streaming(spec, on_progress=on_progress)
            if self._flatpak._cancelled:
                _emit(TransactionProgressEvent("cancelled", "Flatpak operation canceled.", 0, "", False))
                return False, "Flatpak operation canceled by user."
            if res.returncode != 0:
                err = res.stderr.strip() or res.stdout.strip() or f"Flatpak command failed ({res.returncode})"
                return False, err

        return True, "Flatpak operations completed successfully."

    async def cancel_flatpak_transaction(self) -> tuple[bool, str]:
        return await self._flatpak.cancel()
