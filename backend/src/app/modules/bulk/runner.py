"""The bulk worker: freezes a run's recipients, then sends to them in batches.

How a run moves (spec section 13):

    created ── PREPARING ──(recipients frozen)──> QUEUED ──(its time comes)──> RUNNING
                                                                           │
            PAUSE_REQUESTED ──(before the next batch)──> PAUSED ──(resume)─┘
            CANCEL_REQUESTED ──(before the next batch)──> CANCELLED
            RUNNING ──(nobody left to send to, nothing left in our queue)──> COMPLETED

Every message goes through the messaging service's ``submit``, so the organization and
platform kill switches, the sender number's own pause, template checks and Meta rate limits
all apply exactly as they do to a person's message.

Why nobody is messaged twice, even when a batch is retried or a worker dies halfway:

1. a run's recipient rows are unique per WhatsApp number (``recipient_identity_key``);
2. each recipient's message uses the correlation key ``bulk:{recipient id}``, which the
   messages table keeps unique, so a second ``submit`` returns the first message;
3. the message and the recipient's ``submitted`` state are committed together, so a crash
   either keeps both or neither;
4. a batch locks the run row with ``SKIP LOCKED``: two workers never send the same run at once.

Pause and cancel take effect between batches. Messages already handed to the messaging
service stay queued there (at most ``bulk_max_in_flight``): they are not taken back.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.ids import new_id
from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure.audit import AuditActor, record_audit
from app.infrastructure.outbox import add_event
from app.modules.bulk.definition import JobDefinition
from app.modules.bulk.eligibility import resolve
from app.modules.bulk.events import RUN_AUTO_PAUSED
from app.modules.bulk.models import (
    BulkJobVersion,
    BulkRun,
    BulkRunEvent,
    BulkRunRecipient,
    RecipientState,
    RunStatus,
)
from app.modules.messaging import (
    IN_FLIGHT,
    CorrelationKeyConflictError,
    MessageNotSendableError,
    MessageSource,
    OutboundCommand,
    OutboundPausedError,
    TemplateContent,
    bulk_delivery_view,
    submit,
)
from app.modules.whatsapp_accounts import (
    CredentialVault,
    SenderNotUsableError,
    TemplateNotUsableError,
    get_sendable_template,
    quality_rank,
    sender_number_info,
    template_content_hash,
    template_snapshot,
)

logger = structlog.get_logger(__name__)

_INSERT_CHUNK = 1000
# A run still PREPARING after this long lost its worker: the scheduler prepares it again.
PREPARE_STALE_AFTER = timedelta(minutes=2)
# A sender quality rating we never saw counts as GREEN: any drop pauses the run.
_DEFAULT_QUALITY_RANK = 3

# ``submit`` refusals that are about the run (template, organization), not one recipient:
# the run pauses so a person can look, instead of failing every recipient one by one.
_RUN_LEVEL_REASON_PREFIXES = ("template_",)
_RUN_LEVEL_REASONS = frozenset({"parameter_count_mismatch", "organization_inactive"})


def correlation_key(recipient_id: UUID) -> str:
    return f"bulk:{recipient_id}"


def record_run_event(
    session: Session,
    run: BulkRun,
    event_type: str,
    *,
    occurred_at: datetime,
    actor_user_id: UUID | None = None,
    reason: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    session.add(
        BulkRunEvent(
            organization_id=run.organization_id,
            run_id=run.id,
            event_type=event_type,
            actor_user_id=actor_user_id,
            reason=reason,
            details=details,
            occurred_at=occurred_at,
        )
    )


def cancel_pending(session: Session, run: BulkRun) -> int:
    result = session.execute(
        update(BulkRunRecipient)
        .where(
            BulkRunRecipient.organization_id == run.organization_id,
            BulkRunRecipient.run_id == run.id,
            BulkRunRecipient.state == RecipientState.PENDING,
        )
        .values(state=RecipientState.CANCELLED, reason="run_cancelled")
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def in_flight_count(session: Session, organization_id: UUID, run_id: UUID) -> int:
    """Recipients whose message is still in our own queue (not yet handed to Meta)."""
    delivery = bulk_delivery_view(organization_id)
    return int(
        session.scalar(
            select(func.count())
            .select_from(BulkRunRecipient)
            .join(delivery, delivery.c.message_id == BulkRunRecipient.message_id)
            .where(
                BulkRunRecipient.organization_id == organization_id,
                BulkRunRecipient.run_id == run_id,
                BulkRunRecipient.state == RecipientState.SUBMITTED,
                delivery.c.delivery == IN_FLIGHT.value,
            )
        )
        or 0
    )


@dataclass(frozen=True, slots=True)
class DueRun:
    organization_id: UUID
    run_id: UUID
    prepare: bool  # True: the run needs its recipients frozen first


@dataclass(slots=True)
class BatchResult:
    status: RunStatus | None = None  # None: nothing done (locked elsewhere, gone, not due)
    submitted: int = 0
    failed: int = 0
    more: bool = False  # a full batch went out: run the next one straight away
    held: str | None = None  # a kill switch or the number's own pause is holding the run


@dataclass(slots=True)
class PrepareResult:
    status: RunStatus | None = None
    eligible: int = 0
    excluded: dict[str, int] = field(default_factory=dict)


class Runner:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        vault: CredentialVault,
        *,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self.session = session
        self.settings = settings
        self.vault = vault
        self.now = now

    # --- scheduler -----------------------------------------------------------------------------

    def due_runs(self) -> list[DueRun]:
        """Beat job: runs that need a step now, across every organization."""
        now = self.now()
        with platform_scope(self.session):
            rows = self.session.execute(
                select(
                    BulkRun.organization_id, BulkRun.id, BulkRun.status, BulkRun.created_at
                ).where(
                    BulkRun.status.in_(
                        [
                            RunStatus.PREPARING,
                            RunStatus.QUEUED,
                            RunStatus.RUNNING,
                            RunStatus.PAUSE_REQUESTED,
                            RunStatus.CANCEL_REQUESTED,
                        ]
                    ),
                    (BulkRun.status != RunStatus.QUEUED)
                    | BulkRun.scheduled_at.is_(None)
                    | (BulkRun.scheduled_at <= now),
                )
            ).all()
        self.session.commit()
        due: list[DueRun] = []
        for organization_id, run_id, status, created_at in rows:
            if status is RunStatus.PREPARING:
                if created_at <= now - PREPARE_STALE_AFTER:
                    due.append(DueRun(organization_id, run_id, prepare=True))
                continue
            due.append(DueRun(organization_id, run_id, prepare=False))
        return due

    # --- preparing -----------------------------------------------------------------------------

    def prepare(self, organization_id: UUID, run_id: UUID) -> PrepareResult:
        """Freeze the run's recipients. Runs once: a second call finds the run prepared."""
        bind_tenant(self.session, organization_id)
        run = self._lock(organization_id, run_id, skip_locked=False)
        if run is None:
            self.session.rollback()
            return PrepareResult()
        now = self.now()
        if run.status is RunStatus.CANCEL_REQUESTED:
            self._finish(run, RunStatus.CANCELLED, "cancelled", now)
            self.session.commit()
            return PrepareResult(status=run.status)
        if run.status is not RunStatus.PREPARING:
            self.session.rollback()
            return PrepareResult(status=run.status)

        version = self.session.scalars(
            select(BulkJobVersion).where(
                BulkJobVersion.organization_id == organization_id,
                BulkJobVersion.id == run.job_version_id,
            )
        ).one()
        definition = JobDefinition.model_validate(version.definition)
        try:
            get_sendable_template(
                self.session,
                organization_id,
                phone_number_id=run.phone_number_id,
                template_id=run.template_id,
            )
        except TemplateNotUsableError as exc:
            run.status_reason = exc.reason
            self._finish(run, RunStatus.FAILED, "failed", now, reason=exc.reason)
            self.session.commit()
            return PrepareResult(status=run.status)

        resolution = resolve(
            self.session,
            organization_id,
            definition,
            max_recipients=self.settings.bulk_max_recipients_per_run,
        )
        if resolution.too_many:
            reason = "too_many_recipients"
            run.status_reason = reason
            self._finish(
                run,
                RunStatus.FAILED,
                "failed",
                now,
                reason=reason,
                details={"max_recipients": self.settings.bulk_max_recipients_per_run},
            )
            self.session.commit()
            return PrepareResult(status=run.status)

        rows = [
            {
                "id": new_id(),
                "organization_id": organization_id,
                "run_id": run.id,
                "position": position,
                "recipient_identity_key": candidate.identity_key,
                "contact_id": candidate.contact_id,
                "e164": candidate.e164,
                "body_parameters": list(candidate.body_parameters),
                "state": (
                    RecipientState.PENDING
                    if candidate.exclusion is None
                    else RecipientState.EXCLUDED
                ),
                "reason": candidate.exclusion.value if candidate.exclusion else None,
            }
            for position, candidate in enumerate(resolution.candidates, start=1)
        ]
        for start in range(0, len(rows), _INSERT_CHUNK):
            self.session.execute(insert(BulkRunRecipient), rows[start : start + _INSERT_CHUNK])

        eligible = len(resolution.eligible)
        run.total_recipients = len(rows)
        run.eligible_recipients = eligible
        run.exclusion_counts = resolution.exclusion_counts()
        run.prepared_at = now
        record_run_event(
            self.session,
            run,
            "prepared",
            occurred_at=now,
            details={"eligible": eligible, "excluded": run.exclusion_counts},
        )
        if eligible == 0:
            self._finish(run, RunStatus.COMPLETED, "completed", now, reason="nobody_eligible")
        else:
            run.status = RunStatus.QUEUED
        self.session.commit()
        return PrepareResult(status=run.status, eligible=eligible, excluded=run.exclusion_counts)

    # --- sending -------------------------------------------------------------------------------

    def process_batch(self, organization_id: UUID, run_id: UUID) -> BatchResult:  # noqa: PLR0911  # one return per state
        bind_tenant(self.session, organization_id)
        run = self._lock(organization_id, run_id, skip_locked=True)
        if run is None:
            self.session.rollback()
            return BatchResult()
        now = self.now()

        if run.status is RunStatus.QUEUED:
            if run.scheduled_at is not None and run.scheduled_at > now:
                self.session.rollback()
                return BatchResult(status=run.status)
            run.status = RunStatus.RUNNING
            run.started_at = run.started_at or now
            record_run_event(self.session, run, "started", occurred_at=now)
        elif run.status is RunStatus.PAUSE_REQUESTED:
            run.status = RunStatus.PAUSED
            record_run_event(self.session, run, "paused", occurred_at=now)
            self.session.commit()
            return BatchResult(status=run.status)
        elif run.status is RunStatus.CANCEL_REQUESTED:
            cancelled = cancel_pending(self.session, run)
            self._finish(
                run, RunStatus.CANCELLED, "cancelled", now, details={"not_sent": cancelled}
            )
            self.session.commit()
            return BatchResult(status=run.status)
        elif run.status is not RunStatus.RUNNING:
            self.session.rollback()
            return BatchResult(status=run.status)

        # Checks between batches: the sender, its quality and the template.
        sender = sender_number_info(self.session, organization_id, run.phone_number_id)
        if sender is None or not sender.active:
            return self._auto_pause(run, "sender_unavailable", now)
        baseline = quality_rank(run.quality_baseline) or _DEFAULT_QUALITY_RANK
        current = quality_rank(sender.quality_rating)
        if current is not None and current < baseline:
            return self._auto_pause(
                run,
                "quality_dropped",
                now,
                details={"from": run.quality_baseline, "to": sender.quality_rating},
            )
        snapshot_hash = self._snapshot_hash(run)
        if template_content_hash(self.session, organization_id, run.template_id) != snapshot_hash:
            return self._auto_pause(run, "template_changed", now)
        if sender.sending_paused:
            return self._hold(run, "number_paused")

        return self._send_batch(run, now)

    def _send_batch(self, run: BulkRun, now: datetime) -> BatchResult:
        organization_id = run.organization_id
        in_flight = in_flight_count(self.session, organization_id, run.id)
        room = min(self.settings.bulk_batch_size, self.settings.bulk_max_in_flight - in_flight)
        pending: list[BulkRunRecipient] = []
        if room > 0:
            pending = list(
                self.session.scalars(
                    select(BulkRunRecipient)
                    .where(
                        BulkRunRecipient.organization_id == organization_id,
                        BulkRunRecipient.run_id == run.id,
                        BulkRunRecipient.state == RecipientState.PENDING,
                    )
                    .order_by(BulkRunRecipient.position)
                    .limit(room)
                    .with_for_update(skip_locked=True)
                )
            )
        if not pending:
            if in_flight == 0 and not self._any_pending(run):
                self._finish(run, RunStatus.COMPLETED, "completed", now)
            run.status_reason = None if run.status is RunStatus.RUNNING else run.status_reason
            self.session.commit()
            return BatchResult(status=run.status)

        run.status_reason = None
        result = BatchResult(status=run.status)
        for recipient in pending:
            outcome = self._submit_one(run, recipient, now)
            if outcome == "submitted":
                result.submitted += 1
            elif outcome == "failed":
                result.failed += 1
            elif outcome.startswith("hold:"):
                self.session.commit()
                return self._hold(run, outcome.removeprefix("hold:"), result)
            else:  # "pause:<reason>"
                self.session.commit()
                paused = self._auto_pause(run, outcome.removeprefix("pause:"), now)
                paused.submitted, paused.failed = result.submitted, result.failed
                return paused
        result.more = len(pending) == room
        self.session.commit()
        return result

    def _submit_one(  # noqa: PLR0911  # one outcome per kind of refusal
        self, run: BulkRun, recipient: BulkRunRecipient, now: datetime
    ) -> str:
        """``submitted``, ``failed``, ``hold:<reason>`` or ``pause:<reason>``."""
        savepoint = self.session.begin_nested()
        try:
            message, _created = submit(
                self.session,
                self.settings,
                self.vault,
                OutboundCommand(
                    organization_id=run.organization_id,
                    content=TemplateContent(
                        template_id=run.template_id,
                        body_parameters=tuple(recipient.body_parameters),
                    ),
                    source=MessageSource.BULK_JOB,
                    phone_number_id=run.phone_number_id,
                    to=recipient.e164,
                    correlation_key=correlation_key(recipient.id),
                    created_by_user_id=run.created_by_user_id,
                ),
                commit=False,
            )
        except OutboundPausedError as exc:
            savepoint.rollback()
            return f"hold:{exc.details.get('reason') or 'outbound_paused'}"
        except SenderNotUsableError as exc:
            savepoint.rollback()
            reason = str(exc.details.get("reason") or "sender_not_usable")
            if reason == "number_paused":
                return "hold:number_paused"
            return f"pause:{reason}"
        except MessageNotSendableError as exc:
            savepoint.rollback()
            reason = str(exc.details.get("reason") or "not_sendable")
            if reason in _RUN_LEVEL_REASONS or reason.startswith(_RUN_LEVEL_REASON_PREFIXES):
                return f"pause:{reason}"
            recipient.state = RecipientState.FAILED
            recipient.reason = reason[:64]
            return "failed"
        except CorrelationKeyConflictError:
            # The key is ours alone; a conflict means the stored message differs. Never send
            # a second one: record the recipient as failed for a person to look at.
            savepoint.rollback()
            recipient.state = RecipientState.FAILED
            recipient.reason = "correlation_conflict"
            return "failed"
        savepoint.commit()
        recipient.state = RecipientState.SUBMITTED
        recipient.message_id = message.id
        recipient.submitted_at = now
        recipient.reason = None
        return "submitted"

    # --- helpers -------------------------------------------------------------------------------

    def _lock(self, organization_id: UUID, run_id: UUID, *, skip_locked: bool) -> BulkRun | None:
        return self.session.scalars(
            select(BulkRun)
            .where(BulkRun.organization_id == organization_id, BulkRun.id == run_id)
            .with_for_update(skip_locked=skip_locked)
        ).one_or_none()

    def _any_pending(self, run: BulkRun) -> bool:
        return (
            self.session.scalar(
                select(BulkRunRecipient.id)
                .where(
                    BulkRunRecipient.organization_id == run.organization_id,
                    BulkRunRecipient.run_id == run.id,
                    BulkRunRecipient.state == RecipientState.PENDING,
                )
                .limit(1)
            )
            is not None
        )

    def _snapshot_hash(self, run: BulkRun) -> str | None:
        snapshot = template_snapshot(self.session, run.organization_id, run.template_snapshot_id)
        return snapshot.content_hash if snapshot else None

    def _finish(
        self,
        run: BulkRun,
        status: RunStatus,
        event_type: str,
        now: datetime,
        *,
        reason: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        run.status = status
        run.finished_at = now
        record_run_event(
            self.session, run, event_type, occurred_at=now, reason=reason, details=details
        )

    def _hold(self, run: BulkRun, reason: str, result: BatchResult | None = None) -> BatchResult:
        """A kill switch or the number's own pause: wait, and try again on the next tick."""
        run.status_reason = f"held:{reason}"[:64]
        self.session.commit()
        held = result or BatchResult(status=run.status)
        held.status, held.held, held.more = run.status, reason, False
        return held

    def _auto_pause(
        self, run: BulkRun, reason: str, now: datetime, *, details: dict[str, Any] | None = None
    ) -> BatchResult:
        run.status = RunStatus.PAUSED
        run.status_reason = reason[:64]
        record_run_event(
            self.session, run, "auto_paused", occurred_at=now, reason=reason, details=details
        )
        add_event(
            self.session,
            event_type=RUN_AUTO_PAUSED,
            aggregate_type="bulk_run",
            aggregate_id=run.id,
            organization_id=run.organization_id,
            payload={"run_id": str(run.id), "job_id": str(run.job_id), "reason": reason},
        )
        record_audit(
            self.session,
            actor=AuditActor.system(),
            action="bulk.run_auto_paused",
            organization_id=run.organization_id,
            entity_type="bulk_run",
            entity_id=run.id,
            summary={"reason": reason, **(details or {})},
        )
        self.session.commit()
        logger.info("bulk.run_auto_paused", run_id=str(run.id), reason=reason)
        return BatchResult(status=run.status)
