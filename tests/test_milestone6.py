"""Milestone 6: actions behind review, dry run, guardrails, one-time token, execution mode and audit log."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pydantic import TypeAdapter, ValidationError

from openads.actions import ActionService, Guardrails
from openads.actions.service import _hash
from openads.config import Settings
from openads.core.errors import InvalidRequestError, NotFoundError, ProviderRequestError
from openads.core.models import Action, ActionMode, CampaignState
from openads.data.models import ActionPlanRow
from openads.providers.mock import MockProvider
from openads.server import create_server

ACCT = "mock-us"
NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
parse = TypeAdapter(list[Action]).validate_python


class Clock:
    """Controllable time, so expiry and the daily cap are testable."""

    def __init__(self, t: datetime = NOW) -> None:
        self.t = t

    def __call__(self) -> datetime:
        return self.t


@pytest.fixture
def provider() -> MockProvider:
    return MockProvider()


@pytest.fixture
def clock() -> Clock:
    return Clock()


def make_service(provider, session_factory, clock, enabled=True, **limits) -> ActionService:
    return ActionService(provider, session_factory, Guardrails(**limits), execution_enabled=enabled, now=clock)


@pytest.fixture
def service(provider, session_factory, clock) -> ActionService:
    return make_service(provider, session_factory, clock)


GOOD = [
    {"type": "update_bid", "keyword_id": "kw-2001", "new_bid": "0.70", "reason": "ACOS under target"},
    {"type": "pause_campaign", "campaign_id": "cmp-2001"},
    {"type": "add_negative_keyword", "campaign_id": "cmp-1001", "text": "free coloring pages"},
    {"type": "update_budget", "campaign_id": "cmp-1002", "new_daily_budget": "8.00"},
]


# Action parsing --------------------------------------------------------------


def test_action_union_picks_model_by_type():
    actions = parse(GOOD)
    assert [type(a).__name__ for a in actions] == ["UpdateBid", "PauseCampaign", "AddNegativeKeyword", "UpdateBudget"]
    assert actions[2].match_type == "negative_exact"


def test_unknown_or_invalid_action_rejected():
    with pytest.raises(ValidationError):
        parse([{"type": "delete_campaign", "campaign_id": "cmp-1001"}])
    with pytest.raises(ValidationError):
        parse([{"type": "update_bid", "keyword_id": "kw-2001", "new_bid": "-1"}])


# Guardrails and planning -----------------------------------------------------


async def test_review_plan_passes_and_changes_nothing(service, provider):
    plan = await service.plan(parse(GOOD), ACCT, ActionMode.REVIEW)
    assert plan.executable and plan.confirmation_token
    assert [p.before for p in plan.actions] == ["0.60 USD", "enabled", None, "5.00 USD"]
    assert (await provider.get_keywords(ACCT))[0].bid.amount == Decimal("0.60")
    assert service.audit(ACCT) == []  # review logs nothing


@pytest.mark.parametrize("action, problem", [
    ({"type": "update_bid", "keyword_id": "kw-2001", "new_bid": "0.90"}, "exceeds the 30%"),
    ({"type": "update_bid", "keyword_id": "kw-2001", "new_bid": "0.01"}, "below the minimum"),
    ({"type": "update_bid", "keyword_id": "kw-9999", "new_bid": "0.50"}, "not found"),
    ({"type": "update_budget", "campaign_id": "cmp-1002", "new_daily_budget": "10.01"}, "exceeds 2.0x"),
    ({"type": "update_budget", "campaign_id": "cmp-1002", "new_daily_budget": "0.50"}, "below the minimum"),
    ({"type": "pause_campaign", "campaign_id": "cmp-1003"}, "already paused"),
    ({"type": "pause_campaign", "campaign_id": "cmp-0000"}, "not found"),
])
async def test_guardrail_violations(service, action, problem):
    plan = await service.plan(parse([action]), ACCT, ActionMode.REVIEW)
    assert not plan.executable
    assert plan.confirmation_token is None
    assert problem in plan.actions[0].violations[0]


async def test_exactly_30_percent_and_2x_are_allowed(service):
    plan = await service.plan(parse([
        {"type": "update_bid", "keyword_id": "kw-2001", "new_bid": "0.78"},
        {"type": "update_budget", "campaign_id": "cmp-1002", "new_daily_budget": "10.00"},
    ]), ACCT, ActionMode.REVIEW)
    assert plan.executable


async def test_duplicates_in_one_plan_rejected(service):
    plan = await service.plan(parse([
        {"type": "add_negative_keyword", "campaign_id": "cmp-1001", "text": "Free  Pages"},
        {"type": "add_negative_keyword", "campaign_id": "cmp-1001", "text": "free pages"},
    ]), ACCT, ActionMode.REVIEW)
    assert plan.actions[0].allowed and "Duplicate of action 0" in plan.actions[1].violations[0]


async def test_existing_negative_rejected(service, provider):
    await provider.add_negative_keyword(ACCT, "cmp-1001", "free pages", "negative_exact")
    plan = await service.plan(parse([{"type": "add_negative_keyword", "campaign_id": "cmp-1001", "text": "FREE pages"}]), ACCT, ActionMode.REVIEW)
    assert "already a negative_exact" in plan.actions[0].violations[0]


async def test_empty_plan_rejected(service):
    with pytest.raises(InvalidRequestError):
        await service.plan([], ACCT, ActionMode.REVIEW)


# Dry run ---------------------------------------------------------------------


async def test_dry_run_logs_without_writing(service, provider):
    plan = await service.plan(parse(GOOD), ACCT, ActionMode.DRY_RUN)
    log = service.audit(ACCT)
    assert len(log) == 4 and {e.status for e in log} == {"simulated"}
    assert {e.plan_id for e in log} == {plan.plan_id}
    # The ad account is untouched.
    assert (await provider.get_keywords(ACCT))[0].bid.amount == Decimal("0.60")
    assert (await provider.get_campaign(ACCT, "cmp-2001")).state == CampaignState.ENABLED
    assert await provider.get_negative_keywords(ACCT) == []
    assert (await provider.get_campaign(ACCT, "cmp-1002")).daily_budget.amount == Decimal("5.00")


async def test_dry_run_logs_rejections_too(service):
    await service.plan(parse([{"type": "update_bid", "keyword_id": "kw-2001", "new_bid": "5"}]), ACCT, ActionMode.DRY_RUN)
    [entry] = service.audit(ACCT)
    assert entry.status == "rejected" and "30%" in entry.message


# Execute ---------------------------------------------------------------------


async def test_execute_applies_and_audits(service, provider):
    plan = await service.plan(parse(GOOD), ACCT, ActionMode.REVIEW)
    result = await service.execute(plan.plan_id, plan.confirmation_token)
    assert result.status == "executed"
    assert [o.status for o in result.outcomes] == ["applied"] * 4
    assert (await provider.get_keywords(ACCT))[0].bid.amount == Decimal("0.70")
    assert (await provider.get_campaign(ACCT, "cmp-2001")).state == CampaignState.PAUSED
    assert (await provider.get_negative_keywords(ACCT))[0].text == "free coloring pages"
    assert (await provider.get_campaign(ACCT, "cmp-1002")).daily_budget.amount == Decimal("8.00")
    log = service.audit(ACCT)
    assert [e.status for e in log] == ["applied"] * 4
    assert log[-1].reason == "ACOS under target" and log[-1].before == "0.60 USD" and log[-1].after == "0.70 USD"


async def test_token_is_single_use(service):
    plan = await service.plan(parse(GOOD[:1]), ACCT, ActionMode.REVIEW)
    await service.execute(plan.plan_id, plan.confirmation_token)
    with pytest.raises(InvalidRequestError, match="already used"):
        await service.execute(plan.plan_id, plan.confirmation_token)


async def test_wrong_token_and_unknown_plan(service):
    plan = await service.plan(parse(GOOD[:1]), ACCT, ActionMode.REVIEW)
    with pytest.raises(InvalidRequestError, match="does not match"):
        await service.execute(plan.plan_id, "guess")
    with pytest.raises(NotFoundError):
        await service.execute("no-such-plan", plan.confirmation_token)


async def test_token_is_stored_hashed(service, session_factory):
    plan = await service.plan(parse(GOOD[:1]), ACCT, ActionMode.REVIEW)
    with session_factory() as s:
        row = s.get(ActionPlanRow, plan.plan_id)
    assert row.token_hash == _hash(plan.confirmation_token) != plan.confirmation_token


async def test_expired_plan_refused(service, clock, provider):
    plan = await service.plan(parse(GOOD[:1]), ACCT, ActionMode.REVIEW)
    clock.t = NOW + timedelta(minutes=16)
    with pytest.raises(InvalidRequestError, match="expired"):
        await service.execute(plan.plan_id, plan.confirmation_token)
    assert (await provider.get_keywords(ACCT))[0].bid.amount == Decimal("0.60")


async def test_blocked_plan_cannot_execute(service):
    plan = await service.plan(parse([{"type": "update_bid", "keyword_id": "kw-2001", "new_bid": "5"}]), ACCT, ActionMode.REVIEW)
    with pytest.raises(InvalidRequestError):
        await service.execute(plan.plan_id, "anything")


async def test_execute_disabled(provider, session_factory, clock):
    service = make_service(provider, session_factory, clock, enabled=False)
    plan = await service.plan(parse(GOOD[:1]), ACCT, ActionMode.REVIEW)
    assert "disabled" in plan.next_step
    with pytest.raises(InvalidRequestError, match="disabled"):
        await service.execute(plan.plan_id, plan.confirmation_token)


async def test_revalidates_against_live_state(service, provider):
    """Someone changed the bid after review: the reviewed change is now over 30%, so nothing runs."""
    plan = await service.plan(parse([
        {"type": "update_bid", "keyword_id": "kw-2001", "new_bid": "0.70"},
        {"type": "pause_campaign", "campaign_id": "cmp-2001"},
    ]), ACCT, ActionMode.REVIEW)
    from openads.core.models import Money
    await provider.update_bid(ACCT, "kw-2001", Money(amount=Decimal("0.40"), currency="USD"))

    result = await service.execute(plan.plan_id, plan.confirmation_token)
    assert result.status == "rejected"
    assert [o.status for o in result.outcomes] == ["rejected", "skipped"]
    assert (await provider.get_campaign(ACCT, "cmp-2001")).state == CampaignState.ENABLED


async def test_stops_at_first_failure(service, provider, monkeypatch):
    async def boom(*args, **kwargs):
        raise ProviderRequestError("platform said no")

    monkeypatch.setattr(provider, "pause_campaign", boom)
    plan = await service.plan(parse(GOOD), ACCT, ActionMode.REVIEW)
    result = await service.execute(plan.plan_id, plan.confirmation_token)
    assert result.status == "partial"
    assert [o.status for o in result.outcomes] == ["applied", "failed", "skipped", "skipped"]
    assert "platform said no" in result.outcomes[1].message
    assert [e.status for e in reversed(service.audit(ACCT))] == ["applied", "failed", "skipped", "skipped"]


async def test_daily_cap(provider, session_factory, clock):
    service = make_service(provider, session_factory, clock, max_actions_per_day=2)
    plan = await service.plan(parse(GOOD[:2]), ACCT, ActionMode.REVIEW)
    await service.execute(plan.plan_id, plan.confirmation_token)

    plan = await service.plan(parse(GOOD[2:3]), ACCT, ActionMode.REVIEW)
    assert plan.actions_applied_today == 2
    assert "daily limit" in plan.actions[0].violations[0]

    clock.t = NOW + timedelta(days=1)  # new UTC day, cap resets
    assert (await service.plan(parse(GOOD[2:3]), ACCT, ActionMode.REVIEW)).executable


async def test_dry_runs_do_not_count_toward_cap(provider, session_factory, clock):
    service = make_service(provider, session_factory, clock, max_actions_per_day=1)
    await service.plan(parse(GOOD), ACCT, ActionMode.DRY_RUN)
    assert (await service.plan(parse(GOOD[:1]), ACCT, ActionMode.REVIEW)).executable


# Settings and MCP tools ------------------------------------------------------


def test_guardrails_from_settings():
    g = Guardrails.from_settings(Settings(_env_file=None, max_bid_change="0.2", max_actions_per_day=5))
    assert g.max_bid_change == Decimal("0.2") and g.max_actions_per_day == 5


def test_execution_disabled_by_default():
    assert Settings(_env_file=None).execution_enabled is False


async def test_execute_tool_hidden_by_default(settings):
    async with Client(create_server(settings)) as client:
        names = {t.name for t in await client.list_tools()}
    assert {"plan_actions", "get_audit_log", "get_negative_keywords"} <= names
    assert "execute_plan" not in names


async def test_full_flow_over_mcp(tmp_path):
    settings = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'm6.db'}", execution_enabled=True)
    async with Client(create_server(settings)) as client:
        assert "execute_plan" in {t.name for t in await client.list_tools()}

        dry = (await client.call_tool("plan_actions", {"actions": GOOD[:2], "mode": "dry_run"})).structured_content
        assert dry["executable"] and dry["mode"] == "dry_run"
        kws = (await client.call_tool("get_keywords", {"campaign_id": "cmp-1002"})).structured_content["result"]
        assert kws[0]["bid"]["amount"] == "0.60"

        done = (await client.call_tool("execute_plan", {
            "plan_id": dry["plan_id"], "confirmation_token": dry["confirmation_token"],
        })).structured_content
        assert done["status"] == "executed"

        log = (await client.call_tool("get_audit_log", {})).structured_content["result"]
        assert [e["status"] for e in log] == ["applied", "applied", "simulated", "simulated"]

        with pytest.raises(ToolError, match="already used"):
            await client.call_tool("execute_plan", {
                "plan_id": dry["plan_id"], "confirmation_token": dry["confirmation_token"],
            })
