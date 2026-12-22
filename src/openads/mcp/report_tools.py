"""get_daily_report and get_dashboard_numbers: the arithmetic done, so the chat only shows or uploads results."""

import asyncio

from fastmcp import FastMCP

from openads.analytics.dashboard_numbers import (
    BookInput,
    DashboardInputs,
    DashboardNumbers,
    build_dashboard_numbers,
    parse_book_names,
)
from openads.analytics.daily_report import DailyReport, ReportInputs, build_daily_report, parse_break_even, parse_rates
from openads.actions import ActionService, Guardrails
from openads.analytics.proposals import Proposal, plan_points
from openads.mcp.ads_data import gather_ads
from openads.mcp.sales_tools import import_new_sales_files, latest_sales_day, royalty_dashboard


def register_report_tools(mcp: FastMCP, deps) -> None:
    from openads.mcp.tools import _call

    settings = deps.settings

    async def month_royalties(today):
        """Import new KDP downloads, then this month's royalty dashboard. (through, dashboard) or (None, None)."""
        if not settings.sales_enabled:
            return None, None
        await asyncio.to_thread(import_new_sales_files, deps.session_factory, settings.sales_import_dir)
        through = await asyncio.to_thread(latest_sales_day, deps.session_factory)
        if through is None:
            return None, None
        first = today.replace(day=1)
        dash = await asyncio.to_thread(royalty_dashboard, deps.session_factory, first, max(through, first), today)
        return through, dash

    async def build_report(account_id: str | None) -> DailyReport:
        today = deps.today()
        through, dash = await month_royalties(today)
        ads = await gather_ads(deps, account_id, today.replace(day=1))
        net_royalties = None
        if dash and through and ads.through and ads.through < through:
            # Royalties run to the KDP day, ads only to the earliest account's day. Net compares the same days.
            first = today.replace(day=1)
            cut = await asyncio.to_thread(royalty_dashboard, deps.session_factory, first, max(ads.through, first), today)
            net_royalties = cut.royalties
        return build_daily_report(ReportInputs(
            today=today, royalties=dash.royalties if dash else [], royalty_orders=dash.orders if dash else 0,
            royalty_through=through, ads_through=ads.through, ads_through_by_account=ads.through_by_account,
            net_royalties=net_royalties, campaigns=ads.campaigns, goal=settings.royalty_goal,
            usd_inr=settings.usd_inr, fx=parse_rates(settings.fx_to_usd),
            break_even=parse_break_even(settings.book_break_even), pending_accounts=ads.pending,
            failed_accounts=ads.failed))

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
        return await _call(build_report(account_id))

    @mcp.tool
    async def get_dashboard_numbers(account_id: str | None = None) -> DashboardNumbers:
        """The exact numbers the Parallel Tree KDP dashboard needs after a daily update, already added up:
        the month row (royalties, orders, ad spend, ad sales, ad orders, rupee rate), today's
        month-to-date row, and one row per book. Book rows add up to the month row: royalties and orders
        KDP cannot place on a known book land in "All other books".

        Upload these as they are. Do not recompute them. If checks_ok is false, read notes and tell the
        user before writing anything. New KDP downloads in the sales folder are imported first.

        Ad numbers cover the 1st to each account's last complete day; KDP covers up to its latest
        imported day. The month row's `through` says so when they differ.

        Args:
            account_id: Limit the ad numbers to one account. Omit for every account.
        """
        async def work() -> DashboardNumbers:
            today = deps.today()
            through, dash = await month_royalties(today)
            ads = await gather_ads(deps, account_id, today.replace(day=1), with_bids=False)
            kdp_books = [BookInput(title=b.title, royalties=b.royalties, orders=b.orders)
                         for b in (dash.books if dash else [])]
            result = build_dashboard_numbers(DashboardInputs(
                today=today, royalties=dash.royalties if dash else [], orders=dash.orders if dash else 0,
                royalty_through=through, ads_through=ads.through, ads_through_by_account=ads.through_by_account,
                kdp_books=kdp_books, campaigns=ads.campaigns,
                usd_inr=settings.usd_inr, fx=parse_rates(settings.fx_to_usd),
                book_names=parse_book_names(settings.dashboard_books)))
            extra = [f"Ads for {a} are still being built; its spend is missing. Ask again in about 20 minutes."
                     for a in ads.pending] + [f"Could not read ads for {a}." for a in ads.failed]
            if extra:
                result = result.model_copy(update={"checks_ok": False, "notes": [*extra, *result.notes]})
            return result

        return await _call(work())

    service = ActionService(deps.provider, deps.session_factory, Guardrails.from_settings(settings),
                            settings.execution_enabled)

    @mcp.tool
    async def propose_changes(account_id: str | None = None) -> Proposal:
        """Turn today's daily report into changes ready for the user to approve. Applies nothing.

        Takes the report's bid actions (lower a losing campaign's highest bid, raise a winner's close-match
        bid, in 0.05 steps) and checks them against the live account and the guardrails. Each account gets
        one plan with a one-time confirmation token. A change is left out, and listed under `blocked`, if it
        breaks a guardrail or if the bid has moved since the report was made. Book-page audits are listed
        under `audits`: nothing to apply.

        Show the user every change (campaign, target, old to new) and anything blocked. Apply nothing until
        they say yes in this conversation. Then call execute_plan for each approved plan.

        Args:
            account_id: Limit to one account. Omit for every account.
        """
        async def work() -> Proposal:
            report = await build_report(account_id)
            return await plan_points(service, report.actions)

        return await _call(work())
