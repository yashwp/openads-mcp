"""MCP tools exposed to Claude.

Rule for this layer: a tool only validates input, calls the analytics or
provider layer, and returns domain models. No business logic lives here.

Changes to ad accounts go through mcp/action_tools.py only: plan, dry run,
guardrails, a one-time token, the audit log, and an execute tool that exists
only when EXECUTION_ENABLED=true.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from sqlalchemy.orm import Session, sessionmaker

from openads.config import Settings
from openads.core.errors import OpenAdsError
from openads.core.models import Campaign, Keyword, SearchTerm
from openads.data.sync import SyncResult, sync_campaigns as run_sync
from openads.providers.base import AdProvider


@dataclass(frozen=True)
class ToolDeps:
    """Everything tools need, built once in server.py. Tests build their own."""

    settings: Settings
    session_factory: sessionmaker[Session]
    provider: AdProvider
    #: Clock for default date ranges. Injectable so tests never depend on the real date.
    today: Callable[[], date] = field(default=lambda: datetime.now(UTC).date())


async def _call[T](awaitable: Awaitable[T]) -> T:
    """Await a lower-layer call; turn expected failures into a clean message for Claude."""
    try:
        return await awaitable
    except OpenAdsError as exc:
        raise ToolError(str(exc)) from exc


def register_tools(mcp: FastMCP, deps: ToolDeps) -> None:
    """Attach every tool to the server instance.

    Kept as a function (not module-level decorators) so tests can build a
    fresh server and so later milestones can register tools conditionally,
    for example hiding write tools unless execution mode is enabled.
    """
    from openads.mcp.action_tools import register_action_tools
    from openads.mcp.analytics_tools import register_analytics_tools
    from openads.mcp.brief_tools import register_brief_tools
    from openads.mcp.history_tools import register_history_tools
    from openads.mcp.report_tools import register_report_tools
    from openads.mcp.performance_tools import register_performance_tools
    from openads.mcp.sales_tools import register_sales_tools

    register_analytics_tools(mcp, deps)
    register_performance_tools(mcp, deps)
    register_action_tools(mcp, deps)
    if deps.settings.sales_enabled:
        register_sales_tools(mcp, deps)
    register_brief_tools(mcp, deps)
    register_history_tools(mcp, deps)
    register_report_tools(mcp, deps)
    provider = deps.provider

    def account(account_id: str | None) -> str:
        return account_id or deps.settings.default_account_id

    @mcp.tool
    async def get_campaigns(account_id: str | None = None) -> list[Campaign]:
        """List all advertising campaigns for an account.

        Args:
            account_id: Account identifier. Omit to use the configured default account.
        """
        return await _call(provider.get_campaigns(account(account_id)))

    @mcp.tool
    async def get_campaign(campaign_id: str, account_id: str | None = None) -> Campaign:
        """Get one campaign by id.

        Args:
            campaign_id: Campaign identifier, as returned by get_campaigns.
            account_id: Account identifier. Omit to use the configured default account.
        """
        return await _call(provider.get_campaign(account(account_id), campaign_id))

    @mcp.tool
    async def get_keywords(account_id: str | None = None, campaign_id: str | None = None) -> list[Keyword]:
        """List bid-on keywords with their match type, state and current bid.

        Args:
            account_id: Account identifier. Omit to use the configured default account.
            campaign_id: Limit to one campaign. Omit for all campaigns.
        """
        return await _call(provider.get_keywords(account(account_id), campaign_id))

    @mcp.tool
    async def get_search_terms(
        start_date: date,
        end_date: date,
        account_id: str | None = None,
        campaign_id: str | None = None,
    ) -> list[SearchTerm]:
        """List what shoppers searched, with impressions, clicks, spend, sales, orders,
        CTR, CPC, ACOS, ROAS and conversion rate summed over the date range.

        Ratios are fractions: acos 0.25 means 25%. acos is null when a term spent
        money but made no sales, which means wasted spend, not a perfect score.

        Args:
            start_date: First day, inclusive (YYYY-MM-DD).
            end_date: Last day, inclusive (YYYY-MM-DD).
            account_id: Account identifier. Omit to use the configured default account.
            campaign_id: Limit to one campaign. Omit for all campaigns.
        """
        return await _call(provider.get_search_terms(account(account_id), start_date, end_date, campaign_id))

    @mcp.tool
    async def sync_campaigns(account_id: str | None = None) -> SyncResult:
        """Fetch campaigns for an account and store today's snapshot in the database.

        Running it twice on the same UTC day updates rows instead of duplicating them.

        Args:
            account_id: Account identifier. Omit to use the configured default account.
        """
        return await _call(run_sync(deps.session_factory, provider, account(account_id)))
