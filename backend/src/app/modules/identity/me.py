"""``GET /me``: everything the dashboard needs to know about the signed-in person."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.identity.access import Principal
from app.modules.identity.permissions import permissions_for
from app.modules.identity.repository import UserRepository, active_memberships_for_user
from app.modules.identity.schemas import MembershipSummary, MeResponse, UserRead
from app.modules.organizations import OrganizationService, OrganizationStatus


def build_me(session: Session, settings: Settings, principal: Principal) -> MeResponse:
    user = UserRepository(session).get(principal.user_id)
    if user is None:  # pragma: no cover - authenticate() already guarantees the user exists
        raise LookupError
    memberships = active_memberships_for_user(session, principal.user_id)
    organizations = OrganizationService(session, settings).get_many(
        [m.organization_id for m in memberships]
    )
    summaries = [
        MembershipSummary(
            organization_id=m.organization_id,
            organization_name=organizations[m.organization_id].name,
            organization_slug=organizations[m.organization_id].slug,
            role=m.role,
            permissions=sorted(permissions_for(m.role)),
        )
        for m in memberships
        if m.organization_id in organizations
        and organizations[m.organization_id].status is OrganizationStatus.ACTIVE
    ]
    return MeResponse(
        user=UserRead.model_validate(user),
        platform_roles=sorted(principal.platform_roles),
        platform_permissions=sorted(principal.platform_permissions),
        memberships=summaries,
    )
