"""Accounts, targets and performance tools: the daily dashboard data. Read-only.

Date ranges default to the 7 days ending yesterday. On Amazon, performance
comes from reports Amazon builds in the background; the first question about
new days may answer "still building, ask again later". After that it is instant.
"""

from datetime import date, timedelta

from fastmcp import FastMCP

from openads.analytics.daily import DayComparison, build_day_comparison
from openads.core.models import (
    Account,
    CampaignMetrics,
    DailyCampaignMetrics,
    PlacementPerformance,
    Target,
    TargetingPerformance,
)


def register_performance_tools(mcp: FastMCP, deps) -> None:
    from openads.mcp.tools import _call

    provider = deps.provider

    def account(account_id: str | None) -> str:
        return account_id or deps.settings.default_account_id

    def span(start: date | None, end: date | None) -> tuple[date, date]:
        last = end or deps.today() - timedelta(days=1)
        return start or last - timedelta(days=6), last

    @mcp.tool
    async def get_accounts() -> list[Account]:
        """List every ad account the credentials can see, one per marketplace, with currency.

        On Amazon an account id is a profile id; the country code (US, UK, CA, AU) also
        works as the account id when that country has one profile.
        """
        return await _call(provider.get_accounts())

    @mcp.tool
    async def get_targets(account_id: str | None = None, campaign_id: str | None = None) -> list[Target]:
        """List non-keyword targets with their bids: auto groups (close match, loose match,
        substitutes, complements) and product or category targets. bid_is_default means the
        target uses its ad group's default bid.

        Args:
            account_id: Account id or country code. Omit for the configured default.
            campaign_id: Limit to one campaign.
        """
        return await _call(provider.get_targets(account(account_id), campaign_id))

    @mcp.tool
    async def get_campaign_performance(
        start_date: date | None = None, end_date: date | None = None, account_id: str | None = None
    ) -> list[CampaignMetrics]:
        """Per campaign over a date range: impressions, clicks, CTR, CPC, spend, orders, sales,
        ACOS, ROAS, and Kindle pages read from ads. Includes campaigns with no traffic.

        Args:
            start_date: First day (YYYY-MM-DD). Omit for 7 days ending yesterday.
            end_date: Last day. Omit for yesterday.
            account_id: Account id or country code. Omit for the configured default.
        """
        start, end = span(start_date, end_date)
        return await _call(provider.get_campaign_metrics(account(account_id), start, end))

    @mcp.tool
    async def get_daily_performance(
        start_date: date | None = None,
        end_date: date | None = None,
        account_id: str | None = None,
        campaign_id: str | None = None,
    ) -> list[DailyCampaignMetrics]:
        """One row per campaign per day: impressions, clicks, CTR, CPC, spend, orders, sales, ACOS.

        Args:
            start_date: First day (YYYY-MM-DD). Omit for 7 days ending yesterday.
            end_date: Last day. Omit for yesterday.
            account_id: Account id or country code. Omit for the configured default.
            campaign_id: Limit to one campaign.
        """
        start, end = span(start_date, end_date)
        return await _call(provider.get_daily_campaign_metrics(account(account_id), start, end, campaign_id))

    @mcp.tool
    async def compare_days(day: date | None = None, account_id: str | None = None) -> DayComparison:
        """Each campaign on one day against the day before: impressions, clicks, spend, orders,
        sales. Biggest movement first. Use it to see the effect of yesterday's bid changes.

        Args:
            day: The day to look at (YYYY-MM-DD). Omit for yesterday.
            account_id: Account id or country code. Omit for the configured default.
        """
        acct = account(account_id)
        target = day or deps.today() - timedelta(days=1)

        async def run() -> DayComparison:
            rows = await provider.get_daily_campaign_metrics(acct, target - timedelta(days=1), target)
            campaigns = await provider.get_campaigns(acct)
            currency = campaigns[0].daily_budget.currency if campaigns else "USD"
            return build_day_comparison(campaigns[0].account_id if campaigns else acct, target, rows, campaigns, currency)

        return await _call(run())

    @mcp.tool
    async def get_targeting_performance(
        start_date: date | None = None,
        end_date: date | None = None,
        account_id: str | None = None,
        campaign_id: str | None = None,
    ) -> list[TargetingPerformance]:
        """Per keyword and per target (close match, loose match, substitutes, complements,
        products, categories) over a date range: bid, impressions, clicks, CTR, CPC, spend,
        orders, sales, ACOS, ROAS.

        Args:
            start_date: First day (YYYY-MM-DD). Omit for 7 days ending yesterday.
            end_date: Last day. Omit for yesterday.
            account_id: Account id or country code. Omit for the configured default.
            campaign_id: Limit to one campaign.
        """
        start, end = span(start_date, end_date)
        return await _call(provider.get_targeting_performance(account(account_id), start, end, campaign_id))

    @mcp.tool
    async def get_placement_performance(
        start_date: date | None = None,
        end_date: date | None = None,
        account_id: str | None = None,
        campaign_id: str | None = None,
    ) -> list[PlacementPerformance]:
        """Per campaign per placement (top of search, rest of search, product pages) over a
        date range: impressions, clicks, spend, orders, sales, ACOS. Shows whether a
        top-of-search bid adjustment pays off.

        Args:
            start_date: First day (YYYY-MM-DD). Omit for 7 days ending yesterday.
            end_date: Last day. Omit for yesterday.
            account_id: Account id or country code. Omit for the configured default.
            campaign_id: Limit to one campaign.
        """
        start, end = span(start_date, end_date)
        return await _call(provider.get_placement_performance(account(account_id), start, end, campaign_id))

    @mcp.tool
    async def refresh_reports(
        start_date: date | None = None, end_date: date | None = None, account_id: str | None = None
    ) -> list[str]:
        """Ask the ad platform to rebuild performance reports for a range, replacing cached days
        when ready. Use for the last 14 days: sales keep being credited to ads for 14 days after
        a click. Returns the jobs started; results arrive in minutes, not instantly.

        Args:
            start_date: First day (YYYY-MM-DD). Omit for 14 days ending yesterday.
            end_date: Last day. Omit for yesterday.
            account_id: Account id or country code. Omit for the configured default.
        """
        last = end_date or deps.today() - timedelta(days=1)
        return await _call(provider.refresh_reports(account(account_id), start_date or last - timedelta(days=13), last))
