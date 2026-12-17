"""FastAPI dependencies shared by every module's routes."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import ValidationFailedError
from app.db.session import get_database

_IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,255}$")


def get_db_session() -> Iterator[Session]:
    """One session per request. Services commit; anything left uncommitted is rolled back."""
    session = get_database().session_factory()
    try:
        yield session
    finally:
        session.close()


def get_idempotency_key(
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Unique key (e.g. a UUID) so a retried request is not applied twice.",
        ),
    ] = None,
) -> str | None:
    if idempotency_key is None:
        return None
    if not _IDEMPOTENCY_KEY_PATTERN.fullmatch(idempotency_key):
        raise ValidationFailedError(
            "Idempotency-Key must be 8-255 characters of letters, digits, '.', '_', ':' or '-'."
        )
    return idempotency_key


DbSession = Annotated[Session, Depends(get_db_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]
IdempotencyKey = Annotated[str | None, Depends(get_idempotency_key)]
