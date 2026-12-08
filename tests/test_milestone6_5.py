"""Milestone 6.5: live Amazon reads, region routing, report cache, new performance tools.

No test talks to Amazon. FakeAmazon answers over httpx.MockTransport with the
response shapes recorded from a live account (ids and names are invented).
"""

import gzip
import json
from datetime import date
from decimal import Decimal

import httpx
import pytest
from fastmcp import Client

from openads.analytics.daily import build_day_comparison
from openads.core.errors import InvalidRequestError, NotFoundError, ProviderNotAvailableError, ReportPendingError
from openads.core.models import BiddingStrategy, Placement, TargetingType, TargetKind
from openads.data.repositories.reports import ReportStore
from openads.providers.amazon import AmazonProvider
from openads.providers.amazon.reports import chunks
from openads.providers.amazon.settings import AmazonSettings, load
from openads.providers.mock import MockProvider
from openads.server import create_server

TODAY = date(2026, 12, 8)
D1, D2 = date(2026, 12, 6), date(2026, 12, 7)

CAMPAIGNS = [
    {"campaignId": "c-auto", "name": "Book - Auto", "state": "ENABLED", "targetingType": "AUTO",
     "budget": {"budget": 7.0, "budgetType": "DAILY"}, "startDate": "2026-08-01", "endDate": "2026-12-31",
     "dynamicBidding": {"strategy": "LEGACY_FOR_SALES",
                        "placementBidding": [{"placement": "PLACEMENT_TOP", "percentage": 25}]},
     "extendedData": {"servingStatus": "CAMPAIGN_STATUS_ENABLED"}},
    {"campaignId": "c-manual", "name": "Book - Exact", "state": "ENABLED", "targetingType": "MANUAL",
     "budget": {"budget": 5.0, "budgetType": "DAILY"}, "startDate": "2026-09-01",
     "dynamicBidding": {"strategy": "AUTO_FOR_SALES", "placementBidding": []},
     "extendedData": {"servingStatus": "CAMPAIGN_OUT_OF_BUDGET"}},
]
AD_GROUPS = [{"adGroupId": "ag-auto", "campaignId": "c-auto", "defaultBid": 0.6},
             {"adGroupId": "ag-man", "campaignId": "c-manual", "defaultBid": 0.5}]
KEYWORDS = [{"keywordId": "k1", "campaignId": "c-manual", "adGroupId": "ag-man", "keywordText": "kids book",
             "matchType": "EXACT", "state": "ENABLED", "bid": 0.55},
            {"keywordId": "k2", "campaignId": "c-manual", "adGroupId": "ag-man", "keywordText": "toddler book",
             "matchType": "PHRASE", "state": "PAUSED"}]
TARGETS = [
    {"targetId": "t-close", "campaignId": "c-auto", "adGroupId": "ag-auto", "expressionType": "AUTO",
     "expression": [{"type": "QUERY_HIGH_REL_MATCHES"}], "resolvedExpression": [{"type": "QUERY_HIGH_REL_MATCHES"}],
     "state": "ENABLED", "bid": 0.55},
    {"targetId": "t-loose", "campaignId": "c-auto", "adGroupId": "ag-auto", "expressionType": "AUTO",
     "expression": [{"type": "QUERY_BROAD_REL_MATCHES"}], "state": "ENABLED"},
    {"targetId": "t-sub", "campaignId": "c-auto", "adGroupId": "ag-auto", "expressionType": "AUTO",
     "expression": [{"type": "ASIN_SUBSTITUTE_RELATED"}], "state": "ENABLED", "bid": 0.4},
    {"targetId": "t-comp", "campaignId": "c-auto", "adGroupId": "ag-auto", "expressionType": "AUTO",
     "expression": [{"type": "ASIN_ACCESSORY_RELATED"}], "state": "PAUSED"},
    {"targetId": "t-asin", "campaignId": "c-manual", "adGroupId": "ag-man", "expressionType": "MANUAL",
     "expression": [{"type": "ASIN_SAME_AS", "value": "B0TEST0001"}], "state": "ENABLED", "bid": 0.7},
    {"targetId": "t-old", "campaignId": "c-manual", "adGroupId": "ag-man", "expressionType": "MANUAL",
     "expression": [{"type": "ASIN_SAME_AS", "value": "B0TEST0002"}], "state": "ARCHIVED", "bid": 0.7},
]
NEGATIVES = [{"keywordId": "n1", "campaignId": "c-auto", "adGroupId": "ag-auto", "keywordText": "free",
              "matchType": "NEGATIVE_EXACT", "state": "ENABLED"},
             {"keywordId": "n2", "campaignId": "c-auto", "adGroupId": "ag-auto", "keywordText": "old",
              "matchType": "NEGATIVE_EXACT", "state": "ARCHIVED"}]
