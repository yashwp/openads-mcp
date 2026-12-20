"""Edge and failure cases for applying changes: stale reads, HTTP failures, races, caps, logging.

Happy paths live in test_writes.py. Here each test is something that can go wrong with real money attached.
No test talks to Amazon.
"""

import asyncio
import copy
import logging
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from fastmcp import Client

from openads.actions import ActionService, Guardrails
from openads.analytics.proposals import plan_points
from openads.config import Settings
from openads.core.errors import AuthenticationError, InvalidRequestError, ProviderRequestError
from openads.core.models import ActionMode, Money, NegativeMatchType
from openads.data.repositories.reports import ReportStore
from openads.providers.amazon import AmazonProvider
from openads.providers.amazon.settings import AmazonSettings, load
from openads.providers.mock import MockProvider
from openads.server import create_server
from tests import test_milestone6_5 as base
from tests.test_propose import point
from tests.test_writes import WritableAmazon, parse, usd

D = Decimal
NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


class Flaky(WritableAmazon):
    """Amazon answers a write with an error status, a bad body, or a dropped connection."""

    def __init__(self, status: int | None = None, body: dict | None = None, drop: bool = False, **kw) -> None:
        super().__init__(**kw)
        self.status, self.body, self.drop = status, body, drop

    def _write(self, request, path):
        self.writes.append({"path": path})
        if self.drop:
            raise httpx.ConnectError("connection reset")
        if self.status:
            return httpx.Response(self.status, text="slow down")
        if self.body is not None:
            return httpx.Response(200, json=self.body)
        self.writes.pop()
        return super()._write(request, path)


class SlowToSettle(WritableAmazon):
    """Amazon lists the old value for the first `stale` reads after a write, as an eventually consistent store may."""

    def __init__(self, stale: int) -> None:
        super().__init__()
        self.stale = stale
        self.before: dict | None = None
        self.list_reads_after_write = 0

    def _write(self, request, path):
        self.before = copy.deepcopy(self.state)
        return super()._write(request, path)

    def _list(self, request, path):
        if self.before is not None:
            self.list_reads_after_write += 1
            if self.stale > 0:
                self.stale -= 1
                live, self.state = self.state, self.before
                try:
                    return super()._list(request, path)
                finally:
                    self.state = live
        return super()._list(request, path)


def provider_for(fake, session_factory, naps: list | None = None) -> AmazonProvider:
    async def nap(seconds):  # no real waiting in tests
        if naps is not None:
            naps.append(seconds)

    return AmazonProvider(load(AmazonSettings), store=ReportStore(session_factory, "amazon"),
                          http=httpx.AsyncClient(transport=httpx.MockTransport(fake)), today=lambda: base.TODAY,
                          sleep=nap)


# Eventual consistency: Amazon applied the change but the list still shows the old value for a moment

async def test_a_briefly_stale_read_back_is_retried_and_succeeds(amazon_env, session_factory):
    fake, naps = SlowToSettle(stale=2), []
    kw = await provider_for(fake, session_factory, naps).update_bid("US", "k1", usd("0.60"))
    assert kw.bid.amount == D("0.6") and len(fake.writes) == 1      # one write, never repeated
    assert len(naps) == 2 and all(n > 0 for n in naps)


async def test_a_read_back_that_never_settles_fails_and_says_to_check_the_console(amazon_env, session_factory):
    fake = SlowToSettle(stale=99)
    with pytest.raises(ProviderRequestError, match="may still be applying") as info:
        await provider_for(fake, session_factory).update_target_bid("US", "t-close", usd("0.60"))
    assert "console" in str(info.value)
    assert len(fake.writes) == 1 and fake.list_reads_after_write <= 4   # bounded: no endless polling


# The write itself fails: nothing is retried, and the error is typed

@pytest.mark.parametrize("status,error", [(429, ProviderRequestError), (500, ProviderRequestError),
                                           (503, ProviderRequestError), (403, AuthenticationError),
                                           (401, AuthenticationError)])
