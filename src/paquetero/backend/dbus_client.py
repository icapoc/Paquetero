"""Cliente D-Bus asíncrono para dnf5daemon-server (org.rpm.dnf.v0) usando dbus-fast."""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus

from paquetero.backend.json_stream import IncrementalJsonObjectParser
from paquetero.models.entities import (
    AdvisoryInfo,
    GroupInfo,
    HistoryTransaction,
    OfflineStatus,
    PackageSummary,
    RepoInfo,
    ResolvedItem,
    ResolvedTransaction,
)

DNF5_BUS_NAME = "org.rpm.dnf.v0"
DNF5_ROOT_PATH = "/org/rpm/dnf/v0"
IFACE_SESSION_MANAGER = "org.rpm.dnf.v0.SessionManager"
IFACE_BASE = "org.rpm.dnf.v0.Base"
IFACE_RPM = "org.rpm.dnf.v0.rpm.Rpm"
IFACE_REPO = "org.rpm.dnf.v0.rpm.Repo"
IFACE_GROUP = "org.rpm.dnf.v0.comps.Group"
IFACE_GOAL = "org.rpm.dnf.v0.Goal"
IFACE_ADVISORY = "org.rpm.dnf.v0.Advisory"
IFACE_HISTORY = "org.rpm.dnf.v0.History"
IFACE_OFFLINE = "org.rpm.dnf.v0.Offline"


class DbusCallError(RuntimeError):
    """Error devuelto por dnf5daemon-server o el bus D-Bus."""

    def __init__(self, error_name: str, body: Sequence[Any] = ()) -> None:
        self.error_name = error_name
        self.body = list(body)
        detail = str(body[0]) if body else error_name
        super().__init__(f"{error_name}: {detail}")


