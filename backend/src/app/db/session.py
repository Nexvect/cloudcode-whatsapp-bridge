"""Database engine, sessions, and the unit-of-work helper.

Transaction rule for the whole codebase:

* **Repositories** add/query/flush. They never commit.
* **Services** own the transaction: one use case = one ``session.commit()`` at the end.
  That is what lets "save the business change" and "write the outbox event" succeed or fail
  together.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def create_db_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
        pool_pre_ping=True,  # transparently replace connections the DB closed
        connect_args={
            # A runaway query should fail, not hold locks forever.
            "options": f"-c statement_timeout={settings.database_statement_timeout_ms}",
            "application_name": settings.app_name,
        },
    )


class Database:
    """Holds the engine and session factory for one process."""

    def __init__(self, settings: Settings) -> None:
        self.engine = create_db_engine(settings)
        self.session_factory = sessionmaker(
            bind=self.engine,
            expire_on_commit=False,  # objects stay readable after commit (we return them as DTOs)
            autoflush=False,
        )

    def dispose(self) -> None:
        self.engine.dispose()


@lru_cache
def get_database() -> Database:
    return Database(get_settings())


@contextmanager
def unit_of_work(database: Database | None = None) -> Iterator[Session]:
    """Open a session for a background job: commit on success, roll back on any error.

    The API uses a request-scoped session instead (see ``app.infrastructure.web.dependencies``).
    """
    session = (database or get_database()).session_factory()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
