"""Applying changes: target bids in the action layer, and the Amazon write adapter.

Writes always pass plan -> guardrails -> one-time token -> execute -> audit log. This file covers the new
target-bid action (auto campaigns have targets, not keywords) and the Amazon adapter that applies actions.
No test talks to Amazon: an in-process fake answers over httpx.MockTransport and applies writes to its own copy.
"""

import copy
import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from pydantic import TypeAdapter

from openads.actions import ActionService, Guardrails
from openads.core.errors import InvalidRequestError, NotFoundError, ProviderRequestError
from openads.core.models import Action, ActionMode, CampaignState, Money, NegativeMatchType
from openads.data.repositories.reports import ReportStore
from openads.providers.amazon import AmazonProvider
from openads.providers.amazon.settings import AmazonSettings, load
from openads.providers.mock import MockProvider
from tests import test_milestone6_5 as base

parse = TypeAdapter(list[Action]).validate_python
NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
D = Decimal


# Action layer over the mock provider

@pytest.fixture
def service(session_factory) -> ActionService:
    return ActionService(MockProvider(), session_factory, Guardrails(), execution_enabled=True, now=lambda: NOW)


def test_update_target_bid_is_an_action_type():
    [a] = parse([{"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50", "reason": "ACoS under break-even"}])
    assert type(a).__name__ == "UpdateTargetBid" and a.new_bid == D("0.50")


async def test_plan_shows_before_and_after_for_a_target_bid(service):
    plan = await service.plan(parse([{"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50"}]),
                              "mock-us", ActionMode.REVIEW)
    [p] = plan.actions
    assert p.allowed and p.before == "0.45 USD" and p.after == "0.50 USD"
    assert "close-match" in p.description


async def test_a_target_on_the_default_bid_shows_the_default_as_its_before(service):
    plan = await service.plan(parse([{"type": "update_target_bid", "target_id": "tgt-1102", "new_bid": "0.45"}]),
                              "mock-us", ActionMode.REVIEW)
    assert plan.actions[0].before == "0.40 USD" and plan.actions[0].allowed


async def test_target_bid_guardrails_apply(service):
    plan = await service.plan(parse([{"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.90"}]),
                              "mock-us", ActionMode.REVIEW)
    assert not plan.actions[0].allowed and "limit" in plan.actions[0].violations[0]


async def test_unknown_target_is_a_violation(service):
    plan = await service.plan(parse([{"type": "update_target_bid", "target_id": "nope", "new_bid": "0.50"}]),
                              "mock-us", ActionMode.REVIEW)
    assert "not found" in plan.actions[0].violations[0]


async def test_two_changes_to_one_target_in_a_plan_are_a_duplicate(service):
    plan = await service.plan(parse([{"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50"},
                                     {"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.48"}]),
                              "mock-us", ActionMode.REVIEW)
    assert "Duplicate" in plan.actions[1].violations[0]


async def test_a_target_bid_plan_executes_with_its_token_and_changes_the_account(service):
    plan = await service.plan(parse([{"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50"}]),
                              "mock-us", ActionMode.REVIEW)
    result = await service.execute(plan.plan_id, plan.confirmation_token)
    assert result.status == "executed" and result.outcomes[0].after == "0.50 USD"
    targets = {t.id: t for t in await service.provider.get_targets("mock-us")}
    assert targets["tgt-1101"].bid.amount == D("0.50") and targets["tgt-1101"].bid_is_default is False
    [entry] = service.audit("mock-us")
    assert entry.action_type == "update_target_bid" and entry.status == "applied" and entry.target_id == "tgt-1101"


async def test_mock_target_bid_rejects_wrong_currency_and_nonpositive(service):
    p = service.provider
    with pytest.raises(InvalidRequestError):
        await p.update_target_bid("mock-us", "tgt-1101", Money(amount=D("0.5"), currency="GBP"))
    with pytest.raises(InvalidRequestError):
        await p.update_target_bid("mock-us", "tgt-1101", Money(amount=D("0"), currency="USD"))
    with pytest.raises(NotFoundError):
        await p.update_target_bid("mock-us", "nope", Money(amount=D("0.5"), currency="USD"))


# Amazon adapter over a fake that applies writes

