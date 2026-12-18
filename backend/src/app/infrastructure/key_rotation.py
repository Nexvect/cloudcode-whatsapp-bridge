"""Re-encrypt stored secrets with the newest ``ENCRYPTION_KEYS`` key (Phase 10).

Rotation, in short (full steps: ``docs/runbooks/key-rotation.md``):

1. put a new key FIRST in ``ENCRYPTION_KEYS`` and keep the old ones after it, then restart:
   new secrets use the new key, old ones still decrypt;
2. run ``python -m app.cli rotate-encryption-keys``: every stored secret is re-encrypted
   with the new key;
3. remove the old key and restart.

Rows are locked while they are rewritten, so a secret the app changes at the same moment is
never overwritten with an older value. The caller must open ``platform_scope`` because the
tables are tenant-scoped.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.infrastructure.crypto import SecretBox

BATCH = 500


def rotate_columns(
    session: Session, box: SecretBox, *columns: InstrumentedAttribute[str | None]
) -> int:
    """Re-encrypt every non-empty value of ``columns`` (all on one model). Returns values done."""
    model: Any = columns[0].class_
    done = 0
    last_id = None
    while True:
        query = (
            select(model)
            .where(or_(*(column.is_not(None) for column in columns)))
            .order_by(model.id)
            .limit(BATCH)
            .with_for_update()
        )
        if last_id is not None:
            query = query.where(model.id > last_id)
        rows = session.scalars(query).all()
        if not rows:
            return done
        for row in rows:
            for column in columns:
                value = getattr(row, column.key)
                if value:
                    setattr(row, column.key, box.rotate(value))
                    done += 1
        session.flush()
        last_id = rows[-1].id
