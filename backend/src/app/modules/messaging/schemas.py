"""API shapes for conversations, messages and kill switches."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.modules.contacts import IdentityType
from app.modules.messaging.models import (
    AutomationState,
    ConversationStatus,
    MessageDirection,
    MessageSource,
    PauseScope,
    ProcessingState,
    ProviderStatus,
)

# Kept to plain parameters: Meta rejects new lines, tabs and 4+ spaces in a template parameter.
TemplateParameter = Annotated[str, StringConstraints(min_length=1, max_length=1024)]


class CustomerRead(BaseModel):
    identity_id: UUID
    contact_id: UUID
    identifier_type: IdentityType
    identifier_value: str
    profile_name: str | None


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    phone_number_id: UUID
    contact_id: UUID
    customer: CustomerRead | None
    status: ConversationStatus
    automation_state: AutomationState
    last_inbound_at: datetime | None
    last_outbound_at: datetime | None
    last_message_at: datetime | None
    last_message_preview: str | None
    unread_count: int
    window_expires_at: datetime | None = Field(
        description="Free-form replies are allowed until this time (24 hours after the "
        "customer's last message). After it, only approved templates can be sent."
    )
    window_open: bool


class MessageRead(BaseModel):
    id: UUID
    conversation_id: UUID
    direction: MessageDirection
    source: MessageSource
    message_type: str
    content: dict[str, Any]
    wamid: str | None
    reply_to_wamid: str | None
    occurred_at: datetime
    processing_state: ProcessingState | None = Field(
        description="Our side of sending (outbound only). `unknown_outcome` means the message "
        "may or may not have reached Meta; it is never resent automatically."
    )
    provider_status: ProviderStatus | None
    attempt_count: int
    sent_at: datetime | None
    delivered_at: datetime | None
    read_at: datetime | None
    failed_at: datetime | None
    last_error_code: str | None
    created_by_user_id: UUID | None


class TextMessageCreate(BaseModel):
    type: Literal["text"]
    text: Annotated[str, StringConstraints(min_length=1, max_length=4096)]


class TemplateMessageCreate(BaseModel):
    type: Literal["template"]
    template_id: UUID
    body_parameters: list[TemplateParameter] = Field(default_factory=list, max_length=100)


class MessageCreate(BaseModel):
    """Reply in an existing conversation. Send an `Idempotency-Key` header so a retried
    request never sends twice."""

    message: Annotated[TextMessageCreate | TemplateMessageCreate, Field(discriminator="type")]


class ConversationStart(BaseModel):
    """Message a customer first. Only an approved template can open a conversation."""

    phone_number_id: UUID = Field(description="Which of your WhatsApp numbers sends it.")
    to: Annotated[str, StringConstraints(min_length=7, max_length=32)] = Field(
        description="The customer's phone number in international format, e.g. +923001234567."
    )
    template_id: UUID
    body_parameters: list[TemplateParameter] = Field(default_factory=list, max_length=100)


class UnknownOutcomeResolve(BaseModel):
    action: Literal["retry", "abandon"] = Field(
        description="`retry` sends again (the customer may get it twice if the first one "
        "arrived); `abandon` gives up."
    )
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500, strip_whitespace=True)]


class OutboundPauseSet(BaseModel):
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500, strip_whitespace=True)]


class OutboundPauseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    scope: PauseScope
    organization_id: UUID | None
    reason: str
    created_by_user_id: UUID | None
    created_at: datetime
