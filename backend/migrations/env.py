"""Alembic migration environment.

Every module's models must be imported below, so that ``alembic revision --autogenerate`` and
``alembic check`` can compare them with the database.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# --- Register all models (add one import per module that owns tables) ------------------------
import app.infrastructure.audit.models
import app.infrastructure.idempotency.models
import app.infrastructure.outbox.models
import app.modules.automation.models
import app.modules.bulk.models
import app.modules.contacts.models
import app.modules.identity.models
import app.modules.messaging.models
import app.modules.notifications.models
import app.modules.organizations.models
import app.modules.teams.models
import app.modules.webhooks.models
import app.modules.whatsapp_accounts.models  # noqa: F401
from app.core.config import get_settings
from app.db.base import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database_url() -> str:
    # Allow an explicit URL (e.g. from tests); otherwise use the application settings.
    explicit = config.attributes.get("database_url")
    if isinstance(explicit, str):
        return explicit
    return get_settings().database_url.get_secret_value()


def run_migrations_offline() -> None:
    """Emit SQL to stdout instead of executing it (``alembic upgrade head --sql``)."""
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = config.attributes.get("connection")
    if connectable is None:
        connectable = engine_from_config(
            {"sqlalchemy.url": _database_url()},
            prefix="sqlalchemy.",
            poolclass=pool.NullPool,
        )
        with connectable.connect() as connection:
            _run(connection)
    else:
        _run(connectable)


def _run(connection: object) -> None:
    context.configure(
        connection=connection,  # type: ignore[arg-type]
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
