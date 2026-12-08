"""Google Ads and Meta Ads adapters, goals, and the brief for conversion accounts.

No test talks to Google or Meta: httpx.MockTransport answers every call in-process.
All ids, names and numbers are invented.
"""

import asyncio
import json
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from pydantic import SecretStr

from openads.analytics.brief import build_daily_brief
from openads.analytics.thresholds import Thresholds
from openads.core.errors import AuthenticationError, InvalidRequestError, ProviderNotAvailableError, ProviderRequestError
from openads.core.models import AccountGoal, CampaignState, CampaignType, Money, Provider
from openads.data.repositories.goals import GoalStore
from openads.providers.google import GoogleProvider
from openads.providers.google.auth import GoogleLogin
from openads.providers.google.settings import GoogleSettings
from openads.providers.meta import MetaProvider
from openads.providers.meta.settings import MetaSettings
from openads.providers.multi import MultiProvider

DAY = date(2026, 12, 7)
PREV = date(2026, 12, 6)
MANAGER, CLIENT, CANCELLED = "1112223333", "4445556666", "9998887777"
T = Thresholds(target_acos=Decimal("0.4"), max_bid_change=Decimal("0.3"), max_budget_multiplier=Decimal(2),
               min_bid=Decimal("0.02"))


# Google -------------------------------------------------------------------------


def google_handler(calls: list):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append((url, request.headers.get("login-customer-id"), request.content.decode()))
        if url.startswith("https://oauth2.googleapis.com/token"):
            return httpx.Response(200, json={"access_token": "ya29.test", "expires_in": 3600})
        if url.endswith("customers:listAccessibleCustomers"):
            return httpx.Response(200, json={"resourceNames": [f"customers/{MANAGER}", f"customers/{CANCELLED}"]})
        assert request.headers["authorization"] == "Bearer ya29.test"
        assert "developer-token" not in request.headers  # retired; must not be sent
        q = json.loads(request.content)["query"]
        cid = url.split("/customers/")[1].split("/")[0]
        if cid == CANCELLED:
            return httpx.Response(403, json={"error": {"code": 403, "message": "denied", "details": [
                {"errors": [{"errorCode": {"authorizationError": "CUSTOMER_NOT_ENABLED"}, "message": "Not enabled"}]}]}})
        if "FROM customer_client" in q:
            return httpx.Response(200, json={"results": [
                {"customerClient": {"id": CLIENT, "descriptiveName": "Fintech Co", "currencyCode": "INR",
                                    "timeZone": "Asia/Kolkata", "manager": False}}]})
        if "FROM customer" in q:
            return httpx.Response(200, json={"results": [{"customer": {"id": cid, "manager": cid == MANAGER}}]})
        if "FROM conversion_action" in q:
            return httpx.Response(200, json={"results": [
                {"conversionAction": {"id": "71", "name": "Sign-up", "category": "SIGNUP", "primaryForGoal": True}},
                {"conversionAction": {"id": "72", "name": "Page view", "category": "PAGE_VIEW"}}]})
        if "segments.conversion_action" in q:
            day = "segments.date" in q
            rows = [
                {"campaign": {"id": "11"}, "segments": {"conversionAction": f"customers/{CLIENT}/conversionActions/71",
                                                       **({"date": DAY.isoformat()} if day else {})},
                 "metrics": {"conversions": 2.6, "allConversions": 3}},
                {"campaign": {"id": "11"}, "segments": {"conversionAction": f"customers/{CLIENT}/conversionActions/72",
                                                       **({"date": DAY.isoformat()} if day else {})},
                 "metrics": {"conversions": 40, "allConversions": 40}},
            ]
            return httpx.Response(200, json={"results": rows})
        if "FROM campaign WHERE campaign.status" in q:
            return httpx.Response(200, json={"results": [
                {"campaign": {"id": "11", "name": "Brand search", "status": "ENABLED", "primaryStatus": "ELIGIBLE",
                              "advertisingChannelType": "SEARCH", "biddingStrategyType": "MAXIMIZE_CONVERSIONS"},
                 "campaignBudget": {"amountMicros": "1500000000"}},
                {"campaign": {"id": "12", "name": "Display test", "status": "PAUSED", "primaryStatus": "PAUSED",
                              "advertisingChannelType": "DISPLAY", "biddingStrategyType": "MANUAL_CPC"},
                 "campaignBudget": {"amountMicros": "500000000"}}]})
        if "FROM campaign" in q and "metrics.cost_micros" in q:
            if "segments.date," in q or "campaign.id, segments.date" in q:
                return httpx.Response(200, json={"results": [
                    {"campaign": {"id": "11"}, "segments": {"date": PREV.isoformat()},
                     "metrics": {"impressions": "1000", "clicks": "50", "costMicros": "800000000", "conversions": 4}},
                    {"campaign": {"id": "11"}, "segments": {"date": DAY.isoformat()},
                     "metrics": {"impressions": "900", "clicks": "40", "costMicros": "1200000000", "conversions": 2.6}}]})
            # Page 1 of 2, then page 2: paging must be followed. Sums the days inside the range.
            if "pageToken" not in json.loads(request.content):
                return httpx.Response(200, json={"results": [], "nextPageToken": "p2"})
            start, end = (date.fromisoformat(d) for d in q.split("BETWEEN '")[1].split("'")[::2][:2])
            days = {PREV: (1000, 50, 800000000, 4), DAY: (900, 40, 1200000000, 2.6)}
            inside = [v for d, v in days.items() if start <= d <= end]
            if not inside:
                return httpx.Response(200, json={"results": []})
            imp, clk, cost, conv = (sum(x) for x in zip(*inside))
            return httpx.Response(200, json={"results": [
                {"campaign": {"id": "11"}, "metrics": {"impressions": str(imp), "clicks": str(clk),
                                                       "costMicros": str(cost), "conversions": conv}}]})
        if "FROM search_term_view" in q:
            return httpx.Response(200, json={"results": [
                {"searchTermView": {"searchTerm": "free stock tips"}, "campaign": {"id": "11"}, "adGroup": {"id": "5"},
                 "metrics": {"impressions": "300", "clicks": "20", "costMicros": "400000000"}}]})
        return httpx.Response(200, json={"results": []})

    return handler


