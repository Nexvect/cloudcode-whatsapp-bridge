# 0017. Hardening and launch checks

Status: accepted (Phase 10)

## Context

Phase 10 has to show that the system holds up under load, attack and failure before real
customers use it. Some of that is code (tests, scans, tools); some is work only the owner can
do (Meta App Review, user acceptance testing, a paid penetration test). This ADR records the
code-side choices.

## Decisions

### Every route's access rule is generated, reviewed and tested

- `app/api/inventory.py` reads each route's dependencies and classifies it: public,
  signed in, an organization permission, or a platform permission.
- Public routes must be in a reviewed list with a reason. A new public route fails the
  architecture test until someone adds it on purpose.
- The generated table is committed as `docs/security/route-inventory.md`. A test fails when the
  file is out of date, so every access change shows up in review as a diff.
- An integration test calls every non-public route without a token (expects 401) and as a
  signed-in stranger (expects 404 for organization routes, 403 for platform routes).

### Encryption keys rotate with a command

- `python -m app.cli rotate-encryption-keys` re-encrypts every stored secret with the first
  key in `ENCRYPTION_KEYS`, in batches of 500 rows, locking each batch. It covers Meta tokens,
  onboarding codes, registration PINs, MFA secrets and secrets inside outbox payloads.
- Each module lists its own encrypted columns (`identity/secrets.py`,
  `whatsapp_accounts/secrets.py`); `operations` calls them. No module reads another's tables.

### Load is measured with our own command, not k6 or Locust

- The roadmap names k6 or Locust. Both are new tools to install and maintain, and the part
  that matters first (Meta's webhook burst) needs our signing code anyway.
- `python -m app.cli load-webhooks` signs and sends many webhooks at once and reports status
  codes and p50, p95 and p99 times. It runs only in local or test environments and refuses any
  address that is not this machine or a container next to it.
- Inbox concurrency and a 50,000-recipient bulk run still need a staging server with real
  data volumes; they are listed in the launch checklist.

### Images are scanned in CI

- A `containers` job in the security workflow builds both images for x86 and scans them with
  Trivy (run as a container, like gitleaks). It fails on CRITICAL problems that already have a
  fix and lists HIGH ones. It also runs weekly, because new problems appear in unchanged images.

### Organizations can be suspended and archived by platform staff

- `PUT /platform/operations/organizations/{id}/status` needs `platform.operations.manage` and
  a reason, and is audited. The status already existed and was already enforced (members are
  locked out, sending stops); there was just no way to change it.
- Data is never deleted by this. Retention and deletion are the owner's decision.

## Consequences

- Adding a public endpoint is a deliberate, reviewed act.
- The runbooks in `docs/runbooks/` (incident, rollback, key rotation, offboarding, drills) are
  the operating manual; drills still have to be run on staging.
- `docs/security/asvs-l2.md` and `docs/launch-checklist.md` list what is done, what is only
  partly done and what the owner must decide.