class WritableAmazon(base.FakeAmazon):
    """FakeAmazon plus v3 write endpoints. Keeps its own copy of the data so a write is visible on read-back."""

    def __init__(self, ignore_writes: bool = False) -> None:
        super().__init__()
        self.state = {
            "campaigns": copy.deepcopy(base.CAMPAIGNS), "adGroups": copy.deepcopy(base.AD_GROUPS),
            "keywords": copy.deepcopy(base.KEYWORDS), "targetingClauses": copy.deepcopy(base.TARGETS),
            "negativeKeywords": copy.deepcopy(base.NEGATIVES),
            "campaignNegativeKeywords": copy.deepcopy(base.CAMPAIGN_NEGATIVES),
        }
        self.writes: list[dict] = []
        self.fail_with: str | None = None
        self.ignore_writes = ignore_writes

    ID_KEYS = {"campaigns": "campaignId", "keywords": "keywordId", "targetingClauses": "targetId"}
    LISTS = {"/sp/campaigns": "campaigns", "/sp/keywords": "keywords", "/sp/targets": "targetingClauses",
             "/sp/adGroups": "adGroups", "/sp/negativeKeywords": "negativeKeywords",
             "/sp/campaignNegativeKeywords": "campaignNegativeKeywords"}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method in ("PUT", "POST") and path in self.LISTS and not path.endswith("/list"):
            self.calls.append(f"{request.method} {request.url.host}{path}")
            return self._write(request, path)
        if request.method == "POST" and path.endswith("/list") and path.removesuffix("/list") in self.LISTS:
            self.calls.append(f"{request.method} {request.url.host}{path}")
            return self._list(request, path)
        return super().__call__(request)

    def _list(self, request, path):
        key = self.LISTS[path.removesuffix("/list")]
        body = json.loads(request.content)
        items = self.state[key]
        for flt, field in (("campaignIdFilter", "campaignId"), ("keywordIdFilter", "keywordId"),
                           ("targetIdFilter", "targetId"), ("adGroupIdFilter", "adGroupId")):
            wanted = body.get(flt, {}).get("include")
            if wanted:
                items = [i for i in items if str(i.get(field)) in wanted]
        return httpx.Response(200, json={key: items})

    def _write(self, request, path):
        key = self.LISTS[path]
        body = json.loads(request.content)
        self.writes.append({"method": request.method, "path": path, "body": body, "headers": dict(request.headers)})
        if self.fail_with:
            return httpx.Response(207, json={key: {"success": [], "error": [
                {"index": 0, "errors": [{"errorType": "INVALID_ARGUMENT", "errorValue": {"message": self.fail_with}}]}]}})
        items = body[key]
        success = []
        for i, item in enumerate(items):
            if request.method == "PUT":
                id_key = self.ID_KEYS[key]
                target = next(x for x in self.state[key] if str(x[id_key]) == str(item[id_key]))
                if not self.ignore_writes:
                    target.update({k: v for k, v in item.items() if k != id_key})
                success.append({"index": i, id_key: item[id_key]})
            else:
                new = {**item, "keywordId": f"new-{len(self.state[key]) + 1}"}
                self.state[key].append(new)
                success.append({"index": i, "keywordId": new["keywordId"]})
        return httpx.Response(207, json={key: {"success": success, "error": []}})


@pytest.fixture
def fake_amazon():
    return WritableAmazon()


@pytest.fixture
def amazon(amazon_env, fake_amazon, session_factory) -> AmazonProvider:
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake_amazon))
    return AmazonProvider(load(AmazonSettings), store=ReportStore(session_factory, "amazon"), http=http,
                          today=lambda: base.TODAY)


def usd(x) -> Money:
    return Money(amount=D(str(x)), currency="USD")


async def test_keyword_bid_is_sent_as_a_number_and_read_back(amazon, fake_amazon):
    kw = await amazon.update_bid("US", "k1", usd("0.60"))
    [w] = fake_amazon.writes
    assert (w["method"], w["path"]) == ("PUT", "/sp/keywords")
    assert w["body"] == {"keywords": [{"keywordId": "k1", "bid": 0.6}]}
    assert w["headers"]["content-type"] == "application/vnd.spKeyword.v3+json"
    assert w["headers"]["amazon-advertising-api-scope"] == "111"
    assert kw.bid.amount == D("0.6") and kw.id == "k1"


async def test_target_bid_on_an_auto_target_is_applied(amazon, fake_amazon):
    t = await amazon.update_target_bid("US", "t-close", usd("0.60"))
    [w] = fake_amazon.writes
    assert (w["method"], w["path"]) == ("PUT", "/sp/targets")
    assert w["body"] == {"targetingClauses": [{"targetId": "t-close", "bid": 0.6}]}
    assert w["headers"]["content-type"] == "application/vnd.spTargetingClause.v3+json"
    assert t.bid.amount == D("0.6") and t.bid_is_default is False


async def test_a_target_on_the_ad_group_default_gets_its_own_bid(amazon, fake_amazon):
    t = await amazon.update_target_bid("US", "t-loose", usd("0.65"))
    assert t.bid.amount == D("0.65") and t.bid_is_default is False


async def test_budget_is_sent_as_a_daily_budget(amazon, fake_amazon):
    c = await amazon.update_campaign_budget("US", "c-auto", usd("9"))
    [w] = fake_amazon.writes
    assert (w["method"], w["path"]) == ("PUT", "/sp/campaigns")
    assert w["body"] == {"campaigns": [{"campaignId": "c-auto", "budget": {"budgetType": "DAILY", "budget": 9.0}}]}
    assert c.daily_budget.amount == D("9.0")


