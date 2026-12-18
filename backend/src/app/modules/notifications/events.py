"""Outbox event types published by the notifications module."""

from __future__ import annotations

# One email for one person, sent by a worker after the commit (``notifications`` queue).
EMAIL_REQUESTED = "notifications.email_requested"
