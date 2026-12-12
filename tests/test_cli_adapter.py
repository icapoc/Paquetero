"""Tests unitarios para Dnf5CliAdapter (comandos, seguridad y parsers)."""

from __future__ import annotations

import asyncio
import unittest

from paquetero.backend.cli_adapter import Dnf5CliAdapter, PrivilegedOperationBlockedError


class Dnf5CliAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.adapter = Dnf5CliAdapter(allow_privileged=False)

    def test_read_queries_never_use_pkexec(self) -> None:
        cmds = [
            self.adapter.build_environment_list_cmd(),
            self.adapter.build_environment_info_cmd("kde-desktop-environment"),
            self.adapter.build_copr_list_cmd(),
            self.adapter.build_history_info_json_cmd([376]),
            self.adapter.build_history_action_cmd("undo", 376, dry_run=True),
            self.adapter.build_unneeded_query_cmd(),
            self.adapter.build_versionlock_list_cmd(),
        ]
        for spec in cmds:
            self.assertFalse(spec.requires_root, spec.display_command())
            self.assertEqual(spec.argv[0], "dnf5")
            self.assertNotIn("pkexec", spec.argv)

    def test_mutations_use_pkexec_and_are_blocked_by_default(self) -> None:
        specs = [
            self.adapter.build_environment_action_cmd("install", ["kde-desktop-environment"]),
            self.adapter.build_group_action_cmd("install", ["3d-printing"], with_optional=True),
            self.adapter.build_copr_action_cmd("enable", "timlau/yumex-ng"),
            self.adapter.build_history_action_cmd("undo", 376, dry_run=False),
            self.adapter.build_versionlock_action_cmd("add", ["kernel"]),
            self.adapter.build_mark_reason_cmd("user", ["htop"]),
            self.adapter.build_addrepo_cmd("https://example.org/repo.repo"),
        ]
        for spec in specs:
            self.assertTrue(spec.requires_root)
            self.assertEqual(spec.argv[0], "pkexec")
            self.assertEqual(spec.argv[1], "dnf5")
            with self.assertRaises(PrivilegedOperationBlockedError):
                asyncio.run(self.adapter.run(spec))

    def test_parse_environment_list_deduplicates_preferring_installed(self) -> None:
        sample = """\
Updating and loading repositories:
Repositories loaded.
ID                                Name                                 Installed
workstation-product-environment   Fedora Workstation                          no
workstation-product-environment   Fedora Workstation                         yes
kde-desktop-environment           KDE Plasma Workspaces                       no
"""
        envs = self.adapter.parse_environment_list(sample)
        self.assertEqual(len(envs), 2)
        by_id = {e.groupid: e for e in envs}
        self.assertTrue(by_id["workstation-product-environment"].installed)
        self.assertFalse(by_id["kde-desktop-environment"].installed)
        self.assertTrue(by_id["kde-desktop-environment"].is_environment)

    def test_parse_copr_list(self) -> None:
        sample = """\
copr.fedorainfracloud.org/timlau/yumex-ng
copr.fedorainfracloud.org/user/disabled-repo (disabled)
"""
        entries = self.adapter.parse_copr_list(sample)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].slug, "timlau/yumex-ng")
        self.assertTrue(entries[0].enabled)
        self.assertEqual(entries[1].slug, "user/disabled-repo")
        self.assertFalse(entries[1].enabled)

    def test_parse_versionlock_list(self) -> None:
        sample = """\
# Added lock on 2026-12-11
Package name: kernel-core
evr = 6.18.0-1.fc45

# Excluded package
Package name: firefox
exclude = true
"""
        locks = self.adapter.parse_versionlock_list(sample)
        self.assertEqual(len(locks), 2)
        self.assertEqual(locks[0].package_spec, "kernel-core")
        self.assertEqual(locks[0].mode, "lock")
        self.assertEqual(locks[1].package_spec, "firefox")
        self.assertEqual(locks[1].mode, "exclude")

    def test_parse_unneeded_packages(self) -> None:
        sample = (
            "drpm-0:0.5.3-4.fc45.x86_64\tdrpm\tx86_64\t0.5.3-4.fc45\t134463\n"
            "icoutils-0:0.32.3-21.fc45.x86_64\ticoutils\tx86_64\t0.32.3-21.fc45\t196387\n"
        )
        pkgs = self.adapter.parse_unneeded_packages(sample)
        self.assertEqual(len(pkgs), 2)
        self.assertEqual(pkgs[0].name, "drpm")
        self.assertEqual(pkgs[0].install_size, 134463)
        self.assertTrue(pkgs[1].is_installed)

    def test_parse_history_json(self) -> None:
        sample = '[{"id": 376, "command_line": "dnf5 install -y python3-dbus-fast"}]'
        parsed = self.adapter.parse_history_json(sample)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["id"], 376)


if __name__ == "__main__":
    unittest.main()
