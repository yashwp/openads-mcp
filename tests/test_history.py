"""Change history: daily snapshots of bids, budgets and states, and the changes found between them.

Why: the rules say "one bid change per campaign every 3 days", but the server could not
see when a bid last changed. Each snapshot is compared with the previous one, and every
difference is stored as an event with the day it was first seen.

No test touches the network: the provider is an in-memory fake.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastmcp import Client

from openads.core.models import (
    Campaign,
    CampaignState,
    CampaignType,
    Keyword,
    KeywordState,
    MatchType,
    Money,
    Provider,
    Target,
    TargetKind,
    TargetState,
)
from openads.data.history import HistoryStore, snapshot_account
from openads.server import create_server

ACCOUNT = "amazon:US"
D1, D2, D3 = date(2026, 12, 17), date(2026, 12, 18), date(2026, 12, 20)


def at(day: date):
    return lambda: datetime(day.year, day.month, day.day, 8, 0, tzinfo=UTC)


def usd(x: str) -> Money:
    return Money(amount=Decimal(x), currency="USD")


def campaign(cid="c1", name="Tonsil-Auto-US", budget="3.00", state=CampaignState.ENABLED, account=ACCOUNT) -> Campaign:
    return Campaign(id=cid, provider=Provider.AMAZON, account_id=account, name=name,
                    type=CampaignType.SPONSORED_PRODUCTS, state=state, daily_budget=usd(budget))


def target(tid="t1", cid="c1", kind=TargetKind.CLOSE_MATCH, bid="0.70", state=TargetState.ENABLED,
           default=False, account=ACCOUNT) -> Target:
    return Target(id=tid, provider=Provider.AMAZON, account_id=account, campaign_id=cid, ad_group_id="g1", kind=kind,
                  expression=kind.value.replace("_", "-"), state=state, bid=usd(bid), bid_is_default=default)


def keyword(kid="k1", cid="c2", text="retirement guest book", bid="0.50", state=KeywordState.ENABLED) -> Keyword:
    return Keyword(id=kid, provider=Provider.AMAZON, account_id=ACCOUNT, campaign_id=cid, ad_group_id="g2", text=text,
                   match_type=MatchType.PHRASE, state=state, bid=usd(bid))


class FakeProvider:
    """Only the three reads a snapshot needs. Tests change the lists between snapshots."""

    def __init__(self, campaigns=(), targets=(), keywords=()):
        self.campaigns, self.targets, self.keywords = list(campaigns), list(targets), list(keywords)

    async def get_campaigns(self, account_id):
        return [c for c in self.campaigns if c.account_id == account_id]

    async def get_targets(self, account_id, campaign_id=None):
        return [t for t in self.targets if t.account_id == account_id]

    async def get_keywords(self, account_id, campaign_id=None):
        return [k for k in self.keywords if k.account_id == account_id]


@pytest.fixture
def store(session_factory):
    return HistoryStore(session_factory)


async def snap(session_factory, provider, day, account=ACCOUNT):
    return await snapshot_account(session_factory, provider, account, now=at(day))


async def test_first_snapshot_is_a_baseline_with_no_events(session_factory, store):
    p = FakeProvider([campaign()], [target()], [keyword(cid="c1")])
    result = await snap(session_factory, p, D1)
    assert (result.campaigns, result.targets, result.new_events) == (1, 2, 0)
    assert result.snapshot_date == D1
    assert store.events(ACCOUNT, since=D1) == []


async def test_a_changed_bid_becomes_an_event(session_factory, store):
    p = FakeProvider([campaign()], [target(bid="0.70")])
    await snap(session_factory, p, D1)
    p.targets = [target(bid="0.75")]
    result = await snap(session_factory, p, D2)
    assert result.new_events == 1
    [e] = store.events(ACCOUNT, since=D1)
    assert (e.subject, e.old_value, e.new_value, e.currency) == ("bid", "0.70", "0.75", "USD")
    assert (e.campaign_id, e.campaign_name, e.target_id, e.target_text) == ("c1", "Tonsil-Auto-US", "t1", "close-match")
    assert (e.detected_on, e.previous_snapshot_on) == (D2, D1)


async def test_a_keyword_bid_change_names_the_keyword(session_factory, store):
    p = FakeProvider([campaign("c2", "Retirement-KW-US")], keywords=[keyword(bid="0.50")])
    await snap(session_factory, p, D1)
    p.keywords = [keyword(bid="0.65")]
    await snap(session_factory, p, D2)
    [e] = store.events(ACCOUNT, since=D1)
    assert (e.subject, e.target_text, e.old_value, e.new_value) == ("bid", "retirement guest book", "0.50", "0.65")


async def test_a_default_bid_change_counts_as_a_bid_change(session_factory, store):
    p = FakeProvider([campaign()], [target(bid="0.35", default=True)])
    await snap(session_factory, p, D1)
    p.targets = [target(bid="0.30", default=True)]
    await snap(session_factory, p, D2)
    assert [e.subject for e in store.events(ACCOUNT, since=D1)] == ["bid"]


async def test_budget_and_state_changes_are_events(session_factory, store):
    p = FakeProvider([campaign(budget="3.00")], [target(state=TargetState.ENABLED)])
    await snap(session_factory, p, D1)
    p.campaigns = [campaign(budget="5.00", state=CampaignState.PAUSED)]
    p.targets = [target(state=TargetState.PAUSED)]
    await snap(session_factory, p, D2)
    got = {(e.subject, e.old_value, e.new_value) for e in store.events(ACCOUNT, since=D1)}
    assert got == {("budget", "3.00", "5.00"), ("campaign_state", "enabled", "paused"), ("target_state", "enabled", "paused")}


async def test_no_change_means_no_event(session_factory, store):
    p = FakeProvider([campaign()], [target()])
    await snap(session_factory, p, D1)
    result = await snap(session_factory, p, D2)
    assert result.new_events == 0 and store.events(ACCOUNT, since=D1) == []


async def test_new_campaigns_and_new_targets_are_not_changes(session_factory, store):
    p = FakeProvider([campaign()], [target()])
    await snap(session_factory, p, D1)
    p.campaigns = [campaign(), campaign("c9", "NostWS-Auto-US")]
    p.targets = [target(), target("t9", "c9", bid="0.50"), target("t2", "c1", TargetKind.LOOSE_MATCH, "0.40")]
    result = await snap(session_factory, p, D2)
    assert result.new_events == 0


async def test_running_twice_on_the_same_day_does_not_duplicate_events(session_factory, store):
    p = FakeProvider([campaign()], [target(bid="0.70")])
    await snap(session_factory, p, D1)
    p.targets = [target(bid="0.75")]
    await snap(session_factory, p, D2)
    again = await snap(session_factory, p, D2)
    assert len(store.events(ACCOUNT, since=D1)) == 1
    assert again.new_events == 0


async def test_a_change_made_after_the_days_first_snapshot_is_still_detected(session_factory, store):
    """Applied from here at 12:30, after the 10:30 snapshot: the next snapshot must not lose it."""
    p = FakeProvider([campaign()], [target(bid="0.70")])
    await snap(session_factory, p, D1)
    await snap(session_factory, p, D2)               # the morning snapshot
    p.targets = [target(bid="0.75")]                  # a change later the same day
    result = await snap(session_factory, p, D2)       # the snapshot right after it
    [e] = store.events(ACCOUNT, since=D1)
    assert result.new_events == 1
    assert (e.old_value, e.new_value, e.detected_on, e.previous_snapshot_on) == ("0.70", "0.75", D2, D2)
    again = await snap(session_factory, p, D3)        # the next day sees nothing new
    assert again.new_events == 0 and len(store.events(ACCOUNT, since=D1)) == 1


async def test_the_comparison_uses_the_latest_earlier_snapshot(session_factory, store):
    p = FakeProvider([campaign()], [target(bid="0.70")])
    await snap(session_factory, p, D1)
    p.targets = [target(bid="0.75")]
    await snap(session_factory, p, D3)  # three days later: the change was made between D1 and D3
    [e] = store.events(ACCOUNT, since=D1)
    assert (e.detected_on, e.previous_snapshot_on) == (D3, D1)


async def test_events_are_per_account_and_respect_since_and_campaign(session_factory, store):
    us = FakeProvider([campaign()], [target(bid="0.70")])
    other = FakeProvider([campaign("u1", "Tonsil-Auto-UK", account="amazon:UK")], [target("ut", "u1", bid="0.40", account="amazon:UK")])
    for p, acct in ((us, ACCOUNT), (other, "amazon:UK")):
        await snap(session_factory, p, D1, acct)
    us.targets = [target(bid="0.75")]
    other.targets = [target("ut", "u1", bid="0.45", account="amazon:UK")]
    await snap(session_factory, us, D2)
    await snap(session_factory, other, D2, "amazon:UK")
    assert len(store.events(ACCOUNT, since=D1)) == 1
    assert len(store.events("amazon:UK", since=D1)) == 1
    assert store.events(ACCOUNT, since=D3) == []
    assert store.events(ACCOUNT, since=D1, campaign_id="nope") == []


async def test_last_changes_gives_the_latest_day_per_campaign_and_kind(session_factory, store):
    p = FakeProvider([campaign(), campaign("c2", "Quiet-Auto-US")], [target(bid="0.70"), target("t2", "c2", bid="0.40")])
    await snap(session_factory, p, D1)
    p.targets = [target(bid="0.75"), target("t2", "c2", bid="0.40")]
    await snap(session_factory, p, D2)
    p.campaigns = [campaign(budget="4.00"), campaign("c2", "Quiet-Auto-US")]
    p.targets = [target(bid="0.80"), target("t2", "c2", bid="0.40")]
    await snap(session_factory, p, D3)
    last = store.last_changes(ACCOUNT)
    assert last["c1"].last_bid_change == D3
    assert last["c1"].last_budget_change == D3
    assert last["c1"].last_state_change is None
    assert last["c1"].campaign_name == "Tonsil-Auto-US"
    assert "c2" not in last or last["c2"].last_bid_change is None


async def test_money_values_keep_their_exact_text(session_factory, store):
    p = FakeProvider([campaign()], [target(bid="0.7")])
    await snap(session_factory, p, D1)
    p.targets = [target(bid="0.65")]
    await snap(session_factory, p, D2)
    [e] = store.events(ACCOUNT, since=D1)
    assert Decimal(e.old_value) == Decimal("0.7") and Decimal(e.new_value) == Decimal("0.65")


# MCP tools and command line

async def test_track_changes_tool_snapshots_and_get_recent_changes_reads(settings):
    async with Client(create_server(settings)) as client:
        first = await client.call_tool("track_changes", {"account_id": "mock-us"})
        [row] = first.data
        assert row.account_id == "mock-us" and row.campaigns > 0 and row.new_events == 0
        again = await client.call_tool("track_changes", {"account_id": "mock-us"})
        assert again.data[0].new_events == 0
        recent = await client.call_tool("get_recent_changes", {"account_id": "mock-us", "days": 7})
        assert recent.data.events == []
        assert recent.data.campaigns == []


async def test_get_recent_changes_rejects_a_bad_window(settings):
    from fastmcp.exceptions import ToolError

    async with Client(create_server(settings)) as client:
        with pytest.raises(ToolError):
            await client.call_tool("get_recent_changes", {"days": 0})


def test_snapshot_command_runs_against_the_mock_provider(settings, monkeypatch, capsys):
    from openads import reports_cli

    monkeypatch.setattr(reports_cli, "get_settings", lambda: settings)
    reports_cli.main(["snapshot", "--all"])
    out = capsys.readouterr().out
    assert "mock-us" in out and "0 changes" in out
