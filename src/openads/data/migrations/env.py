"""Alembic environment. Used by both the CLI (`uv run alembic ...`) and init_db() at startup.

The database URL comes from DATABASE_URL via Settings, never from alembic.ini,
so there is one source of truth and no password in a config file.
"""

from alembic import context

from openads.config import get_settings
from openads.data.db import make_engine
from openads.data.models import Base  # importing the package registers every table

target_metadata = Base.metadata


def _configure_and_run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,  # SQLite cannot ALTER most columns; batch mode rebuilds the table instead
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # init_db() passes its own open connection; the CLI opens one from DATABASE_URL.
    connection = context.config.attributes.get("connection")
    if connection is not None:
        _configure_and_run(connection)
        return
    engine = make_engine(get_settings().database_url)
    with engine.connect() as conn:
        _configure_and_run(conn)
    engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline (SQL script) mode is not supported. Run against a database.")
run_migrations_online()
