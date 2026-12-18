"""Lookups and updates other modules need from the WhatsApp asset registry.

* Webhooks: "which organization owns Meta phone number 1234?" Meta's payload names a phone
  number and a WABA, never our tenant. We map them through OUR registry and never trust a
  tenant ID from a payload (spec section 9.6).
* Messaging: "is this template sendable, and what does its send payload look like?"
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.db.tenancy import platform_scope
from app.infrastructure import outbox
from app.modules.whatsapp_accounts.events import TEMPLATE_SYNC_REQUESTED
from app.modules.whatsapp_accounts.models import (
    AssetStatus,
    MetaMessagingAccount,
    MetaPhoneNumber,
    MetaTemplate,
    MetaTemplateSnapshot,
    SyncState,
)

_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")


@dataclass(frozen=True, slots=True)
class PhoneLocation:
    organization_id: UUID
    phone_number_id: UUID
    messaging_account_id: UUID
    display_phone_number: str
    is_coexistence: bool


@dataclass(frozen=True, slots=True)
class AccountLocation:
    organization_id: UUID
    messaging_account_id: UUID


def locate_phone_number(
    session: Session, *, meta_phone_number_id: str, meta_waba_id: str | None
) -> PhoneLocation | None:
    """Find the ACTIVE local number for a Meta phone number ID (all tenants: platform scope).

    When the webhook also names the WABA, it must match the number's account. A mismatch
    means our registry and Meta disagree, and guessing could put a message in the wrong
    tenant, so we report "not found" and the event is kept as UNMAPPED.
    """
    with platform_scope(session):
        row = session.execute(
            select(MetaPhoneNumber, MetaMessagingAccount.meta_waba_id)
            .join(
                MetaMessagingAccount,
                (MetaMessagingAccount.id == MetaPhoneNumber.messaging_account_id)
                & (MetaMessagingAccount.organization_id == MetaPhoneNumber.organization_id),
            )
            .where(
                MetaPhoneNumber.meta_phone_number_id == meta_phone_number_id,
                MetaPhoneNumber.status == AssetStatus.ACTIVE,
            )
        ).one_or_none()
    if row is None:
        return None
    phone, waba_id = row
    if meta_waba_id is not None and waba_id != meta_waba_id:
        return None
    return PhoneLocation(
        organization_id=phone.organization_id,
        phone_number_id=phone.id,
        messaging_account_id=phone.messaging_account_id,
        display_phone_number=phone.display_phone_number,
        is_coexistence=phone.is_coexistence,
    )


def locate_messaging_account(session: Session, *, meta_waba_id: str) -> AccountLocation | None:
    with platform_scope(session):
        account = session.scalars(
            select(MetaMessagingAccount).where(
                MetaMessagingAccount.meta_waba_id == meta_waba_id,
                MetaMessagingAccount.status == AssetStatus.ACTIVE,
            )
        ).one_or_none()
    if account is None:
        return None
    return AccountLocation(account.organization_id, account.id)


def phone_number_ids_for(session: Session, organization_id: UUID) -> dict[UUID, str]:
    """Local phone number ID → display number, for showing conversations."""
    rows = session.execute(
        select(MetaPhoneNumber.id, MetaPhoneNumber.display_phone_number).where(
            MetaPhoneNumber.organization_id == organization_id
        )
    ).all()
    return {row[0]: row[1] for row in rows}


# --- webhook-driven updates -------------------------------------------------------------------


def record_webhook_seen(session: Session, organization_id: UUID, account_id: UUID) -> None:
    """The first webhook proves the subscription works end to end (shown on the dashboard)."""
    account = session.scalars(
        select(MetaMessagingAccount).where(
            MetaMessagingAccount.organization_id == organization_id,
            MetaMessagingAccount.id == account_id,
        )
    ).one_or_none()
    if account is not None and account.webhook_verified_at is None:
        account.webhook_verified_at = utcnow()


def apply_template_status_update(
    session: Session,
    organization_id: UUID,
    account_id: UUID,
    *,
    meta_template_id: str,
    status: str,
) -> bool:
    """Meta changed a template's status (approved, rejected, paused, disabled...).

    The status changes immediately, so a paused template stops being sendable at once. A full
    re-sync is requested too: it refreshes everything else and writes a snapshot.
    """
    template = session.scalars(
        select(MetaTemplate).where(
            MetaTemplate.organization_id == organization_id,
            MetaTemplate.messaging_account_id == account_id,
            MetaTemplate.meta_template_id == meta_template_id,
        )
    ).one_or_none()
    if template is not None:
        template.status = status.upper()[:32]
    outbox.add_event(
        session,
        event_type=TEMPLATE_SYNC_REQUESTED,
        aggregate_type="meta_messaging_account",
        aggregate_id=account_id,
        organization_id=organization_id,
        payload={"messaging_account_id": str(account_id)},
    )
    return template is not None


def apply_phone_quality_update(
    session: Session,
    organization_id: UUID,
    phone_number_id: UUID,
    *,
    quality_rating: str | None,
    messaging_limit_tier: str | None,
) -> None:
    phone = session.scalars(
        select(MetaPhoneNumber).where(
            MetaPhoneNumber.organization_id == organization_id,
            MetaPhoneNumber.id == phone_number_id,
        )
    ).one_or_none()
    if phone is None:
        return
    if quality_rating:
        phone.quality_rating = quality_rating.upper()[:16]
    if messaging_limit_tier:
        phone.messaging_limit_tier = messaging_limit_tier[:32]


def locate_phone_by_display_number(
    session: Session, *, meta_waba_id: str, display_phone_number: str
) -> PhoneLocation | None:
    """Quality webhooks name the number by its display form, not by ID."""
    account = locate_messaging_account(session, meta_waba_id=meta_waba_id)
    if account is None:
        return None
    wanted = "".join(ch for ch in display_phone_number if ch.isdigit())
    phones = session.scalars(
        select(MetaPhoneNumber).where(
            MetaPhoneNumber.organization_id == account.organization_id,
            MetaPhoneNumber.messaging_account_id == account.messaging_account_id,
            MetaPhoneNumber.status == AssetStatus.ACTIVE,
        )
    ).all()
    for phone in phones:
        if "".join(ch for ch in phone.display_phone_number if ch.isdigit()) == wanted:
            return PhoneLocation(
                organization_id=phone.organization_id,
                phone_number_id=phone.id,
                messaging_account_id=phone.messaging_account_id,
                display_phone_number=phone.display_phone_number,
                is_coexistence=phone.is_coexistence,
            )
    return None


# --- templates for sending --------------------------------------------------------------------


class TemplateNotUsableError(Exception):
    """Carries a machine-readable reason; the messaging module maps it to an API error."""

    def __init__(self, reason: str, **details: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.details = details


@dataclass(frozen=True, slots=True)
class TemplateSpec:
    template_id: UUID
    meta_template_id: str
    name: str
    language: str
    category: str | None
    body_placeholders: tuple[str, ...]  # "1", "2" (positional) or names (named format)
    named: bool

    def build_payload(self, body_parameters: list[str]) -> dict[str, Any]:
        """The ``template`` object of a Meta send request."""
        if len(body_parameters) != len(self.body_placeholders):
            raise TemplateNotUsableError(
                "parameter_count_mismatch",
                expected=len(self.body_placeholders),
                received=len(body_parameters),
            )
        payload: dict[str, Any] = {"name": self.name, "language": {"code": self.language}}
        if body_parameters:
            parameters: list[dict[str, Any]] = []
            for placeholder, value in zip(self.body_placeholders, body_parameters, strict=True):
                parameter: dict[str, Any] = {"type": "text", "text": value}
                if self.named:
                    parameter["parameter_name"] = placeholder
                parameters.append(parameter)
            payload["components"] = [{"type": "body", "parameters": parameters}]
        return payload


def _placeholders(text: str) -> tuple[str, ...]:
    seen: list[str] = []
    for match in _PLACEHOLDER.findall(text):
        if match not in seen:
            seen.append(match)
    return tuple(seen)


def get_sendable_template(
    session: Session, organization_id: UUID, *, phone_number_id: UUID, template_id: UUID
) -> TemplateSpec:
    """The template must belong to the sender number's own WABA and be APPROVED (spec 10.3)."""
    phone = session.scalars(
        select(MetaPhoneNumber).where(
            MetaPhoneNumber.organization_id == organization_id,
            MetaPhoneNumber.id == phone_number_id,
        )
    ).one_or_none()
    template = session.scalars(
        select(MetaTemplate).where(
            MetaTemplate.organization_id == organization_id, MetaTemplate.id == template_id
        )
    ).one_or_none()
    if template is None or phone is None:
        raise TemplateNotUsableError("template_not_found")
    if template.messaging_account_id != phone.messaging_account_id:
        raise TemplateNotUsableError("template_other_account")
    if not template.is_sendable:
        raise TemplateNotUsableError("template_not_approved", status=template.status)

    body: tuple[str, ...] = ()
    for component in template.components or []:
        kind = str(component.get("type", "")).upper()
        text = str(component.get("text") or "")
        if kind == "BODY":
            body = _placeholders(text)
        elif kind == "HEADER" and (
            _placeholders(text) or str(component.get("format", "TEXT")).upper() != "TEXT"
        ):
            # Media headers need the media service (Phase 4b); header variables come later.
            raise TemplateNotUsableError("template_header_not_supported_yet")
        elif kind == "BUTTONS" and any(
            _placeholders(str(button.get("url") or "")) for button in component.get("buttons") or []
        ):
            raise TemplateNotUsableError("template_button_parameters_not_supported_yet")
    return TemplateSpec(
        template_id=template.id,
        meta_template_id=template.meta_template_id,
        name=template.name,
        language=template.language,
        category=template.category,
        body_placeholders=body,
        named=(template.parameter_format or "").upper() == "NAMED",
    )