CAMPAIGN_NEGATIVES = [{"keywordId": "n3", "campaignId": "c-manual", "keywordText": "coloring",
                       "matchType": "NEGATIVE_PHRASE", "state": "ENABLED"}]


def _perf(imp, clk, cost, orders, sales):
    return {"impressions": imp, "clicks": clk, "cost": cost, "purchases14d": orders, "sales14d": sales}


REPORT_ROWS = {
    "spCampaigns|campaign": [
        {"date": "2026-12-06", "campaignId": 1001, **_perf(1000, 10, 4.5, 1, 9.99),
         "kindleEditionNormalizedPagesRead14d": 120, "kindleEditionNormalizedPagesRoyalties14d": 0.55},
        {"date": "2026-12-07", "campaignId": 1001, **_perf(1500, 12, 5.25, 2, 19.98),
         "kindleEditionNormalizedPagesRead14d": 0, "kindleEditionNormalizedPagesRoyalties14d": 0},
    ],
    "spTargeting|targeting": [
        {"date": "2026-12-06", "campaignId": 1001, "adGroupId": 2001, "keywordId": 3001, "keyword": "close-match",
         "keywordType": "TARGETING_EXPRESSION_PREDEFINED", "matchType": "TARGETING_EXPRESSION_PREDEFINED",
         "targeting": "close-match", "keywordBid": 0.5, **_perf(600, 6, 2.7, 1, 9.99)},
        {"date": "2026-12-07", "campaignId": 1001, "adGroupId": 2001, "keywordId": 3001, "keyword": "close-match",
         "keywordType": "TARGETING_EXPRESSION_PREDEFINED", "matchType": "TARGETING_EXPRESSION_PREDEFINED",
         "targeting": "close-match", "keywordBid": 0.55, **_perf(900, 7, 3.15, 1, 9.99)},
        {"date": "2026-12-07", "campaignId": 1002, "adGroupId": 2002, "keywordId": 3002, "keyword": "kids book",
         "keywordType": "EXACT", "matchType": "EXACT", "targeting": "kids book", "keywordBid": 0.55,
         **_perf(200, 3, 1.5, 0, 0)},
        {"date": "2026-12-07", "campaignId": 1002, "adGroupId": 2002, "keywordId": 3003, "keyword": "",
         "keywordType": "TARGETING_EXPRESSION", "matchType": "TARGETING_EXPRESSION",
         "targeting": 'asin-expanded="B0TEST0003"', "keywordBid": 0.7, **_perf(50, 1, 0.7, 0, 0)},
    ],
    "spSearchTerm|searchTerm": [
        {"date": "2026-12-07", "campaignId": 1001, "adGroupId": 2001, "keywordId": 3001, "keyword": "close-match",
         "matchType": "TARGETING_EXPRESSION_PREDEFINED", "targeting": "close-match", "searchTerm": "kids book gift",
         **_perf(300, 4, 1.8, 1, 9.99)},
        {"date": "2026-12-07", "campaignId": 1002, "adGroupId": 2002, "keywordId": 3002, "keyword": "kids book",
         "matchType": "EXACT", "targeting": "kids book", "searchTerm": "kids book", **_perf(200, 3, 1.5, 0, 0)},
    ],
    "spCampaigns|campaign,campaignPlacement": [
        {"date": "2026-12-07", "campaignId": 1001, "placementClassification": "Top of Search on-Amazon",
         **_perf(500, 8, 3.6, 2, 19.98)},
        {"date": "2026-12-07", "campaignId": 1001, "placementClassification": "Other on-Amazon",
         **_perf(700, 3, 1.2, 0, 0)},
        {"date": "2026-12-07", "campaignId": 1001, "placementClassification": "Detail Page on-Amazon",
         **_perf(300, 1, 0.45, 0, 0)},
    ],
}


