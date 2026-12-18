# Runbook: resilience drills

Run these on **staging**, never on production, once before launch and then every quarter.
Write down the date, how long each took, and anything that surprised you.

| Drill | How | What should happen |
|---|---|---|
| Kill a worker mid-run | Start a bulk run of a few hundred test recipients, then `docker compose ... kill worker-bulk` and start it again | Tasks are acknowledged only after they finish (`task_acks_late`, `task_reject_on_worker_lost`), so the batch that was running is delivered again. The run's state machine skips recipients already submitted; nobody gets the message twice. The run finishes. |
| Restart Redis | `docker compose ... restart redis` during normal traffic | `/health/ready` fails for a few seconds, then recovers. Login rate limits reset. Outbox events written meanwhile are published once beat reconnects (they wait in Postgres, not Redis). Webhooks keep being stored. |
| Restart Postgres | `docker compose ... restart postgres` | API returns errors for a few seconds; webhooks that failed are retried by Meta; nothing is half-written because each change is one transaction. |
| Restore a backup | Follow [backup and restore](backup-restore.md) into a scratch database | Restore finishes; counts look right; time it. |
| Rotate encryption keys | Follow [key rotation](key-rotation.md) | Connections stay active; MFA logins work; the command reports the re-encrypted values. |
| Load burst | `python -m app.cli load-webhooks --phone-number-id <test number> --waba-id <test WABA> --requests 2000 --concurrency 50` against staging's own address from inside its network | Every answer is 200; p99 stays well under Meta's timeout (a few seconds); the webhook backlog in the console drains within a minute. |
| Pause and resume | Pause a test number, send a message, resume | The message waits while paused and goes out after resume. |
| Alerts reach a person | Stop the worker for 10 minutes | `OutboxLagHigh` fires and reaches whoever is on call. |

`load-webhooks` refuses any address that is not this machine or a container on its network,
and runs only with `APP_ENV=local` or `test`, so it cannot send to Meta or to production by
mistake.

## Results so far

- 2026-12-18, a developer laptop (not staging): `load-webhooks` sent 1,000 signed webhooks at
  25 at a time to a local API with 2 processes: all answered 200, about 430 per second, p50
  55 ms, p95 87 ms, p99 103 ms. The test number was not connected, so this measured receiving
  and storing webhooks only, not creating conversations.
- Key rotation is covered by automated tests (`tests/integration/test_key_rotation.py`).
- The other drills have not been run yet: they need a staging server.
