"""Number selection rules (spec section 8.5): may THIS number send for THIS tenant right now?

Every outbound path (Inbox replies, automations, bulk runs, from Phase 5 on) calls
``resolve_sender`` immediately before talking to Meta. It returns everything the sender needs,
or raises ``SenderNotUsableError`` with a machine-readable reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.whatsapp_accounts.credentials import CredentialVault
from app.modules.whatsapp_accounts.exceptions import SenderNotUsableError
from app.modules.whatsapp_accounts.models import AssetStatus, ConnectionState
from app.modules.whatsapp_accounts.repository import (
    ConnectionRepository,
    MessagingAccountRepository,
    PhoneNumberRepository,
)


@dataclass(frozen=True, slots=True)
class Sender:
    phone_number_id: UUID
    meta_phone_number_id: str
    display_phone_number: str
    messaging_account_id: UUID
    meta_waba_id: str
    connection_id: UUID
    max_messages_per_second: int | None
    access_token: str  # for the single Meta call about to happen; never store or log it

    def __repr__(self) -> str:  # keep the token out of logs and tracebacks
        return f"Sender(display_phone_number={self.display_phone_number!r})"


def resolve_sender(
    session: Session,
    organization_id: UUID,
    phone_number_id: UUID,
    vault: CredentialVault,
    *,
    allow_paused: bool = False,
) -> Sender:
    """The number and token to use for a Meta call. ``allow_paused`` is for calls that send
    nothing to a customer (fetching a received file): a sending pause does not stop those."""

    def refuse(reason: str) -> SenderNotUsableError:
        return SenderNotUsableError(details={"reason": reason})

    phone = PhoneNumberRepository(session, organization_id).get(phone_number_id)
    if phone is None:  # also covers "belongs to another tenant": the repository filters it out
        raise refuse("not_found")
    if phone.status is not AssetStatus.ACTIVE:
        raise refuse("number_disconnected")
    if phone.sending_paused and not allow_paused:
        raise refuse("number_paused")
    account = MessagingAccountRepository(session, organization_id).get(phone.messaging_account_id)
    if account is None or account.status is not AssetStatus.ACTIVE:
        raise refuse("account_disconnected")
    connection = ConnectionRepository(session, organization_id).get(account.connection_id)
    if connection is None or connection.state is not ConnectionState.ACTIVE:
        raise refuse("connection_not_active")
    if not vault.has_token(connection):
        raise refuse("credential_missing")
    return Sender(
        phone_number_id=phone.id,
        meta_phone_number_id=phone.meta_phone_number_id,
        display_phone_number=phone.display_phone_number,
        messaging_account_id=account.id,
        meta_waba_id=account.meta_waba_id,
        connection_id=connection.id,
        max_messages_per_second=phone.max_messages_per_second,
        access_token=vault.token_for(connection),
    )
