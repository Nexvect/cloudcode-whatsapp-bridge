"""Shared test fixtures.

Strategy:

* A dedicated test database is created once per test run and migrated with Alembic, so the tests
  also prove that the migrations work.
* Each test runs inside a transaction that is rolled back at the end, so tests never see each
  other's data and need no cleanup. Services may call ``session.commit()``: with
  ``join_transaction_mode="create_savepoint"`` that only releases a SAVEPOINT inside the outer
  transaction.
"""

from __future__ import annotations

import os

# Test configuration must be set BEFORE the application is imported (settings are cached).
os.environ["APP_ENV_FILE"] = ""  # ignore any local .env file
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("LOG_JSON", "false")
os.environ.setdefault("LOG_LEVEL", "WARNING")
# Test-only secrets (never used anywhere else).
os.environ.setdefault("AUTH_ACCESS_TOKEN_SECRET", "test-access-token-secret-0123456789abcdef")
os.environ.setdefault("AUTH_REFRESH_TOKEN_PEPPER", "test-refresh-token-pepper-0123456789abcdef")
# A throwaway key used only by tests and tooling, never by a real deployment.
os.environ.setdefault(
    "ENCRYPTION_KEYS",
    "cbz2tPUCGXmCmY0Ws1Mg0c7PLdNzm92qHR7ZpM-76R4=",  # gitleaks:allow
)
os.environ.setdefault("EMAIL_PROVIDER", "console")
os.environ.setdefault("STORAGE_BACKEND", "memory")  # files live in a dict during tests
os.environ.setdefault(
    "TEST_DATABASE_URL", "postgresql+psycopg://cloudcode:cloudcode@localhost:5432/cloudcode_test"
)
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.infrastructure.redis import get_redis
from app.infrastructure.web.dependencies import get_db_session
from app.main import create_app
from tests.support import Factory

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _recreate_database(url: str) -> None:
    """Drop and create the test database (connecting to the 'postgres' maintenance DB)."""
    target = make_url(url)
    admin_engine = create_engine(
        target.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=None
    )
    with admin_engine.connect() as connection:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{target.database}" WITH (FORCE)'))
        connection.execute(text(f'CREATE DATABASE "{target.database}"'))
    admin_engine.dispose()


@pytest.fixture(scope="session")
def settings() -> Settings:
    return get_settings()


@pytest.fixture(scope="session")
def engine(settings: Settings) -> Iterator[Engine]:
    url = settings.database_url.get_secret_value()
    _recreate_database(url)

    alembic_config = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_config.attributes["database_url"] = url
    command.upgrade(alembic_config, "head")

    engine = create_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(engine: Engine) -> Iterator[Session]:
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
        autoflush=False,
    )
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def app(db_session: Session) -> FastAPI:
    application = create_app()
    application.dependency_overrides[get_db_session] = lambda: db_session
    return application


@pytest.fixture(autouse=True)
def _clean_redis() -> None:
    """Rate-limit counters live in Redis (test database 15): start every test from zero."""
    get_redis().flushdb()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    # raise_server_exceptions=False: we want to see the 500 response our handler produces.
    # https:// base URL: auth cookies are Secure, and a real browser would not send them over
    # plain http either.
    with TestClient(
        app, base_url="https://testserver", raise_server_exceptions=False
    ) as test_client:
        yield test_client


@pytest.fixture
def factory(db_session: Session, app: FastAPI) -> Iterator[Factory]:
    # The factory signs in with its own client, so its cookies never leak into ``client``.
    with TestClient(app, base_url="https://testserver") as login_client:
        yield Factory(db_session, login_client)
