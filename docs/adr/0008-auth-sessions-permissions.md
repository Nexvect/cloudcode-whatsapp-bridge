# 0008 – Authentication, sessions and permissions

- Status: Accepted
- Date: 2026-12-17

## Context
The dashboard is a static site (ADR 0007) calling the API from the browser. Sessions must
survive a page reload, but a script injected into the page (XSS) must not be able to steal a
long-lived credential. Users can belong to several organizations with different roles, and
platform staff need access to organizations without being their members.

## Decision

**Passwords:** Argon2id (`argon2-cffi`), 12–128 characters, rehash on login when parameters
change. Unknown emails are checked against a dummy hash, so the response time does not reveal
whether an account exists.

**Two tokens:**

| | Access token | Refresh token |
| --- | --- | --- |
| Form | JWT HS256, `aud=cloudcode-api` | 32 random bytes, opaque |
| Lifetime | 15 minutes | 30 days (rotated on every use) |
| Lives in | browser **memory** only | `cc_refresh` cookie: `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth` |
| Stored server-side | no (checked against its session row each request) | only its HMAC-SHA256 hash |

- **Rotation + reuse detection:** each refresh issues a new token. Presenting an already-used
  token (outside a 10 s grace window for parallel tabs) revokes the whole session family.
- **CSRF:** cookie endpoints (`refresh`, `logout`) require `X-CSRF-Token` equal to the
  readable `cc_csrf` cookie (double submit), on top of `SameSite=Strict`.
- **MFA:** TOTP with the secret encrypted at rest (Fernet), replay protection by remembering the
  last used time step, and 10 single-use hashed recovery codes. Login with MFA returns a
  5-minute challenge JWT (`aud=cloudcode-mfa-challenge`) that cannot call the API.
- **Emailed tokens** (invitation, password reset): single use, stored hashed, delivered as
  `#token=` in the URL fragment, which browsers never send to servers.
- **Rate limits** (Redis fixed window) on login, MFA, forgot-password and accept-invitation.

**Permissions:** a code-level catalogue. Roles map to permission sets (`ROLE_PERMISSIONS`).
Routes declare what they need with `require_org_access(Permission.X, platform_permission=...)`,
which resolves the organization from the URL, checks the active membership, and binds the RLS
tenant. Non-members get **404** (an organization's existence is not revealed); members without
the permission get **403**. Platform roles do not inherit client permissions.

**Audit:** sensitive actions write `audit_events` in the same transaction; a trigger makes the
table append-only.

## Consequences
- XSS can still act as the user while the page is open, but cannot take away a credential that
  works later. CSP remains the main XSS defence.
- Every authenticated request costs one indexed lookup of the session row: the price of instant
  logout and revocation.
- The frontend needs a single-flight refresh so parallel 401s do not look like token reuse.
- The UI hides what a role cannot do, but only the API's checks count.