class FakeAmazon:
    """In-process Amazon: LWA token, profiles per region, v3 lists, async reports."""

    def __init__(self, polls_before_ready: int = 1) -> None:
        self.calls: list[str] = []
        self.reports: dict[str, dict] = {}
        self.polls_before_ready = polls_before_ready
        self.auth_headers_on_download: list[bool] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url, path = str(request.url), request.url.path
        self.calls.append(f"{request.method} {request.url.host}{path}")
        if path == "/auth/o2/token":
            return httpx.Response(200, json={"access_token": "Atza|fake", "expires_in": 3600})
        if path == "/v2/profiles":
            host = request.url.host
            if host == "advertising-api-fe.amazon.com":
                return httpx.Response(500, text="region down")
            profiles = {
                "advertising-api.amazon.com": [
                    {"profileId": 111, "countryCode": "US", "currencyCode": "USD", "timezone": "America/Los_Angeles",
                     "accountInfo": {"type": "vendor", "name": "Sponsored ads - Author"}},
                    {"profileId": 222, "countryCode": "CA", "currencyCode": "CAD",
                     "accountInfo": {"type": "vendor", "name": "Sponsored ads - Author"}},
                ],
                "advertising-api-eu.amazon.com": [
                    {"profileId": 333, "countryCode": "UK", "currencyCode": "GBP",
                     "accountInfo": {"type": "vendor", "name": "Sponsored ads - Author"}},
                ],
            }[host]
            return httpx.Response(200, json=profiles)
        if url.startswith("https://s3.test/"):
            self.auth_headers_on_download.append("authorization" in request.headers)
            rid = path.strip("/").removesuffix(".json.gz")
            body = REPORT_ROWS[self.reports[rid]["key"]]
            return httpx.Response(200, content=gzip.compress(json.dumps(body).encode()))
        if path == "/reporting/reports" and request.method == "POST":
            body = json.loads(request.content)
            cfg = body["configuration"]
            assert cfg["timeUnit"] == "DAILY" and "date" in cfg["columns"]
            rid = f"00000000-0000-0000-0000-{len(self.reports) + 1:012d}"
            self.reports[rid] = {"key": f"{cfg['reportTypeId']}|{','.join(cfg['groupBy'])}", "polls": 0, "body": body}
            return httpx.Response(200, json={"reportId": rid, "status": "PENDING"})
        if path.startswith("/reporting/reports/"):
            rid = path.rsplit("/", 1)[1]
            job = self.reports[rid]
            job["polls"] += 1
            if job["polls"] < self.polls_before_ready:
                return httpx.Response(200, json={"reportId": rid, "status": "PENDING"})
            return httpx.Response(200, json={"reportId": rid, "status": "COMPLETED", "url": f"https://s3.test/{rid}.json.gz"})
        lists = {
            "/sp/campaigns/list": ("campaigns", CAMPAIGNS),
            "/sp/adGroups/list": ("adGroups", AD_GROUPS),
            "/sp/keywords/list": ("keywords", KEYWORDS),
            "/sp/targets/list": ("targetingClauses", TARGETS),
            "/sp/negativeKeywords/list": ("negativeKeywords", NEGATIVES),
            "/sp/campaignNegativeKeywords/list": ("campaignNegativeKeywords", CAMPAIGN_NEGATIVES),
        }
        if path in lists:
            assert request.headers["Amazon-Advertising-API-Scope"] in {"111", "222", "333"}
            key, items = lists[path]
            body = json.loads(request.content)
            wanted = body.get("campaignIdFilter", {}).get("include")
            items = [i for i in items if not wanted or i["campaignId"] in wanted]
            # Two pages, to exercise nextToken.
            if "nextToken" not in body and len(items) > 1:
                return httpx.Response(200, json={key: items[:1], "nextToken": "page2"})
            return httpx.Response(200, json={key: items[1:] if "nextToken" in body else items})
        return httpx.Response(404, text=f"unexpected {request.method} {path}")


