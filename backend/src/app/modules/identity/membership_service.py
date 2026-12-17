"""Organization members: list, invite, change role, deactivate/reactivate (spec section 21.2).

Rules worth knowing:
* Inviting an email that has no account creates a PENDING user; the invitation link lets them
  set a password. Inviting an existing account only adds a membership.
* An organization can never lose its last active Client Admin (nobody could manage it).
* Deactivating a membership blocks access to THIS organization at the next request (every
  request re-checks membership), without touching the person's other organizations.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.pagination import Page, PageParams
from app.core.time import utcnow
from app.infrastructure import outbox
from app.infrastructure.audit import record_audit
from app.infrastructure.crypto import SecretBox, hash_token, new_token
from app.modules.identity.access import OrgAccess
from app.modules.identity.events import INVITATION_CREATED
from app.modules.identity.exceptions import (
    LastAdminError,
    MemberAlreadyExistsError,
    MemberNotFoundError,
)
from app.modules.identity.models import (
    AuthToken,
    AuthTokenPurpose,
    MembershipStatus,
    OrganizationMembership,
    OrganizationRole,
    User,
    UserStatus,
)
from app.modules.identity.repository import (
    AuthTokenRepository,
    MembershipRepository,
    UserRepository,
)
from app.modules.identity.schemas import InviteMemberRequest, MemberRead, UpdateMemberRequest


def _to_read(membership: OrganizationMembership, user: User) -> MemberRead:
    return MemberRead(
        membership_id=membership.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=membership.role,
        status=membership.status,
        mfa_enabled=user.mfa_enabled,
        invited_at=membership.invited_at,
        accepted_at=membership.accepted_at,
    )


class MembershipService:
    def __init__(self, session: Session, settings: Settings, secret_box: SecretBox) -> None:
        self.session = session
        self.settings = settings
        self.secret_box = secret_box
        self.users = UserRepository(session)
        self.tokens = AuthTokenRepository(session)

    def _members(self, access: OrgAccess) -> MembershipRepository:
        return MembershipRepository(self.session, access.organization_id)

    def list_members(self, access: OrgAccess, params: PageParams) -> Page[MemberRead]:
        rows = self._members(access).list_with_users(limit=params.limit + 1, after=params.after)
        items = [_to_read(membership, user) for membership, user in rows[: params.limit]]
        has_more = len(rows) > params.limit
        return Page(items=items, next_cursor=items[-1].membership_id if has_more else None)

    def get_member(self, access: OrgAccess, user_id: UUID) -> MemberRead:
        membership, user = self._load(access, user_id)
        return _to_read(membership, user)

    def _load(self, access: OrgAccess, user_id: UUID) -> tuple[OrganizationMembership, User]:
        membership = self._members(access).get_for_user(user_id)
        user = self.users.get(user_id) if membership else None
        if membership is None or user is None:
            raise MemberNotFoundError
        return membership, user

    def invite(self, access: OrgAccess, data: InviteMemberRequest) -> MemberRead:
        members = self._members(access)
        user = self.users.get_by_email(data.email)
        if user is None:
            user = self.users.add(
                User(email=data.email, full_name=data.full_name, status=UserStatus.PENDING)
            )

        membership = members.get_for_user(user.id)
        if membership is not None and membership.status is not MembershipStatus.INVITED:
            raise MemberAlreadyExistsError
        if membership is None:
            membership = members.add(
                OrganizationMembership(
                    organization_id=access.organization_id,
                    user_id=user.id,
                    role=data.role,
                    status=MembershipStatus.INVITED,
                    invited_by_user_id=access.principal.user_id,
                )
            )
        else:  # still pending: update the role and send a fresh link
            membership.role = data.role
            membership.invited_at = utcnow()

        self._issue_invitation(access, user)
        record_audit(
            self.session,
            actor=access.audit_actor,
            action="membership.invited",
            organization_id=access.organization_id,
            entity_type="membership",
            entity_id=membership.id,
            summary={"user_id": str(user.id), "role": data.role.value},
        )
        self.session.commit()
        return _to_read(membership, user)

    def _issue_invitation(self, access: OrgAccess, user: User) -> None:
        now = utcnow()
        self.tokens.invalidate_unused(
            user.id, AuthTokenPurpose.INVITATION, now, organization_id=access.organization_id
        )
        token = new_token()
        pepper = self.settings.auth_refresh_token_pepper.get_secret_value()
        self.tokens.add(
            AuthToken(
                user_id=user.id,
                purpose=AuthTokenPurpose.INVITATION,
                token_hash=hash_token(token, pepper),
                organization_id=access.organization_id,
                expires_at=now + timedelta(seconds=self.settings.auth_invitation_ttl_seconds),
            )
        )
        outbox.add_event(
            self.session,
            event_type=INVITATION_CREATED,
            aggregate_type="user",
            aggregate_id=user.id,
            organization_id=access.organization_id,
            payload={
                "user_id": str(user.id),
                "organization_id": str(access.organization_id),
                "invited_by": access.principal.full_name,
                "token_ciphertext": self.secret_box.encrypt(token),
            },
        )

    def update(self, access: OrgAccess, user_id: UUID, data: UpdateMemberRequest) -> MemberRead:
        membership, user = self._load(access, user_id)
        before = {"role": membership.role.value, "status": membership.status.value}

        loses_admin = membership.role is OrganizationRole.ADMIN and (
            (data.role is not None and data.role is not OrganizationRole.ADMIN)
            or data.status is MembershipStatus.DEACTIVATED
        )
        if (
            loses_admin
            and membership.status is MembershipStatus.ACTIVE
            and self._members(access).count_active_admins(excluding_user_id=user_id) == 0
        ):
            raise LastAdminError

        if data.role is not None:
            membership.role = data.role
        if data.status is MembershipStatus.DEACTIVATED:
            membership.status = MembershipStatus.DEACTIVATED
            membership.deactivated_at = utcnow()
        elif data.status is MembershipStatus.ACTIVE and (
            membership.status is MembershipStatus.DEACTIVATED
        ):
            # Someone who never accepted goes back to "invited", not straight to active.
            membership.status = (
                MembershipStatus.ACTIVE if membership.accepted_at else MembershipStatus.INVITED
            )
            membership.deactivated_at = None

        after = {"role": membership.role.value, "status": membership.status.value}
        if after != before:
            record_audit(
                self.session,
                actor=access.audit_actor,
                action="membership.updated",
                organization_id=access.organization_id,
                entity_type="membership",
                entity_id=membership.id,
                summary={"user_id": str(user_id), "before": before, "after": after},
            )
        self.session.commit()
        return _to_read(membership, user)

    def is_active_member(self, access: OrgAccess, user_id: UUID) -> bool:
        membership = self._members(access).get_for_user(user_id)
        return membership is not None and membership.status is not MembershipStatus.DEACTIVATED
