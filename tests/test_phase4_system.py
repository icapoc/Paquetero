"""Tests unitarios de Fase 4: errata/CVE, historial, offline, versionlock y mark reason."""

from __future__ import annotations

import asyncio
import unittest

from paquetero.backend.dbus_backend import DbusBackend
from paquetero.backend.mock_backend import MockBackend
from paquetero.services.command_preview import CommandPreviewService


class Phase4SystemTests(unittest.TestCase):
    def test_advisories_filtering_and_cves(self) -> None:
        backend = MockBackend()
        all_adv = asyncio.run(backend.list_advisories())
        self.assertEqual(len(all_adv), 4)

        sec_crit = asyncio.run(
            backend.list_advisories(types=["security"], severities=["critical"])
        )
        self.assertEqual(len(sec_crit), 1)
        self.assertEqual(sec_crit[0].advisoryid, "FEDORA-2026-KRN618")
        self.assertEqual(sec_crit[0].references[0]["id"], "CVE-2026-1092")

    def test_history_preview_and_undo_redo(self) -> None:
        backend = MockBackend()
        txs = asyncio.run(backend.list_history())
        self.assertGreaterEqual(len(txs), 3)

        ok_dry, preview = asyncio.run(backend.history_action("undo", 376, dry_run=True))
        self.assertTrue(ok_dry)
        self.assertIn("history undo 376", preview)

        ok_exec, msg = asyncio.run(backend.history_action("undo", 376, dry_run=False))
        self.assertTrue(ok_exec)
        self.assertIn("undo #376", msg)
        txs_after = asyncio.run(backend.list_history())
        self.assertEqual(len(txs_after), len(txs) + 1)

    def test_offline_lifecycle(self) -> None:
        backend = MockBackend()
        st0 = asyncio.run(backend.get_offline_status())
        self.assertFalse(st0.is_pending)

        asyncio.run(backend.resolve_transaction(upgrade_specs=["firefox.x86_64"]))
        self.assertTrue(asyncio.run(backend.execute_transaction(offline=True)))

        st1 = asyncio.run(backend.get_offline_status())
        self.assertTrue(st1.is_pending)
        self.assertEqual(st1.status, "ready")

        ok_act, _ = asyncio.run(backend.offline_set_finish_action("poweroff"))
        self.assertTrue(ok_act)
        self.assertTrue(asyncio.run(backend.get_offline_status()).details.get("poweroff_after"))

        ok_cancel, _ = asyncio.run(backend.offline_cancel())
        self.assertTrue(ok_cancel)
        self.assertFalse(asyncio.run(backend.get_offline_status()).is_pending)

        ok_clean, _ = asyncio.run(backend.offline_clean())
        self.assertTrue(ok_clean)

    def test_versionlock_and_mark_reason(self) -> None:
        backend = MockBackend()
        locks = asyncio.run(backend.list_versionlocks())
        self.assertEqual([v.package_spec for v in locks], ["kernel-core"])

        ok_add, _ = asyncio.run(backend.versionlock_action("add", ["firefox"]))
        self.assertTrue(ok_add)
        ok_exc, _ = asyncio.run(backend.versionlock_action("exclude", ["gimp"]))
        self.assertTrue(ok_exc)
        locks2 = asyncio.run(backend.list_versionlocks())
        self.assertEqual(len(locks2), 3)

        ok_del, _ = asyncio.run(backend.versionlock_action("delete", ["firefox"]))
        self.assertTrue(ok_del)
        self.assertEqual(len(asyncio.run(backend.list_versionlocks())), 2)

        ok_clear, _ = asyncio.run(backend.versionlock_action("clear"))
        self.assertTrue(ok_clear)
        self.assertEqual(asyncio.run(backend.list_versionlocks()), [])

        ok_mark, _ = asyncio.run(backend.mark_install_reason("user", ["drpm"]))
        self.assertTrue(ok_mark)
        drpm = backend._find_pkg("drpm.x86_64", installed=True)
        self.assertIsNotNone(drpm)
        assert drpm is not None
        self.assertEqual(drpm.reason, "user")

    def test_dbus_backend_readonly_blocks_phase4_mutations(self) -> None:
        ro = DbusBackend(read_only=True)
        with self.assertRaises(PermissionError):
            asyncio.run(ro.history_action("undo", 376, dry_run=False))
        with self.assertRaises(PermissionError):
            asyncio.run(ro.offline_set_finish_action("reboot"))
        with self.assertRaises(PermissionError):
            asyncio.run(ro.offline_cancel())
        with self.assertRaises(PermissionError):
            asyncio.run(ro.offline_clean())
        with self.assertRaises(PermissionError):
            asyncio.run(ro.versionlock_action("add", ["kernel-core"]))
        with self.assertRaises(PermissionError):
            asyncio.run(ro.mark_install_reason("user", ["drpm"]))

    def test_command_preview_phase4_helpers(self) -> None:
        self.assertEqual(
            CommandPreviewService.advisory_list(availability="available", types=["security"], severities=["critical"]),
            "dnf5 advisory list --available --security --advisory-severities=critical",
        )
        self.assertEqual(
            CommandPreviewService.history_action("undo", 376, dry_run=True),
            "dnf5 history undo --assumeno 376",
        )
        self.assertEqual(
            CommandPreviewService.versionlock_action("add", ["kernel-core"]),
            "sudo dnf5 versionlock add kernel-core",
        )
        self.assertEqual(
            CommandPreviewService.mark_reason("user", ["drpm"]),
            "sudo dnf5 mark user drpm",
        )


if __name__ == "__main__":
    unittest.main()
