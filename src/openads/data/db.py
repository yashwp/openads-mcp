"""Engine, session factory and schema migrations. The only file that turns a URL into a connection."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

#: First migration. Databases built by Milestone 2's create_all match it exactly.
BASELINE_REVISION = "0001"


def make_engine(database_url: str) -> Engine:
    """Create a connection pool for any SQLAlchemy URL.

    pool_pre_ping drops dead connections, which matters for hosted Postgres
    (Neon, RDS) that close idle sockets.
    """
    return create_engine(database_url, pool_pre_ping=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a callable that opens a new Session bound to the engine."""
    return sessionmaker(bind=engine, expire_on_commit=False)


def _alembic_config(connection) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    # Hand Alembic our open connection; the URL (and its password) never enters Alembic's config.
    cfg.attributes["connection"] = connection
    return cfg


def init_db(engine: Engine) -> None:
    """Bring the schema to the latest migration. Safe to run on every start.

    A database created before migrations existed (tables present, no
    alembic_version) is stamped at the baseline first, then upgraded.
    """
    with engine.begin() as connection:
        cfg = _alembic_config(connection)
        tables = set(inspect(connection).get_table_names())
        if "alembic_version" not in tables and "campaign_snapshots" in tables:
            command.stamp(cfg, BASELINE_REVISION)
        command.upgrade(cfg, "head")
