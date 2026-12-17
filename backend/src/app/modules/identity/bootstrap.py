"""First-run setup: the very first platform super admin cannot be invited by anyone."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.infrastructure.audit import AuditActor, record_audit
from app.modules.identity.models import PlatformRole, User, UserStatus
from app.modules.identity.passwords import hash_password, validate_new_password
from app.modules.identity.repository import UserRepository


def create_platform_admin(session: Session, *, email: str, full_name: str, password: str) -> UUID:
    """Create (or promote) a user to PLATFORM_SUPER_ADMIN. Safe to run twice."""
    email = email.strip().lower()
    validate_new_password(password, email=email)
    users = UserRepository(session)
    user = users.get_by_email(email)
    if user is None:
        user = users.add(User(email=email, full_name=full_name, status=UserStatus.ACTIVE))
    if user.password_hash is None:
        user.password_hash = hash_password(password)
        user.password_changed_at = utcnow()
        user.status = UserStatus.ACTIVE
    users.grant_platform_role(user.id, PlatformRole.SUPER_ADMIN, granted_by=None)
    record_audit(
        session,
        actor=AuditActor.system(),
        action="platform.admin_bootstrapped",
        organization_id=None,
        entity_type="user",
        entity_id=user.id,
    )
    session.commit()
    return user.id