def mark_history_sync_completed(
    session: Session, organization_id: UUID, phone_number_id: UUID
) -> bool:
    """Coexistence: Meta reported the history import at 100%. Returns True if it changed."""
    phone = session.scalars(
        select(MetaPhoneNumber).where(
            MetaPhoneNumber.organization_id == organization_id,
            MetaPhoneNumber.id == phone_number_id,
        )
    ).one_or_none()
    if phone is None or phone.coexistence_sync_state is not SyncState.REQUESTED:
        return False
    phone.coexistence_sync_state = SyncState.COMPLETED
    phone.synced_at = utcnow()
    return True


def existing_template_ids(session: Session, organization_id: UUID, ids: set[UUID]) -> set[UUID]:
    """Which of these templates belong to the organization (any status). Whether one can be
    sent is checked at send time, because approval changes."""
    if not ids:
        return set()
    return set(
        session.scalars(
            select(MetaTemplate.id).where(
                MetaTemplate.organization_id == organization_id, MetaTemplate.id.in_(ids)
            )
        )
    )


# --- bulk messaging (Phase 8) -----------------------------------------------------------------

# Meta's number quality, best first. Anything else (UNKNOWN, missing) has no rank.
_QUALITY_RANK = {"GREEN": 3, "YELLOW": 2, "RED": 1}