async def test_an_error_status_on_a_write_is_raised_once_and_not_retried(amazon_env, session_factory, status, error):
    fake = Flaky(status=status)
    with pytest.raises(error):
        await provider_for(fake, session_factory).update_bid("US", "k1", usd("0.60"))
    assert len(fake.writes) == 1


async def test_a_dropped_connection_on_a_write_is_one_attempt_with_a_clear_error(amazon_env, session_factory):
    fake = Flaky(drop=True)
    with pytest.raises(ProviderRequestError, match="Could not reach Amazon"):
        await provider_for(fake, session_factory).add_negative_keyword("US", "c-auto", "toddler",
                                                                       NegativeMatchType.NEGATIVE_PHRASE)
    assert len(fake.writes) == 1            # a retried POST could have created a duplicate negative


@pytest.mark.parametrize("body", [{}, {"keywords": {}}, {"keywords": {"success": [], "error": []}},
                                   {"keywords": {"success": [{"index": 0}, {"index": 1}], "error": []}}])
async def test_an_answer_that_does_not_confirm_the_change_is_an_error(amazon_env, session_factory, body):
    with pytest.raises(ProviderRequestError, match="rejected"):
        await provider_for(Flaky(body=body), session_factory).update_bid("US", "k1", usd("0.60"))


async def test_the_error_names_amazons_reason_even_when_nested_differently(amazon_env, session_factory):
    body = {"keywords": {"success": [], "error": [{"index": 0, "errors": [
        {"errorType": "BID_TOO_LOW", "errorValue": {"bidTooLow": {"message": "minimum bid is 0.02"}}}]}]}}
    with pytest.raises(ProviderRequestError, match="minimum bid is 0.02"):
        await provider_for(Flaky(body=body), session_factory).update_bid("US", "k1", usd("0.01"))


# Inputs that must never reach Amazon

async def test_blank_or_whitespace_negative_text_is_refused_before_any_write(amazon_env):
    fake = WritableAmazon()
    p = AmazonProvider(load(AmazonSettings), http=httpx.AsyncClient(transport=httpx.MockTransport(fake)),
                       today=lambda: base.TODAY)
    for text in ("", "   ", "\t\n"):
        with pytest.raises(InvalidRequestError, match="empty"):
            await p.add_negative_keyword("US", "c-auto", text, NegativeMatchType.NEGATIVE_EXACT)
    assert fake.writes == []


async def test_negative_text_is_trimmed_before_it_is_sent(amazon_env, session_factory):
    fake = WritableAmazon()
    await provider_for(fake, session_factory).add_negative_keyword("US", "c-auto", "  toddler  ",
                                                                   NegativeMatchType.NEGATIVE_EXACT)
    assert fake.writes[0]["body"]["campaignNegativeKeywords"][0]["keywordText"] == "toddler"


@pytest.mark.parametrize("amount", ["0", "-0.10"])
async def test_a_zero_or_negative_amount_is_refused_before_any_write(amazon_env, session_factory, amount):
    fake = WritableAmazon()
    p = provider_for(fake, session_factory)
    with pytest.raises(InvalidRequestError, match="greater than zero"):
        await p.update_bid("US", "k1", Money(amount=D(amount), currency="USD"))
    with pytest.raises(InvalidRequestError, match="greater than zero"):
        await p.update_target_bid("US", "t-close", Money(amount=D(amount), currency="USD"))
    with pytest.raises(InvalidRequestError, match="greater than zero"):
        await p.update_campaign_budget("US", "c-auto", Money(amount=D(amount), currency="USD"))
    assert fake.writes == []


@pytest.mark.parametrize("bid", ["0.35", "0.55", "0.05", "1.15", "0.07"])
async def test_ordinary_bids_survive_the_float_round_trip(amazon_env, session_factory, bid):
    t = await provider_for(WritableAmazon(), session_factory).update_target_bid("US", "t-close", usd(bid))
    assert t.bid.amount == D(bid)


