"""Ad data must end on the earliest day any account has, and net must compare like with like.

Found live at 12:13 India time on Dec 22: the US account was still on Dec 21 (so its last full day was Dec 20)
while the UK's last full day was Dec 21. The report said ads ran to Dec 21, the US numbers stopped at Dec 20,
and net after ads looked too high because royalties ran a day further than the ad spend.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from openads.analytics.dashboard_numbers import DashboardInputs, build_dashboard_numbers
from openads.analytics.daily_report import ReportInputs, build_daily_report
from openads.core.errors import ProviderRequestError
from openads.core.models import Account, Money, Provider
from openads.mcp import ads_data
from openads.mcp.ads_data import gather_ads
from tests.test_daily_report import D, camp, inputs, usd

US, UK, CA = "amazon:US", "amazon:UK", "amazon:CA"


class StubProvider:
    """Three accounts. Nothing else is needed: no campaigns, so only the dates matter."""

    name = Provider.AMAZON

    def __init__(self, broken: set[str] = frozenset()):
        self.broken = broken

    async def get_accounts(self):
        return [Account(id=a, name=a, provider=Provider.AMAZON, currency="USD", country_code=a[-2:],
                        timezone="America/Los_Angeles" if a == US else "Europe/London")
                for a in (US, UK, CA)]

    async def get_campaign_metrics(self, account_id, start, end):
        if account_id in self.broken:
            raise ProviderRequestError("down")
        return []

    async def get_campaigns(self, account_id):
        return []

    async def get_targets(self, account_id):
        return []

    async def get_keywords(self, account_id):
        return []


@pytest.fixture
def deps(session_factory):
    every_account = SimpleNamespace(multi_provider=True, default_account_id=None)
    return SimpleNamespace(settings=every_account, session_factory=session_factory, provider=StubProvider())


def last_days(monkeypatch, **days):
    monkeypatch.setattr(ads_data, "account_yesterday", lambda account, now=None: days[account.id[-2:]])


async def test_each_account_keeps_its_own_last_day(deps, monkeypatch):
    last_days(monkeypatch, US=date(2026, 12, 20), UK=date(2026, 12, 21), CA=date(2026, 12, 20))
    data = await gather_ads(deps, None, date(2026, 12, 1))
    assert data.through_by_account == {"US": date(2026, 12, 20), "UK": date(2026, 12, 21), "CA": date(2026, 12, 20)}


async def test_two_accounts_in_one_country_are_named_by_id(deps, monkeypatch):
    class TwoUs(StubProvider):
        async def get_accounts(self):
            return [Account(id=a, name=a, provider=Provider.AMAZON, currency="USD", country_code="US",
                            timezone="America/Los_Angeles") for a in ("amazon:1", "amazon:2")]

    deps.provider = TwoUs()
    monkeypatch.setattr(ads_data, "account_yesterday", lambda account, now=None: date(2026, 12, 20))
    data = await gather_ads(deps, None, date(2026, 12, 1))
    assert sorted(data.through_by_account) == ["amazon:1", "amazon:2"]


async def test_combined_through_is_the_earliest_day_not_the_latest(deps, monkeypatch):
    last_days(monkeypatch, US=date(2026, 12, 20), UK=date(2026, 12, 21), CA=date(2026, 12, 21))
    assert (await gather_ads(deps, None, date(2026, 12, 1))).through == date(2026, 12, 20)


async def test_an_account_that_failed_does_not_set_the_date(deps, monkeypatch):
    deps.provider = StubProvider(broken={US})
    last_days(monkeypatch, US=date(2026, 12, 1), UK=date(2026, 12, 21), CA=date(2026, 12, 21))
    data = await gather_ads(deps, None, date(2026, 12, 1))
    assert data.failed == [US] and data.through == date(2026, 12, 21) and "US" not in data.through_by_account


async def test_no_account_gives_no_date(deps, monkeypatch):
    last_days(monkeypatch, US=date(2026, 11, 30), UK=date(2026, 11, 30), CA=date(2026, 11, 30))
    data = await gather_ads(deps, None, date(2026, 12, 1))
    assert data.through is None and data.through_by_account == {}


def test_the_report_names_each_accounts_ads_day():
    by = {"US": date(2026, 12, 20), "UK": date(2026, 12, 21)}
    r = build_daily_report(inputs(ads_through=date(2026, 12, 20), ads_through_by_account=by,
                                  royalty_through=date(2026, 12, 21)))
    assert r.standing.ads_through == date(2026, 12, 20)
    assert r.standing.ads_through_by_account == by


def test_net_uses_royalties_cut_at_the_ads_day():
    full = build_daily_report(inputs(royalties=[usd(200)], campaigns=[camp(spend="50", sales="150")],
                                     royalty_through=date(2026, 12, 21), ads_through=date(2026, 12, 20)))
    cut = build_daily_report(inputs(royalties=[usd(200)], net_royalties=[usd(190)],
                                    campaigns=[camp(spend="50", sales="150")],
                                    royalty_through=date(2026, 12, 21), ads_through=date(2026, 12, 20)))
    assert full.standing.net_usd == D("150.00")
    assert cut.standing.net_usd == D("140.00")
    assert cut.standing.royalties_usd == D("200.00")  # royalties and pace still use every KDP day


def test_net_is_unchanged_when_no_cut_is_given():
    r = build_daily_report(inputs(royalties=[usd(200)], campaigns=[camp(spend="50", sales="150")]))
    assert r.standing.net_usd == D("150.00")


def test_a_note_says_when_net_was_cut_to_the_ads_day():
    r = build_daily_report(inputs(net_royalties=[usd(190)], royalty_through=date(2026, 12, 21),
                                  ads_through=date(2026, 12, 20)))
    assert any("Net uses KDP to Dec 20" in line for line in r.standing.notes)


def test_dashboard_through_label_uses_the_earliest_ads_day():
    inp = DashboardInputs(today=date(2026, 12, 22), royalties=[usd(100)], orders=10,
                          royalty_through=date(2026, 12, 21), ads_through=date(2026, 12, 20), kdp_books=[],
                          campaigns=[], usd_inr=D("92.6"), fx={"USD": D("1")}, book_names={})
    assert build_dashboard_numbers(inp).months.through == "Dec 21 (ads to Dec 20)"


def test_dashboard_notes_which_accounts_end_on_different_days():
    inp = DashboardInputs(today=date(2026, 12, 22), royalties=[usd(100)], orders=10,
                          royalty_through=date(2026, 12, 21), ads_through=date(2026, 12, 20), kdp_books=[],
                          campaigns=[], usd_inr=D("92.6"), fx={"USD": D("1")}, book_names={},
                          ads_through_by_account={"US": date(2026, 12, 20), "UK": date(2026, 12, 21)})
    notes = build_dashboard_numbers(inp).notes
    assert any("US to Dec 20" in n and "UK to Dec 21" in n for n in notes)


def test_dashboard_has_no_note_when_every_account_ends_the_same_day():
    inp = DashboardInputs(today=date(2026, 12, 22), royalties=[usd(100)], orders=10,
                          royalty_through=date(2026, 12, 21), ads_through=date(2026, 12, 21), kdp_books=[],
                          campaigns=[], usd_inr=D("92.6"), fx={"USD": D("1")}, book_names={},
                          ads_through_by_account={"US": date(2026, 12, 21), "UK": date(2026, 12, 21)})
    assert build_dashboard_numbers(inp).notes == []


# The tool: net after ads uses the KDP days the ads cover

async def test_the_tool_cuts_net_royalties_at_the_ads_day(tmp_path, session_factory, monkeypatch):
    from fastmcp import Client, FastMCP

    from openads.config import Settings
    from openads.mcp.report_tools import register_report_tools
    from openads.mcp.tools import ToolDeps
    from tests.test_sales import A, TITLE_A, kdp_file, order, paperback

    kdp_file(tmp_path / "KDP_Orders-1.xlsx",
             paperbacks=[paperback("2026-12-19", A, TITLE_A, "Amazon.com", 1, "5.00", "USD"),
                         paperback("2026-12-21", A, TITLE_A, "Amazon.com", 1, "7.00", "USD")],
             orders=[order("2026-12-19", A, TITLE_A, "Amazon.com", 1), order("2026-12-21", A, TITLE_A, "Amazon.com", 1)])
    s = Settings(_env_file=None, sales_import_dir=tmp_path, default_account_id=None,
                 database_url="sqlite:///" + str(tmp_path / "t.db"))
    deps = ToolDeps(settings=s, session_factory=session_factory, provider=StubProvider(),
                    today=lambda: date(2026, 12, 22))
    last_days(monkeypatch, US=date(2026, 12, 20), UK=date(2026, 12, 21), CA=date(2026, 12, 21))
    server = FastMCP("t")
    register_report_tools(server, deps)

    async with Client(server) as client:
        r = (await client.call_tool("get_daily_report", {})).data

    assert r.standing.royalty_through == date(2026, 12, 21)
    assert r.standing.ads_through == date(2026, 12, 20)
    assert D(str(r.standing.royalties_usd)) == D("12.00")
    assert D(str(r.standing.net_usd)) == D("5.00")  # royalties to Dec 20 only, no ad spend in the stub
    assert any("Net uses KDP to Dec 20" in n for n in r.standing.notes)
