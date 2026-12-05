"""Milestone 2: snapshots persist, re-sync is idempotent, data round-trips exactly."""

from datetime import UTC, datetime
from decimal import Decimal

from fastmcp import Client
from sqlalchemy import func, select

from openads.config import Settings
from openads.data.models import CampaignSnapshot
from openads.data.repositories import CampaignSnapshotRepository
from openads.data.sync import sync_campaigns
from openads.providers.mock import MockProvider
from openads.server import create_server


def _count(session_factory) -> int:
    with session_factory() as s:
        return s.scalar(select(func.count()).select_from(CampaignSnapshot))


def test_settings_read_database_url_from_env(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/openads")
    assert Settings(_env_file=None).database_url == "postgresql+psycopg://u:p@db:5432/openads"


def test_settings_default_to_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert Settings(_env_file=None).database_url.startswith("sqlite")


async def test_sync_inserts_then_updates_same_day(session_factory):
    first = await sync_campaigns(session_factory, MockProvider(), "mock-uk")
    assert (first.inserted, first.updated, first.total) == (4, 0, 4)

    second = await sync_campaigns(session_factory, MockProvider(), "mock-uk")
    assert (second.inserted, second.updated) == (0, 4)
    assert _count(session_factory) == 4


async def test_new_day_creates_new_snapshot(session_factory):
    day1 = lambda: datetime(2026, 12, 1, 9, tzinfo=UTC)  # noqa: E731
    day2 = lambda: datetime(2026, 12, 2, 9, tzinfo=UTC)  # noqa: E731
    await sync_campaigns(session_factory, MockProvider(), "mock-us", now=day1)
    await sync_campaigns(session_factory, MockProvider(), "mock-us", now=day2)
    assert _count(session_factory) == 8


async def test_round_trip_keeps_money_exact(session_factory):
    await sync_campaigns(session_factory, MockProvider(), "mock-uk")
    with session_factory() as s:
        campaigns = CampaignSnapshotRepository(s).latest("mock-uk")
    assert len(campaigns) == 4
    budget = campaigns[0].daily_budget
    assert budget.amount == Decimal("10.00") and isinstance(budget.amount, Decimal)
    assert budget.currency == "GBP"
    paused = next(c for c in campaigns if c.id == "cmp-1003")
    assert paused.state == "paused" and paused.end_date is not None


async def test_accounts_are_isolated(session_factory):
    await sync_campaigns(session_factory, MockProvider(), "mock-us")
    with session_factory() as s:
        assert CampaignSnapshotRepository(s).latest("mock-uk") == []


async def test_sync_campaigns_tool(settings):
    async with Client(create_server(settings)) as client:
        names = sorted(t.name for t in await client.list_tools())
        assert "sync_campaigns" in names
        result = await client.call_tool("sync_campaigns", {"account_id": "mock-uk"})
        assert result.structured_content["inserted"] == 4
        assert result.structured_content["total"] == 4