# Through the action service against Amazon

def service_for(provider, session_factory, **limits) -> ActionService:
    return ActionService(provider, session_factory, Guardrails(**limits), execution_enabled=True, now=lambda: NOW)


async def test_when_the_second_write_fails_the_third_is_skipped_and_all_are_audited(amazon_env, session_factory):
    class FailsOnCampaigns(WritableAmazon):
        def _write(self, request, path):
            if path == "/sp/campaigns":
                self.writes.append({"path": path})
                return httpx.Response(500, text="boom")
            return super()._write(request, path)

    fake = FailsOnCampaigns()
    svc = service_for(provider_for(fake, session_factory), session_factory)
    plan = await svc.plan(parse([
        {"type": "update_target_bid", "target_id": "t-close", "new_bid": "0.60"},
        {"type": "update_budget", "campaign_id": "c-auto", "new_daily_budget": "9.00"},
        {"type": "update_bid", "keyword_id": "k1", "new_bid": "0.60"}]), "US", ActionMode.REVIEW)
    result = await svc.execute(plan.plan_id, plan.confirmation_token)
    assert result.status == "partial"
    assert [o.status.value for o in result.outcomes] == ["applied", "failed", "skipped"]
    assert [w["path"] for w in fake.writes] == ["/sp/targets", "/sp/campaigns"]   # the keyword was never touched
    assert [e.status for e in svc.audit("US")].count("applied") == 1
    assert result.outcomes[1].message and "500" in result.outcomes[1].message


async def test_a_bid_that_moved_after_planning_is_rechecked_at_execute(service_mock):
    svc, mock = service_mock
    plan = await svc.plan(parse([{"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50"}]),
                          "mock-us", ActionMode.REVIEW)
    await mock.update_target_bid("mock-us", "tgt-1101", usd("0.80"))       # someone changed it in the console
    result = await svc.execute(plan.plan_id, plan.confirmation_token)
    assert result.status == "rejected" and result.outcomes[0].status.value == "rejected"
    targets = {t.id: t for t in await mock.get_targets("mock-us")}
    assert targets["tgt-1101"].bid.amount == D("0.80")                      # our change was not applied over theirs


async def test_two_executes_with_one_token_apply_the_change_once(amazon_env, session_factory):
    fake = WritableAmazon()
    svc = service_for(provider_for(fake, session_factory), session_factory)
    plan = await svc.plan(parse([{"type": "update_target_bid", "target_id": "t-close", "new_bid": "0.60"}]),
                          "US", ActionMode.REVIEW)
    results = await asyncio.gather(svc.execute(plan.plan_id, plan.confirmation_token),
                                   svc.execute(plan.plan_id, plan.confirmation_token), return_exceptions=True)
    assert sum(1 for r in results if not isinstance(r, Exception)) == 1
    assert sum(1 for r in results if isinstance(r, InvalidRequestError)) == 1
    assert len(fake.writes) == 1


async def test_the_daily_cap_counts_target_bid_changes(service_mock):
    _, mock = service_mock
    svc = ActionService(mock, service_mock[0].session_factory, Guardrails(max_actions_per_day=2),
                        execution_enabled=True, now=lambda: NOW)
    first = await svc.plan(parse([{"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50"},
                                  {"type": "update_target_bid", "target_id": "tgt-1103", "new_bid": "0.40"}]),
                           "mock-us", ActionMode.REVIEW)
    await svc.execute(first.plan_id, first.confirmation_token)
    second = await svc.plan(parse([{"type": "update_target_bid", "target_id": "tgt-1104", "new_bid": "0.31"}]),
                            "mock-us", ActionMode.REVIEW)
    assert second.actions[0].allowed is False and "daily limit" in second.actions[0].violations[0]
    assert second.confirmation_token is None


