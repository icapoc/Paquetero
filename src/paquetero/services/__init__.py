"""Capa de servicios de dominio para Paquetero."""

from paquetero.services.catalog_service import CatalogService, extract_capability_name
from paquetero.services.command_preview import CommandPreviewService
from paquetero.services.comps_service import CompsService
from paquetero.services.repo_service import RepoService
from paquetero.services.safety import (
    CRITICAL_PACKAGE_NAMES,
    CRITICAL_PREFIXES,
    detect_critical_removals,
    is_critical_package,
)
from paquetero.services.system_service import SystemService
from paquetero.services.transaction_service import TransactionService

__all__ = [
    "CRITICAL_PACKAGE_NAMES",
    "CRITICAL_PREFIXES",
    "CatalogService",
    "CommandPreviewService",
    "CompsService",
    "RepoService",
    "SystemService",
    "TransactionService",
    "detect_critical_removals",
    "extract_capability_name",
    "is_critical_package",
]
