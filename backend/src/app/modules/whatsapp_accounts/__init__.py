"""WhatsApp accounts: Embedded Signup onboarding and the Meta asset registry (Phase 3).

Public API for other modules: ``resolve_sender`` (Phase 5 sending) and the read models.
"""

from app.modules.whatsapp_accounts.credentials import CredentialVault
from app.modules.whatsapp_accounts.directory import (
    AccountLocation,
    PhoneLocation,
    SenderNumberInfo,
    TemplateNotUsableError,
    TemplateSnapshotRef,
    TemplateSpec,
    apply_phone_quality_update,
    apply_template_status_update,
    capture_template_snapshot,
    existing_phone_number_ids,
    existing_template_ids,
    get_sendable_template,
    locate_messaging_account,
    locate_phone_by_display_number,
    locate_phone_number,
    mark_history_sync_completed,
    phone_number_ids_for,
    quality_rank,
    record_webhook_seen,
    sender_number_info,
    template_content_hash,
    template_snapshot,
)
from app.modules.whatsapp_accounts.events import (
    CONNECTION_DISCONNECTED,
    CONNECTION_NEEDS_ATTENTION,
    CONNECTION_REVALIDATION_REQUESTED,
    ONBOARDING_CODE_RECEIVED,
    TEMPLATE_SYNC_REQUESTED,
)
from app.modules.whatsapp_accounts.exceptions import SenderNotUsableError
from app.modules.whatsapp_accounts.models import ConnectionMode, ConnectionState
from app.modules.whatsapp_accounts.operations import (
    ConnectionHealth,
    NumberHealth,
    connection_health,
    organization_numbers,
    set_number_paused,
)
from app.modules.whatsapp_accounts.secrets import rotate_secrets
from app.modules.whatsapp_accounts.senders import Sender, resolve_sender

__all__ = [
    "CONNECTION_DISCONNECTED",
    "CONNECTION_NEEDS_ATTENTION",
    "CONNECTION_REVALIDATION_REQUESTED",
    "ONBOARDING_CODE_RECEIVED",
    "TEMPLATE_SYNC_REQUESTED",
    "AccountLocation",
    "ConnectionHealth",
    "ConnectionMode",
    "ConnectionState",
    "CredentialVault",
    "NumberHealth",
    "PhoneLocation",
    "Sender",
    "SenderNotUsableError",
    "SenderNumberInfo",
    "TemplateNotUsableError",
    "TemplateSnapshotRef",
    "TemplateSpec",
    "apply_phone_quality_update",
    "apply_template_status_update",
    "capture_template_snapshot",
    "connection_health",
    "existing_phone_number_ids",
    "existing_template_ids",
    "get_sendable_template",
    "locate_messaging_account",
    "locate_phone_by_display_number",
    "locate_phone_number",
    "mark_history_sync_completed",
    "organization_numbers",
    "phone_number_ids_for",
    "quality_rank",
    "record_webhook_seen",
    "resolve_sender",
    "rotate_secrets",
    "sender_number_info",
    "set_number_paused",
    "template_content_hash",
    "template_snapshot",
]
