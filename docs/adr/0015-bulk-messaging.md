# 0015 – Bulk messaging: versioned jobs, frozen runs, one message per recipient

- Status: Accepted
- Date: 2026-12-18

## Context
Phase 8 lets a business send an approved template to many contacts at once and run the same
campaign again later. A bulk run speaks to thousands of customers in the business's name and
uses its WhatsApp quality rating, so the dangerous failures are a second copy to the same
person, a message to someone who opted out, a run that keeps sending after the number's quality
drops, and an edit that silently changes a run already in progress. The spec (.docx) is not in
this repository, so the choices below are our defaults (listed in `docs/HANDOFF.md` section 5f
for the owner to check).

## Decision

**A job is data with versions.** `bulk_jobs` holds the name and status (draft, active,
archived). Its settings live in `bulk_job_versions.definition`, JSON validated by Pydantic
(`modules/bulk/definition.py`, `schema_version: 1`): sender number, template, up to 20 variables
(fixed text, contact name, or a contact field, each with an optional fallback), audience (all
contacts, any of some tags, or up to 1000 contact ids, minus excluded tags) and the consent
policy. Saving a changed definition writes a new version; versions are never edited. Jobs carry
a `revision` so two people editing at once get `409 BULK_JOB_CHANGED` instead of overwriting
each other. Only an active job can run; activating checks the template is sendable from that
number and that the variable count matches.

**A run freezes everything it needs.** Starting a run (`POST …/jobs/{id}/runs`, with
`expected_version` so a person never starts a version they did not preview, and an
`Idempotency-Key`) records the job version, sender, template and a row in
`meta_template_snapshots` with the template's content hash. A worker then works out the
audience once and writes one `bulk_run_recipients` row per contact considered, with its
parameters already filled in and its exclusion reason if left out. Editing the job, the
contacts or the template afterwards never changes that list.

**Eligibility has one set of rules, in one place.** `modules/bulk/eligibility.py` is used by
the preview and by run preparation, and gives each left-out contact the first reason that
applies: unavailable, excluded tag, no phone, suppressed, opted out, no recorded consent (unless
the job allows unknown consent), unusable number, duplicate number, missing variable, variable
too long. Opted-out and suppressed numbers are never sent to, whatever the policy.

**One message per recipient, enforced three times.** `UNIQUE (run_id, recipient_identity_key)`
stops the same number entering a run twice. Each recipient is sent through the Messaging Service
with the correlation key `bulk:{recipient_id}`, so if a worker dies after queueing the message but
before marking the recipient, the retry finds the existing message instead of making another.
Batches take recipients with `FOR UPDATE SKIP LOCKED`, so two workers never take the same one.

**Sending goes through the Messaging Service.** The runner never calls Meta. It queues messages
(source `bulk_job`) that the outbound worker sends, so kill switches, number pauses, rate limits,
the 24-hour rules and template checks all apply. The runner keeps at most
`BULK_MAX_IN_FLIGHT` messages waiting at once and sends `BULK_BATCH_SIZE` per batch, so a large
run never floods the outbound queue.

**Runs are a state machine checked between batches.** preparing → queued → running →
completed, with pause_requested → paused, cancel_requested → cancelled, and failed. Pause and
cancel requests take effect at the next batch; cancel marks every waiting recipient cancelled.
One unfinished run per job is enforced by a partial unique index. Beat runs `bulk.tick` every
`BULK_TICK_INTERVAL_SECONDS` to start scheduled runs, continue running ones and re-prepare a run
stuck in preparing for over two minutes.

**Automatic pause, with an alert.** Before every batch the runner checks the sender. If its
quality rating dropped below the rating at the start of the run, it can no longer send, or the
template's content changed in Meta, the run moves to paused with a reason, writes a
`bulk.run_auto_paused` outbox event and a system audit entry. A kill switch or number pause only
holds the run (no recipient fails) until sending is allowed again. Resuming resets the quality
baseline to the current rating, but is refused when the number is red, unavailable or the
template changed (start a new run instead).

**Delivery comes from messages, not copies.** Per-recipient delivery (queued, accepted, sent,
delivered, read, failed) is read from the messages table through a view, so the run monitor and
the inbox can never disagree.

## Consequences
- Re-running a job is cheap and safe, and past runs stay readable exactly as they ran.
- A pause or cancel stops new messages at the next batch; messages already queued (at most
  `BULK_MAX_IN_FLIGHT`) still go out.
- Very large audiences are capped (`BULK_MAX_RECIPIENTS_PER_RUN`, 50,000); a run over the cap
  fails at preparation rather than sending a partial campaign.
- The auto-pause alert is only an outbox event until notifications exist (Phase 9).
