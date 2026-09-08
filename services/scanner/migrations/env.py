"""Alembic environment.

The target URL is resolved in this order:

1. ``-x db_url=...`` passed on the alembic command line
2. ``sqlalchemy.url`` in alembic.ini (normally absent on purpose)
3. ``Settings.database_url`` — i.e. the ``DATABASE_URL`` environment variable

``render_as_batch=True`` keeps the migrations replayable on SQLite, which is
what the offline test suite and the schema-drift check run against.
"""

from __future__ import annotations

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, pool

SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.core.config import get_settings  # noqa: E402
from app.db import models as _models  # noqa: E402,F401  (registers every table)
from app.db.base import Base  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_url() -> str:
    """Resolve the database URL for this migration run."""
    overrides = context.get_x_argument(as_dictionary=True)
    url = overrides.get("db_url")
    if url:
        return url
    url = config.get_main_option("sqlalchemy.url", None)
    if url:
        return url
    return get_settings().database_url


def run_migrations_offline() -> None:
    """Emit SQL to stdout without connecting to a database."""
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        render_as_batch=True,
        include_schemas=False,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live connection."""
    connectable = create_engine(get_url(), poolclass=pool.NullPool)
    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                render_as_batch=True,
                include_schemas=False,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
