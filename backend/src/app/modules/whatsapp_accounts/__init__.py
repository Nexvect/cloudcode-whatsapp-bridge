"""WhatsApp accounts: Embedded Signup onboarding and the Meta asset registry (Phase 3).

Public API for other modules: ``resolve_sender`` (Phase 5 sending) and the read models.
"""

from app.modules.whatsapp_accounts.credentials import CredentialVault
from app.modules.whatsapp_accounts.directory import (
    AccountLocation,
    PhoneLocation,
    TemplateNotUsableError,
    TemplateSpec,
    apply_phone_quality_update,
    apply_template_status_update,
    existing_template_ids,
    get_sendable_template,
    locate_messaging_account,
    locate_phone_by_display_number,
    locate_phone_number,
    mark_history_sync_completed,
    phone_number_ids_for,
    record_webhook_seen,
)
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
    "AccountLocation",
    "ConnectionMode",
    "ConnectionState",
    "CredentialVault",
    "PhoneLocation",
    "Sender",
    "SenderNotUsableError",
    "TemplateNotUsableError",
    "TemplateSpec",
    "apply_phone_quality_update",
    "apply_template_status_update",
    "existing_template_ids",
    "get_sendable_template",
    "locate_messaging_account",
    "locate_phone_by_display_number",
    "locate_phone_number",
    "mark_history_sync_completed",
    "phone_number_ids_for",
    "record_webhook_seen",
    "resolve_sender",
]