@pytest.fixture
def fake():
    return FakeAmazon()


@pytest.fixture
def amazon(amazon_env, fake, session_factory) -> AmazonProvider:
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return AmazonProvider(load(AmazonSettings), store=ReportStore(session_factory, "amazon"), http=http,
                          today=lambda: TODAY)


# Accounts and region routing -------------------------------------------------


async def test_accounts_from_every_region(amazon, fake):
    accounts = await amazon.get_accounts()
    assert [(a.id, a.country_code, a.currency) for a in accounts] == [
        ("333", "UK", "GBP"), ("222", "CA", "CAD"), ("111", "US", "USD")]
    assert accounts[2].aliases == ["US"]
    # fe failed with HTTP 500 and was skipped, not fatal.


async def test_country_code_routes_to_region(amazon, fake):
    await amazon.get_campaigns("uk")
    await amazon.get_campaigns("GB")  # alias for UK
    hosts = [c for c in fake.calls if "/sp/campaigns/list" in c]
    assert all(h.startswith("POST advertising-api-eu.amazon.com") for h in hosts)


async def test_unknown_account(amazon):
    with pytest.raises(NotFoundError, match="CA, UK, US"):
        await amazon.get_campaigns("DE")


# Entities ----------------------------------------------------------------------


async def test_campaign_fields(amazon):
    auto, manual = await amazon.get_campaigns("US")
    assert auto.account_id == "111" and auto.daily_budget.amount == Decimal("7.0")
    assert auto.targeting_type == TargetingType.AUTO and auto.bidding_strategy == BiddingStrategy.DOWN_ONLY
    assert auto.placement_adjustments[0].placement == Placement.TOP_OF_SEARCH
    assert auto.placement_adjustments[0].percentage == 25
    assert auto.delivering is True and auto.end_date == date(2026, 12, 31)
    assert manual.delivering is False and manual.delivery_status == "out_of_budget"
    assert manual.bidding_strategy == BiddingStrategy.UP_AND_DOWN and manual.end_date is None


async def test_keywords_fall_back_to_ad_group_bid(amazon):
    k1, k2 = await amazon.get_keywords("US")
    assert k1.bid.amount == Decimal("0.55") and k2.bid.amount == Decimal("0.5")
    assert k2.match_type == "phrase" and k2.state == "paused"


async def test_targets_auto_groups_and_default_bids(amazon):
    targets = {t.id: t for t in await amazon.get_targets("US")}
    assert "t-old" not in targets  # archived
    assert targets["t-close"].kind == TargetKind.CLOSE_MATCH and targets["t-close"].expression == "close-match"
    assert targets["t-loose"].bid.amount == Decimal("0.6") and targets["t-loose"].bid_is_default
    assert targets["t-sub"].kind == TargetKind.SUBSTITUTES and not targets["t-sub"].bid_is_default
    assert targets["t-comp"].kind == TargetKind.COMPLEMENTS and targets["t-comp"].state == "paused"
    assert targets["t-asin"].expression == 'asin="B0TEST0001"'


async def test_negatives_both_levels(amazon):
    negs = await amazon.get_negative_keywords("US")
    assert {(n.id, n.ad_group_id, n.match_type) for n in negs} == {
        ("n1", "ag-auto", "negative_exact"), ("n3", None, "negative_phrase")}


