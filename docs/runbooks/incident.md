# Runbook: incident response

Use this when something is wrong in production: an alert fired, customers report missing or
duplicate messages, the site is down, or you suspect a security problem.

## 1. First five minutes

1. **Say it out loud.** Post in the team channel: what you see, when it started, who is on it.
   One person leads; everyone else helps the lead.
2. **Is anyone being harmed right now?** If messages are going to the wrong people, or a
   number's quality is falling, stop sending first and investigate second:
   - one number: Platform console → Operations → organization → Numbers → *Pause sending*;
   - one organization: `PUT /api/v1/platform/outbound-pauses/organizations/{id}`;
   - everything: `PUT /api/v1/platform/outbound-pauses/platform`.

   A pause **holds** queued messages; nothing is lost and nothing is rejected. Inbound messages
   are always stored. Each pause is audited.
3. **Suspected breach or leaked secret?** Go to [Security incident](#5-security-incident) now.

## 2. Look

| Question | Where |
|---|---|
| Is the API up? | `curl -fsS https://<domain>/health/ready` (checks Postgres and Redis) |
| What do the alerts say? | Prometheus/Alertmanager; rules in `deploy/prometheus/alerts.yml` |
| Background work stuck? | Console → Operations: outbox pending/dead, oldest pending age, queue sizes |
| Webhooks failing? | Console → Operations: webhooks that need a look; `WebhooksFailing` alert |
| Sending failing? | Console overview: outbound outcomes in the last 15 minutes |
| What changed? | `git log` on the server, the last deploy time, recent audit events (Console → Platform audit) |
| Logs | `make prod-logs`, or `docker compose ... logs --since 30m api worker worker-bulk beat` |

Every request has a `request_id` (response header and error body). Search the logs for it.

## 3. Common causes and fixes

| Symptom | Likely cause | Fix |
|---|---|---|
| `/health/ready` fails | Postgres or Redis down, disk full | `docker compose ... ps`; `df -h`; restart the failed service |
| Outbox pending grows, nothing dead | No beat or no worker running | Check that exactly ONE `beat` and at least one `worker` run; restart them |
| Dead events appear | A consumer keeps failing | Read `last_error` in the console, fix the cause, then *Replay* |
| Webhooks unmapped | A number is not connected here, or was disconnected | Reconnect the number; then *Process again* in the console |
| Many `rejected` sends | Meta token expired, template paused, quality red | Check the connection state; reconnect; pause the number if quality is red |
| Everything slow | Database load | `select * from pg_stat_activity where state <> 'idle'`; look for long queries |

## 4. Fix, then roll back if the fix is not obvious

A bad release is fixed fastest by going back: see [rollback](rollback.md). Do not try
untested fixes on production while customers are affected.

## 5. Security incident

1. Contain: pause sending if messages could be misused; suspend an affected organization
   (Console → Operations → organization → status *Suspended*: waiting messages are then
   rejected, not held); end support access grants.
2. Rotate whatever may have leaked: [key rotation](key-rotation.md). If staff accounts may be
   compromised, reset their passwords and MFA.
3. Keep evidence: export the audit log (Console → Platform audit → Export CSV) and save logs
   before they rotate out.
4. Tell the owner. Data-breach notification duties depend on the customers' countries and
   contracts, and are the owner's decision, not the on-call engineer's.

## 6. Afterwards

Write a short report within two working days: timeline, impact (which organizations, how many
messages), root cause, what stopped it, and the follow-up tasks with owners. No blame.
