"""propose_changes: turn the daily report's bid actions into checked plans, one per account, awaiting approval.

Nothing is applied. Each plan carries its one-time token; the chat shows the changes, the user says yes,
and only then does execute_plan run (and only where execution is switched on).
"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastmcp import Client

from openads.actions import ActionService, Guardrails
from openads.analytics.daily_report import ActionPoint
from openads.core.models import ActionMode
from openads.providers.mock import MockProvider
from openads.server import create_server

D = Decimal
NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


def point(target_id, target_type, old, new, account="mock-us", campaign="Camp", field="bid", cid="cmp-1001"):
    return ActionPoint(campaign=campaign, campaign_id=cid, account_id=account, target="close-match",
                       target_id=target_id, target_type=target_type, field=field, old=old, new=new,
                       currency="USD", reason="ACoS 75% against break-even 36%.", waste=D("10"))


@pytest.fixture
def service(session_factory) -> ActionService:
    return ActionService(MockProvider(), session_factory, Guardrails(), execution_enabled=True, now=lambda: NOW)


def test_bid_points_become_the_matching_action_type():
    from openads.analytics.proposals import to_actions

    got = to_actions([point("tgt-1101", "target", "0.45", "0.50"), point("kw-2001", "keyword", "0.65", "0.60")])
    assert [(a.type, getattr(a, "target_id", None) or a.keyword_id, a.new_bid) for a in got["mock-us"]] == [
        ("update_target_bid", "tgt-1101", D("0.50")), ("update_bid", "kw-2001", D("0.60"))]
    assert "ACoS 75%" in got["mock-us"][0].reason


def test_audit_points_are_not_actions():
    from openads.analytics.proposals import to_actions

    assert to_actions([point("t", None, None, None, field="book page")]) == {}


def test_points_are_grouped_per_account():
    from openads.analytics.proposals import to_actions

    got = to_actions([point("a", "target", "0.45", "0.50", account="amazon:US"),
                      point("b", "target", "0.30", "0.35", account="amazon:UK")])
    assert sorted(got) == ["amazon:UK", "amazon:US"]


async def test_each_account_gets_a_reviewed_plan_with_a_token(service):
    from openads.analytics.proposals import plan_points

    proposal = await plan_points(service, [point("tgt-1101", "target", "0.45", "0.50")])
    [plan] = proposal.plans
    assert plan.mode == ActionMode.REVIEW and plan.confirmation_token and plan.actions[0].allowed
    assert proposal.blocked == [] and proposal.audits == []


async def test_a_change_that_breaks_a_guardrail_is_listed_as_blocked_not_planned(service):
    from openads.analytics.proposals import plan_points

    proposal = await plan_points(service, [point("tgt-1101", "target", "0.45", "0.90"),   # +100%: over the 30% limit
                                           point("tgt-1103", "target", "0.35", "0.40")])
    [plan] = proposal.plans
    assert [p.action.target_id for p in plan.actions] == ["tgt-1103"]
    assert len(proposal.blocked) == 1 and "limit" in proposal.blocked[0]


async def test_audits_are_passed_through_for_the_user(service):
    from openads.analytics.proposals import plan_points

    audit = point("t", None, None, None, field="book page", campaign="SrCat-Auto-US")
    proposal = await plan_points(service, [audit])
    assert proposal.plans == [] and "SrCat-Auto-US" in proposal.audits[0]


async def test_a_stale_report_is_caught_when_the_bid_has_moved(service):
    from openads.analytics.proposals import plan_points

    # The report says the bid is 0.50, but the account has 0.45: the user changed it since.
    proposal = await plan_points(service, [point("tgt-1101", "target", "0.50", "0.55")])
    assert proposal.plans == [] and "0.45" in proposal.blocked[0] and "changed" in proposal.blocked[0]


async def test_nothing_to_do_gives_an_empty_proposal(service):
    from openads.analytics.proposals import plan_points

    proposal = await plan_points(service, [])
    assert proposal.plans == [] and "Nothing" in proposal.next_step


async def test_propose_changes_tool_runs_and_never_applies(settings):
    async with Client(create_server(settings)) as client:
        result = (await client.call_tool("propose_changes", {})).data
        assert result.next_step
        audit = await client.call_tool("get_audit_log", {"account_id": "mock-us"})
        assert audit.data == []
