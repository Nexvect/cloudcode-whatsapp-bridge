"""WhatsApp accounts: Embedded Signup onboarding and the Meta asset registry (Phase 3).

Public API for other modules: ``resolve_sender`` (Phase 5 sending) and the read models.
"""

from app.modules.whatsapp_accounts.credentials import CredentialVault
from app.modules.whatsapp_accounts.events import (
    CONNECTION_DISCONNECTED,
    CONNECTION_REVALIDATION_REQUESTED,
    ONBOARDING_CODE_RECEIVED,
    TEMPLATE_SYNC_REQUESTED,
)
from app.modules.whatsapp_accounts.exceptions import SenderNotUsableError
from app.modules.whatsapp_accounts.models import ConnectionMode, ConnectionState
from app.modules.whatsapp_accounts.senders import Sender, resolve_sender

__all__ = [
    "CONNECTION_DISCONNECTED",
    "CONNECTION_REVALIDATION_REQUESTED",
    "ONBOARDING_CODE_RECEIVED",
    "TEMPLATE_SYNC_REQUESTED",
    "ConnectionMode",
    "ConnectionState",
    "CredentialVault",
    "Sender",
    "SenderNotUsableError",
    "resolve_sender",
]