def google(session_factory=None, calls=None, login_customer_id=None) -> GoogleProvider:
    settings = GoogleSettings(_env_file=None, client_id="123-abc.apps.googleusercontent.com",
                              client_secret=SecretStr("GOCSPX-test"), refresh_token=SecretStr("1//refresh-test"),
                              login_customer_id=login_customer_id)
    http = httpx.AsyncClient(transport=httpx.MockTransport(google_handler(calls if calls is not None else [])))
    goals = GoalStore(session_factory, "google") if session_factory else None
    return GoogleProvider(settings, goals=goals, http=http, today=lambda: date(2026, 12, 8))


async def test_google_accounts_come_from_the_manager_and_skip_unusable_ones():
    calls = []
    p = google(calls=calls)
    accounts = await p.get_accounts()
    assert [(a.id, a.name, a.currency, a.aliases) for a in accounts] == [
        (CLIENT, "Fintech Co", "INR", ["444-555-6666"])]
    client_queries = [lc for url, lc, _ in calls if "customer_client" in _]
    assert client_queries == [MANAGER]  # manager queried with itself as login-customer-id


async def test_google_campaigns_and_metrics():
    calls = []
    p = google(calls=calls)
    campaigns = await p.get_campaigns("444-555-6666")
    brand = campaigns[0]
    assert (brand.name, brand.type, brand.state, brand.delivering) == ("Brand search", CampaignType.SEARCH,
                                                                       CampaignState.ENABLED, True)
    assert brand.daily_budget == Money(amount=Decimal("1500.00"), currency="INR")
    assert brand.bidding_strategy.value == "automated" and campaigns[1].bidding_strategy.value == "fixed"
    assert all(lc == MANAGER for url, lc, _ in calls if f"customers/{CLIENT}/" in url)

    metrics = {m.campaign_id: m for m in await p.get_campaign_metrics(CLIENT, PREV, DAY)}
    assert metrics["11"].spend.amount == Decimal("2000.00") and metrics["11"].orders == 7  # 6.6 rounds to 7
    assert metrics["12"].impressions == 0  # paused campaign, no traffic, still listed
    assert metrics["11"].cpa == Decimal("2000.00") / 7


async def test_google_goal_counts_only_chosen_actions(session_factory):
    p = google(session_factory)
    options = {o.id: o for o in await p.get_conversion_options(CLIENT)}
    assert options["71"].default and options["71"].recent_count == 3 and options["72"].category == "page view"
    with pytest.raises(InvalidRequestError, match="Unknown result types"):
        await p.set_goal(AccountGoal(account_id=CLIENT, provider=Provider.GOOGLE, measure="conversions",
                                     results=["99"], label="sign-ups"))
    goal = await p.set_goal(AccountGoal(account_id="444-555-6666", provider=Provider.GOOGLE,
                                        measure="conversions", results=["71"], label="sign-ups"))
    assert goal.account_id == CLIENT
    daily = await p.get_daily_campaign_metrics(CLIENT, PREV, DAY)
    assert [(d.date, d.orders) for d in daily] == [(PREV, 0), (DAY, 3)]  # only action 71, 2.6 rounds to 3


