"""Milestone 3: provider interface, MockProvider, Amazon stub, registry chosen by config."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from openads.config import Settings
from openads.core.errors import ConfigurationError, InvalidRequestError, NotFoundError, ProviderNotAvailableError
from openads.core.models import CampaignState, Money, Provider
from openads.providers.amazon import AmazonProvider
from openads.providers.base import AdProvider
from openads.providers.mock import MockProvider
from openads.providers.mock.search_terms import WINDOW_END, WINDOW_START
from openads.providers.registry import create_provider
from openads.server import create_server

WEEK = (WINDOW_START, WINDOW_START + timedelta(days=6))
READ_TOOLS = sorted([
    "get_campaign", "get_campaigns", "get_keywords", "get_search_terms", "sync_campaigns",
    "find_wasted_spend", "suggest_negative_keywords", "find_keyword_harvest",
    "suggest_bid_changes", "suggest_budget_changes", "generate_report",
    # Milestone 6: planning and audit change nothing; execute_plan is absent by default.
    "get_negative_keywords", "plan_actions", "get_audit_log",
    # Milestone 6.5: accounts, targets, performance, report refresh.
    "get_accounts", "get_targets", "get_campaign_performance", "get_daily_performance", "compare_days",
    "get_targeting_performance", "get_placement_performance", "refresh_reports",
    # Book sales: import KDP downloads from the configured folder, dashboard, profit per book.
    "import_sales_reports", "get_royalty_dashboard", "get_book_profit",
    # Plugin release: the one-call daily brief.
    "get_daily_brief",
    # Goals: what counts as a result. Stored locally; the ad account is not touched.
    "list_conversion_options", "set_account_goal",
    # Change history: snapshots of bids, budgets and states, and what changed between them.
    "track_changes", "get_recent_changes",
    # One-call daily report: totals in dollars, pace, verdicts against break-even, at most 7 actions.
    "get_daily_report",
    # Exact rows for the Parallel Tree dashboard: month, daily, per book.
    "get_dashboard_numbers",
])


def _settings(tmp_path, **overrides) -> Settings:
    return Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'm3.db'}", **overrides)


# Registry ------------------------------------------------------------------


def test_default_provider_is_mock(tmp_path):
    assert isinstance(create_provider(_settings(tmp_path)), MockProvider)


def test_config_selects_amazon(tmp_path, amazon_env):
    assert isinstance(create_provider(_settings(tmp_path, ads_provider="amazon")), AmazonProvider)


def test_provider_without_settings_fails_loudly(tmp_path, no_env_file):
    with pytest.raises(ConfigurationError, match="GOOGLE_ADS_CLIENT_ID"):
        create_provider(_settings(tmp_path, ads_provider="google"))


def test_ads_provider_env_var(monkeypatch):
    monkeypatch.setenv("ADS_PROVIDER", "amazon")
    assert Settings(_env_file=None).ads_provider == Provider.AMAZON


def test_incomplete_adapter_cannot_be_built():
    class HalfDone(AdProvider):
        name = Provider.GOOGLE

        async def get_campaigns(self, account_id):
            return []

    with pytest.raises(TypeError):
        HalfDone()


# MockProvider reads --------------------------------------------------------


async def test_unknown_account_raises():
    with pytest.raises(NotFoundError, match="mock-us"):
        await MockProvider().get_campaigns("nope")


async def test_get_campaign_and_missing_campaign():
    mock = MockProvider()
    assert (await mock.get_campaign("mock-us", "cmp-1002")).name == "Toddler Coloring - Exact Keywords"
    with pytest.raises(NotFoundError):
        await mock.get_campaign("mock-us", "cmp-9999")


async def test_keywords_filter_by_campaign():
    mock = MockProvider()
    assert len(await mock.get_keywords("mock-uk")) == 6
    exact = await mock.get_keywords("mock-uk", "cmp-1002")
    assert {k.id for k in exact} == {"kw-2001", "kw-2002", "kw-2003"}
    assert all(k.bid.currency == "GBP" for k in exact)
    assert await mock.get_keywords("mock-uk", "cmp-1001") == []  # auto campaign


async def test_search_terms_sum_one_week_exactly():
    terms = await MockProvider().get_search_terms("mock-us", *WEEK, campaign_id="cmp-1002")
    winner = next(t for t in terms if t.keyword_id == "kw-2001")
    assert (winner.clicks, winner.orders, winner.impressions) == (41, 15, 1640)
    assert winner.spend == Money(amount=Decimal("23.78"), currency="USD")
    assert winner.sales == Money(amount=Decimal("119.85"), currency="USD")
    assert winner.acos == Decimal("23.78") / Decimal("119.85")


async def test_search_terms_contain_wasted_spend():
    terms = await MockProvider().get_search_terms("mock-us", WINDOW_START, WINDOW_END)
    wasted = {t.query for t in terms if t.orders == 0 and t.clicks > 0}
    assert {"adult coloring book", "free coloring pages printable", "septic tank pump"} <= wasted


async def test_acos_is_undefined_for_spend_without_sales():
    terms = await MockProvider().get_search_terms("mock-us", *WEEK)
    pump = next(t for t in terms if t.query == "septic tank pump")
    assert pump.spend.amount > 0 and pump.sales.amount == 0
    assert pump.acos is None
    assert pump.roas == 0


async def test_search_terms_outside_window_are_empty():
    after = WINDOW_END + timedelta(days=1)
    assert await MockProvider().get_search_terms("mock-us", after, after + timedelta(days=6)) == []


async def test_search_terms_reject_reversed_range():
    with pytest.raises(InvalidRequestError):
        await MockProvider().get_search_terms("mock-us", WINDOW_END, WINDOW_START)


# MockProvider writes -------------------------------------------------------


async def test_update_bid_changes_only_this_instance():
    mock = MockProvider()
    updated = await mock.update_bid("mock-us", "kw-2001", Money(amount=Decimal("0.70"), currency="USD"))
    assert updated.bid.amount == Decimal("0.70")
    assert (await mock.get_keywords("mock-us", "cmp-1002"))[0].bid.amount == Decimal("0.70")
    assert (await MockProvider().get_keywords("mock-us", "cmp-1002"))[0].bid.amount == Decimal("0.60")


async def test_update_bid_rejects_wrong_currency_and_zero():
    mock = MockProvider()
    with pytest.raises(InvalidRequestError, match="currency"):
        await mock.update_bid("mock-uk", "kw-2001", Money(amount=Decimal("0.70"), currency="USD"))
    with pytest.raises(InvalidRequestError):
        await mock.update_bid("mock-uk", "kw-2001", Money(amount=Decimal("0"), currency="GBP"))


async def test_pause_campaign():
    mock = MockProvider()
    paused = await mock.pause_campaign("mock-us", "cmp-1001")
    assert paused.state == CampaignState.PAUSED
    assert (await mock.get_campaign("mock-us", "cmp-1001")).state == CampaignState.PAUSED


# Amazon stub ---------------------------------------------------------------


async def test_amazon_writes_explain_themselves(amazon_env):
    """Amazon reads are live since Milestone 6.5; writes stay off and say so, without any network call."""
    from openads.providers.amazon.settings import AmazonSettings, load

    with pytest.raises(ProviderNotAvailableError, match="not enabled"):
        await AmazonProvider(load(AmazonSettings)).pause_campaign("US", "123")


# MCP tools -----------------------------------------------------------------


async def test_tools_are_read_only(settings):
    async with Client(create_server(settings)) as client:
        names = sorted(t.name for t in await client.list_tools())
        assert names == READ_TOOLS
        assert not {"update_bid", "pause_campaign", "execute_plan"} & set(names)


async def test_default_account_used_when_omitted(tmp_path):
    async with Client(create_server(_settings(tmp_path, default_account_id="mock-uk"))) as client:
        result = await client.call_tool("get_campaigns", {})
        assert result.structured_content["result"][0]["daily_budget"]["currency"] == "GBP"


async def test_search_terms_tool_returns_rounded_ratios(settings):
    async with Client(create_server(settings)) as client:
        result = await client.call_tool(
            "get_search_terms",
            {"start_date": WEEK[0].isoformat(), "end_date": WEEK[1].isoformat(), "campaign_id": "cmp-1002"},
        )
        winner = next(t for t in result.structured_content["result"] if t["keyword_id"] == "kw-2001")
        assert Decimal(str(winner["acos"])) == Decimal("0.1984")  # 23.78 / 119.85, 4 places
        assert {"ctr", "cpc", "roas", "conversion_rate"} <= winner.keys()


async def test_unknown_account_is_a_clean_tool_error(settings):
    async with Client(create_server(settings)) as client:
        with pytest.raises(ToolError, match="Unknown account"):
            await client.call_tool("get_campaigns", {"account_id": "nope"})


async def test_swapping_provider_keeps_tools_identical(tmp_path, amazon_env):
    """The milestone's point: config changes the adapter, never the tools Claude sees."""
    async with Client(create_server(_settings(tmp_path))) as mock_client:
        mock_tools = sorted(t.name for t in await mock_client.list_tools())
    async with Client(create_server(_settings(tmp_path, ads_provider="amazon"))) as amazon_client:
        assert sorted(t.name for t in await amazon_client.list_tools()) == mock_tools


def test_only_providers_import_platform_adapters():
    """Code outside providers/ talks to AdProvider, never to a concrete platform package."""
    import pathlib
    import re

    import openads

    root = pathlib.Path(openads.__file__).parent
    adapter_import = re.compile(r"^\s*(from|import)\s+openads\.providers\.(?!(?:base|registry|mock|multi)\b)\w+", re.M)
    offenders = [
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if not path.relative_to(root).as_posix().startswith("providers/")
        and adapter_import.search(path.read_text(encoding="utf-8"))
    ]
    assert not offenders, offenders
