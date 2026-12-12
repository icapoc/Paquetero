#!/usr/bin/env python3
"""Prueba de concepto (SOLO LECTURA) de dnf5daemon-server con PySide6 + dbus-fast."""

from __future__ import annotations

import json
import sys
import time
import tracemalloc
from collections import Counter
from pathlib import Path
from typing import Any

from PySide6 import QtCore

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.dbus_client import DbusCallError, Dnf5DbusClient, to_dbus_options

LIGHTWEIGHT_PKG_ATTRS = [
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
]


def _read_vm_hwm_mib() -> float | None:
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmHWM:"):
                kb = int(line.split()[1])
                return round(kb / 1024.0, 2)
    except OSError:
        return None
    return None


async def _run_probes(on_progress: Any) -> dict[str, Any]:
    report: dict[str, Any] = {}
    client = Dnf5DbusClient()
    await client.connect()
    t0 = time.perf_counter()
    session_path = await client.open_session(
        load_system_repo=True,
        load_available_repos=True,
    )
    report["session_open_s"] = round(time.perf_counter() - t0, 3)
    report["session_path"] = session_path

    try:
        # 1. rpm.Rpm.list_fd streaming
        chunks_seen = 0

        def _on_chunk(batch: list[dict[str, Any]]) -> None:
            nonlocal chunks_seen
            chunks_seen += 1
            on_progress({"stage": "list_fd", "batch": len(batch), "chunks": chunks_seen})

        t_fd = time.perf_counter()
        raw_pkgs, transfer_id = await client.list_packages_fd(
            {
                "scope": "all",
                "package_attrs": LIGHTWEIGHT_PKG_ATTRS,
            },
            on_chunk=_on_chunk,
            chunk_size=5000,
        )
        elapsed_fd = time.perf_counter() - t_fd

        arch_counts = Counter(str(p.get("arch", "")) for p in raw_pkgs)
        installed_count = sum(1 for p in raw_pkgs if p.get("is_installed"))
        report["list_fd"] = {
            "transfer_id": transfer_id,
            "total_packages": len(raw_pkgs),
            "installed_packages": installed_count,
            "available_packages": len(raw_pkgs) - installed_count,
            "chunks_emitted": chunks_seen,
            "elapsed_s": round(elapsed_fd, 3),
            "arch_counts": dict(arch_counts.most_common(10)),
            "sample_keys": sorted(raw_pkgs[0].keys()) if raw_pkgs else [],
        }

        # 2. rpm.Repo.list (atributos por defecto vs explícitos)
        repos_default = await client._call(
            session_path,
            "org.rpm.dnf.v0.rpm.Repo",
            "list",
            "a{sv}",
            [{}],
        )
        # Re-query properly with all repos and explicit repo_attrs
        repos_all = await client.list_repos({"enable_disable": "all"})
        repos_attrs = await client.list_repos(
            {
                "enable_disable": "all",
                "repo_attrs": [
                    "id",
                    "name",
                    "enabled",
                    "baseurl",
                    "metalink",
                    "mirrorlist",
                    "gpgcheck",
                    "repo_gpgcheck",
                    "priority",
                ],
            }
        )
        report["repos"] = {
            "count_all": len(repos_all),
            "enabled_count": sum(1 for r in repos_all if r.enabled),
            "default_keys": sorted(repos_all[0].raw.keys()) if repos_all else [],
            "explicit_attr_keys": sorted(repos_attrs[0].raw.keys()) if repos_attrs else [],
            "copr_detected": [r.id for r in repos_all if r.is_copr],
            "default_enabled_only_count": len(repos_default[0]) if repos_default else 0,
        }

        # 3. comps.Group.list
        candidate_group_attrs = [
            "groupid",
            "name",
            "description",
            "translated_name",
            "translated_description",
            "installed",
            "uservisible",
            "packages",
        ]
        groups_info: dict[str, Any] = {}
        try:
            groups_raw = await client._call(
                session_path,
                "org.rpm.dnf.v0.comps.Group",
                "list",
                "a{sv}",
                [to_dbus_options({"scope": "all", "attributes": candidate_group_attrs})],
            )
            groups_list = groups_raw[0]
            groups_info = {
                "status": "all_attrs_accepted",
                "count": len(groups_list),
                "sample_keys": sorted(groups_list[0].keys()) if groups_list else [],
                "sample_id": groups_list[0].get("groupid") if groups_list else None,
            }
        except DbusCallError as exc:
            groups_default = await client.list_groups({"scope": "all"})
            groups_info = {
                "status": f"rejected_explicit_attrs: {exc}",
                "fallback_count": len(groups_default),
                "sample_id": groups_default[0].groupid if groups_default else None,
            }
        report["groups"] = groups_info

        # 4. Advisory.list
        advisories = await client.list_advisories(
            {
                "availability": "available",
                "advisory_attrs": [
                    "advisoryid",
                    "name",
                    "title",
                    "type",
                    "severity",
                    "buildtime",
                    "references",
                ],
            }
        )
        report["advisories"] = {
            "available_count": len(advisories),
            "by_type": dict(Counter(a.type for a in advisories)),
            "by_severity": dict(Counter(a.severity for a in advisories)),
        }

        # 5. History.list
        history = await client.list_history({"limit": 5})
        report["history"] = {
            "returned_count": len(history),
            "latest_tx": {
                "id": history[0].id,
                "description": history[0].description,
                "status": history[0].status,
            }
            if history
            else None,
        }

        # 6. Offline.get_status
        offline = await client.get_offline_status()
        report["offline"] = {
            "is_pending": offline.is_pending,
            "status": offline.status,
            "details_keys": sorted(offline.details.keys()),
        }

        # 7. Dry-run Goal.resolve para verificar @grupo (SIEMPRE reset, NUNCA do_transaction)
        test_group = groups_info.get("sample_id") or "core"
        group_spec = f"@{test_group}"
        try:
            resolved = await client.dry_run_resolve(install_specs=[group_spec])
            report["group_install_dry_run"] = {
                "spec": group_spec,
                "result_code": resolved.result_code,
                "items_count": len(resolved.items),
                "object_types": dict(Counter(i.object_type for i in resolved.items)),
                "actions": dict(Counter(i.action for i in resolved.items)),
                "problems": list(resolved.problem_strings),
            }
        except DbusCallError as exc:
            report["group_install_dry_run"] = {
                "spec": group_spec,
                "error": str(exc),
            }

    finally:
        await client.disconnect()

    return report