# Reports -----------------------------------------------------------------------


async def test_report_cycle_pending_then_cached(amazon, fake):
    with pytest.raises(ReportPendingError, match="5 to 40 minutes"):
        await amazon.get_daily_campaign_metrics("US", D1, D2)
    assert len(fake.reports) == 1

    rows = await amazon.get_daily_campaign_metrics("US", D1, D2)  # poll finds it done, stores, answers
    assert [(r.date, r.impressions) for r in rows] == [(D1, 1000), (D2, 1500)]
    assert rows[0].kenp_pages_read == 120 and rows[0].kenp_royalties.amount == Decimal("0.55")
    assert rows[0].campaign_id == "1001"

    calls = len(fake.calls)
    day_two = await amazon.get_daily_campaign_metrics("US", D2, D2)  # subset of cached days
    assert day_two[0].impressions == 1500
    assert len(fake.calls) == calls  # no HTTP at all
    assert fake.auth_headers_on_download == [False]  # credentials never sent to the download URL


async def test_running_job_not_requested_twice(amazon_env, session_factory):
    slow = FakeAmazon(polls_before_ready=5)
    provider = AmazonProvider(load(AmazonSettings), store=ReportStore(session_factory, "amazon"),
                              http=httpx.AsyncClient(transport=httpx.MockTransport(slow)), today=lambda: TODAY)
    for _ in range(3):
        with pytest.raises(ReportPendingError):
            await provider.get_search_terms("US", D1, D2)
    assert len(slow.reports) == 1


async def test_campaign_totals_include_quiet_campaigns(amazon):
    with pytest.raises(ReportPendingError):
        await amazon.get_campaign_metrics("US", D1, D2)
    metrics = {m.campaign_id: m for m in await amazon.get_campaign_metrics("US", D1, D2)}
    assert metrics["1001"].impressions == 2500 and metrics["1001"].orders == 3
    assert metrics["c-auto"].impressions == 0  # listed campaign with no report rows


async def test_targeting_performance(amazon):
    with pytest.raises(ReportPendingError):
        await amazon.get_targeting_performance("US", D1, D2)
    rows = {r.target_id: r for r in await amazon.get_targeting_performance("US", D1, D2)}
    close = rows["3001"]
    assert close.kind == "close_match" and close.impressions == 1500 and close.bid.amount == Decimal("0.55")
    assert close.acos == Decimal("5.85") / Decimal("19.98")
    assert rows["3002"].kind == "keyword" and rows["3002"].match_type == "exact" and rows["3002"].acos is None
    assert rows["3003"].kind == "product_expanded"


async def test_targeting_bid_filled_from_default(amazon_env, session_factory, monkeypatch):
    """Live finding: Amazon omits keywordBid for targets on the ad group default bid."""
    row = dict(REPORT_ROWS["spTargeting|targeting"][0], keywordId="t-loose", keywordBid=None, date="2026-12-07")
    monkeypatch.setitem(REPORT_ROWS, "spTargeting|targeting", [row])
    fake = FakeAmazon()
    provider = AmazonProvider(load(AmazonSettings), store=ReportStore(session_factory, "amazon"),
                              http=httpx.AsyncClient(transport=httpx.MockTransport(fake)), today=lambda: TODAY)
    with pytest.raises(ReportPendingError):
        await provider.get_targeting_performance("US", D2, D2)
    [perf] = await provider.get_targeting_performance("US", D2, D2)
    assert perf.bid.amount == Decimal("0.6")  # ag-auto default bid


