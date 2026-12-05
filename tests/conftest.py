"""Shared pytest fixtures. pytest loads this file automatically.

Every test gets its own throwaway SQLite file, so tests never touch the
real database or read the developer's .env.
"""

import pytest

from openads.config import Settings
from openads.data.db import init_db, make_engine, make_session_factory


@pytest.fixture
def settings(tmp_path) -> Settings:
    # _env_file=None tells pydantic-settings to ignore .env for this instance.
    return Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'test.db'}")


@pytest.fixture
def session_factory(settings):
    engine = make_engine(settings.database_url)
    init_db(engine)
    yield make_session_factory(engine)
    engine.dispose()
