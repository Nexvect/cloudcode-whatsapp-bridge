# Runbook: offboard an organization

When a client company leaves, or must be stopped (unpaid, abuse, legal request).

## Stop access and sending (reversible)

1. Platform console → Operations → the organization → *Numbers* → status **Suspended**, with a
   reason. Members are locked out at once (they get "not found") and nothing more is sent:
   bulk runs pause themselves, and messages still waiting to go out are marked rejected
   rather than sent. Inbound messages are still stored. The change is in the platform audit
   log.
2. End any open support access grants for the organization.
3. Reactivating (status **Active**) gives members their access back with all their data.
   Paused bulk runs can then be resumed; messages that were rejected are not sent again.

If you only want to stop sending while the client keeps working, pause the organization's
sending instead (`PUT /api/v1/platform/outbound-pauses/organizations/{id}`): a pause holds
messages and sends them after you resume.

## When the client has left for good

1. Ask the client's admin to disconnect their WhatsApp account in Settings → WhatsApp **before**
   you suspend, if they still can. Otherwise their number stays registered to this platform's
   app in Meta until they remove it in Meta Business Suite.
2. Give the client their data if the contract says so: contacts (Contacts → Export CSV) and the
   audit log (Settings → Audit log → Export CSV). A platform admin with support access can
   export on their behalf.
3. Set the status to **Archived**, with the reason.

## Deleting data

There is **no automatic deletion** yet. Messages, contacts, media and audit events stay until
deleted by hand. How long to keep them, and whether audit events must outlive the rest, is a
decision for the owner (contracts, local law). Until that decision is written down, do not
delete anything by hand: an archived organization is invisible to its former members and sends
nothing.
