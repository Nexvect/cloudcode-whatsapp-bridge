# 0011 – Files in messages: private storage, fetched copies, short-lived links

- Status: Accepted
- Date: 2026-12-17

## Context
Customers send images, voice notes, videos, documents and stickers; agents send files back.
Meta only keeps a received file behind a link that expires within minutes and needs our access
token, so we must fetch our own copy in the background. Files are untrusted input: a name can
try to climb directories, a "PNG" can be HTML, and a file served from our domain could run as a
page. Every file belongs to exactly one organization, and no other organization may ever read it.
The spec (.docx) is not in this repository, so the size and type limits below are our defaults.

## Decision

**One private bucket, one prefix per organization.** Files live in S3-compatible storage
(MinIO in docker-compose, S3 or similar in production) behind `infrastructure/storage.py`. Keys
are built only by our code: `org/<organization id>/media/<media id>`. Nothing from the user goes
into a key, so a file name can never reach another prefix. Tests and quick local runs use an
in-memory store; production refuses it.

**One `message_media` row per file**, tenant-scoped with RLS (FORCE) and a composite foreign
key to its message. Its `state` is UPLOADED → AVAILABLE for an agent's upload, PROCESSING →
AVAILABLE for a received file, FAILED (with an `error_code`) when a rule stops it, and DELETED
when someone removes our copy. A check constraint ties AVAILABLE to `available_at`.

**Received files are fetched by a worker, never in the webhook request.** Storing a message
with a file adds a PROCESSING row and an outbox event in the same transaction. A worker on the
new `media` queue asks Meta for the link (passing the phone number ID, so a number can only read
its own files), refuses any link that is not https on a Meta download host before our token goes
there, streams the file with a size cap, checks Meta's SHA-256, checks the first bytes match an
allowed type, and only then stores it. Temporary problems retry with backoff up to
`MEDIA_DOWNLOAD_MAX_ATTEMPTS`; rule breaks fail at once. A sweeper restarts lost downloads.

**Sending a file** is upload (`POST /media`, raw body) then a `media` message. Meta gets its
copy inside the outbound worker, before the message is marked SENDING. That upload is safe to
repeat because nothing reaches the customer until the send. A file can be attached to one
message only, and only if it is an outbound upload of the same organization. Uploads not sent
within a day are deleted by the sweeper.

**Allowlist, checked twice.** Each kind has its own types and size limit (images JPEG/PNG 5 MB,
audio and video 16 MB, documents 100 MB, stickers WebP 500 KB, received only). The declared type
must be on the list and the file's first bytes must match it. SVG and HTML are never accepted.
File names are cleaned and their extension is set from the real type.

**Downloads only through short-lived signed links**, issued after the normal permission check
(`inbox.supervise` today). Links last `MEDIA_DOWNLOAD_URL_TTL_SECONDS` (300 by default), force
`Content-Disposition: attachment` and set the content type from our list, so a file never
renders as a page. Links are signed for `STORAGE_PUBLIC_ENDPOINT_URL`, the address browsers use.

## Consequences
- A file is unreadable by another tenant at three layers: the API (404), RLS, and the key prefix.
- Received files appear a moment after their message; the UI shows `processing` until then.
- MinIO joins the stack. Production needs a bucket and credentials (`STORAGE_*`).
- No retention policy for received files yet; deleting is manual (`DELETE /media/{id}`).
- Antivirus scanning is not done; the type check is not a malware check.
