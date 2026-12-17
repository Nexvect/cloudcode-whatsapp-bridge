"""Authentication end to end: login, MFA, refresh rotation, logout, password reset, invitations."""

from __future__ import annotations

from datetime import timedelta

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.db.tenancy import platform_scope
from app.infrastructure.audit import AuditEvent
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.outbox import OutboxEvent
from app.modules.identity.models import AuthSession, OrganizationRole, User, UserStatus
from tests.support import PASSWORD, Factory, org_url

pytestmark = pytest.mark.integration

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"


def login(client: TestClient, email: str, password: str = PASSWORD) -> dict[str, object]:
    response = client.post(LOGIN, json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return dict(response.json())


def bearer(token: object) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("cc_csrf") or ""}


def emailed_token(session: Session, event_type: str) -> str:
    """What the email task would put in the link: decrypt the newest event's token."""
    event = session.scalars(
        select(OutboxEvent)
        .where(OutboxEvent.event_type == event_type)
        .order_by(OutboxEvent.id.desc())
    ).first()
    assert event is not None
    return get_secret_box().decrypt(str(event.payload["token_ciphertext"]))


class TestLogin:
    def test_success_returns_access_token_and_sets_secure_cookies(
        self, client: TestClient, factory: Factory
    ) -> None:
        user = factory.user("ali@example.test")
        response = client.post(LOGIN, json={"email": " Ali@Example.TEST ", "password": PASSWORD})

        assert response.status_code == 200
        body = response.json()
        assert body["mfa_required"] is False
        assert body["expires_in"] == 900
        cookies = response.headers.get_list("set-cookie")
        refresh_cookie = next(c for c in cookies if c.startswith("cc_refresh="))
        assert "HttpOnly" in refresh_cookie
        assert "Secure" in refresh_cookie
        assert "SameSite=strict" in refresh_cookie
        assert "Path=/api/v1/auth" in refresh_cookie

        me = client.get("/api/v1/me", headers=bearer(body["access_token"]))
        assert me.status_code == 200
        assert me.json()["user"]["id"] == str(user.id)

    def test_wrong_password_and_unknown_email_look_identical(
        self, client: TestClient, factory: Factory, db_session: Session
    ) -> None:
        factory.user("ali@example.test")
        wrong = client.post(LOGIN, json={"email": "ali@example.test", "password": "nope-nope-nope"})
        unknown = client.post(LOGIN, json={"email": "nobody@example.test", "password": "x"})

        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"]
        assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]
        with platform_scope(db_session):
            failures = db_session.scalars(
                select(AuditEvent).where(AuditEvent.action == "auth.login_failed")
            ).all()
        assert len(failures) == 2

    def test_disabled_user_cannot_sign_in(self, client: TestClient, factory: Factory) -> None:
        factory.user("off@example.test", status=UserStatus.DISABLED)
        response = client.post(LOGIN, json={"email": "off@example.test", "password": PASSWORD})
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "ACCOUNT_DISABLED"

    def test_brute_force_is_rate_limited(self, client: TestClient, factory: Factory) -> None:
        factory.user("ali@example.test")
        codes = [
            client.post(LOGIN, json={"email": "ali@example.test", "password": "guess"}).status_code
            for _ in range(11)
        ]
        assert codes[:10] == [401] * 10
        assert codes[10] == 429
        last = client.post(LOGIN, json={"email": "ali@example.test", "password": PASSWORD})
        assert last.status_code == 429  # even the right password waits out the window
        assert int(last.headers["Retry-After"]) > 0

    def test_garbage_bearer_token_is_rejected(self, client: TestClient) -> None:
        response = client.get("/api/v1/me", headers=bearer("not-a-jwt"))
        assert response.status_code == 401


