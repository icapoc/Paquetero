"""Capa de acceso a backends (D-Bus, adaptador CLI y mock)."""

from paquetero.backend.async_bridge import AsyncQtBridge
from paquetero.backend.cli_adapter import CliCommandSpec, Dnf5CliAdapter
from paquetero.backend.dbus_backend import DbusBackend
from paquetero.backend.dbus_client import Dnf5DbusClient, to_dbus_options, unwrap_variant
from paquetero.backend.json_stream import IncrementalJsonObjectParser
from paquetero.backend.mock_backend import MockBackend
from paquetero.backend.protocol import PackageBackend

__all__ = [
    "AsyncQtBridge",
    "CliCommandSpec",
    "DbusBackend",
    "Dnf5CliAdapter",
    "Dnf5DbusClient",
    "IncrementalJsonObjectParser",
    "MockBackend",
    "PackageBackend",
    "to_dbus_options",
    "unwrap_variant",
]
