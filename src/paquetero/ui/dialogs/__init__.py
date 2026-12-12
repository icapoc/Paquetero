"""Diálogos modales de Paquetero (Phases 2-4)."""

from paquetero.ui.dialogs.about_dialog import AboutDialog
from paquetero.ui.dialogs.advisories_dialog import AdvisoriesDialog
from paquetero.ui.dialogs.autoremove_dialog import AutoremoveDialog
from paquetero.ui.dialogs.comps_dialog import CompsManagerDialog
from paquetero.ui.dialogs.critical_warning_dialog import CriticalRemovalWarningDialog
from paquetero.ui.dialogs.gpg_key_dialog import GpgKeyConfirmDialog
from paquetero.ui.dialogs.history_dialog import HistoryDialog
from paquetero.ui.dialogs.offline_dialog import OfflineManagerDialog
from paquetero.ui.dialogs.preferences_dialog import PreferencesDialog
from paquetero.ui.dialogs.progress_dialog import TransactionProgressDialog
from paquetero.ui.dialogs.queue_dialog import QueueDialog
from paquetero.ui.dialogs.repo_manager_dialog import RepoManagerDialog
from paquetero.ui.dialogs.transaction_review_dialog import TransactionReviewDialog
from paquetero.ui.dialogs.versionlock_dialog import VersionlockDialog

__all__ = [
    "AboutDialog",
    "AdvisoriesDialog",
    "AutoremoveDialog",
    "CompsManagerDialog",
    "CriticalRemovalWarningDialog",
    "GpgKeyConfirmDialog",
    "HistoryDialog",
    "OfflineManagerDialog",
    "PreferencesDialog",
    "QueueDialog",
    "RepoManagerDialog",
    "TransactionProgressDialog",
    "TransactionReviewDialog",
    "VersionlockDialog",
]
