"""Signed, short-lived tokens (JWT, HS256).

* access token (15 min): sent as ``Authorization: Bearer`` on every API call. Stateless to
  verify, but we still check the session is not revoked (logout must work immediately).
* MFA challenge (5 min): proves "password was correct" between the two login steps. It cannot
  be used as an access token: different audience, and we validate the audience.

Security details that matter:
* ``algorithms=["HS256"]`` is fixed. Never let the token header choose (the "alg=none" attack).
* exp/iat/sub/aud/iss are REQUIRED claims; a token missing one is rejected.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

import jwt

from app.core.config import Settings
from app.core.errors import AuthenticationRequiredError
from app.core.time import utcnow

_ALGORITHM = "HS256"
_ACCESS_AUDIENCE = "cloudcode-api"
_MFA_AUDIENCE = "cloudcode-mfa-challenge"


@dataclass(frozen=True, slots=True)
class AccessClaims:
    user_id: UUID
    session_family_id: UUID


def _encode(settings: Settings, claims: dict[str, object], ttl_seconds: int) -> str:
    now = utcnow()
    payload = {
        **claims,
        "iss": settings.app_name,
        "iat": now,
        "exp": now + timedelta(seconds=ttl_seconds),
    }
    return jwt.encode(
        payload, settings.auth_access_token_secret.get_secret_value(), algorithm=_ALGORITHM
    )


def _decode(settings: Settings, token: str, audience: str) -> dict[str, object]:
    try:
        return jwt.decode(
            token,
            settings.auth_access_token_secret.get_secret_value(),
            algorithms=[_ALGORITHM],
            audience=audience,
            issuer=settings.app_name,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except jwt.InvalidTokenError as exc:
        raise AuthenticationRequiredError from exc


def issue_access_token(settings: Settings, *, user_id: UUID, session_family_id: UUID) -> str:
    return _encode(
        settings,
        {"sub": str(user_id), "sid": str(session_family_id), "aud": _ACCESS_AUDIENCE},
        settings.auth_access_token_ttl_seconds,
    )


def decode_access_token(settings: Settings, token: str) -> AccessClaims:
    claims = _decode(settings, token, _ACCESS_AUDIENCE)
    try:
        return AccessClaims(
            user_id=UUID(str(claims["sub"])), session_family_id=UUID(str(claims["sid"]))
        )
    except (KeyError, ValueError) as exc:
        raise AuthenticationRequiredError from exc


def issue_mfa_challenge(settings: Settings, *, user_id: UUID) -> str:
    return _encode(
        settings,
        {"sub": str(user_id), "aud": _MFA_AUDIENCE},
        settings.auth_mfa_challenge_ttl_seconds,
    )


def decode_mfa_challenge(settings: Settings, token: str) -> UUID:
    claims = _decode(settings, token, _MFA_AUDIENCE)
    try:
        return UUID(str(claims["sub"]))
    except ValueError as exc:
        raise AuthenticationRequiredError from exc