def quality_rank(quality_rating: str | None) -> int | None:
    return _QUALITY_RANK.get((quality_rating or "").upper())


@dataclass(frozen=True, slots=True)
class SenderNumberInfo:
    """What a bulk run needs to know about its sender number, without its credentials."""

    phone_number_id: UUID
    display_phone_number: str
    quality_rating: str | None
    active: bool
    sending_paused: bool


def sender_number_info(
    session: Session, organization_id: UUID, phone_number_id: UUID
) -> SenderNumberInfo | None:
    phone = session.scalars(
        select(MetaPhoneNumber).where(
            MetaPhoneNumber.organization_id == organization_id,
            MetaPhoneNumber.id == phone_number_id,
        )
    ).one_or_none()
    if phone is None:
        return None
    return SenderNumberInfo(
        phone_number_id=phone.id,
        display_phone_number=phone.display_phone_number,
        quality_rating=phone.quality_rating,
        active=phone.status is AssetStatus.ACTIVE,
        sending_paused=phone.sending_paused,
    )


def existing_phone_number_ids(session: Session, organization_id: UUID, ids: set[UUID]) -> set[UUID]:
    if not ids:
        return set()
    return set(
        session.scalars(
            select(MetaPhoneNumber.id).where(
                MetaPhoneNumber.organization_id == organization_id, MetaPhoneNumber.id.in_(ids)
            )
        )
    )


@dataclass(frozen=True, slots=True)
class TemplateSnapshotRef:
    id: UUID
    content_hash: str
    content: dict[str, Any]


def _template_content(template: MetaTemplate) -> dict[str, Any]:
    """Same shape the template sync stores, so the two share snapshots."""
    return {
        "name": template.name,
        "language": template.language,
        "category": template.category,
        "parameter_format": template.parameter_format,
        "components": template.components,
    }


def capture_template_snapshot(
    session: Session, organization_id: UUID, template_id: UUID
) -> TemplateSnapshotRef:
    """The snapshot of the template's current content (created if the sync has none yet).

    A bulk run stores it, so what a run sent stays known after the template changes in Meta.
    """
    template = session.scalars(
        select(MetaTemplate).where(
            MetaTemplate.organization_id == organization_id, MetaTemplate.id == template_id
        )
    ).one()
    session.execute(
        insert(MetaTemplateSnapshot)
        .values(
            organization_id=organization_id,
            template_id=template.id,
            content_hash=template.content_hash,
            content=_template_content(template),
            captured_at=utcnow(),
        )
        .on_conflict_do_nothing(index_elements=["template_id", "content_hash"])
    )
    snapshot = session.scalars(
        select(MetaTemplateSnapshot).where(
            MetaTemplateSnapshot.organization_id == organization_id,
            MetaTemplateSnapshot.template_id == template.id,
            MetaTemplateSnapshot.content_hash == template.content_hash,
        )
    ).one()
    return TemplateSnapshotRef(snapshot.id, snapshot.content_hash, dict(snapshot.content))


def template_snapshot(
    session: Session, organization_id: UUID, snapshot_id: UUID
) -> TemplateSnapshotRef | None:
    snapshot = session.scalars(
        select(MetaTemplateSnapshot).where(
            MetaTemplateSnapshot.organization_id == organization_id,
            MetaTemplateSnapshot.id == snapshot_id,
        )
    ).one_or_none()
    if snapshot is None:
        return None
    return TemplateSnapshotRef(snapshot.id, snapshot.content_hash, dict(snapshot.content))


def template_content_hash(session: Session, organization_id: UUID, template_id: UUID) -> str | None:
    return session.scalar(
        select(MetaTemplate.content_hash).where(
            MetaTemplate.organization_id == organization_id, MetaTemplate.id == template_id
        )
    )
