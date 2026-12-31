"""Tools say whether they only read, so a client can allow all reads once and ask only for changes.

Without these hints an MCP client cannot tell get_campaigns from execute_plan, so it asks before every call.
"""

import pytest
from fastmcp import Client

from openads.config import Settings
from openads.mcp.annotations import annotations_for
from openads.server import create_server

READS = {
    "compare_days", "find_keyword_harvest", "find_wasted_spend", "generate_report", "get_accounts", "get_audit_log",
    "get_book_profit", "get_campaign", "get_campaign_performance", "get_campaigns", "get_daily_brief",
    "get_daily_performance", "get_daily_report", "get_dashboard_numbers", "get_keywords", "get_negative_keywords",
    "get_placement_performance", "get_recent_changes", "get_royalty_dashboard", "get_search_terms",
    "get_targeting_performance", "get_targets", "list_conversion_options", "suggest_bid_changes",
    "suggest_budget_changes", "suggest_negative_keywords", "plan_actions", "propose_changes",
}
LOCAL_ONLY_WRITES = {"import_sales_reports", "refresh_reports", "set_account_goal", "sync_campaigns", "track_changes"}


@pytest.fixture
async def tools(tmp_path):
    s = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 't.db'}", execution_enabled=True)
    async with Client(create_server(s)) as client:
        yield {t.name: t for t in await client.list_tools()}


@pytest.mark.asyncio
async def test_every_tool_says_whether_it_only_reads(tools):
    assert tools, "no tools listed"
    missing = [n for n, t in tools.items() if t.annotations is None or t.annotations.readOnlyHint is None]
    assert missing == []


@pytest.mark.asyncio
async def test_reading_tools_are_marked_read_only(tools):
    wrong = [n for n in READS if tools[n].annotations.readOnlyHint is not True]
    assert wrong == []


@pytest.mark.asyncio
async def test_execute_plan_is_the_only_tool_that_changes_the_ad_account(tools):
    a = tools["execute_plan"].annotations
    assert a.readOnlyHint is False and a.destructiveHint is True and a.openWorldHint is True
    others = [n for n, t in tools.items() if n != "execute_plan" and t.annotations.destructiveHint]
    assert others == []


@pytest.mark.asyncio
async def test_local_cache_writers_are_not_read_only_and_not_destructive(tools):
    for n in LOCAL_ONLY_WRITES:
        a = tools[n].annotations
        assert a.readOnlyHint is False and a.destructiveHint is False, n


@pytest.mark.asyncio
async def test_no_tool_is_left_unclassified(tools):
    classified = READS | LOCAL_ONLY_WRITES | {"execute_plan"}
    assert set(tools) - classified == set(), "classify new tools in openads/mcp/annotations.py and this test"


def test_an_unknown_tool_is_treated_as_a_change_not_a_read():
    a = annotations_for("something_new")
    assert a.readOnlyHint is False


def test_a_future_get_tool_counts_as_a_read():
    assert annotations_for("get_something_new").readOnlyHint is True
