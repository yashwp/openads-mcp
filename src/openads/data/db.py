"""Engine and session factory. The only file that turns a URL into a connection."""

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from openads.data.models import Base


def make_engine(database_url: str) -> Engine:
    """Create a connection pool for any SQLAlchemy URL.

    pool_pre_ping drops dead connections, which matters for hosted Postgres
    (Neon, RDS) that close idle sockets.
    """
    return create_engine(database_url, pool_pre_ping=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a callable that opens a new Session bound to the engine."""
    return sessionmaker(bind=engine, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    """Create missing tables. Safe to run on every start.

    Good enough while the schema is young. Alembic migrations replace this
    once real data must survive schema changes.
    """
    Base.metadata.create_all(engine)