async def test_pause_sets_the_state_to_paused(amazon, fake_amazon):
    c = await amazon.pause_campaign("US", "c-auto")
    assert fake_amazon.writes[0]["body"] == {"campaigns": [{"campaignId": "c-auto", "state": "PAUSED"}]}
    assert c.state == CampaignState.PAUSED


async def test_a_campaign_level_negative_is_posted_to_campaign_negatives(amazon, fake_amazon):
    n = await amazon.add_negative_keyword("US", "c-auto", "toddler", NegativeMatchType.NEGATIVE_PHRASE)
    [w] = fake_amazon.writes
    assert (w["method"], w["path"]) == ("POST", "/sp/campaignNegativeKeywords")
    assert w["body"] == {"campaignNegativeKeywords": [
        {"campaignId": "c-auto", "keywordText": "toddler", "matchType": "NEGATIVE_PHRASE", "state": "ENABLED"}]}
    assert n.text == "toddler" and n.match_type == NegativeMatchType.NEGATIVE_PHRASE and n.ad_group_id is None


async def test_an_ad_group_negative_is_posted_to_ad_group_negatives(amazon, fake_amazon):
    n = await amazon.add_negative_keyword("US", "c-auto", "free", NegativeMatchType.NEGATIVE_EXACT, ad_group_id="ag-auto")
    [w] = fake_amazon.writes
    assert (w["method"], w["path"]) == ("POST", "/sp/negativeKeywords")
    assert w["body"]["negativeKeywords"][0]["adGroupId"] == "ag-auto"
    assert n.ad_group_id == "ag-auto"


async def test_uk_writes_go_to_the_eu_host_with_the_uk_profile(amazon, fake_amazon):
    await amazon.update_campaign_budget("UK", "c-auto", Money(amount=D("9"), currency="GBP"))  # fake serves the same data for every profile
    assert any(c.startswith("PUT advertising-api-eu.amazon.com/sp/campaigns") for c in fake_amazon.calls)
    assert fake_amazon.writes[0]["headers"]["amazon-advertising-api-scope"] == "333"


async def test_an_amazon_error_is_raised_with_amazons_reason_and_not_retried(amazon, fake_amazon):
    fake_amazon.fail_with = "bid is below the minimum"
    with pytest.raises(ProviderRequestError, match="below the minimum"):
        await amazon.update_bid("US", "k1", usd("0.01"))
    assert len(fake_amazon.writes) == 1


async def test_a_write_amazon_accepts_but_does_not_apply_is_caught_on_read_back(amazon_env, session_factory):
    ignoring = WritableAmazon(ignore_writes=True)
    provider = AmazonProvider(load(AmazonSettings), store=ReportStore(session_factory, "amazon"),
                              http=httpx.AsyncClient(transport=httpx.MockTransport(ignoring)), today=lambda: base.TODAY)
    with pytest.raises(ProviderRequestError, match="reads back"):
        await provider.update_bid("US", "k1", usd("0.60"))


async def test_wrong_currency_is_refused_before_any_write(amazon, fake_amazon):
    with pytest.raises(InvalidRequestError, match="currency"):
        await amazon.update_bid("US", "k1", Money(amount=D("0.6"), currency="GBP"))
    assert fake_amazon.writes == []


async def test_unknown_ids_are_refused_before_any_write(amazon, fake_amazon):
    with pytest.raises(NotFoundError):
        await amazon.update_bid("US", "nope", usd("0.6"))
    with pytest.raises(NotFoundError):
        await amazon.update_target_bid("US", "nope", usd("0.6"))
    with pytest.raises(NotFoundError):
        await amazon.pause_campaign("US", "nope")
    assert fake_amazon.writes == []


async def test_a_full_plan_executes_against_amazon_and_is_audited(amazon, fake_amazon, session_factory):
    service = ActionService(amazon, session_factory, Guardrails(), execution_enabled=True, now=lambda: NOW)
    actions = parse([{"type": "update_target_bid", "target_id": "t-close", "new_bid": "0.60", "reason": "winner"},
                     {"type": "update_budget", "campaign_id": "c-auto", "new_daily_budget": "9.00"}])
    plan = await service.plan(actions, "US", ActionMode.REVIEW)
    assert all(p.allowed for p in plan.actions), [p.violations for p in plan.actions]
    result = await service.execute(plan.plan_id, plan.confirmation_token)
    assert result.status == "executed"
    assert [o.status.value for o in result.outcomes] == ["applied", "applied"]
    assert len(fake_amazon.writes) == 2
    assert {e.status for e in service.audit("US")} == {"applied"}


async def test_a_rejected_plan_makes_no_amazon_write(amazon, fake_amazon, session_factory):
    service = ActionService(amazon, session_factory, Guardrails(), execution_enabled=True, now=lambda: NOW)
    plan = await service.plan(parse([{"type": "update_target_bid", "target_id": "t-close", "new_bid": "5.00"}]),
                              "US", ActionMode.REVIEW)
    assert plan.confirmation_token is None
    assert fake_amazon.writes == []
