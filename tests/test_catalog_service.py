"""Tests para CatalogService y CommandPreviewService."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.mock_backend import MockBackend
from paquetero.models.cache import CatalogCache
from paquetero.services.catalog_service import CatalogService, extract_capability_name
from paquetero.services.command_preview import CommandPreviewService


class CatalogServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self) -> None:
        self.bridge = AsyncQtBridge()
        self.bridge.start()
        self.backend = MockBackend()
        self.cache = CatalogCache(":memory:")
        self.service = CatalogService(self.bridge, self.backend, self.cache)

    def tearDown(self) -> None:
        self.service.cancel_pending()
        self.cache.close()
        self.bridge.stop()

    def test_command_preview_strings(self) -> None:
        self.assertEqual(CommandPreviewService.catalog_load(), "dnf5 repoquery --all")
        self.assertEqual(CommandPreviewService.package_info("bash", "x86_64"), "dnf5 info bash.x86_64")
        self.assertEqual(CommandPreviewService.search("/usr/bin/bash", "file"), "dnf5 provides '*/usr/bin/bash*'")
        self.assertEqual(CommandPreviewService.search("webclient", "provides"), "dnf5 repoquery --whatprovides webclient")
        self.assertEqual(
            CommandPreviewService.filter_query(status="upgradable", arch="x86_64", repo_id="updates"),
            "dnf5 repoquery --upgrades --arch=x86_64 --repo=updates",
        )

    def test_extract_capability_name(self) -> None:
        self.assertEqual(extract_capability_name("kwin >= 6.6.0"), "kwin")
        self.assertEqual(extract_capability_name("libc.so.6(GLIBC_2.38)(64bit)"), "libc.so.6(GLIBC_2.38)(64bit)")

    def test_load_catalog_detail_search_and_dependency_resolution(self) -> None:
        loop = QtCore.QEventLoop()
        state: dict[str, object] = {}

        self.service.catalog_ready.connect(
            lambda entries, repos, groups: (state.update({"entries": entries, "repos": repos, "groups": groups}), loop.quit())
        )
        self.service.load_catalog()
        QtCore.QTimer.singleShot(3000, loop.quit)
        loop.exec()

        entries = state["entries"]
        self.assertGreater(len(entries), 20)
        self.assertGreater(len(state["repos"]), 3)
        self.assertGreater(len(state["groups"]), 1)

        # Detalle y caché LRU
        detail_loop = QtCore.QEventLoop()
        detail_box: dict[str, object] = {}
        self.service.detail_ready.connect(
            lambda d, v, r: (detail_box.update({"detail": d, "versions": v, "rev": r}), detail_loop.quit())
        )
        self.service.load_package_detail("qt6-qtbase", "x86_64")
        QtCore.QTimer.singleShot(3000, detail_loop.quit)
        detail_loop.exec()

        self.assertIsNotNone(detail_box.get("detail"))
        self.assertGreaterEqual(len(detail_box["rev"]), 2)  # plasma-desktop, kwin, breeze, etc.
        self.assertIsNotNone(self.cache.get_detail("qt6-qtbase", "x86_64"))

        # Búsqueda por archivo
        search_loop = QtCore.QEventLoop()
        search_box: dict[str, object] = {}
        self.service.search_ready.connect(
            lambda rid, keys: (search_box.update({"rid": rid, "keys": keys}), search_loop.quit())
        )
        req_id = self.service.search_backend("/usr/bin/bash", "file")
        QtCore.QTimer.singleShot(3000, search_loop.quit)
        search_loop.exec()

        self.assertEqual(search_box["rid"], req_id)
        self.assertIn(("bash", "x86_64"), search_box["keys"])

        # Resolución de proveedor de capacidad (webclient -> firefox)
        dep_loop = QtCore.QEventLoop()
        dep_box: dict[str, object] = {}
        self.service.dependency_resolved.connect(
            lambda cap, key: (dep_box.update({"cap": cap, "key": key}), dep_loop.quit())
        )
        self.service.resolve_dependency_provider("webclient", entries)
        QtCore.QTimer.singleShot(3000, dep_loop.quit)
        dep_loop.exec()

        self.assertEqual(dep_box.get("key"), ("firefox", "x86_64"))


if __name__ == "__main__":
    unittest.main()
