# 0012 – Contacts: phone-first records, final merges, background CSV jobs

- Status: Accepted
- Date: 2026-12-17

## Context
Businesses without a CRM need one place for the people they talk to on WhatsApp: names,
several numbers, tags, their own fields, and a way to bring a spreadsheet in and take it out.
A contact can also appear twice, once typed in by staff and once from an inbound WhatsApp
message. CSV files are untrusted input, can be large, and a spreadsheet program will run a cell
that starts with `=` as a formula. The spec (.docx) is not in this repository, so the limits and
rules below are our defaults (listed in `docs/HANDOFF.md` for the owner to check).

## Decision

**Phone numbers are the key.** Every number is stored in E.164 form (`phonenumbers`) in
`contact_phone_numbers`, unique per organization, with one primary number per contact and its own
opt-in status and suppression flag. Numbers written without a country code need a default
country; we never guess one. A new inbound WhatsApp sender whose number is already on a contact
joins that contact instead of creating a second one.

**Tags and custom fields belong to the organization.** Custom fields have a fixed key, a label
and a type (text, number, date, yes or no); values are checked against the type. A field is
archived, not deleted, so old values stay readable.

**Duplicates are suggested, merges are explicit and final.** `/contact-duplicates` groups
contacts that share a number (as a phone row or a WhatsApp identity) or an email address. A merge
locks both contacts in id order, moves numbers, WhatsApp identities and tags to the kept contact,
fills only its empty fields, marks the other contact MERGED with `merged_into_id`, writes a
`contact_merge_events` row, an audit entry and an outbox event. The messaging module handles that
event and moves conversations, so contacts never write messaging tables. A merged contact stays
readable for history and cannot be edited. There is no unmerge.

**CSV import is upload, map, preview, start.** The upload is a raw body, capped while it streams,
stored privately under `org/<id>/contact_imports/<job id>`, and hashed; the same file again is
refused unless the caller says it is on purpose. Nothing is written until `start`. The preview
runs the same row rules as the import on the first rows. The `bulk` worker imports in chunks,
commits a checkpoint after each chunk (so a restart continues where it stopped), and runs each
row in a savepoint, so one bad row never stops the file. Every row ends as created, updated,
skipped or failed, and every non-created row is stored with a code and a short excerpt of the
value. Empty cells never erase data, and an import can set opt-in but never suppression. The
uploaded file is deleted once the job ends.

**CSV export is a background job with a frozen filter.** It records the filter and the moment it
was asked for, writes the file in the `bulk` worker, and keeps it for a day. Every cell that
starts with `=`, `+`, `-`, `@`, tab or carriage return gets a leading `'`, including phone
numbers, and the importer strips that `'` so an exported file imports back cleanly. Downloads go
through a five-minute signed link that is recorded in the audit log.

**Isolation as everywhere else.** Every new table carries `organization_id`, composite foreign
keys and FORCE row-level security (ADR 0004). Import and export need `contacts.manage`; reading
needs `contacts.read`. Search uses `pg_trgm` indexes on name, email and number with keyset
pagination.

## Consequences
- A contact can only be imported with a phone number; email-only rows fail with
  `PHONE_MISSING`.
- A merge cannot be undone; the UI asks for confirmation.
- The migration creates the `pg_trgm` extension, so the migration role needs `CREATE` on the
  database (or an admin creates the extension first).
- The preview cannot see duplicates within the same file; the import itself handles them.
- A beat task (`contacts.sweep_jobs`, every 5 minutes) restarts stuck jobs, cancels uploads that
  were never started after a day and deletes expired export files.
