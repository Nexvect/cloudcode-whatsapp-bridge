"""Platform operations views of connections and numbers (health, number-level kill switch)."""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure.audit import AuditActor, record_audit
from app.modules.whatsapp_accounts.exceptions import PhoneNumberNotFoundError
from app.modules.whatsapp_accounts.models import AssetStatus, MetaConnection, MetaPhoneNumber


@dataclass(slots=True)
class ConnectionHealth:
    connections_by_state: dict[str, int] = field(default_factory=dict)
    numbers: int = 0
    numbers_paused: int = 0
    numbers_low_quality: int = 0  # Meta's quality rating is yellow or red


@dataclass(frozen=True, slots=True)
class NumberHealth:
    id: UUID
    organization_id: UUID
    display_phone_number: str
    quality_rating: str | None
    sending_paused: bool


def connection_health(session: Session) -> dict[UUID, ConnectionHealth]:
    """Per organization, across every tenant (platform read; counts only)."""
    health: dict[UUID, ConnectionHealth] = {}
    with platform_scope(session):
        for organization_id, state, count in session.execute(
            select(MetaConnection.organization_id, MetaConnection.state, func.count()).group_by(
                MetaConnection.organization_id, MetaConnection.state
            )
        ):
            health.setdefault(organization_id, ConnectionHealth()).connections_by_state[
                state.value
            ] = count
        low = func.upper(func.coalesce(MetaPhoneNumber.quality_rating, "")).in_(["YELLOW", "RED"])
        for organization_id, total, paused, low_quality in session.execute(
            select(
                MetaPhoneNumber.organization_id,
                func.count(),
                func.count().filter(MetaPhoneNumber.sending_paused.is_(True)),
                func.count().filter(low),
            )
            .where(MetaPhoneNumber.status == AssetStatus.ACTIVE)
            .group_by(MetaPhoneNumber.organization_id)
        ):
            item = health.setdefault(organization_id, ConnectionHealth())
            item.numbers, item.numbers_paused, item.numbers_low_quality = total, paused, low_quality
    return health


def organization_numbers(session: Session, organization_id: UUID) -> list[NumberHealth]:
    bind_tenant(session, organization_id)
    return [
        NumberHealth(
            id=phone.id,
            organization_id=phone.organization_id,
            display_phone_number=phone.display_phone_number,
            quality_rating=phone.quality_rating,
            sending_paused=phone.sending_paused,
        )
        for phone in session.scalars(
            select(MetaPhoneNumber)
            .where(
                MetaPhoneNumber.organization_id == organization_id,
                MetaPhoneNumber.status == AssetStatus.ACTIVE,
            )
            .order_by(MetaPhoneNumber.display_phone_number)
        )
    ]


def set_number_paused(
    session: Session,
    *,
    organization_id: UUID,
    phone_number_id: UUID,
    paused: bool,
    actor: AuditActor,
    reason: str | None = None,
) -> NumberHealth:
    """The number-level kill switch, for platform staff. Audited in the customer's log."""
    bind_tenant(session, organization_id)
    phone = session.scalar(
        select(MetaPhoneNumber)
        .where(
            MetaPhoneNumber.organization_id == organization_id,
            MetaPhoneNumber.id == phone_number_id,
        )
        .with_for_update()
    )
    if phone is None:
        raise PhoneNumberNotFoundError
    if phone.sending_paused != paused:
        phone.sending_paused = paused
        record_audit(
            session,
            actor=actor,
            action="whatsapp.phone_number_paused" if paused else "whatsapp.phone_number_resumed",
            organization_id=organization_id,
            entity_type="meta_phone_number",
            entity_id=phone.id,
            summary={
                "display_phone_number": phone.display_phone_number,
                **({"reason": reason} if reason else {}),
            },
        )
    return NumberHealth(
        id=phone.id,
        organization_id=organization_id,
        display_phone_number=phone.display_phone_number,
        quality_rating=phone.quality_rating,
        sending_paused=phone.sending_paused,
    )