async def test_search_terms_and_placements(amazon):
    for read in (amazon.get_search_terms, amazon.get_placement_performance):
        with pytest.raises(ReportPendingError):
            await read("US", D2, D2)
    terms = {t.query: t for t in await amazon.get_search_terms("US", D2, D2)}
    assert terms["kids book gift"].keyword_id is None and terms["kids book gift"].matched_by == "close-match"
    assert terms["kids book"].keyword_id == "3002"
    places = {p.placement: p for p in await amazon.get_placement_performance("US", D2, D2)}
    assert places[Placement.TOP_OF_SEARCH].orders == 2 and places[Placement.PRODUCT_PAGES].clicks == 1
    assert places[Placement.REST_OF_SEARCH].impressions == 700


async def test_report_range_limits(amazon):
    with pytest.raises(InvalidRequestError, match="95 days"):
        await amazon.get_daily_campaign_metrics("US", date(2026, 8, 1), D2)
    with pytest.raises(InvalidRequestError):
        await amazon.get_daily_campaign_metrics("US", D2, D1)


async def test_refresh_requests_every_kind(amazon, fake):
    started = await amazon.refresh_reports("US", D1, D2)
    assert len(started) == 5 and len(fake.reports) == 5  # campaign, targeting, search term, placement, product


def test_chunks_split_long_and_gapped_ranges():
    from datetime import timedelta

    days = [date(2026, 9, 1) + timedelta(n) for n in range(40)] + [date(2026, 11, 1)]
    assert chunks(days) == [(date(2026, 9, 1), date(2026, 10, 1)), (date(2026, 10, 2), date(2026, 10, 10)),
                            (date(2026, 11, 1), date(2026, 11, 1))]


async def test_amazon_writes_still_off(amazon):
    with pytest.raises(ProviderNotAvailableError, match="not enabled"):
        await amazon.pause_campaign("US", "c-auto")


# Mock and tools ------------------------------------------------------------------


async def test_mock_has_every_new_read():
    m = MockProvider()
    start, end = date(2026, 11, 28), date(2026, 12, 4)
    targets = await m.get_targets("mock-us")
    assert {t.kind for t in targets} >= {TargetKind.CLOSE_MATCH, TargetKind.LOOSE_MATCH,
                                         TargetKind.SUBSTITUTES, TargetKind.COMPLEMENTS}
    assert any(t.bid_is_default for t in targets)
    perf = await m.get_targeting_performance("mock-us", start, end)
    assert {p.kind for p in perf} >= {"keyword", "close_match"}
    daily = await m.get_daily_campaign_metrics("mock-us", start, end)
    weekly = await m.get_campaign_metrics("mock-us", start, end)
    assert sum(d.impressions for d in daily) == sum(w.impressions for w in weekly)
    assert await m.get_placement_performance("mock-us", start, end)


def test_day_comparison_orders_by_movement():
    from openads.core.models import DailyCampaignMetrics, Money

    def row(cid, d, imp):
        z = Money(amount=Decimal(0), currency="USD")
        return DailyCampaignMetrics(campaign_id=cid, date=d, impressions=imp, spend=z, sales=z)

    result = build_day_comparison("111", D2, [row("a", D1, 100), row("a", D2, 110), row("b", D1, 500), row("b", D2, 100)], [], "USD")
    assert [c.campaign_id for c in result.campaigns] == ["b", "a"]
    assert result.impressions == 210 and result.previous_impressions == 600
    assert result.campaigns[0].impressions_change == Decimal("-0.8")


async def test_new_tools_over_mcp(settings):
    async with Client(create_server(settings)) as client:
        accounts = (await client.call_tool("get_accounts", {})).structured_content["result"]
        assert {a["id"] for a in accounts} == {"mock-us", "mock-uk"}
        args = {"start_date": "2026-11-28", "end_date": "2026-12-04"}
        perf = (await client.call_tool("get_targeting_performance", args)).structured_content["result"]
        assert any(p["kind"] == "loose_match" for p in perf)
        cmp = (await client.call_tool("compare_days", {"day": "2026-12-04"})).structured_content
        assert cmp["previous_day"] == "2026-12-03" and cmp["campaigns"]
        assert (await client.call_tool("refresh_reports", {})).structured_content["result"] == []
