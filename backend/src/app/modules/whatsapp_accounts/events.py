"""Outbox event types published by this module."""

ONBOARDING_CODE_RECEIVED = "whatsapp.onboarding_code_received"
CONNECTION_REVALIDATION_REQUESTED = "whatsapp.connection_revalidation_requested"
CONNECTION_DISCONNECTED = "whatsapp.connection_disconnected"
TEMPLATE_SYNC_REQUESTED = "whatsapp.template_sync_requested"
# A connection moved to action_required or failed: admins are told (Phase 9 notifications).
CONNECTION_NEEDS_ATTENTION = "whatsapp.connection_needs_attention"
