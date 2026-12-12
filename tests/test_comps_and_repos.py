"""Tests de grupos/entornos comps, repositorios RPM, caché y COPR."""

from __future__ import annotations

import asyncio
import unittest

from paquetero.backend.dbus_backend import DbusBackend
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.entities import GpgKeyRequest
from paquetero.services.command_preview import CommandPreviewService


class CompsAndReposTests(unittest.TestCase):
    def test_repo_toggle_cache_clean_and_copr_lifecycle(self) -> None:
        backend = MockBackend()

        # Habilitar repositorio deshabilitado
        repos_disabled = asyncio.run(backend.list_repos(enable_disable="disabled"))
        self.assertEqual([r.id for r in repos_disabled], ["fedora-cisco-openh264"])
        asyncio.run(backend.set_repo_enabled("fedora-cisco-openh264", True))
        repos_disabled_after = asyncio.run(backend.list_repos(enable_disable="disabled"))
        self.assertEqual(repos_disabled_after, [])

        # Limpiar caché y refrescar
        ok_clean, err_clean = asyncio.run(backend.clean_cache("metadata"))
        self.assertTrue(ok_clean)
        self.assertEqual(err_clean, "")
        self.assertTrue(asyncio.run(backend.refresh_repos()))

        # COPR enable -> disable -> remove
        ok_en, _ = asyncio.run(backend.copr_action("enable", "fedora/demo-tools"))
        self.assertTrue(ok_en)
        coprs = asyncio.run(backend.list_copr_repos())
        self.assertIn("fedora/demo-tools", [c.slug for c in coprs])
        all_repos = asyncio.run(backend.list_repos(enable_disable="all"))
        self.assertIn("copr:copr.fedorainfracloud.org:fedora:demo-tools", [r.id for r in all_repos])

        ok_dis, _ = asyncio.run(backend.copr_action("disable", "fedora/demo-tools"))
        self.assertTrue(ok_dis)
        copr_entry = next(c for c in asyncio.run(backend.list_copr_repos()) if c.slug == "fedora/demo-tools")
        self.assertFalse(copr_entry.enabled)

        ok_rm, _ = asyncio.run(backend.copr_action("remove", "fedora/demo-tools"))
        self.assertTrue(ok_rm)
        self.assertNotIn("fedora/demo-tools", [c.slug for c in asyncio.run(backend.list_copr_repos())])

    def test_group_transaction_and_environment_actions(self) -> None:
        backend = MockBackend()

        # Grupos ocultos excluidos por defecto
        visible = asyncio.run(backend.list_groups(with_hidden=False))
        with_hidden = asyncio.run(backend.list_groups(with_hidden=True))
        self.assertNotIn("core", [g.groupid for g in visible])
        self.assertIn("core", [g.groupid for g in with_hidden])

        # Resolver y aplicar @multimedia (incluye gimp y vlc)
        resolved = asyncio.run(backend.resolve_transaction(install_specs=["@multimedia"]))
        self.assertEqual(resolved.result_code, 0)
        self.assertTrue(any(i.object_type == "Group" and i.package["groupid"] == "multimedia" for i in resolved.items))

        async def _accept_gpg(_req: GpgKeyRequest) -> bool:
            return True

        self.assertTrue(asyncio.run(backend.execute_transaction(on_gpg_key_request=_accept_gpg)))
        multimedia = next(g for g in asyncio.run(backend.list_groups()) if g.groupid == "multimedia")
        self.assertTrue(multimedia.installed)
        self.assertIsNotNone(backend._find_pkg("gimp.x86_64", installed=True))

        # Entorno comps
        ok_env, _ = asyncio.run(backend.environment_action("install", "workstation-product-environment"))
        self.assertTrue(ok_env)
        env = next(
            e for e in asyncio.run(backend.list_environments()) if e.groupid == "workstation-product-environment"
        )
        self.assertTrue(env.installed)

    def test_dbus_backend_readonly_blocks_repo_copr_and_env_mutations(self) -> None:
        ro = DbusBackend(read_only=True)
        with self.assertRaises(PermissionError):
            asyncio.run(ro.set_repo_enabled("updates", False))
        with self.assertRaises(PermissionError):
            asyncio.run(ro.clean_cache("metadata"))
        with self.assertRaises(PermissionError):
            asyncio.run(ro.copr_action("enable", "timlau/yumex-ng"))
        with self.assertRaises(PermissionError):
            asyncio.run(ro.environment_action("install", "kde-desktop-environment"))

    def test_command_preview_phase3_helpers(self) -> None:
        self.assertEqual(
            CommandPreviewService.repo_toggle("fedora-cisco-openh264", True),
            "sudo dnf5 config-manager setopt fedora-cisco-openh264.enabled=1",
        )
        self.assertEqual(
            CommandPreviewService.cache_clean("metadata"),
            "sudo dnf5 clean metadata && dnf5 makecache",
        )
        self.assertEqual(
            CommandPreviewService.copr_action("enable", "timlau/yumex-ng"),
            "sudo dnf5 copr enable timlau/yumex-ng",
        )
        self.assertEqual(
            CommandPreviewService.environment_action("install", "kde-desktop-environment"),
            "sudo dnf5 environment install kde-desktop-environment",
        )


if __name__ == "__main__":
    unittest.main()
