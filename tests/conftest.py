"""Shared pytest fixtures. pytest loads this file automatically.

Every test gets its own throwaway SQLite file, so tests never touch the
real database or read the developer's .env.
"""

import pytest

from openads.config import Settings
from openads.data.db import init_db, make_engine, make_session_factory


@pytest.fixture(autouse=True)
def _isolated_install(monkeypatch):
    """No test sees the developer's installed-mode folder or platform selection."""
    for key in ("OPENADS_HOME", "ADS_PROVIDERS", "ALLOWED_ACCOUNTS", "SALES_ENABLED"):
        monkeypatch.delenv(key, raising=False)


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


FAKE_AMAZON = {
    "AMAZON_ADS_CLIENT_ID": "amzn1.application-oa2-client.test0000",
    "AMAZON_ADS_CLIENT_SECRET": "test-client-secret-SHOULD-NOT-LEAK",
    "AMAZON_ADS_REFRESH_TOKEN": "Atzr|test-refresh-token-SHOULD-NOT-LEAK",
}


@pytest.fixture
def no_env_file(tmp_path, monkeypatch):
    """Run from an empty directory so no real .env is read, and clear Amazon vars."""
    monkeypatch.chdir(tmp_path)
    for key in [*FAKE_AMAZON, "AMAZON_ADS_REGION", "AMAZON_ADS_REDIRECT_URI", "GOOGLE_ADS_CLIENT_ID",
                "GOOGLE_ADS_CLIENT_SECRET", "GOOGLE_ADS_REFRESH_TOKEN", "GOOGLE_ADS_LOGIN_CUSTOMER_ID",
                "META_ADS_ACCESS_TOKEN", "META_ADS_APP_SECRET"]:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def amazon_env(no_env_file, monkeypatch):
    """Well-formed fake Amazon credentials. Nothing here is real."""
    for key, value in FAKE_AMAZON.items():
        monkeypatch.setenv(key, value)
    return dict(FAKE_AMAZON)
