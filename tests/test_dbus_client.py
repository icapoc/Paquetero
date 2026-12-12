"""Tests unitarios de serialización D-Bus, entidades y streaming por pipe."""

from __future__ import annotations

import asyncio
import json
import os
import unittest
from unittest.mock import patch

from dbus_fast import Message, MessageType, Variant

from paquetero.backend.dbus_client import DbusCallError, Dnf5DbusClient, to_dbus_options, unwrap_variant
from paquetero.models.entities import (
    AdvisoryInfo,
    GroupInfo,
    HistoryTransaction,
    OfflineStatus,
    PackageDetail,
    PackageSummary,
    RepoInfo,
)


class DbusSerializationAndEntitiesTests(unittest.TestCase):
    def test_unwrap_variant_recursive(self) -> None:
        nested = {
            "name": Variant("s", "bash"),
            "flags": Variant("as", ["a", "b"]),
            "meta": Variant("a{sv}", {"size": Variant("x", 123), "ok": Variant("b", True)}),
        }
        self.assertEqual(
            unwrap_variant(nested),
            {"name": "bash", "flags": ["a", "b"], "meta": {"size": 123, "ok": True}},
        )

    def test_to_dbus_options_bool_not_int(self) -> None:
        opts = to_dbus_options(
            {
                "interactive": False,
                "limit": 50,
                "latest-limit": 1,
                "scope": "all",
                "arch": ["x86_64", "noarch"],
                "config": {"assumeyes": "0"},
            }
        )
        self.assertEqual(opts["interactive"].signature, "b")
        self.assertEqual(opts["interactive"].value, False)
        self.assertEqual(opts["limit"].signature, "x")
        self.assertEqual(opts["latest-limit"].signature, "i")
        self.assertEqual(opts["latest-limit"].value, 1)
        self.assertEqual(opts["scope"].signature, "s")
        self.assertEqual(opts["arch"].signature, "as")
        self.assertEqual(opts["config"].signature, "a{ss}")

    def test_entity_conversions(self) -> None:
        pkg = PackageSummary.from_dbus_dict(
            {
                "name": "bash",
                "epoch": "0",
                "version": "5.3.0",
                "release": "1.fc45",
                "arch": "x86_64",
                "repo_id": "@System",
                "is_installed": True,
                "install_size": 8_000_000,
                "summary": "The GNU Bourne Again shell",
            }
        )
        self.assertEqual(pkg.evr, "5.3.0-1.fc45")
        self.assertEqual(pkg.nevra, "bash-5.3.0-1.fc45.x86_64")
        self.assertTrue(pkg.is_installed)

        detail = PackageDetail.from_dbus_dict(
            {
                "name": "bash",
                "epoch": "1",
                "version": "5.3.0",
                "release": "1.fc45",
                "arch": "x86_64",
                "requires": ["glibc >= 2.38"],
                "files": ["/usr/bin/bash"],
                "changelogs": [{"author": "Maintainer", "text": "- Update"}],
            }
        )
        self.assertEqual(detail.evr, "1:5.3.0-1.fc45")
        self.assertEqual(detail.files, ("/usr/bin/bash",))
        self.assertEqual(detail.requires, ("glibc >= 2.38",))

        repo = RepoInfo.from_dbus_dict(
            {
                "id": "copr:copr.fedorainfracloud.org:timlau:yumex-ng",
                "name": "Copr repo for yumex-ng",
                "enabled": True,
                "baseurl": ["https://download.copr.fedorainfracloud.org/results/timlau/yumex-ng/"],
            }
        )
        self.assertTrue(repo.is_copr)
        self.assertTrue(repo.enabled)

        grp = GroupInfo.from_dbus_dict(
            {
                "groupid": "3d-printing",
                "name": "3D Printing",
                "translated_name": "Impresión 3D",
                "installed": False,
                "packages": [{"name": "prusa-slicer"}, {"name": "openscad"}],
            }
        )
        self.assertEqual(grp.name, "Impresión 3D")
        self.assertEqual(grp.packages, ("prusa-slicer", "openscad"))

        adv = AdvisoryInfo.from_dbus_dict(
            {
                "advisoryid": "FEDORA-2026-1234",
                "type": "security",
                "severity": "Important",
                "references": [{"id": "CVE-2026-0001", "type": "cve"}],
            }
        )
        self.assertEqual(adv.severity, "Important")

        tx = HistoryTransaction.from_dbus_dict(
            {
                "id": 376,
                "description": "dnf5 install python3-dbus-fast",
                "status": "Ok",
                "installed": [{"name": "python3-dbus-fast"}],
            }
        )
        self.assertEqual(tx.id, 376)
        self.assertEqual(len(tx.installed), 1)

        offline = OfflineStatus.from_dbus_tuple(True, {"status": "ready"})
        self.assertTrue(offline.is_pending)
        self.assertEqual(offline.status, "ready")


class DbusPipeStreamingTests(unittest.TestCase):
    def test_list_packages_fd_streams_chunks_over_mock_pipe(self) -> None:
        client = Dnf5DbusClient()
        client._session_path = "/org/rpm/dnf/v0/mock_session"

        sample_pkgs = [
            {"name": f"pkg-{i}", "arch": "x86_64", "evr": "1.0-1.fc45", "is_installed": i % 2 == 0}
            for i in range(15)
        ]

        async def _fake_call(path, interface, member, signature="", body=None, unix_fds=None):
            self.assertEqual(member, "list_fd")
            self.assertEqual(body[1], 0)
            self.assertEqual(len(unix_fds), 1)
            peer_w_fd = os.dup(unix_fds[0])
            payload = "".join(json.dumps(p) for p in sample_pkgs).encode("utf-8")

            async def _writer():
                try:
                    # Escribir en trozos pequeños simulando streaming del daemon
                    for start in range(0, len(payload), 64):
                        os.write(peer_w_fd, payload[start : start + 64])
                        await asyncio.sleep(0.001)
                finally:
                    os.close(peer_w_fd)

            asyncio.create_task(_writer())
            return ["mock-transfer-1"]

        chunks: list[list[PackageSummary]] = []

        async def _run():
            with patch.object(client, "_call", side_effect=_fake_call):
                return await client.list_package_summaries_fd(
                    {"scope": "all"},
                    on_chunk=chunks.append,
                    chunk_size=4,
                )

        items, transfer_id = asyncio.run(_run())
        self.assertEqual(transfer_id, "mock-transfer-1")
        self.assertEqual(len(items), 15)
        self.assertEqual([len(c) for c in chunks], [4, 4, 4, 3])
        self.assertEqual(items[0].name, "pkg-0")
        self.assertTrue(items[0].is_installed)

    def test_call_raises_dbus_call_error_on_error_reply(self) -> None:
        client = Dnf5DbusClient()

        class _FakeBus:
            connected = True

            async def call(self, _msg):
                return Message(
                    message_type=MessageType.ERROR,
                    error_name="org.rpm.dnf.v0.Error",
                    reply_serial=1,
                    signature="s",
                    body=["Error simulado"],
                )

        client._bus = _FakeBus()  # type: ignore[assignment]

        with self.assertRaises(DbusCallError) as ctx:
            asyncio.run(client._call("/org/rpm/dnf/v0", "org.rpm.dnf.v0.Base", "reset"))
        self.assertIn("Error simulado", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