# propose_changes edges

@pytest.fixture
def service_mock(session_factory):
    mock = MockProvider()
    return ActionService(mock, session_factory, Guardrails(), execution_enabled=True, now=lambda: NOW), mock


async def test_with_execution_off_the_proposal_says_the_server_cannot_apply(session_factory):
    svc = ActionService(MockProvider(), session_factory, Guardrails(), execution_enabled=False, now=lambda: NOW)
    proposal = await plan_points(svc, [point("tgt-1101", "target", "0.45", "0.50")])
    assert "cannot apply" in proposal.next_step and "console" in proposal.next_step


async def test_when_every_change_is_blocked_no_plan_is_made(service_mock):
    svc, _ = service_mock
    proposal = await plan_points(svc, [point("tgt-1101", "target", "0.45", "0.95"),
                                       point("tgt-1103", "target", "0.99", "1.04")])      # second one: stale
    assert proposal.plans == [] and len(proposal.blocked) == 2 and "blocked" in proposal.next_step


async def test_a_mixed_proposal_plans_only_the_good_change_and_its_token_executes_only_that(service_mock):
    svc, mock = service_mock
    proposal = await plan_points(svc, [point("tgt-1101", "target", "0.45", "0.90"),      # over the limit
                                       point("tgt-1103", "target", "0.35", "0.40")])
    [plan] = proposal.plans
    assert [p.action.target_id for p in plan.actions] == ["tgt-1103"] and len(proposal.blocked) == 1
    await svc.execute(plan.plan_id, plan.confirmation_token)
    targets = {t.id: t for t in await mock.get_targets("mock-us")}
    assert (targets["tgt-1103"].bid.amount, targets["tgt-1101"].bid.amount) == (D("0.40"), D("0.45"))


async def test_the_same_target_twice_in_a_report_is_planned_once(service_mock):
    svc, _ = service_mock
    proposal = await plan_points(svc, [point("tgt-1101", "target", "0.45", "0.50"),
                                       point("tgt-1101", "target", "0.45", "0.48")])
    assert [p.action.new_bid for p in proposal.plans[0].actions] == [D("0.50")]
    assert len(proposal.blocked) == 1 and "Duplicate" in proposal.blocked[0]


async def test_a_keyword_point_and_a_target_point_in_one_plan(service_mock):
    svc, _ = service_mock
    proposal = await plan_points(svc, [point("tgt-1101", "target", "0.45", "0.50"),
                                       point("kw-1001", "keyword", None, "0.60")])
    kinds = [p.action.type for p in proposal.plans[0].actions] if proposal.plans else []
    assert "update_target_bid" in kinds


# Secrets

async def test_the_confirmation_token_never_reaches_the_log(tmp_path, caplog):
    s = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'f.db'}", execution_enabled=True)
    caplog.set_level(logging.DEBUG)
    async with Client(create_server(s)) as client:
        plan = (await client.call_tool("plan_actions", {"account_id": "mock-us", "actions": [
            {"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50"}]})).data
        await client.call_tool("execute_plan", {"plan_id": plan.plan_id,
                                                 "confirmation_token": plan.confirmation_token})
    assert "execute_plan" in caplog.text and plan.confirmation_token not in caplog.text


async def test_a_wrong_token_is_refused_and_the_change_not_applied(service_mock):
    svc, mock = service_mock
    plan = await svc.plan(parse([{"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50"}]),
                          "mock-us", ActionMode.REVIEW)
    with pytest.raises(InvalidRequestError, match="does not match"):
        await svc.execute(plan.plan_id, "x" * len(plan.confirmation_token))
    targets = {t.id: t for t in await mock.get_targets("mock-us")}
    assert targets["tgt-1101"].bid.amount == D("0.45")
    again = await svc.execute(plan.plan_id, plan.confirmation_token)       # the real token still works once
    assert again.status == "executed"
