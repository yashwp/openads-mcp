"""After a plan is applied: refresh change history so the 3-day rule sees it, and hand back a timeline note."""

from datetime import date

from fastmcp import Client

from openads.actions.followup import timeline_note
from openads.actions.models import ActionOutcome, ActionStatus, ExecutionResult
from openads.server import create_server

TODAY = date(2026, 12, 20)


def outcome(i, status, text="Change bid on target 'close-match' in 'Tonsil-Auto-US' from 0.45 to 0.50 USD (+11%)"):
    return ActionOutcome(index=i, description=text, status=status, before="0.45 USD", after="0.50 USD")


def result(*outcomes, status="executed"):
    return ExecutionResult(plan_id="p", account_id="amazon:US", status=status, outcomes=list(outcomes))


def test_note_lists_what_was_applied_with_the_date():
    note = timeline_note(result(outcome(0, ActionStatus.APPLIED), outcome(1, ActionStatus.APPLIED, "Pause campaign 'X'")), TODAY)
    assert note.startswith("Dec 20: applied from OpenAds after approval.")
    assert "Tonsil-Auto-US" in note and "Pause campaign 'X'" in note


def test_note_says_when_part_of_the_plan_failed():
    note = timeline_note(result(outcome(0, ActionStatus.APPLIED), outcome(1, ActionStatus.FAILED), status="partial"), TODAY)
    assert "1 of 2 applied" in note and "failed" in note.lower()


def test_nothing_applied_gives_no_note():
    assert timeline_note(result(outcome(0, ActionStatus.REJECTED), status="rejected"), TODAY) is None


async def test_execute_plan_refreshes_history_and_returns_the_note(tmp_path):
    from openads.config import Settings

    s = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'f.db'}", execution_enabled=True)
    async with Client(create_server(s)) as client:
        await client.call_tool("track_changes", {"account_id": "mock-us"})  # this morning's snapshot
        plan = (await client.call_tool("plan_actions", {"account_id": "mock-us", "actions": [
            {"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50", "reason": "winner"}]})).data
        done = (await client.call_tool("execute_plan", {"plan_id": plan.plan_id,
                                                         "confirmation_token": plan.confirmation_token})).data
        assert done.status == "executed" and done.history_refreshed is True
        assert "applied from OpenAds" in done.timeline_note
        changes = (await client.call_tool("get_recent_changes", {"account_id": "mock-us", "days": 3})).data
        assert [(e.subject, e.old_value, e.new_value) for e in changes.events] == [("bid", "0.45", "0.50")]


async def test_a_failed_history_refresh_does_not_fail_the_execution(tmp_path, monkeypatch):
    from openads.config import Settings
    from openads.mcp import action_tools

    async def broken(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(action_tools, "snapshot_account", broken)
    s = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'f.db'}", execution_enabled=True)
    async with Client(create_server(s)) as client:
        plan = (await client.call_tool("plan_actions", {"account_id": "mock-us", "actions": [
            {"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50"}]})).data
        done = (await client.call_tool("execute_plan", {"plan_id": plan.plan_id,
                                                         "confirmation_token": plan.confirmation_token})).data
        assert done.status == "executed" and done.history_refreshed is False

