"""Analytics and report tools. Read-only: every one returns recommendations, none changes the account."""

from datetime import date, timedelta
from decimal import Decimal

from fastmcp import FastMCP

from openads.analytics import ReportKind, Thresholds, analyze, build_report, write_report
from openads.analytics.models import (
    AnalysisResult,
    BidRecommendation,
    BudgetRecommendation,
    HarvestCandidate,
    NegativeKeywordCandidate,
    WastedSpend,
)
from openads.analytics.reports import Report
from openads.core.errors import InvalidRequestError


def register_analytics_tools(mcp: FastMCP, deps) -> None:
    from openads.mcp.tools import _call  # shared error translation

    def thresholds(target_acos: Decimal | None) -> Thresholds:
        if target_acos is not None and not (0 < target_acos <= 5):
            raise InvalidRequestError("target_acos must be a fraction between 0 and 5, for example 0.35.")
        s = deps.settings
        return Thresholds(
            target_acos=target_acos or s.target_acos,
            max_bid_change=s.max_bid_change,
            max_budget_multiplier=s.max_budget_multiplier,
            min_bid=s.min_bid,
        )

    async def run(start_date, end_date, account_id, target_acos) -> AnalysisResult:
        end = end_date or deps.today() - timedelta(days=1)
        start = start_date or end - timedelta(days=6)
        acct = account_id or deps.settings.default_account_id
        return await analyze(deps.provider, acct, start, end, thresholds(target_acos))

    @mcp.tool
    async def find_wasted_spend(
        start_date: date | None = None,
        end_date: date | None = None,
        account_id: str | None = None,
        target_acos: Decimal | None = None,
    ) -> WastedSpend:
        """Search terms that got enough clicks to judge and produced no orders, biggest spend first.

        Args:
            start_date: First day, inclusive (YYYY-MM-DD). Omit for the 7 days ending yesterday.
            end_date: Last day, inclusive (YYYY-MM-DD). Omit for yesterday.
            account_id: Account identifier. Omit to use the configured default account.
            target_acos: Override the configured target ACOS, as a fraction (0.35 = 35%).
        """
        return (await _call(run(start_date, end_date, account_id, target_acos))).wasted_spend

    @mcp.tool
    async def suggest_negative_keywords(
        start_date: date | None = None,
        end_date: date | None = None,
        account_id: str | None = None,
        target_acos: Decimal | None = None,
    ) -> list[NegativeKeywordCandidate]:
        """Search terms to add as negative exact keywords in the campaign that keeps paying for them.

        Args:
            start_date: First day, inclusive (YYYY-MM-DD). Omit for the 7 days ending yesterday.
            end_date: Last day, inclusive (YYYY-MM-DD). Omit for yesterday.
            account_id: Account identifier. Omit to use the configured default account.
            target_acos: Override the configured target ACOS, as a fraction (0.35 = 35%).
        """
        return (await _call(run(start_date, end_date, account_id, target_acos))).negatives

    @mcp.tool
    async def find_keyword_harvest(
        start_date: date | None = None,
        end_date: date | None = None,
        account_id: str | None = None,
        target_acos: Decimal | None = None,
    ) -> list[HarvestCandidate]:
        """Converting search terms at or under target ACOS that are not yet exact keywords, with a starting bid.

        Args:
            start_date: First day, inclusive (YYYY-MM-DD). Omit for the 7 days ending yesterday.
            end_date: Last day, inclusive (YYYY-MM-DD). Omit for yesterday.
            account_id: Account identifier. Omit to use the configured default account.
            target_acos: Override the configured target ACOS, as a fraction (0.35 = 35%).
        """
        return (await _call(run(start_date, end_date, account_id, target_acos))).harvest

    @mcp.tool
    async def suggest_bid_changes(
        start_date: date | None = None,
        end_date: date | None = None,
        account_id: str | None = None,
        target_acos: Decimal | None = None,
    ) -> list[BidRecommendation]:
        """Keyword bid changes that steer ACOS toward target, at most 30% per step.

        Args:
            start_date: First day, inclusive (YYYY-MM-DD). Omit for the 7 days ending yesterday.
            end_date: Last day, inclusive (YYYY-MM-DD). Omit for yesterday.
            account_id: Account identifier. Omit to use the configured default account.
            target_acos: Override the configured target ACOS, as a fraction (0.35 = 35%).
        """
        return (await _call(run(start_date, end_date, account_id, target_acos))).bid_changes

    @mcp.tool
    async def suggest_budget_changes(
        start_date: date | None = None,
        end_date: date | None = None,
        account_id: str | None = None,
        target_acos: Decimal | None = None,
    ) -> list[BudgetRecommendation]:
        """Profitable campaigns that run out of daily budget, with a raised budget (at most 2x).

        Args:
            start_date: First day, inclusive (YYYY-MM-DD). Omit for the 7 days ending yesterday.
            end_date: Last day, inclusive (YYYY-MM-DD). Omit for yesterday.
            account_id: Account identifier. Omit to use the configured default account.
            target_acos: Override the configured target ACOS, as a fraction (0.35 = 35%).
        """
        return (await _call(run(start_date, end_date, account_id, target_acos))).budget_changes

    async def make_report(kind, as_of, account_id, target_acos) -> Report:
        day = as_of or deps.today() - timedelta(days=1)
        acct = account_id or deps.settings.default_account_id
        report = await build_report(
            deps.provider, acct, kind, day, thresholds(target_acos), deps.settings.report_timezone
        )
        path = write_report(report, deps.settings.reports_dir)
        return report.model_copy(update={"file_path": str(path)})

    @mcp.tool
    async def generate_report(
        kind: ReportKind,
        as_of: date | None = None,
        account_id: str | None = None,
        target_acos: Decimal | None = None,
    ) -> Report:
        """Build a daily, weekly or executive report with KPIs, period comparison and every
        recommendation, and save it as Markdown under the reports folder.

        Args:
            kind: daily (one day vs the day before), weekly (7 days vs the 7 before),
                or executive (30 days vs the 30 before, top items only).
            as_of: Last day the report covers (YYYY-MM-DD). Omit for yesterday.
            account_id: Account identifier. Omit to use the configured default account.
            target_acos: Override the configured target ACOS for this report, as a fraction.
        """
        return await _call(make_report(kind, as_of, account_id, target_acos))
