"""Milestone 1: the server starts and get_campaigns returns valid data."""

from decimal import Decimal

from fastmcp import Client

from openads.core.models import CampaignMetrics, Money
from openads.server import create_server


async def test_get_campaigns_tool_is_registered(settings):
    async with Client(create_server(settings)) as client:
        tools = await client.list_tools()
        assert "get_campaigns" in [t.name for t in tools]


async def test_get_campaigns_returns_campaigns(settings):
    async with Client(create_server(settings)) as client:
        result = await client.call_tool("get_campaigns", {"account_id": "mock-uk"})
        campaigns = result.structured_content["result"]
        assert len(campaigns) == 4
        assert all(c["account_id"] == "mock-uk" for c in campaigns)
        assert campaigns[0]["daily_budget"]["currency"] == "GBP"


def test_derived_metrics():
    m = CampaignMetrics(
        campaign_id="cmp-1001",
        start_date="2026-10-01",
        end_date="2026-10-07",
        impressions=10_000,
        clicks=120,
        spend=Money(amount=Decimal("60.00"), currency="USD"),
        sales=Money(amount=Decimal("240.00"), currency="USD"),
        orders=12,
    )
    assert m.ctr == Decimal("0.012")
    assert m.cpc == Decimal("0.5")
    assert m.acos == Decimal("0.25")
    assert m.roas == Decimal("4")


def test_zero_division_is_safe():
    m = CampaignMetrics(
        campaign_id="x",
        start_date="2026-10-01",
        end_date="2026-10-01",
        spend=Money(amount=Decimal("0"), currency="USD"),
        sales=Money(amount=Decimal("0"), currency="USD"),
    )
    assert m.ctr == 0 and m.cpc == 0 and m.acos == 0 and m.roas == 0
