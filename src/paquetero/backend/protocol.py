"""Contrato abstracto para backends de Paquetero (D-Bus real o mock)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from paquetero.models.entities import (
    AdvisoryInfo,
    FlatpakRemoteInfo,
    GpgKeyRequest,
    GroupInfo,
    HistoryTransaction,
    OfflineStatus,
    PackageDetail,
    PackageSummary,
    QueuedChange,
    RepoInfo,
    ResolvedTransaction,
    TransactionProgressEvent,
)

if TYPE_CHECKING:
    from paquetero.backend.cli_adapter import CoprRepoEntry, VersionlockEntry


@runtime_checkable
class PackageBackend(Protocol):
    """Interfaz asíncrona común entre el backend real D-Bus/CLI y el backend mock."""

    async def connect(self) -> None:
        """Abre conexión y sesión con el backend."""
        ...

    async def disconnect(self) -> None:
        """Cierra la sesión activa y libera recursos."""
        ...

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
        """Lista paquetes de forma asíncrona (streaming para catálogos grandes)."""
        ...

    async def get_package_detail(
        self,
        name: str,
        *,
        arch: str | None = None,
        evr: str | None = None,
    ) -> PackageDetail | None:
        """Obtiene el detalle completo de un paquete."""
        ...

    async def list_package_versions(self, name: str) -> list[PackageSummary]:
        """Devuelve todas las versiones disponibles/instaladas para un nombre de paquete."""
        ...

    async def list_reverse_dependencies(self, capabilities: Sequence[str]) -> list[PackageSummary]:
        """Lista paquetes que dependen de alguna de las capacidades indicadas."""
        ...

    async def list_repos(self, *, enable_disable: str = "all") -> list[RepoInfo]:
        """Lista repositorios configurados."""
        ...

    async def list_groups(self, *, scope: str = "all", with_hidden: bool = False) -> list[GroupInfo]:
        """Lista grupos comps."""
        ...

    async def list_environments(self, *, scope: str = "all") -> list[GroupInfo]:
        """Lista entornos comps."""
        ...

    async def list_advisories(
        self,
        *,
        availability: str = "available",
        types: Sequence[str] = (),
        severities: Sequence[str] = (),
    ) -> list[AdvisoryInfo]:
        """Lista avisos de seguridad / errata."""
        ...

    async def list_history(self, *, limit: int = 100) -> list[HistoryTransaction]:
        """Lista transacciones históricas."""
        ...

    async def get_offline_status(self) -> OfflineStatus:
        """Consulta si hay una transacción offline pendiente."""
        ...

    async def list_unneeded_nevras(self) -> set[str]:
        """Devuelve NEVRA de paquetes instalados no necesarios (hojas huérfanas)."""
        ...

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
        """Resuelve una transacción pendiente sin ejecutarla."""
        ...

    async def reset_goal(self) -> None:
        """Limpia la cola Goal de la sesión."""
        ...

    async def inspect_local_rpm(self, path: str) -> PackageSummary:
        """Inspecciona un archivo .rpm local sin ejecutar transacción."""
        ...

    async def execute_transaction(
        self,
        *,
        comment: str = "",
        offline: bool = False,
        downloadonly: bool = False,
        on_progress: Callable[[TransactionProgressEvent], None] | None = None,
        on_gpg_key_request: Callable[[GpgKeyRequest], Awaitable[bool]] | None = None,
    ) -> bool:
        """Ejecuta una transacción previamente resuelta."""
        ...

    async def cancel_transaction(self) -> tuple[bool, str]:
        """Solicita cancelación de la transacción en curso (solo fase de descarga)."""
        ...

    async def confirm_gpg_key(self, key_id: str, confirmed: bool) -> None:
        """Confirma o rechaza la importación de una clave GPG."""
        ...

    async def set_repo_enabled(self, repo_id: str, enabled: bool) -> None:
        """Habilita o deshabilita un repositorio RPM."""
        ...

    async def clean_cache(self, cache_type: str = "metadata") -> tuple[bool, str]:
        """Limpia la caché local de DNF."""
        ...

    async def refresh_repos(self) -> bool:
        """Recarga los metadatos de repositorios habilitados."""
        ...

    async def list_copr_repos(self) -> list[CoprRepoEntry]:
        """Lista repositorios COPR configurados."""
        ...

    async def copr_action(self, action: str, project: str, *, hub: str | None = None) -> tuple[bool, str]:
        """Habilita, deshabilita o elimina un repositorio COPR."""
        ...

    async def environment_action(self, action: str, env_id: str) -> tuple[bool, str]:
        """Instala, actualiza o quita un entorno comps."""
        ...

    async def history_action(self, action: str, tx_id: int, *, dry_run: bool = False) -> tuple[bool, str]:
        """Previsualiza o ejecuta undo/redo/rollback sobre una transacción histórica."""
        ...

    async def offline_set_finish_action(self, action: str) -> tuple[bool, str]:
        """Configura acción post-reinicio ('reboot' o 'poweroff')."""
        ...

    async def offline_cancel(self) -> tuple[bool, str]:
        """Cancela la programación offline para el próximo reinicio."""
        ...

    async def offline_clean(self) -> tuple[bool, str]:
        """Cancela y limpia paquetes/datos de la transacción offline."""
        ...

    async def list_versionlocks(self) -> list[VersionlockEntry]:
        """Lista reglas actuales de versionlock."""
        ...

    async def versionlock_action(self, action: str, specs: Sequence[str] = ()) -> tuple[bool, str]:
        """Ejecuta add/exclude/delete/clear en versionlock."""
        ...

    async def mark_install_reason(self, reason: str, pkg_specs: Sequence[str]) -> tuple[bool, str]:
        """Cambia el motivo de instalación (user/dependency/weak/group)."""
        ...

    async def list_flatpak_packages(self) -> list[PackageSummary]:
        """Lista aplicaciones y runtimes Flatpak instalados y disponibles."""
        ...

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
        """Obtiene el detalle completo y permisos de una app/runtime Flatpak."""
        ...

    async def list_flatpak_remotes(self) -> list[FlatpakRemoteInfo]:
        """Lista remotos Flatpak configurados (system y user)."""
        ...

    async def add_flatpak_remote(
        self,
        name: str,
        url: str,
        *,
        scope: str = "system",
    ) -> tuple[bool, str]:
        """Agrega un repositorio remoto Flatpak."""
        ...

    async def set_flatpak_remote_enabled(
        self,
        name: str,
        enabled: bool,
        *,
        scope: str = "system",
    ) -> tuple[bool, str]:
        """Habilita o deshabilita un repositorio remoto Flatpak."""
        ...

    async def remove_flatpak_remote(
        self,
        name: str,
        *,
        scope: str = "system",
    ) -> tuple[bool, str]:
        """Elimina un repositorio remoto Flatpak."""
        ...

    async def inspect_local_flatpak(self, path: str) -> PackageSummary:
        """Inspecciona un archivo local .flatpak o .flatpakref."""
        ...

    async def execute_flatpak_changes(
        self,
        changes: Sequence[QueuedChange],
        *,
        default_scope: str = "system",
        on_progress: Callable[[TransactionProgressEvent], None] | None = None,
    ) -> tuple[bool, str]:
        """Ejecuta cambios Flatpak pendientes."""
        ...

    async def cancel_flatpak_transaction(self) -> tuple[bool, str]:
        """Solicita cancelación de la operación Flatpak en curso."""
        ...

    async def refresh_session(self) -> None:
        """Recarga la sesión del backend desde disco tras cambios en el sistema."""
        ...

    async def request_system_reboot(self) -> tuple[bool, str]:
        """Solicita reiniciar el equipo (p. ej. para aplicar una actualización offline)."""
        ...

    async def notify_offline_scheduled(self, title: str, body: str) -> bool:
        """Envía una notificación al escritorio indicando actualización offline programada."""
        ...
