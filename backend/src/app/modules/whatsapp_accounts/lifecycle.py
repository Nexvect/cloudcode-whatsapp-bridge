"""Moving a connection between states: checked, timestamped, and audited (spec 7.6)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.infrastructure.audit import AuditActor, record_audit
from app.infrastructure.outbox import add_event
from app.modules.whatsapp_accounts.events import CONNECTION_NEEDS_ATTENTION
from app.modules.whatsapp_accounts.models import ConnectionState, MetaConnection
from app.modules.whatsapp_accounts.state_machine import check_transition


def move_to(
    session: Session,
    connection: MetaConnection,
    target: ConnectionState,
    *,
    actor: AuditActor,
    reason: str,
    error_code: str | None = None,
    error_message: str | None = None,
    diagnostic: dict[str, Any] | None = None,
) -> None:
    previous = connection.state
    check_transition(previous, target)
    connection.state = target
    connection.state_changed_at = utcnow()
    if target in {ConnectionState.ACTION_REQUIRED, ConnectionState.FAILED}:
        connection.last_error_code = error_code
        connection.last_error_message = error_message
        connection.last_error_diagnostic = diagnostic
    elif target is not ConnectionState.DISCONNECTED:
        connection.last_error_code = None
        connection.last_error_message = None
        connection.last_error_diagnostic = None
    if target is ConnectionState.ACTIVE:
        connection.activated_at = utcnow()
    if target is ConnectionState.DISCONNECTED:
        connection.disconnected_at = utcnow()
    record_audit(
        session,
        actor=actor,
        action="whatsapp.connection_state_changed",
        organization_id=connection.organization_id,
        entity_type="meta_connection",
        entity_id=connection.id,
        summary={
            "state": {"from": previous.value, "to": target.value},
            "reason": reason,
            **({"error_code": error_code} if error_code else {}),
        },
    )
    if target in {ConnectionState.ACTION_REQUIRED, ConnectionState.FAILED} and previous != target:
        add_event(
            session,
            event_type=CONNECTION_NEEDS_ATTENTION,
            aggregate_type="meta_connection",
            aggregate_id=connection.id,
            organization_id=connection.organization_id,
            payload={
                "connection_id": str(connection.id),
                "state": target.value,
                "error_code": error_code,
            },
        )