async def test_google_search_terms_and_guards():
    p = google()
    terms = await p.get_search_terms(CLIENT, PREV, DAY)
    assert terms[0].query == "free stock tips" and terms[0].orders == 0 and terms[0].acos is None
    with pytest.raises(InvalidRequestError, match="digits only"):
        await p.get_keywords(CLIENT, campaign_id="1 OR 1=1")
    with pytest.raises(ProviderNotAvailableError, match="not enabled"):
        await p.pause_campaign(CLIENT, "11")


async def test_google_403_names_the_access_level():
    p = google()
    with pytest.raises(ProviderRequestError, match="Explorer access"):
        await p.client.search(CANCELLED, "SELECT customer.id FROM customer")


async def test_google_login_catches_the_browser_on_loopback(monkeypatch):
    monkeypatch.setenv("GOOGLE_ADS_CLIENT_ID", "123-abc.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_ADS_CLIENT_SECRET", "GOCSPX-test")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"access_token": "ya29.x", "refresh_token": "1//new-refresh"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        login = GoogleLogin(http)
        url = await login.start()
        q = parse_qs(urlparse(url).query)
        assert q["code_challenge_method"] == ["S256"] and q["access_type"] == ["offline"]
        redirect = q["redirect_uri"][0]
        assert redirect.startswith("http://127.0.0.1:")

        async def browser():  # what the browser does after the user approves
            await asyncio.sleep(0.05)
            async with httpx.AsyncClient() as b:
                page = await b.get(f"{redirect}/?code=4/abc&state={q['state'][0]}&scope=x")
                assert "connected" in page.text

        values, _ = await asyncio.gather(login.finish(""), browser())
    assert values == {"GOOGLE_ADS_REFRESH_TOKEN": "1//new-refresh"}
    assert seen["code"] == ["4/abc"] and seen["code_verifier"][0] and seen["redirect_uri"] == [redirect]


# Meta ---------------------------------------------------------------------------


def meta_handler(calls: list):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        url = request.url
        path, params = url.path, dict(url.params)
        if request.headers.get("authorization") != "Bearer EAAtest-system-user-token-0123456789":
            return httpx.Response(400, json={"error": {"code": 190, "message": "Invalid OAuth access token."}})
        if path.endswith("/me/adaccounts"):
            if params.get("after") != "c2":
                return httpx.Response(200, json={"data": [
                    {"id": "act_555", "account_id": "555", "name": "Fintech Co Meta", "currency": "INR",
                     "timezone_name": "Asia/Kolkata", "account_status": 1}],
                    "paging": {"next": "https://graph.facebook.com/v27.0/me/adaccounts?after=c2"}})
            return httpx.Response(200, json={"data": [
                {"id": "act_556", "account_id": "556", "name": "Old", "currency": "INR", "account_status": 101}]})
        if path.endswith("/act_555/campaigns"):
            return httpx.Response(200, json={"data": [
                {"id": "901", "name": "Lead gen", "status": "ACTIVE", "effective_status": "ACTIVE",
                 "daily_budget": "250000", "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
                 "start_time": "2026-10-01T10:00:00+0530"}]})
        if path.endswith("/act_555/customconversions"):
            return httpx.Response(200, json={"data": [{"id": "777", "name": "KYC complete"}]})
        if path.endswith("/act_555/insights"):
            actions = [{"action_type": "lead", "value": "12"}, {"action_type": "post_engagement", "value": "300"},
                       {"action_type": "offsite_conversion.custom.777", "value": "5"}]
            if params.get("level") == "account":
                return httpx.Response(200, json={"data": [{"actions": actions}]})
            span = json.loads(params["time_range"])
            daily = [
                {"campaign_id": "901", "date_start": PREV.isoformat(), "impressions": "5000",
                 "inline_link_clicks": "100", "spend": "2000.00", "actions": [{"action_type": "lead", "value": "10"}]},
                {"campaign_id": "901", "date_start": DAY.isoformat(), "impressions": "5200",
                 "inline_link_clicks": "90", "spend": "2100.50", "actions": [{"action_type": "lead", "value": "4"}]},
            ]
            daily = [r for r in daily if span["since"] <= r["date_start"] <= span["until"]]
            if params.get("time_increment") == "1" or not daily:
                return httpx.Response(200, json={"data": daily})
            return httpx.Response(200, json={"data": [{
                "campaign_id": "901",
                "impressions": str(sum(int(r["impressions"]) for r in daily)),
                "inline_link_clicks": str(sum(int(r["inline_link_clicks"]) for r in daily)),
                "spend": str(sum(Decimal(r["spend"]) for r in daily)),
                "actions": [{"action_type": "lead", "value": str(sum(int(r["actions"][0]["value"]) for r in daily))}],
            }]})
        return httpx.Response(404, json={"error": {"code": 100, "message": "Unknown path"}})

    return handler


