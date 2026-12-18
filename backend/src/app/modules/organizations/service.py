"""Organization use cases. Business rules and the transaction live here.

``create_organization`` is the reference for every future "create" use case:

1. claim the idempotency key (a retried request returns the original result);
2. check business rules;
3. write the change;
4. write an outbox event in the SAME transaction (workers learn about it reliably);
5. store the idempotent response;
6. commit once.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.pagination import Page, PageParams
from app.infrastructure import idempotency, outbox
from app.infrastructure.audit import AuditActor, record_audit
from app.modules.organizations.exceptions import (
    OrganizationNotFoundError,
    OrganizationSlugTakenError,
)
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.organizations.repository import OrganizationRepository
from app.modules.organizations.schemas import (
    OrganizationCreate,
    OrganizationRead,
    OrganizationUpdate,
)

logger = get_logger(__name__)

ORGANIZATION_CREATED = "organization.created"
_CREATE_SCOPE = "organizations.create"
_HTTP_CREATED = 201


@dataclass(frozen=True, slots=True)
class CreateResult:
    organization: OrganizationRead
    replayed: bool  # True when this was a retry answered from the idempotency store


class OrganizationService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.repository = OrganizationRepository(session)

    def create_organization(
        self,
        data: OrganizationCreate,
        *,
        actor: AuditActor,
        idempotency_key: str | None = None,
    ) -> CreateResult:
        request_fingerprint = idempotency.fingerprint(data.model_dump(mode="json"))
        if idempotency_key is not None:
            stored = idempotency.claim(
                self.session,
                scope=_CREATE_SCOPE,
                key=idempotency_key,
                fingerprint=request_fingerprint,
                ttl=timedelta(hours=self.settings.idempotency_key_ttl_hours),
            )
            if stored is not None:
                self.session.rollback()  # nothing to write; release the transaction
                return CreateResult(OrganizationRead.model_validate(stored.body), replayed=True)

        if self.repository.slug_exists(data.slug):
            raise OrganizationSlugTakenError

        try:
            organization = self.repository.add(
                Organization(name=data.name, slug=data.slug, timezone=data.timezone)
            )
        except IntegrityError as exc:
            # Two requests raced past slug_exists(); the unique constraint is the real guard.
            self.session.rollback()
            raise OrganizationSlugTakenError from exc

        outbox.add_event(
            self.session,
            event_type=ORGANIZATION_CREATED,
            aggregate_type="organization",
            aggregate_id=organization.id,
            organization_id=organization.id,
            payload={"organization_id": str(organization.id), "slug": organization.slug},
        )

        record_audit(
            self.session,
            actor=actor,
            action="organization.created",
            organization_id=organization.id,
            entity_type="organization",
            entity_id=organization.id,
            summary={"slug": organization.slug},
        )

        self.session.refresh(organization)  # load DB-generated timestamps
        result = OrganizationRead.model_validate(organization)
        if idempotency_key is not None:
            idempotency.complete(
                self.session,
                scope=_CREATE_SCOPE,
                key=idempotency_key,
                status_code=_HTTP_CREATED,
                body=result.model_dump(mode="json"),
            )

        self.session.commit()
        logger.info("organization.created", organization_id=str(organization.id))
        return CreateResult(result, replayed=False)

    def get_organization(self, organization_id: UUID) -> OrganizationRead:
        organization = self.repository.get(organization_id)
        if organization is None:
            raise OrganizationNotFoundError
        return OrganizationRead.model_validate(organization)

    def find_organization(self, organization_id: UUID) -> OrganizationRead | None:
        organization = self.repository.get(organization_id)
        return OrganizationRead.model_validate(organization) if organization else None

    def get_many(self, organization_ids: list[UUID]) -> dict[UUID, OrganizationRead]:
        return {
            org.id: OrganizationRead.model_validate(org)
            for org in self.repository.get_many(organization_ids)
        }

    def update_organization(
        self, organization_id: UUID, data: OrganizationUpdate, *, actor: AuditActor
    ) -> OrganizationRead:
        organization = self.repository.get(organization_id)
        if organization is None:
            raise OrganizationNotFoundError
        changes = data.model_dump(exclude_none=True)
        before = {field: getattr(organization, field) for field in changes}
        for field, value in changes.items():
            setattr(organization, field, value)
        if changes:
            record_audit(
                self.session,
                actor=actor,
                action="organization.updated",
                organization_id=organization.id,
                entity_type="organization",
                entity_id=organization.id,
                summary={"before": before, "after": changes},
            )
        self.session.flush()
        self.session.refresh(organization)
        result = OrganizationRead.model_validate(organization)
        self.session.commit()
        return result

    def set_status(
        self,
        organization_id: UUID,
        new_status: OrganizationStatus,
        *,
        reason: str,
        actor: AuditActor,
    ) -> OrganizationRead:
        """Suspend, archive or reactivate an organization (a platform operation).

        Anything but ``active`` locks members out and stops all sending: bulk runs pause and
        messages still queued are rejected at delivery. The data stays, so reactivating gives
        members everything back. Setting the current status changes nothing. The caller commits.
        """
        organization = self.repository.get(organization_id)
        if organization is None:
            raise OrganizationNotFoundError
        before = organization.status
        if before is not new_status:
            organization.status = new_status
            record_audit(
                self.session,
                actor=actor,
                action="organization.status_changed",
                organization_id=organization.id,
                entity_type="organization",
                entity_id=organization.id,
                summary={"before": before.value, "after": new_status.value, "reason": reason},
            )
            self.session.flush()
            self.session.refresh(organization)
        return OrganizationRead.model_validate(organization)

    def list_organizations(self, params: PageParams) -> Page[OrganizationRead]:
        # Fetch one extra row to know whether another page exists.
        rows = self.repository.list(limit=params.limit + 1, after=params.after)
        items = [OrganizationRead.model_validate(row) for row in rows[: params.limit]]
        next_cursor = items[-1].id if len(rows) > params.limit else None
        return Page(items=items, next_cursor=next_cursor)


def handle_organization_created(session: Session, envelope: outbox.EventEnvelope) -> bool:
    """Reference event handler (the background half of the pipeline).

    Returns False when the event was already processed (a duplicate delivery). Real handlers in
    later work packages will, for example, create the organization's default team here.
    """
    handler_name = "organizations.handle_organization_created"
    if not outbox.mark_event_processed(session, event_id=envelope.event_id, handler=handler_name):
        logger.info("event.duplicate_skipped", event_id=str(envelope.event_id))
        return False

    logger.info(
        "organization.created_handled",
        event_id=str(envelope.event_id),
        organization_id=str(envelope.aggregate_id),
    )
    return True