class TestRefreshAndLogout:
    def test_refresh_rotates_the_cookie(self, client: TestClient, factory: Factory) -> None:
        factory.user("ali@example.test")
        login(client, "ali@example.test")
        first_cookie = client.cookies.get("cc_refresh")

        response = client.post(REFRESH, headers=csrf(client))

        assert response.status_code == 200
        assert client.get("/api/v1/me", headers=bearer(response.json()["access_token"])).is_success
        assert client.cookies.get("cc_refresh") != first_cookie

    def test_refresh_requires_the_csrf_header(self, client: TestClient, factory: Factory) -> None:
        factory.user("ali@example.test")
        login(client, "ali@example.test")
        response = client.post(REFRESH)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "CSRF_CHECK_FAILED"

    def test_reusing_a_rotated_token_revokes_the_whole_session(
        self, client: TestClient, factory: Factory, db_session: Session
    ) -> None:
        factory.user("ali@example.test")
        login(client, "ali@example.test")
        stolen = client.cookies.get("cc_refresh")
        assert stolen is not None
        fresh = client.post(REFRESH, headers=csrf(client)).json()["access_token"]
        # Pretend the rotation happened a minute ago (outside the concurrent-tab grace period).
        db_session.execute(
            update(AuthSession)
            .where(AuthSession.rotated_at.is_not(None))
            .values(rotated_at=utcnow() - timedelta(minutes=1))
        )

        # The thief presents the old (stolen) refresh token. "testserver.local" is how Python's
        # cookie jar stores cookies for a host name without dots.
        client.cookies.set("cc_refresh", stolen, domain="testserver.local", path="/api/v1/auth")
        replay = client.post(REFRESH, headers=csrf(client))

        assert replay.status_code == 401
        # The legitimate user's newest access token stops working too: the family is revoked.
        assert client.get("/api/v1/me", headers=bearer(fresh)).status_code == 401
        with platform_scope(db_session):
            assert db_session.scalars(
                select(AuditEvent).where(AuditEvent.action == "auth.refresh_token_reuse_detected")
            ).one()

    def test_logout_ends_the_session_immediately(
        self, client: TestClient, factory: Factory
    ) -> None:
        factory.user("ali@example.test")
        token = login(client, "ali@example.test")["access_token"]

        assert client.post(LOGOUT, headers=csrf(client)).status_code == 204

        assert client.get("/api/v1/me", headers=bearer(token)).status_code == 401
        assert client.post(REFRESH, headers=csrf(client)).status_code in {401, 403}


class TestMfa:
    def _enable_mfa(self, client: TestClient, headers: dict[str, str]) -> tuple[str, list[str]]:
        setup = client.post("/api/v1/auth/mfa/setup", headers=headers).json()
        assert setup["otpauth_uri"].startswith("otpauth://totp/")
        code = pyotp.TOTP(setup["secret"]).now()
        confirmed = client.post(
            "/api/v1/auth/mfa/setup/confirm", json={"code": code}, headers=headers
        )
        assert confirmed.status_code == 200, confirmed.text
        return setup["secret"], confirmed.json()["recovery_codes"]

    def test_login_requires_second_factor_once_enabled(
        self, client: TestClient, factory: Factory, db_session: Session
    ) -> None:
        user = factory.user("ali@example.test")
        secret, recovery_codes = self._enable_mfa(client, factory.login(user))
        assert len(recovery_codes) == 10
        # The confirmation code used the current time step; the next login code must be newer.
        db_session.execute(update(User).where(User.id == user.id).values(mfa_last_used_step=None))

        step1 = login(client, "ali@example.test")
        assert step1["mfa_required"] is True
        assert step1["access_token"] is None

        code = pyotp.TOTP(secret).now()
        verify = client.post(
            "/api/v1/auth/mfa/verify", json={"mfa_token": step1["mfa_token"], "code": code}
        )
        assert verify.status_code == 200
        assert client.get("/api/v1/me", headers=bearer(verify.json()["access_token"])).is_success

        replay = client.post(
            "/api/v1/auth/mfa/verify", json={"mfa_token": step1["mfa_token"], "code": code}
        )
        assert replay.status_code == 401  # the same 6-digit code cannot be used twice

    def test_recovery_code_works_exactly_once(self, client: TestClient, factory: Factory) -> None:
        user = factory.user("ali@example.test")
        _, recovery_codes = self._enable_mfa(client, factory.login(user))
        mfa_token = login(client, "ali@example.test")["mfa_token"]
        body = {"mfa_token": mfa_token, "recovery_code": recovery_codes[0].upper()}

        assert client.post("/api/v1/auth/mfa/verify", json=body).status_code == 200
        assert client.post("/api/v1/auth/mfa/verify", json=body).status_code == 401

    def test_mfa_token_cannot_be_used_as_access_token(
        self, client: TestClient, factory: Factory
    ) -> None:
        user = factory.user("ali@example.test")
        self._enable_mfa(client, factory.login(user))
        mfa_token = login(client, "ali@example.test")["mfa_token"]
        assert client.get("/api/v1/me", headers=bearer(mfa_token)).status_code == 401


