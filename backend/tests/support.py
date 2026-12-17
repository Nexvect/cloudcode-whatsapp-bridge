"""Test helpers: build users, organizations and memberships, and sign in through the real API.

Rows are inserted directly (fast). Signing in goes through ``POST /auth/login``, so every test
that uses ``login`` also exercises the real authentication path.
"""

from __future__ import annotations

from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.db.tenancy import platform_scope
from app.modules.identity.models import (
    MembershipStatus,
    OrganizationMembership,
    OrganizationRole,
    PlatformRole,
    PlatformRoleAssignment,
    User,
    UserStatus,
)
from app.modules.identity.passwords import hash_password
from app.modules.organizations.models import Organization

PASSWORD = "correct horse battery staple"
# Argon2 is slow on purpose; hash the shared test password once, not for every user.
_PASSWORD_HASH = hash_password(PASSWORD)


class Factory:
    def __init__(self, session: Session, client: TestClient) -> None:
        self.session = session
        self.client = client
        self._counter = 0

    def _next(self) -> int:
        self._counter += 1
        return self._counter

    def organization(self, slug: str | None = None) -> Organization:
        slug = slug or f"org-{self._next()}"
        organization = Organization(name=slug.title(), slug=slug)
        self.session.add(organization)
        self.session.flush()
        return organization

    def user(
        self,
        email: str | None = None,
        *,
        platform_role: PlatformRole | None = None,
        status: UserStatus = UserStatus.ACTIVE,
    ) -> User:
        user = User(
            email=email or f"user{self._next()}@example.test",
            full_name="Test Person",
            password_hash=_PASSWORD_HASH,
            status=status,
        )
        self.session.add(user)
        self.session.flush()
        if platform_role is not None:
            self.session.add(PlatformRoleAssignment(user_id=user.id, role=platform_role))
            self.session.flush()
        return user

    def member(
        self,
        organization: Organization,
        role: OrganizationRole,
        user: User | None = None,
        *,
        status: MembershipStatus = MembershipStatus.ACTIVE,
    ) -> User:
        user = user or self.user()
        with platform_scope(self.session):  # test setup writes across tenants
            self.session.add(
                OrganizationMembership(
                    organization_id=organization.id,
                    user_id=user.id,
                    role=role,
                    status=status,
                    accepted_at=utcnow() if status is MembershipStatus.ACTIVE else None,
                )
            )
            self.session.flush()
        return user

    def login(self, user: User, password: str = PASSWORD) -> dict[str, str]:
        """Sign in through the API; return the Authorization header for later requests."""
        response = self.client.post(
            "/api/v1/auth/login", json={"email": user.email, "password": password}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["mfa_required"] is False
        return {"Authorization": f"Bearer {body['access_token']}"}

    def org_with_admin(self) -> tuple[Organization, dict[str, str]]:
        organization = self.organization()
        admin = self.member(organization, OrganizationRole.ADMIN)
        return organization, self.login(admin)


def org_url(organization_id: UUID, path: str = "") -> str:
    return f"/api/v1/organizations/{organization_id}{path}"
