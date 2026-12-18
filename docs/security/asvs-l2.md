# OWASP ASVS Level 2: where we stand

A self-review against the chapters of the OWASP Application Security Verification Standard
(version 4.0.3), level 2. It is **not** a certification and not a substitute for an external
penetration test. "Done" means the code does it and a test or config shows it; "Partly"
names the gap; "Open" needs work or an owner decision.

| Chapter | State | Evidence and gaps |
|---|---|---|
| V1 Architecture | Done | Modular monolith with enforced layers (import-linter); ADRs 0001–0017; tenancy has two locks (filtered repositories and Postgres RLS with FORCE). |
| V2 Authentication | Partly | Argon2id; at least 12 characters, at most 128; not the email; TOTP MFA; login rate limits per email and per IP; same response time for unknown emails. **Gap:** no check against known breached passwords (ASVS 2.1.7); MFA is optional, not required for platform staff. |
| V3 Session management | Done | 15-minute access tokens in memory; rotating HttpOnly, Secure refresh cookie; CSRF double-submit; logout revokes the refresh token; refresh-token reuse ends the session family. |
| V4 Access control | Done | Every route classified in `docs/security/route-inventory.md`; tests prove 401 without a token and 404/403 for strangers on every route; non-members get 404; support access is read-only, time-limited and visible to the organization. |
| V5 Validation, sanitisation, encoding | Done | Pydantic models with `extra="forbid"`; SQLAlchemy parameters only; React escapes output; CSV exports neutralise spreadsheet formulas. |
| V6 Stored cryptography | Done | Secrets encrypted with Fernet (`ENCRYPTION_KEYS`, MultiFernet); rotation command and runbook; refresh tokens and reset tokens stored only as hashes. |
| V7 Errors and logging | Done | One error shape with a `request_id`; no stack traces to clients; structured JSON logs; secrets are `SecretStr` and never logged; audit log for every sensitive change, exportable. |
| V8 Data protection | Partly | Tenant isolation, encrypted secrets, no payloads in the platform console. **Gap:** no retention periods or automatic deletion yet (owner decision); backups must be encrypted at the storage side (S3/EBS settings). |
| V9 Communication | Done | HTTPS only through Caddy with HSTS; Postgres and Redis not exposed outside the Docker network. Database TLS depends on the hosting choice (RDS requires it). |
| V10 Malicious code | Done | gitleaks on every push, pip-audit and pnpm audit, Trivy image scans (CRITICAL with a fix fails the build), locked dependencies. |
| V11 Business logic | Done | Idempotency keys on create endpoints; outbox with idempotent consumers; bulk runs never send one recipient two messages; kill switches at three levels. |
| V12 Files | Done | Media size limits per type; files kept in object storage, not on the web server; CSV imports run in the background with row limits. |
| V13 API | Done | OpenAPI schema generated from the code; CORS off unless origins are configured; webhooks verify Meta's signature. |
| V14 Configuration | Partly | Security headers and a strict Content Security Policy in Caddy; production refuses test-only settings. **Gap:** the policy allows `'unsafe-inline'` scripts and styles because Next.js static export and Meta's SDK need them. |

## Before launch

- An external penetration test, if the budget allows (roadmap Phase 10).
- Decide whether MFA is required for platform staff and organization admins.
- Decide retention periods (messages, media, audit events).