def unwrap_variant(value: Any) -> Any:
    """Convierte recursivamente instancias de dbus_fast.Variant en tipos nativos."""
    if isinstance(value, Variant):
        return unwrap_variant(value.value)
    if isinstance(value, dict):
        return {unwrap_variant(k): unwrap_variant(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unwrap_variant(item) for item in value]
    if isinstance(value, tuple):
        return tuple(unwrap_variant(item) for item in value)
    return value


_INT32_OPTION_KEYS = frozenset({"latest-limit"})


def _to_variant(value: Any, *, key: str = "") -> Variant:
    if isinstance(value, Variant):
        return value
    if isinstance(value, bool):
        return Variant("b", value)
    if isinstance(value, int):
        sig = "i" if key in _INT32_OPTION_KEYS else "x"
        return Variant(sig, value)
    if isinstance(value, str):
        return Variant("s", value)
    if isinstance(value, (list, tuple)):
        return Variant("as", [str(item) for item in value])
    if isinstance(value, Mapping):
        return Variant("a{ss}", {str(k): str(v) for k, v in value.items()})
    raise TypeError(f"Tipo no soportado en opción D-Bus a{{sv}}: {type(value).__name__}")


def to_dbus_options(options: Mapping[str, Any] | None) -> dict[str, Variant]:
    """Convierte un diccionario Python a un mapa D-Bus a{sv}."""
    if not options:
        return {}
    return {str(k): _to_variant(v, key=str(k)) for k, v in options.items()}


class Dnf5DbusClient:
    """Cliente de bajo nivel para org.rpm.dnf.v0 sobre dbus-fast."""

    def __init__(self, bus_type: BusType = BusType.SYSTEM) -> None:
        self._bus_type = bus_type
        self._bus: MessageBus | None = None
        self._session_path: str | None = None

    @property
    def is_connected(self) -> bool:
        return self._bus is not None and self._bus.connected

    @property
    def session_path(self) -> str | None:
        return self._session_path

    async def connect(self) -> None:
        """Conecta al bus del sistema negociando paso de descriptores Unix (FDs)."""
        if self.is_connected:
            return
        self._bus = await MessageBus(bus_type=self._bus_type, negotiate_unix_fd=True).connect()

    async def disconnect(self) -> None:
        """Cierra la sesión si está abierta y desconecta del bus."""
        try:
            if self._session_path is not None and self.is_connected:
                await self.close_session()
        finally:
            if self._bus is not None:
                self._bus.disconnect()
                self._bus = None

    async def _call(
        self,
        path: str,
        interface: str,
        member: str,
        signature: str = "",
        body: list[Any] | None = None,
        unix_fds: list[int] | None = None,
    ) -> list[Any]:
        if self._bus is None or not self._bus.connected:
            raise RuntimeError("D-Bus no está conectado; llamá a connect() primero")

        msg = Message(
            destination=DNF5_BUS_NAME,
            path=path,
            interface=interface,
            member=member,
            signature=signature,
            body=body or [],
            unix_fds=unix_fds or [],
        )
        reply = await self._bus.call(msg)
        if reply.message_type == MessageType.ERROR:
            raise DbusCallError(reply.error_name or "org.freedesktop.DBus.Error.Failed", reply.body)
        return [unwrap_variant(item) for item in reply.body]

    def _require_session(self) -> str:
        if not self._session_path:
            raise RuntimeError("No hay una sesión activa en dnf5daemon-server")
        return self._session_path

    async def open_session(
        self,
        *,
        load_system_repo: bool = True,
        load_available_repos: bool = True,
        locale: str | None = None,
        config: Mapping[str, str] | None = None,
        releasever: str | None = None,
    ) -> str:
        """Abre una sesión nueva en SessionManager."""
        if not self.is_connected:
            await self.connect()
        opts: dict[str, Any] = {
            "load_system_repo": load_system_repo,
            "load_available_repos": load_available_repos,
        }
        if locale:
            opts["locale"] = locale
        if config:
            opts["config"] = dict(config)
        if releasever:
            opts["releasever"] = releasever

        (session_path,) = await self._call(
            DNF5_ROOT_PATH,
            IFACE_SESSION_MANAGER,
            "open_session",
            "a{sv}",
            [to_dbus_options(opts)],
        )
        self._session_path = str(session_path)
        return self._session_path

    async def close_session(self, session_path: str | None = None) -> bool:
        """Cierra la sesión D-Bus activa."""
        target = session_path or self._session_path
        if not target:
            return False
        (success,) = await self._call(
            DNF5_ROOT_PATH,
            IFACE_SESSION_MANAGER,
            "close_session",
            "o",
            [target],
        )
        if target == self._session_path:
            self._session_path = None
        return bool(success)

    async def base_reset(self) -> tuple[bool, str]:
        """Reinicia el estado interno de Base en la sesión actual."""
        session = self._require_session()
        success, error_msg = await self._call(session, IFACE_BASE, "reset")
        return bool(success), str(error_msg)

    async def reopen_session(self) -> str:
        """Cierra y reabre la sesión D-Bus para recargar @System y repositorios desde disco."""
        if self._session_path is not None and self.is_connected:
            with contextlib.suppress(Exception):
                await self.close_session()
        self._session_path = None
        return await self.open_session(load_system_repo=True, load_available_repos=True)

    async def list_packages(self, options: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        """Consulta paquetes directamente por D-Bus (adecuado para consultas filtradas pequeñas)."""
        session = self._require_session()
        (packages,) = await self._call(
            session,
            IFACE_RPM,
            "list",
            "a{sv}",
            [to_dbus_options(options)],
        )
        return list(packages)

    async def list_packages_fd(
        self,
        options: Mapping[str, Any] | None = None,
        *,
        on_chunk: Callable[[list[dict[str, Any]]], None] | None = None,
        chunk_size: int = 2000,
        timeout: float = 120.0,
    ) -> tuple[list[dict[str, Any]], str]:
        """Transmite paquetes vía pipe Unix (rpm.Rpm.list_fd) sin bloquear el loop."""
        session = self._require_session()
        loop = asyncio.get_running_loop()
        r_fd, w_fd = os.pipe()
        os.set_blocking(r_fd, False)

        parser = IncrementalJsonObjectParser()
        all_items: list[dict[str, Any]] = []
        pending_chunk: list[dict[str, Any]] = []
        eof_event = asyncio.Event()
        read_error: list[BaseException] = []
        reader_active = True

        def _flush_chunk(*, force: bool = False) -> None:
            if on_chunk is None or not pending_chunk:
                return
            if force or len(pending_chunk) >= chunk_size:
                batch = pending_chunk.copy()
                pending_chunk.clear()
                on_chunk(batch)

        def _on_readable() -> None:
            nonlocal reader_active
            try:
                while True:
                    try:
                        data = os.read(r_fd, 65536)
                    except BlockingIOError:
                        return
                    if not data:
                        if reader_active:
                            loop.remove_reader(r_fd)
                            reader_active = False
                        eof_event.set()
                        return
                    parsed = parser.feed(data)
                    if parsed:
                        all_items.extend(parsed)
                        if on_chunk is not None:
                            pending_chunk.extend(parsed)
                            _flush_chunk(force=False)
            except BaseException as exc:
                read_error.append(exc)
                if reader_active:
                    loop.remove_reader(r_fd)
                    reader_active = False
                eof_event.set()

        loop.add_reader(r_fd, _on_readable)
        w_closed = False
        try:
            try:
                (transfer_id,) = await self._call(
                    session,
                    IFACE_RPM,
                    "list_fd",
                    "a{sv}h",
                    [to_dbus_options(options), 0],
                    unix_fds=[w_fd],
                )
            finally:
                os.close(w_fd)
                w_closed = True

            await asyncio.wait_for(eof_event.wait(), timeout=timeout)
            if read_error:
                raise read_error[0]

            tail = parser.finish()
            if tail:
                all_items.extend(tail)
                if on_chunk is not None:
                    pending_chunk.extend(tail)
            _flush_chunk(force=True)
            return all_items, str(transfer_id)
        finally:
            if reader_active:
                with contextlib.suppress(Exception):
                    loop.remove_reader(r_fd)
            if not w_closed:
                with contextlib.suppress(OSError):
                    os.close(w_fd)
            with contextlib.suppress(OSError):
                os.close(r_fd)

    async def list_package_summaries_fd(
        self,
        options: Mapping[str, Any] | None = None,
        *,
        on_chunk: Callable[[list[PackageSummary]], None] | None = None,
        chunk_size: int = 2000,
        timeout: float = 120.0,
    ) -> tuple[list[PackageSummary], str]:
        """Variante tipada de list_packages_fd que devuelve PackageSummary."""
        def _mapped_chunk(raw_batch: list[dict[str, Any]]) -> None:
            if on_chunk is not None:
                on_chunk([PackageSummary.from_dbus_dict(item) for item in raw_batch])

        raw_items, transfer_id = await self.list_packages_fd(
            options,
            on_chunk=_mapped_chunk if on_chunk is not None else None,
            chunk_size=chunk_size,
            timeout=timeout,
        )
        return [PackageSummary.from_dbus_dict(item) for item in raw_items], transfer_id

    DEFAULT_REPO_ATTRS = (
        "id",
        "name",
        "enabled",
        "baseurl",
        "metalink",
        "mirrorlist",
        "gpgcheck",
        "repo_gpgcheck",
        "priority",
        "metadata_expire",
    )

    DEFAULT_GROUP_ATTRS = (
        "groupid",
        "name",
        "description",
        "translated_name",
        "translated_description",
        "installed",
        "uservisible",
        "packages",
    )

    DEFAULT_ADVISORY_ATTRS = (
        "advisoryid",
        "name",
        "title",
        "type",
        "severity",
        "status",
        "vendor",
        "description",
        "buildtime",
        "references",
        "collections",
    )

    async def list_repos(self, options: Mapping[str, Any] | None = None) -> list[RepoInfo]:
        """Consulta repositorios vía org.rpm.dnf.v0.rpm.Repo.list."""
        session = self._require_session()
        opts = dict(options or {})
        opts.setdefault("enable_disable", "all")
        opts.setdefault("repo_attrs", list(self.DEFAULT_REPO_ATTRS))
        (repos,) = await self._call(session, IFACE_REPO, "list", "a{sv}", [to_dbus_options(opts)])
        return [RepoInfo.from_dbus_dict(repo) for repo in repos]

    async def list_groups(self, options: Mapping[str, Any] | None = None) -> list[GroupInfo]:
        """Consulta grupos comps vía org.rpm.dnf.v0.comps.Group.list."""
        session = self._require_session()
        opts = dict(options or {})
        opts.setdefault("scope", "all")
        opts.setdefault("attributes", list(self.DEFAULT_GROUP_ATTRS))
        (groups,) = await self._call(session, IFACE_GROUP, "list", "a{sv}", [to_dbus_options(opts)])
        return [GroupInfo.from_dbus_dict(group) for group in groups]

    async def list_advisories(self, options: Mapping[str, Any] | None = None) -> list[AdvisoryInfo]:
        """Consulta avisos de seguridad y errata vía org.rpm.dnf.v0.Advisory.list."""
        session = self._require_session()
        opts = dict(options or {})
        opts.setdefault("availability", "available")
        opts.setdefault("advisory_attrs", list(self.DEFAULT_ADVISORY_ATTRS))
        (advisories,) = await self._call(
            session,
            IFACE_ADVISORY,
            "list",
            "a{sv}",
            [to_dbus_options(opts)],
        )
        return [AdvisoryInfo.from_dbus_dict(adv) for adv in advisories]

    async def list_history(self, options: Mapping[str, Any] | None = None) -> list[HistoryTransaction]:
        """Consulta el historial de transacciones vía org.rpm.dnf.v0.History.list."""
        session = self._require_session()
        (transactions,) = await self._call(
            session,
            IFACE_HISTORY,
            "list",
            "a{sv}",
            [to_dbus_options(options)],
        )
        return [HistoryTransaction.from_dbus_dict(tx) for tx in transactions]

    async def recent_changes(self, options: Mapping[str, Any] | None = None) -> dict[str, list[dict[str, Any]]]:
        """Consulta cambios recientes vía org.rpm.dnf.v0.History.recent_changes."""
        session = self._require_session()
        (changeset,) = await self._call(
            session,
            IFACE_HISTORY,
            "recent_changes",
            "a{sv}",
            [to_dbus_options(options)],
        )
        return dict(changeset)

    async def get_offline_status(self) -> OfflineStatus:
        """Consulta si existe una transacción offline pendiente."""
        session = self._require_session()
        is_pending, details = await self._call(session, IFACE_OFFLINE, "get_status")
        return OfflineStatus.from_dbus_tuple(bool(is_pending), details)

    async def reset_goal(self) -> None:
        """Limpia los objetivos pendientes de la sesión en curso."""
        session = self._require_session()
        await self._call(session, IFACE_GOAL, "reset")

    async def rpm_install(self, pkg_specs: Sequence[str], *, interactive: bool = True) -> None:
        session = self._require_session()
        await self._call(
            session,
            IFACE_RPM,
            "install",
            "asa{sv}",
            [list(pkg_specs), to_dbus_options({"interactive": interactive})],
        )

    async def rpm_upgrade(self, pkg_specs: Sequence[str], *, interactive: bool = True) -> None:
        session = self._require_session()
        await self._call(
            session,
            IFACE_RPM,
            "upgrade",
            "asa{sv}",
            [list(pkg_specs), to_dbus_options({"interactive": interactive})],
        )

    async def rpm_remove(self, pkg_specs: Sequence[str]) -> None:
        session = self._require_session()
        await self._call(
            session,
            IFACE_RPM,
            "remove",
            "asa{sv}",
            [list(pkg_specs), to_dbus_options({})],
        )

    async def rpm_reinstall(self, pkg_specs: Sequence[str], *, interactive: bool = True) -> None:
        session = self._require_session()
        await self._call(
            session,
            IFACE_RPM,
            "reinstall",
            "asa{sv}",
            [list(pkg_specs), to_dbus_options({"interactive": interactive})],
        )

    async def rpm_downgrade(self, pkg_specs: Sequence[str], *, interactive: bool = True) -> None:
        session = self._require_session()
        await self._call(
            session,
            IFACE_RPM,
            "downgrade",
            "asa{sv}",
            [list(pkg_specs), to_dbus_options({"interactive": interactive})],
        )

    async def rpm_distro_sync(self, pkg_specs: Sequence[str]) -> None:
        session = self._require_session()
        await self._call(
            session,
            IFACE_RPM,
            "distro_sync",
            "asa{sv}",
            [list(pkg_specs), to_dbus_options({})],
        )

    async def goal_resolve(
        self,
        *,
        allow_erasing: bool = False,
        interactive: bool = False,
    ) -> ResolvedTransaction:
        """Resuelve la transacción encolada en la sesión actual."""
        session = self._require_session()
        items_raw, result_code = await self._call(
            session,
            IFACE_GOAL,
            "resolve",
            "a{sv}",
            [to_dbus_options({"allow_erasing": allow_erasing, "interactive": interactive})],
        )
        (problem_strings,) = await self._call(session, IFACE_GOAL, "get_transaction_problems_string")
        (problems,) = await self._call(session, IFACE_GOAL, "get_transaction_problems")
        items = tuple(
            ResolvedItem(
                object_type=str(obj_type),
                action=str(action),
                reason=str(reason),
                attrs=dict(attrs),
                package=dict(pkg),
            )
            for obj_type, action, reason, attrs, pkg in items_raw
        )
        return ResolvedTransaction(
            result_code=int(result_code),
            items=items,
            problems=tuple(dict(p) for p in problems),
            problem_strings=tuple(str(s) for s in problem_strings),
        )

    async def goal_do_transaction(
        self,
        *,
        comment: str = "",
        offline: bool = False,
        downloadonly: bool = False,
        interactive: bool = True,
        on_signal: Callable[[str, str, list[Any]], None] | None = None,
    ) -> None:
        """Ejecuta la transacción resuelta escuchando señales de progreso y GPG."""
        session = self._require_session()
        assert self._bus is not None
        match_rule = f"type='signal',sender='{DNF5_BUS_NAME}'"

        def _message_handler(msg: Message) -> bool:
            if msg.message_type != MessageType.SIGNAL or on_signal is None:
                return False
            args = [unwrap_variant(item) for item in msg.body]
            if args and str(args[0]) != session:
                return False
            on_signal(msg.interface or "", msg.member or "", args)
            return False

        await self._bus.call(
            Message(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member="AddMatch",
                signature="s",
                body=[match_rule],
            )
        )
        self._bus.add_message_handler(_message_handler)
        try:
            opts: dict[str, Any] = {
                "offline": offline,
                "downloadonly": downloadonly,
                "interactive": interactive,
            }
            if comment:
                opts["comment"] = comment
            await self._call(
                session,
                IFACE_GOAL,
                "do_transaction",
                "a{sv}",
                [to_dbus_options(opts)],
            )
        finally:
            self._bus.remove_message_handler(_message_handler)
            with contextlib.suppress(Exception):
                await self._bus.call(
                    Message(
                        destination="org.freedesktop.DBus",
                        path="/org/freedesktop/DBus",
                        interface="org.freedesktop.DBus",
                        member="RemoveMatch",
                        signature="s",
                        body=[match_rule],
                    )
                )

    async def goal_cancel(self) -> tuple[bool, str]:
        """Solicita cancelación de la descarga en curso."""
        session = self._require_session()
        success, error_msg = await self._call(session, IFACE_GOAL, "cancel")
        return bool(success), str(error_msg)

    async def repo_confirm_key(
        self,
        key_id: str,
        confirmed: bool,
        *,
        interactive: bool = True,
    ) -> None:
        """Confirma o rechaza la importación de una clave OpenPGP."""
        session = self._require_session()
        await self._call(
            session,
            IFACE_REPO,
            "confirm_key_with_options",
            "sba{sv}",
            [key_id, bool(confirmed), to_dbus_options({"interactive": interactive})],
        )

    async def repo_enable(self, repo_ids: Sequence[str], *, interactive: bool = True) -> None:
        """Habilita repositorios mediante org.rpm.dnf.v0.rpm.Repo.enable_with_options."""
        session = self._require_session()
        await self._call(
            session,
            IFACE_REPO,
            "enable_with_options",
            "asa{sv}",
            [list(repo_ids), to_dbus_options({"interactive": interactive})],
        )

    async def repo_disable(self, repo_ids: Sequence[str], *, interactive: bool = True) -> None:
        """Deshabilita repositorios mediante org.rpm.dnf.v0.rpm.Repo.disable_with_options."""
        session = self._require_session()
        await self._call(
            session,
            IFACE_REPO,
            "disable_with_options",
            "asa{sv}",
            [list(repo_ids), to_dbus_options({"interactive": interactive})],
        )

    async def base_clean(self, cache_type: str = "metadata", *, interactive: bool = True) -> tuple[bool, str]:
        """Limpia caché DNF vía org.rpm.dnf.v0.Base.clean_with_options."""
        session = self._require_session()
        success, error_msg = await self._call(
            session,
            IFACE_BASE,
            "clean_with_options",
            "sa{sv}",
            [cache_type, to_dbus_options({"interactive": interactive})],
        )
        return bool(success), str(error_msg)

    async def base_read_all_repos(self) -> bool:
        """Recarga metadatos de repositorios en la sesión activa."""
        session = self._require_session()
        (success,) = await self._call(session, IFACE_BASE, "read_all_repos")
        return bool(success)

    async def offline_cancel(self, *, interactive: bool = True) -> tuple[bool, str]:
        """Cancela la transacción offline programada (mantiene paquetes descargados)."""
        session = self._require_session()
        success, error_msg = await self._call(
            session,
            IFACE_OFFLINE,
            "cancel_with_options",
            "a{sv}",
            [to_dbus_options({"interactive": interactive})],
        )
        return bool(success), str(error_msg)

    async def offline_clean(self, *, interactive: bool = True) -> tuple[bool, str]:
        """Cancela y elimina datos de transacción offline (firma viva: clean_with_options(a{sv}))."""
        session = self._require_session()
        success, error_msg = await self._call(
            session,
            IFACE_OFFLINE,
            "clean_with_options",
            "a{sv}",
            [to_dbus_options({"interactive": interactive})],
        )
        return bool(success), str(error_msg)

    async def offline_set_finish_action(
        self,
        action: str,
        *,
        interactive: bool = True,
    ) -> tuple[bool, str]:
        """Configura 'reboot' o 'poweroff' tras aplicar la transacción offline."""
        session = self._require_session()
        success, error_msg = await self._call(
            session,
            IFACE_OFFLINE,
            "set_finish_action_with_options",
            "sa{sv}",
            [action, to_dbus_options({"interactive": interactive})],
        )
        return bool(success), str(error_msg)

    async def offline_schedule_for_next_boot(self, *, interactive: bool = True) -> tuple[bool, str]:
        """Programa una transacción offline descargada para el próximo reinicio."""
        session = self._require_session()
        success, error_msg = await self._call(
            session,
            IFACE_OFFLINE,
            "schedule_for_next_boot",
            "a{sv}",
            [to_dbus_options({"interactive": interactive})],
        )
        return bool(success), str(error_msg)

    async def dry_run_resolve(
        self,
        *,
        install_specs: Sequence[str] = (),
        remove_specs: Sequence[str] = (),
        allow_erasing: bool = False,
    ) -> ResolvedTransaction:
        """Prueba de resolución en seco (SIEMPRE llama Goal.reset() y nunca ejecuta)."""
        try:
            if install_specs:
                await self.rpm_install(install_specs, interactive=False)
            if remove_specs:
                await self.rpm_remove(remove_specs)
            return await self.goal_resolve(allow_erasing=allow_erasing, interactive=False)
        finally:
            with contextlib.suppress(Exception):
                await self.reset_goal()
