"""WhatsApp account endpoints (spec sections 7 and 21).

Reading needs ``meta_accounts.read`` (admins and managers); connecting, disconnecting and
pausing numbers need ``meta_accounts.manage`` (admins). The template list is the exception:
anyone who handles the inbox (agents too) may read it, so they can reply with a template once
the 24-hour window has closed (Phase 6).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.infrastructure.crypto import get_secret_box
from app.infrastructure.web.dependencies import AppSettings, DbSession
from app.modules.identity import OrgAccess, Permission, require_org_access
from app.modules.whatsapp_accounts.credentials import CredentialVault
from app.modules.whatsapp_accounts.schemas import (
    ConnectionRead,
    OnboardingCancel,
    OnboardingComplete,
    OnboardingSessionCreate,
    OnboardingSessionStarted,
    PhoneNumberRead,
    PhoneNumberUpdate,
    SignupConfig,
    TemplateRead,
)
from app.modules.whatsapp_accounts.service import WhatsAppAccountsService, signup_config

router = APIRouter(prefix="/organizations/{organization_id}/whatsapp", tags=["whatsapp"])

Read = Annotated[OrgAccess, Depends(require_org_access(Permission.META_ACCOUNTS_READ))]
Manage = Annotated[OrgAccess, Depends(require_org_access(Permission.META_ACCOUNTS_MANAGE))]
InboxReader = Annotated[OrgAccess, Depends(require_org_access(Permission.INBOX_HANDLE))]


def get_service(session: DbSession, settings: AppSettings) -> WhatsAppAccountsService:
    return WhatsAppAccountsService(session, settings, CredentialVault(get_secret_box()))


Service = Annotated[WhatsAppAccountsService, Depends(get_service)]


@router.get("/signup-config", summary="Public settings for launching Embedded Signup")
def get_signup_config(_access: Manage, settings: AppSettings) -> SignupConfig:
    return signup_config(settings)


@router.post(
    "/onboarding-sessions",
    status_code=status.HTTP_201_CREATED,
    summary="Start connecting a WhatsApp account (or reconnect one)",
)
def start_onboarding(
    body: OnboardingSessionCreate, access: Manage, service: Service
) -> OnboardingSessionStarted:
    return service.start_onboarding(access, body)


@router.post(
    "/onboarding-sessions/{session_id}/complete",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Hand over the Embedded Signup result; setup continues in the background",
)
def complete_onboarding(
    session_id: UUID, body: OnboardingComplete, access: Manage, service: Service
) -> ConnectionRead:
    return service.complete_onboarding(access, session_id, body)


@router.post(
    "/onboarding-sessions/{session_id}/cancel",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Record that the Meta window was closed or reported an error",
)
def cancel_onboarding(
    session_id: UUID, body: OnboardingCancel, access: Manage, service: Service
) -> None:
    service.cancel_onboarding(access, session_id, body)


@router.get("/connections", summary="List WhatsApp connections with their accounts and numbers")
def list_connections(access: Read, service: Service) -> list[ConnectionRead]:
    return service.list_connections(access)


@router.get("/connections/{connection_id}", summary="Get one connection")
def get_connection(connection_id: UUID, access: Read, service: Service) -> ConnectionRead:
    return service.read_connection(access, connection_id)


@router.post(
    "/connections/{connection_id}/revalidate",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Re-check a connection with Meta and refresh its numbers and templates",
)
def revalidate_connection(connection_id: UUID, access: Manage, service: Service) -> ConnectionRead:
    return service.revalidate(access, connection_id)


@router.delete(
    "/connections/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Disconnect: stop sending now, unsubscribe and delete the token in the background",
)
def disconnect_connection(connection_id: UUID, access: Manage, service: Service) -> None:
    service.disconnect(access, connection_id)


@router.get("/phone-numbers", summary="List connected phone numbers")
def list_phone_numbers(access: Read, service: Service) -> list[PhoneNumberRead]:
    return service.list_phone_numbers(access)


@router.patch("/phone-numbers/{phone_number_id}", summary="Pause or resume sending from a number")
def update_phone_number(
    phone_number_id: UUID, body: PhoneNumberUpdate, access: Manage, service: Service
) -> PhoneNumberRead:
    return service.update_phone_number(access, phone_number_id, body)


@router.get("/templates", summary="List synced message templates")
def list_templates(
    access: InboxReader,
    service: Service,
    messaging_account_id: UUID | None = None,
    template_status: Annotated[str | None, "Meta status, e.g. APPROVED"] = None,
    include_removed: bool = False,
) -> list[TemplateRead]:
    return service.list_templates(
        access,
        messaging_account_id=messaging_account_id,
        status=template_status,
        include_removed=include_removed,
    )


@router.post(
    "/messaging-accounts/{messaging_account_id}/templates/sync",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Sync templates from Meta now",
)
def sync_templates(messaging_account_id: UUID, access: Read, service: Service) -> None:
    # Read access is enough: syncing only refreshes the local copy of what Meta already has.
    service.request_template_sync(access, messaging_account_id)
