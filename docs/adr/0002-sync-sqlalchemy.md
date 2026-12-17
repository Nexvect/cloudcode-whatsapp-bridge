# 0002 – Synchronous SQLAlchemy

- Status: Accepted
- Date: 2026-12-17

## Context
FastAPI supports async endpoints, but Celery tasks are synchronous. Mixing async and sync
database code means two session setups, two sets of patterns, and subtle bugs (blocking calls
inside the event loop, lazy loads failing under async).

## Decision
Use synchronous SQLAlchemy 2.x (psycopg 3) everywhere. Route handlers are plain `def`, which
FastAPI runs in a threadpool. The same services and repositories run in the API and in workers.

## Consequences
- One way to write data access, shared by API and workers.
- Concurrency per API process is bounded by the threadpool + connection pool. This is fine for this
  workload, since slow work (Meta calls, bulk sends) runs in Celery, not in requests.
- Revisit if profiling shows the API is limited by waiting on I/O inside requests.
