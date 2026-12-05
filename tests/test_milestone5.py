"""Milestone 5: analytics formulas and reports.

Expected numbers were worked out by hand from the mock data before the code
ran (mock search terms repeat every 7 days, so any 7-day window has the same totals):

    account week: spend 94.94, sales 263.67 (33 orders x 7.99), ACOS 0.3601
    wasted spend: 9.36 + 8.80 + 6.24 + 2.70 = 27.10
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastmcp import Client

from openads.analytics import ReportKind, Thresholds, analyze, build_report, render_markdown, write_report
from openads.analytics.bids import suggest_bid_changes, suggested_bid
from openads.analytics.budgets import suggest_budget_changes
from openads.analytics.harvesting import find_harvest_candidates
from openads.analytics.negatives import suggest_negatives
from openads.analytics.reports import report_periods
from openads.analytics.summary import compare, sum_money, summarize
from openads.analytics.waste import find_wasted_spend
from openads.config import Settings
from openads.core.models import (
    Campaign,
    CampaignMetrics,
    CampaignState,
    CampaignType,
    Keyword,
    KeywordState,
    MatchType,
    Money,
    Provider,
    SearchTerm,
)
from openads.mcp.tools import ToolDeps
from openads.providers.mock import MockProvider
from openads.server import create_server

T = Thresholds()  # target ACOS 0.40
WEEK = (date(2026, 11, 28), date(2026, 12, 4))  # last 7 days of the mock window


def usd(x) -> Money:
    return Money(amount=Decimal(str(x)), currency="USD")


def term(query, clicks, orders, spend, sales, campaign="c1", keyword_id=None) -> SearchTerm:
    return SearchTerm(
        provider=Provider.MOCK, account_id="a", campaign_id=campaign, ad_group_id="ag", keyword_id=keyword_id,
        query=query, start_date=WEEK[0], end_date=WEEK[1], impressions=clicks * 50,
        clicks=clicks, orders=orders, spend=usd(spend), sales=usd(sales),
    )


def kw(id, text, match=MatchType.EXACT, bid="1.00", state=KeywordState.ENABLED, campaign="c1") -> Keyword:
    return Keyword(id=id, provider=Provider.MOCK, account_id="a", campaign_id=campaign, ad_group_id="ag",
                   text=text, match_type=match, state=state, bid=usd(bid))


# Bid formula ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("bid", "acos", "orders", "expected"),
    [
        ("1.00", "0.50", 5, "0.80"),   # 1.00 x 0.40/0.50
        ("1.00", "0.32", 5, "1.25"),   # 1.00 x 0.40/0.32
        ("1.00", "0.10", 5, "1.30"),   # x4 clamped to +30%
        ("1.00", "2.00", 5, "0.70"),   # x0.2 clamped to -30%
        ("1.00", None, 0, "0.70"),     # no orders: -30%
        ("0.02", None, 0, "0.02"),     # never below min bid
        ("0.55", None, 0, "0.39"),     # 0.385 rounds UP on a cut (smaller change)
        ("1.00", "0.3369", 6, "1.18"), # 1.1873 rounds DOWN on a raise (smaller change)
    ],
)
def test_suggested_bid_formula(bid, acos, orders, expected):
    a = None if acos is None else Decimal(acos)
    assert suggested_bid(Decimal(bid), a, orders, T) == Decimal(expected)


def test_bid_guardrail_never_exceeded():
    """Sweep bids and ACOS values: no suggestion moves more than max_bid_change."""
    for cents in range(3, 400, 7):
        bid = Decimal(cents) / 100
        for acos_pct in range(1, 300, 3):
            new = suggested_bid(bid, Decimal(acos_pct) / 100, 3, T)
            if new > T.min_bid:
                assert abs(new - bid) / bid <= T.max_bid_change, (bid, acos_pct, new)


def test_bid_changes_need_enough_clicks_and_skip_noise():
    keywords = [kw("k1", "few clicks"), kw("k2", "on target"), kw("k3", "paused", state=KeywordState.PAUSED)]
    terms = [
        term("few clicks", 9, 0, "9.00", "0", keyword_id="k1"),              # below 10 clicks
        term("on target", 20, 5, "16.00", "40.00", keyword_id="k2"),         # ACOS 0.40 exactly
        term("paused", 50, 0, "50.00", "0", keyword_id="k3"),                # paused keyword
    ]
    assert suggest_bid_changes(terms, keywords, T) == []


def test_bid_changes_aggregate_all_terms_of_a_keyword():
    keywords = [kw("k1", "septic tank maintenance log", MatchType.BROAD, "0.85")]
    terms = [
        term("septic tank maintenance record book", 8, 2, "6.40", "15.98", keyword_id="k1"),
        term("septic tank pump", 12, 0, "9.36", "0", keyword_id="k1"),
    ]
    (rec,) = suggest_bid_changes(terms, keywords, T)
    assert (rec.clicks, rec.orders) == (20, 2)
    assert rec.acos == Decimal("15.76") / Decimal("15.98")
    assert rec.suggested_bid.amount == Decimal("0.60") and rec.action == "decrease"
    assert "Capped at 30%" in rec.reason


# Waste, negatives, harvest -------------------------------------------------


def test_waste_threshold_and_order():
    terms = [
        term("seven clicks", 7, 0, "5.00", "0"),     # under 8 clicks: not judged
        term("small", 8, 0, "2.00", "0"),
        term("big", 12, 0, "9.00", "0"),
        term("sells", 20, 1, "9.00", "7.99"),
    ]
    waste = find_wasted_spend(terms, T, "USD")
    assert [i.query for i in waste.items] == ["big", "small"]
    assert waste.total == usd("11.00")


def test_negatives_skip_exact_keyword_own_text():
    keywords = [kw("k1", "Jumbo Coloring Book", MatchType.EXACT), kw("k2", "septic log", MatchType.BROAD)]
    terms = [
        term("jumbo  coloring book", 12, 0, "6.24", "0", keyword_id="k1"),  # exact keyword itself: bid issue
        term("septic tank pump", 12, 0, "9.36", "0", keyword_id="k2"),      # broad match leak: negative
        term("free pages", 9, 0, "2.70", "0"),                              # auto targeting: negative
        term("free pages", 9, 0, "2.70", "0"),                              # duplicate collapses
    ]
    assert [(n.query, n.match_type) for n in suggest_negatives(terms, keywords, T)] == [
        ("septic tank pump", "negative_exact"),
        ("free pages", "negative_exact"),
    ]


def test_harvest_rules():
    keywords = [kw("k1", "toddler coloring book", MatchType.EXACT), kw("k2", "septic", MatchType.PHRASE)]
    terms = [
        term("toddler coloring book", 27, 6, "12.15", "47.94"),             # already an exact keyword
        term("kids ages 2-4", 15, 3, "6.00", "23.97"),                      # harvest
        term("one order", 10, 1, "2.00", "7.99"),                           # too few orders
        term("too expensive", 8, 2, "6.40", "15.98"),                       # ACOS 0.4005 > 0.40
        term("septic log book", 17, 6, "16.15", "47.94", keyword_id="k2"),  # phrase match: harvest
    ]
    result = find_harvest_candidates(terms, keywords, T)
    assert [(h.query, str(h.suggested_bid.amount)) for h in result] == [("septic log book", "0.95"), ("kids ages 2-4", "0.40")]


# Budgets -------------------------------------------------------------------


def _campaign(id, budget, state=CampaignState.ENABLED) -> Campaign:
    return Campaign(id=id, provider=Provider.MOCK, account_id="a", name=id, type=CampaignType.SPONSORED_PRODUCTS,
                    state=state, daily_budget=usd(budget), start_date=date(2026, 1, 1))


def _metrics(id, spend, sales, orders) -> CampaignMetrics:
    return CampaignMetrics(campaign_id=id, start_date=WEEK[0], end_date=WEEK[1], clicks=50, orders=orders,
                           spend=usd(spend), sales=usd(sales))


def test_budget_rules_and_cap():
    campaigns = [_campaign("capped", "5.00"), _campaign("idle", "20.00"), _campaign("pricey", "5.00"),
                 _campaign("paused", "5.00", CampaignState.PAUSED), _campaign("star", "5.00")]
    metrics = [
        _metrics("capped", "33.38", "127.84", 16),   # 95% used, ACOS 0.2611 -> x1.5319
        _metrics("idle", "30.00", "120.00", 15),     # 21% used
        _metrics("pricey", "34.00", "60.00", 8),     # ACOS 0.567 over target
        _metrics("paused", "34.00", "200.00", 25),
        _metrics("star", "35.00", "700.00", 80),     # ACOS 0.05 -> x8, capped at 2x
    ]
    result = {r.campaign_id: r.suggested_budget.amount for r in suggest_budget_changes(campaigns, metrics, T, days=7)}
    assert result == {"capped": Decimal("7.65"), "star": Decimal("10.00")}


# Summary -------------------------------------------------------------------


def test_compare_handles_zero_previous():
    cur = summarize([_metrics("x", "10", "40", 4)], *WEEK, "USD")
    prev = summarize([], WEEK[0] - timedelta(7), WEEK[1] - timedelta(7), "USD")
    changes = {c.metric: c for c in compare(cur, prev)}
    assert changes["spend"].change is None and changes["acos"].previous == 0


def test_sum_money_refuses_mixed_currencies():
    with pytest.raises(ValueError, match="GBP"):
        sum_money([usd(1), Money(amount=Decimal(1), currency="GBP")], "USD")


# Whole account on mock data ------------------------------------------------


async def test_mock_account_week_matches_hand_calculation():
    r = await analyze(MockProvider(), "mock-us", *WEEK, T)
    assert (r.summary.spend.amount, r.summary.sales.amount, r.summary.orders) == (Decimal("94.94"), Decimal("263.67"), 33)
    assert r.wasted_spend.total.amount == Decimal("27.10")
    assert {n.query for n in r.negatives} == {"septic tank pump", "adult coloring book", "free coloring pages printable"}
    assert [h.query for h in r.harvest] == ["septic log book", "coloring book for kids ages 2-4"]
    assert {b.keyword_id: str(b.suggested_bid.amount) for b in r.bid_changes} == {
        "kw-2001": "0.78", "kw-3002": "0.60", "kw-2003": "0.39", "kw-3001": "1.18"}
    assert [(b.campaign_id, b.suggested_budget.amount) for b in r.budget_changes] == [("cmp-1002", Decimal("7.65"))]


async def test_target_acos_changes_recommendations():
    strict = await analyze(MockProvider(), "mock-us", *WEEK, Thresholds(target_acos=Decimal("0.20")))
    assert strict.harvest == [] and strict.budget_changes == []


# Reports -------------------------------------------------------------------


def test_report_periods():
    as_of = date(2026, 12, 4)
    assert report_periods(ReportKind.DAILY, as_of) == (as_of, as_of, date(2026, 12, 3), date(2026, 12, 3), date(2026, 11, 28))
    assert report_periods(ReportKind.WEEKLY, as_of)[:4] == (date(2026, 11, 28), as_of, date(2026, 11, 21), date(2026, 11, 27))
    assert report_periods(ReportKind.EXECUTIVE, as_of)[:4] == (date(2026, 11, 5), as_of, date(2026, 10, 6), date(2026, 11, 4))


@pytest.mark.parametrize("kind", list(ReportKind))
async def test_every_report_kind_writes_markdown(kind, tmp_path):
    now = datetime(2026, 12, 5, 3, 30, tzinfo=UTC)
    report = await build_report(MockProvider(), "mock-uk", kind, date(2026, 12, 4), T, "Asia/Kolkata", now)
    path = write_report(report, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert path == tmp_path / "mock-uk" / f"{kind.value}_2026-12-04.md"
    assert text.startswith(f"# {kind.value.title()} report: mock-uk")
    assert "Generated 2026-12-05 09:00 Asia/Kolkata" in text  # 03:30 UTC shown in IST
    assert "£" in text and "$" not in text
    assert "Nothing was changed in the ad account" in text


async def test_executive_report_limits_lists_and_estimates_waste():
    report = await build_report(MockProvider(), "mock-us", ReportKind.EXECUTIVE, date(2026, 12, 4), T)
    # 30 days = 4 full weeks + 2 days; 30-day waste projected to 30 days is itself.
    assert report.estimated_monthly_waste == report.analysis.wasted_spend.total.model_copy(
        update={"amount": report.analysis.wasted_spend.total.amount.quantize(Decimal("0.01"))})
    md = render_markdown(report)
    assert "(top 3 of 4)" in md  # 4 bid changes, executive shows 3
    assert report.previous.spend.amount == 0  # before the mock window
    assert {c.metric: c.change for c in report.changes}["spend"] is None


async def test_weekly_report_week_over_week_is_flat_on_repeating_mock():
    report = await build_report(MockProvider(), "mock-us", ReportKind.WEEKLY, date(2026, 12, 4), T)
    assert {c.metric: c.change for c in report.changes}["spend"] == 0


def test_report_path_cannot_escape_reports_dir(tmp_path):
    from openads.analytics.reports import Report

    report = Report.model_construct(kind=ReportKind.DAILY, account_id="../../etc/passwd", period_end=date(2026, 12, 4))
    import openads.analytics.reports as reports_module

    original = reports_module.render_markdown
    reports_module.render_markdown = lambda r: "x"
    try:
        path = write_report(report, tmp_path / "reports")
    finally:
        reports_module.render_markdown = original
    assert path.resolve().is_relative_to((tmp_path / "reports").resolve())
    assert path.parent.name == "etc_passwd"


# Tools ---------------------------------------------------------------------


async def test_generate_report_tool_writes_file(tmp_path):
    settings = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'r.db'}", reports_dir=tmp_path / "reports")
    from openads.data.db import init_db, make_engine, make_session_factory
    from fastmcp import FastMCP
    from openads.mcp.tools import register_tools

    engine = make_engine(settings.database_url)
    init_db(engine)
    mcp = FastMCP("test")
    register_tools(mcp, ToolDeps(settings, make_session_factory(engine), MockProvider(), today=lambda: date(2026, 12, 5)))
    async with Client(mcp) as client:
        result = await client.call_tool("generate_report", {"kind": "weekly"})
        data = result.structured_content
        assert data["period_end"] == "2026-12-04"  # default as_of is yesterday
        assert (tmp_path / "reports" / "mock-us" / "weekly_2026-12-04.md").exists()
        waste = await client.call_tool("find_wasted_spend", {"account_id": "mock-uk"})
        assert waste.structured_content["total"] == {"amount": "27.10", "currency": "GBP"}
    engine.dispose()


async def test_invalid_target_acos_is_clean_tool_error(settings):
    from fastmcp.exceptions import ToolError

    async with Client(create_server(settings)) as client:
        with pytest.raises(ToolError, match="target_acos"):
            await client.call_tool("generate_report", {"kind": "daily", "as_of": "2026-12-04", "target_acos": 9})
