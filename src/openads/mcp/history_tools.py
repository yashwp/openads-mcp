"""Change history tools: take a snapshot, and read what changed between snapshots. Neither changes an ad account."""

from datetime import timedelta

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from openads.core.models import RecentChanges
from openads.data.history import HistoryStore, SnapshotResult, snapshot_account
from openads.mcp.accounts import resolve_accounts

MAX_EVENTS = 500


def register_history_tools(mcp: FastMCP, deps) -> None:
    from openads.mcp.tools import _call

    store = HistoryStore(deps.session_factory)

    @mcp.tool
    async def track_changes(account_id: str | None = None) -> list[SnapshotResult]:
        """Take today's snapshot of every campaign budget, campaign state and keyword or target bid,
        and record what differs from the previous snapshot. Reads the ad account only.

        Run it once a day (the pre-fetch task does) so changes are dated within a day. Running it
        again on the same day is safe. The first snapshot of an account has nothing to compare with,
        so it records no changes.

        Args:
            account_id: Limit to one account. Omit for every account.
        """
        results = []
        for account in await _call(resolve_accounts(deps, account_id)):
            results.append(await _call(snapshot_account(deps.session_factory, deps.provider, account.id)))
        return results

    @mcp.tool
    async def get_recent_changes(
        account_id: str | None = None, days: int = 14, campaign_id: str | None = None
    ) -> RecentChanges:
        """What changed in an ad account lately: bid, budget and enabled/paused changes, newest first,
        plus the last day each kind of change was seen per campaign.

        Use it before suggesting a bid change: the rule is one change per campaign every 3 days, so a
        campaign whose last_bid_change is within 3 days should be left alone. Changes are dated the day
        they were first seen, which is at most a day after the real edit.

        Args:
            account_id: Limit to one account. Omit for every account.
            days: How far back to look, 1 to 365. Default 14.
            campaign_id: Limit to one campaign.
        """
        if not 1 <= days <= 365:
            raise ToolError("days must be between 1 and 365.")
        since = deps.today() - timedelta(days=days)
        events, campaigns = [], []
        for account in await _call(resolve_accounts(deps, account_id)):
            events += store.events(account.id, since, campaign_id)
            campaigns += [c for c in store.last_changes(account.id).values()
                          if not campaign_id or c.campaign_id == campaign_id]
        events.sort(key=lambda e: e.detected_on, reverse=True)
        return RecentChanges(events=events[:MAX_EVENTS], campaigns=sorted(campaigns, key=lambda c: c.campaign_name))