def meta(session_factory=None, calls=None, token="EAAtest-system-user-token-0123456789", app_secret=None):
    settings = MetaSettings(_env_file=None, access_token=SecretStr(token),
                            app_secret=SecretStr(app_secret) if app_secret else None)
    http = httpx.AsyncClient(transport=httpx.MockTransport(meta_handler(calls if calls is not None else [])))
    goals = GoalStore(session_factory, "meta") if session_factory else None
    return MetaProvider(settings, goals=goals, http=http, today=lambda: date(2026, 12, 8))


async def test_meta_accounts_follow_paging_and_skip_closed():
    accounts = await meta().get_accounts()
    assert [(a.id, a.aliases, a.currency) for a in accounts] == [("555", ["act_555"], "INR")]


async def test_meta_campaigns_budget_is_in_minor_units():
    [c] = await meta().get_campaigns("act_555")
    assert c.daily_budget == Money(amount=Decimal("2500.00"), currency="INR")
    assert (c.type, c.delivering, c.start_date) == (CampaignType.SOCIAL, True, date(2026, 10, 1))


async def test_meta_results_need_a_goal(session_factory):
    p = meta(session_factory)
    assert await p.goal_defaults("555") == ("conversions", True)
    [before] = await p.get_campaign_metrics("555", PREV, DAY)
    assert before.orders == 0 and before.spend.amount == Decimal("4100.50") and before.clicks == 190

    options = await p.get_conversion_options("555")
    assert [(o.id, o.name) for o in options] == [("lead", "Leads (all)"), ("offsite_conversion.custom.777", "KYC complete")]
    with pytest.raises(InvalidRequestError, match="name which results count"):
        await p.set_goal(AccountGoal(account_id="555", provider=Provider.META, measure="conversions", label="leads"))
    await p.set_goal(AccountGoal(account_id="act_555", provider=Provider.META, measure="conversions",
                                 results=["lead"], label="leads", target_cpa=Decimal("300")))
    [after] = await p.get_campaign_metrics("555", PREV, DAY)
    assert after.orders == 14
    assert [d.orders for d in await p.get_daily_campaign_metrics("555", PREV, DAY)] == [10, 4]


async def test_meta_keywords_and_writes_do_not_exist():
    p = meta()
    assert await p.get_keywords("555") == [] and await p.get_search_terms("555", PREV, DAY) == []
    with pytest.raises(ProviderNotAvailableError):
        await p.update_campaign_budget("555", "901", Money(amount=Decimal(1), currency="INR"))


async def test_meta_bad_token_is_an_auth_error_without_the_token():
    with pytest.raises(AuthenticationError) as exc:
        await meta(token="EAAwrong-token-should-not-leak-000").get_accounts()
    assert "should-not-leak" not in str(exc.value) and "META_ADS_ACCESS_TOKEN" in str(exc.value)


async def test_meta_appsecret_proof_is_sent():
    calls = []
    await meta(calls=calls, app_secret="app-secret").get_accounts()
    assert all("appsecret_proof" in dict(c.url.params) for c in calls)


# The brief for a conversion business ---------------------------------------------


async def test_brief_asks_for_meta_goal_and_judges_by_cost_per_result(session_factory):
    multi = MultiProvider({Provider.GOOGLE: google(session_factory), Provider.META: meta(session_factory)})
    accounts = await multi.get_accounts()
    assert sorted(a.id for a in accounts) == [f"google:{CLIENT}", "meta:555"]

    brief = await build_daily_brief(multi, accounts, DAY, T)
    by_id = {a.account_id: a for a in brief.accounts}
    m, g = by_id["meta:555"], by_id[f"google:{CLIENT}"]
    assert m.needs_goal and [o.id for o in m.goal_options][0] == "lead"
    assert brief.todo[0].startswith("[Fintech Co Meta] Ask the user what counts as a result")
    assert g.status == "ready" and g.measure == "conversions" and g.needs_goal and not g.goal_blocks_results
    assert m.goal_blocks_results and "Results show 0" in brief.todo[0]
    assert "default conversions are counted: Sign-up" in brief.todo[1]
    assert "ACOS" not in " ".join(g.report.highlights)
    assert g.headline.startswith("Spent ₹1,200.00 for 3 conversions")

    await multi.set_goal(AccountGoal(account_id="meta:555", provider=Provider.META, measure="conversions",
                                     results=["lead"], label="leads", target_cpa=Decimal("300")))
    brief = await build_daily_brief(multi, accounts, DAY, T)
    m = {a.account_id: a for a in brief.accounts}["meta:555"]
    assert not m.needs_goal and m.goal.label == "leads"
    assert m.headline == "Spent ₹2,100.50 for 4 leads (₹525.12 each); day before ₹2,000.00 for 10 (₹200.00 each)."
    assert any("Cost per result rose 163%" in t for t in brief.todo), brief.todo
    assert any("over the ₹300.00 target" in t for t in brief.todo)
