"""Tests de modelos, comparación EVR, caché SQLite/LRU y escala >75.000 paquetes."""

from __future__ import annotations

import asyncio
import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets

from paquetero.backend.mock_backend import MockBackend
from paquetero.models.cache import CatalogCache
from paquetero.models.entities import (
    CatalogEntry,
    FilterCriteria,
    PackageStatus,
    PackageSummary,
    aggregate_catalog_entries,
    compare_evr,
)
from paquetero.models.package_table_model import ColumnId, PackageTableModel


class ModelsAndScaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_compare_evr_epochs_and_releases(self) -> None:
        self.assertLess(compare_evr("1.0-1.fc45", "1.0-2.fc45"), 0)
        self.assertGreater(compare_evr("1:1.0-1.fc45", "2.0-1.fc45"), 0)
        self.assertEqual(compare_evr("5.4.9.0-1.fc45", "5.4.9.0-1.fc45"), 0)
        self.assertLess(compare_evr("138.0-1.fc45", "138.0.2-1.fc45"), 0)
        self.assertLess(compare_evr("1.0~rc1-1.fc45", "1.0-1.fc45"), 0)

    def test_aggregate_catalog_entries_multiarch_and_unneeded(self) -> None:
        pkgs = [
            PackageSummary(name="firefox", evr="138.0-1.fc45", arch="x86_64", repo_id="@System", from_repo_id="fedora", is_installed=True, nevra="firefox-138.0-1.fc45.x86_64"),
            PackageSummary(name="firefox", evr="138.0.2-1.fc45", arch="x86_64", repo_id="updates", is_installed=False, nevra="firefox-138.0.2-1.fc45.x86_64"),
            PackageSummary(name="glibc", evr="2.44-2.fc45", arch="x86_64", repo_id="@System", from_repo_id="fedora", is_installed=True, nevra="glibc-2.44-2.fc45.x86_64"),
            PackageSummary(name="glibc", evr="2.44-2.fc45", arch="i686", repo_id="@System", from_repo_id="fedora", is_installed=True, nevra="glibc-2.44-2.fc45.i686"),
            PackageSummary(name="drpm", evr="0.5.3-4.fc45", arch="x86_64", repo_id="@System", from_repo_id="fedora", is_installed=True, nevra="drpm-0.5.3-4.fc45.x86_64"),
        ]
        entries = aggregate_catalog_entries(pkgs, unneeded_nevras={"drpm-0.5.3-4.fc45.x86_64"})
        by_key = {e.key: e for e in entries}

        self.assertEqual(by_key[("firefox", "x86_64")].status, PackageStatus.UPGRADABLE)
        self.assertEqual(by_key[("firefox", "x86_64")].installed_evr, "138.0-1.fc45")
        self.assertEqual(by_key[("firefox", "x86_64")].available_evr, "138.0.2-1.fc45")
        self.assertIn(("glibc", "x86_64"), by_key)
        self.assertIn(("glibc", "i686"), by_key)
        self.assertTrue(by_key[("drpm", "x86_64")].is_unneeded)

    def test_catalog_cache_sqlite_roundtrip_and_lru(self) -> None:
        cache = CatalogCache(":memory:", max_details=2)
        try:
            entries = [
                CatalogEntry(
                    name="bash",
                    arch="x86_64",
                    installed_evr="5.3.0-1.fc45",
                    available_evr="5.3.0-1.fc45",
                    status=PackageStatus.INSTALLED,
                    repo_id="fedora",
                    install_size=8_450_000,
                    summary="GNU Bash",
                    reason="user",
                    nevra="bash-5.3.0-1.fc45.x86_64",
                )
            ]
            cache.save_entries(entries)
            loaded = cache.load_entries()
            self.assertEqual(loaded, entries)

            cache.put_detail("a", "x86_64", None, [], [])
            cache.put_detail("b", "x86_64", None, [], [])
            # Tocar "a" para que "b" sea el menos reciente
            self.assertIsNotNone(cache.get_detail("a", "x86_64"))
            cache.put_detail("c", "x86_64", None, [], [])
            self.assertIsNotNone(cache.get_detail("a", "x86_64"))
            self.assertIsNone(cache.get_detail("b", "x86_64"))
            self.assertIsNotNone(cache.get_detail("c", "x86_64"))
        finally:
            cache.close()

    def test_scale_75000_packages_filter_and_sort_performance(self) -> None:
        backend = MockBackend(scale_count=75_000)
        raw = asyncio.run(backend.list_packages(scope="all"))
        entries = aggregate_catalog_entries(raw, asyncio.run(backend.list_unneeded_nevras()))
        self.assertGreaterEqual(len(entries), 75_000)

        model = PackageTableModel()
        t_load = time.perf_counter()
        model.set_entries(entries)
        load_ms = (time.perf_counter() - t_load) * 1000.0
        self.assertEqual(model.total_count, len(entries))
        self.assertEqual(model.visible_count, len(entries))

        t_filter = time.perf_counter()
        model.set_filter(FilterCriteria(arch="i686", text="sintetico"))
        filter_ms = (time.perf_counter() - t_filter) * 1000.0
        self.assertGreater(model.visible_count, 20_000)
        for row in range(min(50, model.visible_count)):
            entry = model.entry_at(row)
            self.assertIsNotNone(entry)
            assert entry is not None
            self.assertEqual(entry.arch, "i686")

        t_sort = time.perf_counter()
        model.sort(int(ColumnId.SIZE), QtCore.Qt.SortOrder.DescendingOrder)
        sort_ms = (time.perf_counter() - t_sort) * 1000.0

        first = model.entry_at(0)
        second = model.entry_at(1)
        assert first is not None and second is not None
        self.assertGreaterEqual(first.display_size, second.display_size)

        # Umbral holgado de seguridad: nunca debe congelar la UI
        self.assertLess(load_ms, 1500.0)
        self.assertLess(filter_ms, 1000.0)
        self.assertLess(sort_ms, 1000.0)


if __name__ == "__main__":
    unittest.main()
