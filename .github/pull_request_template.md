## What and why

<!-- What does this change do, and why is it needed? Link the issue / spec section. -->

## How it was tested

<!-- Commands run, new tests, screenshots for UI changes. -->

## Checklist

- [ ] `make check` passes locally
- [ ] New tables are tenant-scoped (`TenantMixin`) and have RLS enabled in their migration
- [ ] Migration reviewed by hand (autogenerate is a draft) and downgrade works
- [ ] Side effects go through the outbox, and handlers are idempotent
- [ ] No secrets, tokens or personal data in code, logs, or test fixtures
- [ ] `make api-types` run if the API changed
- [ ] Docs / ADR updated if a decision changed
