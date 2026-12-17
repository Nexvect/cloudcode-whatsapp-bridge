# Contributing

## Workflow

1. Branch from `main`: `feat/contacts-import`, `fix/webhook-signature`.
2. Small commits, present tense: `Add contact import validation`.
3. `make check` must pass before you open a pull request. CI runs the same checks.
4. Fill in the pull request template checklist honestly.

## The rules that keep the architecture healthy

These rules are enforced by tools, so breaking one fails CI.

| Rule | Enforced by |
| --- | --- |
| Layers only import downward: `main → api/workers → modules → infrastructure → db → core` | `import-linter` (`lint-imports`) |
| A module only imports another module's public API (`app.modules.x`, never `app.modules.x.service`) | `tests/architecture` |
| Every tenant table has `organization_id`, goes through `TenantScopedRepository`, and has RLS enabled in its migration | review + `tests/integration/test_tenancy.py` pattern |
| Side effects (sending, notifying, calling Meta) never run inside the request. Write an outbox event in the same transaction instead | review |
| Event handlers are idempotent (`mark_event_processed`) | review + tests |
| Every organization route depends on `require_org_access(Permission.X)`; the org ID comes from the URL, never the body | review + `tests/integration/test_access_control.py` pattern |
| Sensitive changes call `record_audit(...)` in the same transaction | review |
| Strict typing (`mypy --strict`, TypeScript `strict`) | CI |
| No secrets in code, logs or fixtures | `gitleaks`, log redaction |

## Adding a feature module

Copy the shape of `backend/src/app/modules/organizations/`:

```
modules/contacts/
  __init__.py      public API: what other modules may use
  models.py        SQLAlchemy tables (TenantMixin for tenant data)
  schemas.py       Pydantic request/response models (extra="forbid" on input)
  repository.py    database access only
  service.py       business rules + transaction boundary + outbox events
  routes.py        HTTP: parse → call service → shape response. No business logic.
  tasks.py         Celery tasks (thin: open unit_of_work, call the service)
  exceptions.py    domain errors (subclass app.core.errors)
```

Then:

1. Import its models in `migrations/env.py`, and register its router in `app/api/v1/router.py`.
2. Add its event handlers to `app/workers/event_routes.py`.
3. `make migration m="..."`, then **read the migration**. Add `enable_tenant_rls_sql()` for tenant tables.
4. `make api-types` if the API changed.

## Tests

- `tests/unit`: no I/O, fast.
- `tests/integration`: real Postgres + Redis. Each test runs in a savepoint that is rolled back.
- `tests/architecture`: rules about the code itself.

Write the failing test first when fixing a bug.

## Migrations

- Autogenerate is a **draft**. Check types, indexes, constraint names, data backfills and `downgrade()`.
- Never edit a migration that has reached `main`; add a new one.
- Large tables: add columns nullable, backfill in batches, then add constraints (expand → migrate → contract).
