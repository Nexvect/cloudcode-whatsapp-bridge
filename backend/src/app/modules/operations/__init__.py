"""Operations module (Phase 9): the platform console and the Prometheus metrics.

It owns no tables. Platform staff use it to see organizations' health, replay dead background
events, reprocess webhooks, search and export the audit trail across organizations, flip
number-level kill switches and open time-bound support access. Every change is audited.
"""

from app.modules.operations.key_rotation import rotate_encryption_keys
from app.modules.operations.metrics import render_metrics

__all__ = ["render_metrics", "rotate_encryption_keys"]