def main() -> int:
    tracemalloc.start()
    app = QtCore.QCoreApplication(sys.argv)
    bridge = AsyncQtBridge(app)
    bridge.start()

    tick_times: list[float] = [time.perf_counter()]
    max_gap_ms = 0.0
    tick_count = 0

    timer = QtCore.QTimer()
    timer.setInterval(20)

    def _on_tick() -> None:
        nonlocal max_gap_ms, tick_count
        now = time.perf_counter()
        gap_ms = (now - tick_times[-1]) * 1000.0
        tick_times.append(now)
        tick_count += 1
        if gap_ms > max_gap_ms:
            max_gap_ms = gap_ms

    timer.timeout.connect(_on_tick)
    timer.start()

    result_box: dict[str, Any] = {}
    error_box: list[BaseException] = []

    def _on_progress(payload: dict[str, Any]) -> None:
        print(
            f"[Qt thread] chunk #{payload['chunks']}: +{payload['batch']} paquetes",
            file=sys.stderr,
        )

    def _on_success(res: dict[str, Any]) -> None:
        result_box.update(res)
        app.quit()

    def _on_error(exc: BaseException) -> None:
        error_box.append(exc)
        app.quit()

    bridge.submit(
        _run_probes,
        on_success=_on_success,
        on_error=_on_error,
        on_progress=_on_progress,
    )

    # Failsafe timeout de 120s para el PoC
    QtCore.QTimer.singleShot(120_000, app.quit)
    app.exec()

    timer.stop()
    bridge.stop()

    current_bytes, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    if error_box:
        print(f"ERROR en PoC D-Bus: {error_box[0]!r}", file=sys.stderr)
        return 1
    if not result_box:
        print("ERROR: PoC finalizó por timeout sin resultados", file=sys.stderr)
        return 1

    result_box["qt_loop_check"] = {
        "timer_interval_ms": 20,
        "ticks_observed": tick_count,
        "max_tick_gap_ms": round(max_gap_ms, 2),
        "python_tracemalloc_current_mib": round(current_bytes / (1024 * 1024), 2),
        "python_tracemalloc_peak_mib": round(peak_bytes / (1024 * 1024), 2),
        "process_vm_hwm_mib": _read_vm_hwm_mib(),
    }
    print(json.dumps(result_box, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