class TestPasswordReset:
    def test_full_reset_flow(
        self, client: TestClient, factory: Factory, db_session: Session
    ) -> None:
        factory.user("ali@example.test")
        old_token = login(client, "ali@example.test")["access_token"]

        assert (
            client.post("/api/v1/auth/forgot-password", json={"email": "ali@example.test"})
        ).status_code == 202
        token = emailed_token(db_session, "identity.password_reset_requested")

        new_password = "a brand new long passphrase"
        reset = client.post(
            "/api/v1/auth/reset-password", json={"token": token, "new_password": new_password}
        )
        assert reset.status_code == 204
        # Every old session ended, the link is single-use, and the new password works.
        assert client.get("/api/v1/me", headers=bearer(old_token)).status_code == 401
        again = client.post(
            "/api/v1/auth/reset-password", json={"token": token, "new_password": new_password}
        )
        assert again.status_code == 422
        assert again.json()["error"]["code"] == "TOKEN_INVALID_OR_EXPIRED"
        assert login(client, "ali@example.test", new_password)["access_token"]

    def test_unknown_email_gets_the_same_answer_and_no_email(
        self, client: TestClient, db_session: Session
    ) -> None:
        response = client.post("/api/v1/auth/forgot-password", json={"email": "no@example.test"})
        assert response.status_code == 202
        assert db_session.scalars(select(OutboxEvent)).first() is None

    def test_outbox_never_stores_the_plain_token(
        self, client: TestClient, factory: Factory, db_session: Session
    ) -> None:
        factory.user("ali@example.test")
        client.post("/api/v1/auth/forgot-password", json={"email": "ali@example.test"})
        token = emailed_token(db_session, "identity.password_reset_requested")
        event = db_session.scalars(select(OutboxEvent)).one()
        assert token not in str(event.payload)


class TestInvitations:
    def test_invite_accept_and_sign_in(
        self, client: TestClient, factory: Factory, db_session: Session
    ) -> None:
        organization, admin_headers = factory.org_with_admin()
        invite = client.post(
            org_url(organization.id, "/users"),
            json={"email": "new@example.test", "full_name": "New Agent", "role": "agent"},
            headers=admin_headers,
        )
        assert invite.status_code == 201, invite.text
        assert invite.json()["status"] == "invited"
        token = emailed_token(db_session, "identity.invitation_created")

        short = client.post(
            "/api/v1/auth/accept-invitation", json={"token": token, "password": "short"}
        )
        assert short.json()["error"]["code"] == "PASSWORD_POLICY"
        accepted = client.post(
            "/api/v1/auth/accept-invitation",
            json={"token": token, "password": "agent passphrase 123"},
        )
        assert accepted.status_code == 200, accepted.text

        access = login(client, "new@example.test", "agent passphrase 123")["access_token"]
        me = client.get("/api/v1/me", headers=bearer(access)).json()
        assert [m["organization_id"] for m in me["memberships"]] == [str(organization.id)]
        assert me["memberships"][0]["role"] == "agent"
        assert "inbox.handle" in me["memberships"][0]["permissions"]
        assert "users.manage" not in me["memberships"][0]["permissions"]

    def test_invitation_cannot_change_an_existing_accounts_password(
        self, client: TestClient, factory: Factory, db_session: Session
    ) -> None:
        organization, admin_headers = factory.org_with_admin()
        factory.user("existing@example.test")
        client.post(
            org_url(organization.id, "/users"),
            json={"email": "existing@example.test", "full_name": "X", "role": "agent"},
            headers=admin_headers,
        )
        token = emailed_token(db_session, "identity.invitation_created")
        client.post(
            "/api/v1/auth/accept-invitation",
            json={"token": token, "password": "attacker chosen password"},
        )
        # The original password still works; the attacker's does not.
        assert login(client, "existing@example.test")["access_token"]
        assert (
            client.post(
                LOGIN,
                json={"email": "existing@example.test", "password": "attacker chosen password"},
            ).status_code
            == 401
        )

    def test_me_lists_only_active_memberships(self, client: TestClient, factory: Factory) -> None:
        first, second = factory.organization(), factory.organization()
        user = factory.member(first, OrganizationRole.MANAGER)
        factory.member(second, OrganizationRole.AGENT, user)
        me = client.get("/api/v1/me", headers=factory.login(user)).json()
        assert {m["organization_id"] for m in me["memberships"]} == {
            str(first.id),
            str(second.id),
        }
