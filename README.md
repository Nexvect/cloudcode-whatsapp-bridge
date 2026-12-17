# CloudCode WhatsApp Bridge

Multi-tenant platform for businesses to run WhatsApp conversations at scale: a shared team
inbox, bulk messaging, contacts, automation and reporting, connected to each customer's
WhatsApp Business Account through Meta's official Cloud API (Embedded Signup).

> **Status:** Work Package 1 – project foundation. It contains the architecture, the
> building blocks every feature will use, and one complete example module (`organizations`).
> No WhatsApp features yet.

## How it fits together

```
 Browser ──HTTPS──▶ Caddy ──┬── static dashboard (Next.js export)
                            └── /api, /health ──▶ FastAPI ──▶ PostgreSQL (source of truth)
                                                     │             ▲
                                     writes event to │ outbox      │
                                     (same transaction)            │
                                                     ▼             │
                Celery beat ──every 2s──▶ outbox relay ──▶ Redis ──▶ Celery workers
                                                     (queues: default, webhooks, outbound,
                                                      bulk, automation, notifications)
```

Read [docs/architecture.md](docs/architecture.md) first, then the decisions in [docs/adr](docs/adr).

## Repository layout

```
backend/                 FastAPI + Celery (Python 3.13, uv)
  src/app/
    core/                config, logging, errors, ids, time, pagination (no app imports)
    db/                  SQLAlchemy base, sessions, tenant isolation (RLS)
    infrastructure/      outbox, idempotency, redis, web dependencies, task base class
    modules/<feature>/   one folder per business capability: models, schemas, repository,
                         service, routes, tasks, exceptions; public API in __init__.py
    workers/             Celery app, queues, beat schedule, event routing
    api/                 middleware, error handlers, health, versioned router
    main.py              create_app() – the composition root
  migrations/            Alembic
  tests/                 unit / integration / architecture
frontend/                Next.js (static export), TanStack Query, generated API types
deploy/                  Caddy edge, Postgres init, backup/restore scripts
docs/                    architecture, ADRs, guides, runbooks
docker-compose.yml       local development stack
docker-compose.prod.yml  production on a single server
```

## Quick start (Docker)

```bash
cp .env.example .env          # optional: compose already has working local defaults
make up                       # postgres, redis, migrations, api, worker, beat, frontend
```

- Dashboard: http://localhost:3000
- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health/ready
- Emails (Mailpit): http://localhost:8025

Create the first platform administrator, then sign in and create an organization from
**Organizations**:

```bash
docker compose exec api python -m app.cli create-platform-admin --email you@example.com --name "Your Name"
```

## Quick start (without Docker)

Needs Python 3.13 + [uv](https://docs.astral.sh/uv/), Node 22+ with pnpm, a local PostgreSQL 16
and Redis. The app's database user **must not be a superuser** (superusers ignore Row-Level
Security):

```sql
CREATE ROLE cloudcode LOGIN PASSWORD 'cloudcode' NOSUPERUSER CREATEDB;
CREATE DATABASE cloudcode OWNER cloudcode;
```

```bash
make install     # dependencies + git hooks
make migrate
make api         # terminal 1
make worker      # terminal 2
make beat        # terminal 3
make web         # terminal 4
make bootstrap-admin email=you@example.com name="Your Name"   # first platform admin
```

Without Mailpit, set `EMAIL_PROVIDER=console`: invitation and password-reset emails are then
printed in the worker's log.

### WhatsApp without Meta credentials

Local development uses a fake Meta API (`META_CLIENT_MODE=fake`, the default in
`.env.example`). On **Settings → WhatsApp accounts** choose a scenario (standard, Coexistence,
missing permission, expired code) and press **Connect**. To use real Meta, set
`META_CLIENT_MODE=graph`, `META_APP_ID`, `META_APP_SECRET` and
`META_EMBEDDED_SIGNUP_CONFIG_ID`. Fake mode is refused outside local and test environments.

## Everyday commands

| Command | What it does |
| --- | --- |
| `make check` | Everything CI runs: lint, types, tests |
| `make test` | Backend + frontend tests |
| `make migration m="add contacts"` | Draft a migration (always review it) |
| `make migrate-check` | Models vs. migrations drift check, plus downgrade/upgrade |
| `make api-types` | Regenerate frontend types after changing the API |
| `make help` | Everything else |

## Production

One server runs everything (see [docs/guides/single-server-deployment.md](docs/guides/single-server-deployment.md)):

```bash
cp .env.production.example .env.production   # fill in; chmod 600
make prod-build && make prod-migrate && make prod-up
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).
