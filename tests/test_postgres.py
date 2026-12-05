"""Same sync code, real Postgres. Skipped unless OPENADS_TEST_POSTGRES_URL is set.

Point it at a throwaway database: the test drops and recreates the tables.
"""

import os
from decimal import Decimal

import pytest
from dotenv import dotenv_values

from openads.data.db import make_engine, make_session_factory
from openads.data.models import Base
from openads.data.repositories import CampaignSnapshotRepository
from openads.data.sync import sync_campaigns
from openads.providers.mock import MockProvider

# Real env var first, then .env. python-dotenv ships with pydantic-settings.
PG_URL = os.environ.get("OPENADS_TEST_POSTGRES_URL") or dotenv_values(".env").get(
    "OPENADS_TEST_POSTGRES_URL"
)

pytestmark = pytest.mark.skipif(not PG_URL, reason="OPENADS_TEST_POSTGRES_URL not set")


async def test_sync_on_postgres():
    engine = make_engine(PG_URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    try:
        assert (await sync_campaigns(factory, MockProvider(), "mock-uk")).inserted == 4
        assert (await sync_campaigns(factory, MockProvider(), "mock-uk")).updated == 4
        with factory() as s:
            campaigns = CampaignSnapshotRepository(s).latest("mock-uk")
        assert len(campaigns) == 4
        assert campaigns[0].daily_budget.amount == Decimal("10.00")
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
