# 0004 – Postgres as source of truth, Row-Level Security for tenancy

- Status: Accepted
- Date: 2026-12-17

## Context
Many businesses share one database. Leaking one tenant's contacts or messages to another is the
worst possible bug for this product. A single forgotten `WHERE organization_id = ...` must not cause it.

## Decision
- PostgreSQL is the only source of truth. Redis holds only queues, caches and locks. Anything
  in Redis may be lost.
- Tenant tables carry `organization_id` (`TenantMixin`).
- Lock 1: `TenantScopedRepository` filters every query and validates writes.
- Lock 2: RLS with `FORCE ROW LEVEL SECURITY` and a policy on the transaction-local setting
  `app.current_organization_id`. Platform jobs use the explicit `app.bypass_rls` setting.
- The application connects as a **non-superuser** role (superusers bypass RLS).

## Consequences
- A missing filter returns no rows instead of foreign data. This is tested.
- Every request/task must set tenant context. Forgetting it fails closed (empty results).
- Migrations for tenant tables must call `enable_tenant_rls_sql()`. This is on the PR checklist.
