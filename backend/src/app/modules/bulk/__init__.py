"""Bulk messaging module (Phase 8): saved campaigns that send one approved template to many
contacts, and never twice to the same number in a run.

A job holds the settings (sender, template, variables, audience) as immutable versions. A run
freezes one version's recipients, template and sender, then the bulk worker sends to them in
batches through the messaging service, so kill switches, rate limits and quality pauses apply.

Public API for other modules: the event names it publishes.
"""

from app.modules.bulk.events import RUN_AUTO_PAUSED, RUN_CREATED
from app.modules.bulk.reports import BulkReport, active_run_counts, bulk_report

__all__ = [
    "RUN_AUTO_PAUSED",
    "RUN_CREATED",
    "BulkReport",
    "active_run_counts",
    "bulk_report",
]
