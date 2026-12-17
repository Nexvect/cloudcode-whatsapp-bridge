# 0013 – Shared inbox: visibility in queries, history per conversation, live hints over SSE

- Status: Accepted
- Date: 2026-12-17

## Context
Phase 6 turns the stored conversations into a team inbox. Several people work the same
conversations from several WhatsApp numbers, so we need clear rules on who sees and changes
what, a record of who did it, a way for a human to stop automations from answering, and screens
that update without reloading. The spec (.docx) is not in this repository, so the rules below
are our defaults (listed in `docs/HANDOFF.md` for the owner to check).

## Decision

**Every conversation belongs to one team queue.** A new conversation goes to the organization's
default team. With no default team it has no team and only admins see it. A team move needs an
admin or a manager of the current team; an assignee who is not in the new team is unassigned.

**Visibility is a SQL condition, not a UI filter.** `InboxScope.visible()` is added to every
inbox query: admins (`inbox.supervise`) see all; team managers see all of their teams'
conversations; agents see their teams' unassigned conversations and those assigned to them.
Leaving a team hides its conversations at the next request. Hidden conversations answer 404,
like any other record from another tenant.

**Assignment is narrow for agents.** Agents can take an unassigned conversation for themselves
or give back their own. Managers assign members of their team; admins assign any active member
with `inbox.handle` who is in the team (or an admin).

**Every change is a `conversation_events` row** (created, reopened, status, team, assignment,
automation pause/resume) with the actor, before/after values and a reason. These are operational
history, not the audit log. Internal notes (`conversation_notes`) are never sent and cannot be
edited or deleted.

**Customer replies reopen.** A resolved conversation becomes open again and keeps its team. A
pending one goes back to open. An assignee who can no longer handle it is unassigned.

**A human reply pauses automation** for that conversation (`automation_paused_at`), and so does
"take over". It stays paused until someone resumes it explicitly. Phase 7's engine must check
this field before acting.

**Live updates are hints over Server-Sent Events.** After a transaction commits, the inbox
publishes `{id, type, entity_id, ts}` to `realtime:org:{id}` in Redis (an `after_commit`
listener; a rollback drops queued hints). The API process subscribes per open stream and passes
on only hints the person may see: the hint carries the conversation's team and old and new
assignee, and the stream strips those before sending. No message text ever goes over the stream;
the browser just refetches through the normal API, which applies the real rules. The browser
also polls every minute, so a lost hint only delays an update.

**The stream is opened with a one-time ticket.** `EventSource` cannot send an Authorization
header, so the browser first POSTs for a ticket (30 seconds, single use, stored hashed in Redis,
bound to the user, session and organization). The stream re-checks the member and session every
30 seconds and ends with `access_revoked` when they are gone. Streams last at most 15 minutes and
then end with `reconnect`, so long-lived connections never outlive a permission change by long.
Caddy proxies the stream path without buffering or compression.

## Alternatives considered
- **WebSockets:** two-way and harder through proxies; the inbox only needs server-to-browser.
- **Sending content in events:** faster, but every event would need the same permission logic
  as the API and could leak text to someone who just lost access. Hints keep one source of truth.
- **Access token in the stream URL:** URLs end up in logs; a short single-use ticket limits that.
- **Assignment in the audit log:** too noisy for the audit log and needed per conversation anyway.

## Consequences
- One Redis subscription per open browser tab. There is no per-user connection limit yet.
- Hints are best effort. The background sweeper that retries messages does not publish them;
  the slow poll covers it.
- Platform staff cannot open the stream (it needs an organization member).
