"""get_daily_report: the whole "what should I do today" answer in one call, with the arithmetic done."""

import asyncio
from datetime import timedelta
from decimal import Decimal

from fastmcp import FastMCP

from openads.analytics.brief import account_yesterday
from openads.analytics.daily_report import (
    BidInput,
    CampaignInput,
    DailyReport,
    ReportInputs,
    build_daily_report,
    parse_break_even,
    parse_rates,
)
from openads.core.errors import OpenAdsError, ReportPendingError
from openads.data.history import HistoryStore
from openads.mcp.accounts import resolve_accounts
from openads.mcp.sales_tools import import_new_sales_files, latest_sales_day, royalty_dashboard


def register_report_tools(mcp: FastMCP, deps) -> None:
    from openads.mcp.tools import _call

    settings = deps.settings
    history = HistoryStore(deps.session_factory)

    @mcp.tool
    async def get_daily_report(account_id: str | None = None) -> DailyReport:
        """The short daily report for "what should I do in my ads today?", worked out and ready to show.

        Gives: a one-line verdict; month-to-date standing in dollars (KDP royalties, ad spend and sales,
        net after ads in dollars and rupees, ROAS, ACoS, pace per day against what the goal needs, and
        a likely finish); a table of the best three and worst five campaigns judged against each
        book's break-even ACoS; at most 7 actions, biggest money first; and at most two things to send.

        Rules applied: bids move in 0.05 steps; a campaign changed in the last 3 days is left alone
        (see track_changes); clicks with no sale mean audit the book page, never pause; amounts in
        pounds, Australian and Canadian dollars are converted with the rates in FX_TO_USD. New KDP
        downloads in the sales folder are imported first. Changes are suggestions only: nothing is applied.

        Show the verdict, the standing table, the campaign table and the actions. Do not add the
        royalties-by-book breakdown or long explanations unless asked.

        If an account is still being built by the platform it is named in the verdict: ask again in
        about 20 minutes.

        Args:
            account_id: Limit to one account. Omit for every account.
        """
        async def work() -> DailyReport:
            today = deps.today()
            month_start = today.replace(day=1)
            if settings.sales_enabled:
                await asyncio.to_thread(import_new_sales_files, deps.session_factory, settings.sales_import_dir)
            through = await asyncio.to_thread(latest_sales_day, deps.session_factory) if settings.sales_enabled else None
            dash = None
            if through is not None:
                dash = await asyncio.to_thread(royalty_dashboard, deps.session_factory, month_start,
                                               max(through, month_start), today)
            campaigns, pending, failed, ads_through = [], [], [], None
            for account in await _call(resolve_accounts(deps, account_id)):
                end = account_yesterday(account)
                if end < month_start:
                    continue
                try:
                    metrics = await deps.provider.get_campaign_metrics(account.id, month_start, end)
                    info = {c.id: c for c in await deps.provider.get_campaigns(account.id)}
                    bids: dict[str, list[BidInput]] = {}
                    for t in await deps.provider.get_targets(account.id):
                        if t.bid is not None and t.state.value == "enabled":
                            bids.setdefault(t.campaign_id, []).append(
                                BidInput(target_id=t.id, text=t.expression, kind=t.kind.value, bid=t.bid.amount))
                    for k in await deps.provider.get_keywords(account.id):
                        if k.state.value == "enabled":
                            bids.setdefault(k.campaign_id, []).append(
                                BidInput(target_id=k.id, text=k.text, kind="keyword", bid=k.bid.amount))
                except ReportPendingError:
                    pending.append(account.id)
                    continue
                except OpenAdsError:
                    failed.append(account.id)
                    continue
                changes = history.last_changes(account.id)
                ads_through = max(filter(None, [ads_through, end]))
                for m in metrics:
                    c = info.get(m.campaign_id)
                    if c is None:
                        continue
                    ch = changes.get(c.id)
                    campaigns.append(CampaignInput(
                        account_id=account.id, campaign_id=c.id, name=c.name, country=account.country_code,
                        currency=m.spend.currency, spend=m.spend.amount, sales=m.sales.amount, clicks=m.clicks,
                        impressions=m.impressions, orders=m.orders, daily_budget=c.daily_budget.amount,
                        state=c.state.value, bids=bids.get(c.id, []),
                        last_bid_change=ch.last_bid_change if ch else None,
                        last_budget_change=ch.last_budget_change if ch else None))
            return build_daily_report(ReportInputs(
                today=today, royalties=dash.royalties if dash else [], royalty_orders=dash.orders if dash else 0,
                royalty_through=through, ads_through=ads_through, campaigns=campaigns, goal=settings.royalty_goal,
                usd_inr=settings.usd_inr, fx=parse_rates(settings.fx_to_usd),
                break_even=parse_break_even(settings.book_break_even), pending_accounts=pending,
                failed_accounts=failed))

        return await _call(work())
