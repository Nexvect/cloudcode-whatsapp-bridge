# 0014 – Automation rules: fixed shapes, first match wins, one run per event

- Status: Accepted
- Date: 2026-12-17

## Context
Phase 7 lets a business answer and route conversations without a person: "if the first message
contains 'price', reply with template X and move it to Sales". Rules are written by customers,
run on every inbound message and speak to their customers in their name, so a wrong rule or a
retried task must never send twice, loop, or reach a conversation a person has taken over. The
spec (.docx) is not in this repository, so the rules below are our defaults (listed in
`docs/HANDOFF.md` for the owner to check).

## Decision

**A rule is data, never code.** `automation_rules.definition` is JSON validated by Pydantic
(`modules/automation/definition.py`, `schema_version: 1`). Conditions and actions are a closed
set of shapes: keywords, regex, opening hours, contact tags, first message, message type; reply
text, reply template, move to team, assign person, tag contact, internal note, notify. There are
no expressions or templates that run. At most 10 conditions and 5 actions, one reply, one team
move and one assignment per rule. Team, person, tag, template and number ids are checked when the
rule is saved and again when it runs, because they can be removed in between.

**Regexes are bounded.** Patterns are limited in length, compiled on save, and matched with the
`regex` package and a 50 ms timeout. A timeout counts as no match, so a bad pattern cannot stall
the worker.

**Triggers.** Message received, conversation opened (the customer's first message in the
conversation), conversation reopened, and no reply after N minutes. The first three run from the
`messaging.message_received` outbox event on the `automation` queue. No-reply runs from beat
every 60 seconds and looks back 24 hours.

**First live match wins.** Rules are checked by `priority` (one list per organization, reordered
as a whole). The first live rule whose trigger, numbers and conditions all match acts, and the
rest are skipped. A rule in dry run records what it would have done and does not stop the rules
below it. No match records nothing and leaves the default routing from Phase 6.

**Exactly once per event.** `automation_executions` has a unique `(organization_id,
event_key)`: `message:{message_id}` for message triggers and `no_reply:{rule}:{conversation}:
{waiting since}` for no-reply. The run claims the key with `INSERT … ON CONFLICT DO NOTHING`
under a lock on the conversation row, so a redelivered event or a second worker does nothing.
The reply's outbound command uses `automation:{execution}:{position}` as its correlation key, so
a retried task cannot send the reply twice either.

**Safety checks before acting, in this order:** the conversation is under manual takeover (the
Phase 6 pause), the same rule acted on the same conversation within its cooldown (default 600 s),
or rules already acted on this conversation 10 times in the past hour. Any of these records a
`skipped` run with the reason. Only customer messages trigger rules, so automation replies and
agent replies never loop back.

**Each action is its own savepoint.** A failing action (removed team, person outside the team,
template not sendable) is recorded with an error code and the others still run; the run ends
`succeeded`, `partially_failed` or `failed`. Transient errors (database, broker) roll the whole
task back and Celery retries it, which the event key makes safe. Actions call the existing
services: replies go through `messaging.submit` (rate limits, 24-hour window, kill switches all
apply), team moves, assignments and notes through the inbox rules and show in
`conversation_events` with no actor and the reason `automation_rule`.

**Logs keep no message text.** Executions and action logs keep ids, outcomes and error codes; the
audit log records rule changes without reply text.

## Alternatives considered
- **An expression language (JSONLogic, Jinja, CEL):** flexible, but every new operator becomes a
  way to run slow or unexpected code on our workers. Fixed shapes cover the spec's examples.
- **All matching rules act:** easier to write, but two rules would reply to the same message.
- **Python `re` with a thread timeout:** a catastrophic pattern keeps the CPU busy after the
  thread gives up; `regex` stops the match itself.
- **Drag-and-drop ordering:** nicer, but up/down buttons are keyboard-friendly and simpler to
  test. The API takes the whole order, so drag can be added later without backend changes.
