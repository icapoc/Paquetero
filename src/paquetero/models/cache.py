"""Caché persistente SQLite del catálogo y caché LRU de detalles en memoria."""

from __future__ import annotations

import os
import sqlite3
from collections import OrderedDict
from collections.abc import Sequence
from pathlib import Path

from paquetero.models.entities import CatalogEntry, PackageDetail, PackageStatus, PackageSummary

DetailBundle = tuple[PackageDetail | None, list[PackageSummary], list[PackageSummary]]


def default_cache_path() -> Path:
    """Devuelve la ruta de caché XDG para Paquetero."""
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg_cache) if xdg_cache else Path.home() / ".cache"
    return base / "paquetero" / "catalog.sqlite3"


class CatalogCache:
    """Almacena entradas consolidadas en SQLite y detalles de paquete en LRU."""

    def __init__(self, db_path: str | Path | None = None, *, max_details: int = 256) -> None:
        self._db_path = str(db_path) if db_path is not None else str(default_cache_path())
        self._max_details = max(1, max_details)
        self._detail_lru: OrderedDict[tuple[str, str], DetailBundle] = OrderedDict()
        self._conn = self._open_connection()
        self._init_schema()

    def _open_connection(self) -> sqlite3.Connection:
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db_path, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_schema(self) -> None:
        cols = {
            row[1]
            for row in self._conn.execute("PRAGMA table_info(catalog_entries)").fetchall()
        }
        if cols and "entry_key" not in cols:
            self._conn.execute("DROP TABLE catalog_entries")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS catalog_entries (
                entry_key TEXT NOT NULL,
                name TEXT NOT NULL,
                arch TEXT NOT NULL,
                installed_evr TEXT NOT NULL,
                available_evr TEXT NOT NULL,
                status TEXT NOT NULL,
                repo_id TEXT NOT NULL,
                from_repo_id TEXT NOT NULL,
                install_size INTEGER NOT NULL,
                download_size INTEGER NOT NULL,
                summary TEXT NOT NULL,
                reason TEXT NOT NULL,
                pkg_group TEXT NOT NULL,
                nevra TEXT NOT NULL,
                is_unneeded INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'rpm',
                app_id TEXT NOT NULL DEFAULT '',
                branch TEXT NOT NULL DEFAULT '',
                installation TEXT NOT NULL DEFAULT '',
                is_runtime INTEGER NOT NULL DEFAULT 0,
                ref TEXT NOT NULL DEFAULT '',
                runtime TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (entry_key, arch)
            )
            """
        )
        self._conn.commit()

    def close(self) -> None:
        """Cierra la conexión SQLite."""
        self._conn.close()

    def save_entries(self, entries: Sequence[CatalogEntry]) -> None:
        """Reemplaza atómicamente el catálogo almacenado en SQLite."""
        rows = [
            (
                e.key[0],
                e.name,
                e.arch,
                e.installed_evr,
                e.available_evr,
                str(e.status),
                e.repo_id,
                e.from_repo_id,
                e.install_size,
                e.download_size,
                e.summary,
                e.reason,
                e.group,
                e.nevra,
                1 if e.is_unneeded else 0,
                e.source,
                e.app_id,
                e.branch,
                e.installation,
                1 if e.is_runtime else 0,
                e.ref,
                e.runtime,
            )
            for e in entries
        ]
        with self._conn:
            self._conn.execute("DELETE FROM catalog_entries")
            self._conn.executemany(
                """
                INSERT INTO catalog_entries (
                    entry_key, name, arch, installed_evr, available_evr, status,
                    repo_id, from_repo_id, install_size, download_size,
                    summary, reason, pkg_group, nevra, is_unneeded,
                    source, app_id, branch, installation, is_runtime, ref, runtime
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

    def load_entries(self) -> list[CatalogEntry]:
        """Recupera las entradas cacheadas desde SQLite."""
        cursor = self._conn.execute(
            """
            SELECT name, arch, installed_evr, available_evr, status,
                   repo_id, from_repo_id, install_size, download_size,
                   summary, reason, pkg_group, nevra, is_unneeded,
                   source, app_id, branch, installation, is_runtime, ref, runtime
            FROM catalog_entries
            """
        )
        return [
            CatalogEntry(
                name=row[0],
                arch=row[1],
                installed_evr=row[2],
                available_evr=row[3],
                status=PackageStatus(row[4]),
                repo_id=row[5],
                from_repo_id=row[6],
                install_size=row[7],
                download_size=row[8],
                summary=row[9],
                reason=row[10],
                group=row[11],
                nevra=row[12],
                is_unneeded=bool(row[13]),
                source=row[14],
                app_id=row[15],
                branch=row[16],
                installation=row[17],
                is_runtime=bool(row[18]),
                ref=row[19],
                runtime=row[20],
            )
            for row in cursor
        ]

    def clear_entries(self) -> None:
        """Limpia la tabla SQLite de catálogo."""
        with self._conn:
            self._conn.execute("DELETE FROM catalog_entries")

    def get_detail(self, name: str, arch: str) -> DetailBundle | None:
        """Obtiene el detalle desde LRU en memoria."""
        key = (name, arch)
        bundle = self._detail_lru.get(key)
        if bundle is not None:
            self._detail_lru.move_to_end(key)
        return bundle

    def put_detail(
        self,
        name: str,
        arch: str,
        detail: PackageDetail | None,
        versions: list[PackageSummary],
        reverse_deps: list[PackageSummary],
    ) -> None:
        """Guarda un detalle en LRU expulsando el menos usado si excede el límite."""
        key = (name, arch)
        self._detail_lru[key] = (detail, list(versions), list(reverse_deps))
        self._detail_lru.move_to_end(key)
        while len(self._detail_lru) > self._max_details:
            self._detail_lru.popitem(last=False)

    def clear_details(self) -> None:
        """Vacía la caché LRU de detalles."""
        self._detail_lru.clear()
