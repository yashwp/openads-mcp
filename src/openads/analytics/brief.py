"""The daily brief: "what needs doing today?" across every connected account.

Per account: yesterday against the day before, the full daily report (wasted spend,
negatives, keywords to add, bid and budget changes), and alerts for campaigns whose
delivery dropped. One account still waiting on its platform's report, or failing,
never hides the others.

Book sales (royalties, orders) are added by the tool layer, which owns the database.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel

from openads.analytics.daily import DayComparison, build_day_comparison
from openads.analytics.reports import Report, ReportKind, build_report
from openads.analytics.royalties import RoyaltyDashboard
from openads.analytics.thresholds import Thresholds
from openads.core.errors import OpenAdsError, ReportPendingError
from openads.core.models import Account, SalesImportResult
from openads.providers.base import AdProvider

#: A campaign with at least this many impressions the day before counts as "was delivering".
MIN_IMPRESSIONS_FOR_ALERT = 100
#: Impressions falling by at least this fraction day over day raises an alert.
DROP_ALERT = 0.5


class AccountBrief(BaseModel):
    account_id: str
    name: str
    currency: str
    #: ready: numbers below are complete. pending: the platform is still building a report.
    #: error: something failed; message says what.
    status: Literal["ready", "pending", "error"]
    message: str | None = None
    report: Report | None = None
    campaigns: DayComparison | None = None
    #: Delivery problems: campaigns that stopped or fell sharply day over day.
    alerts: list[str] = []


class DailyBrief(BaseModel):
    #: The day reported on (normally yesterday: platforms finalise a day after it ends).
    day: date
    generated_at: datetime
    accounts: list[AccountBrief]
    #: Platforms set up but not logged in, with how to connect them.
    not_connected: list[str] = []
    #: Book sales from imported KDP reports. None when sales tools are off or nothing is imported.
    royalties: RoyaltyDashboard | None = None
    #: Files picked up from the sales folder while building this brief.
    sales_imported: list[SalesImportResult] = []
    #: The to-do list: every account's recommendations and alerts, most important first.
    todo: list[str] = []


def delivery_alerts(day: DayComparison) -> list[str]:
    alerts = []
    for c in day.campaigns:
        if c.previous_impressions < MIN_IMPRESSIONS_FOR_ALERT:
            continue
        if c.impressions == 0:
            alerts.append(f"'{c.name}' got no impressions on {day.day} after {c.previous_impressions} the day before. "
                          "Check budget, bids and that the ad is still eligible.")
        elif c.impressions_change is not None and c.impressions_change <= -DROP_ALERT:
            alerts.append(f"'{c.name}' impressions fell {-c.impressions_change:.0%} "
                          f"({c.previous_impressions} to {c.impressions}).")
    return alerts


async def brief_account(
    provider: AdProvider, account: Account, day: date, thresholds: Thresholds, timezone: str
) -> AccountBrief:
    base = {"account_id": account.id, "name": account.name, "currency": account.currency}
    try:
        report = await build_report(provider, account.id, ReportKind.DAILY, day, thresholds, timezone)
        rows = await provider.get_daily_campaign_metrics(account.id, day - timedelta(days=1), day)
        campaigns = await provider.get_campaigns(account.id)
    except ReportPendingError as exc:
        return AccountBrief(**base, status="pending", message=str(exc))
    except OpenAdsError as exc:
        return AccountBrief(**base, status="error", message=str(exc))
    comparison = build_day_comparison(account.id, day, rows, campaigns, account.currency)
    return AccountBrief(**base, status="ready", report=report, campaigns=comparison,
                        alerts=delivery_alerts(comparison))


def todo_list(accounts: list[AccountBrief], not_connected: list[str]) -> list[str]:
    """Alerts first (something is broken), then each account's recommendations, then setup gaps."""
    several = len(accounts) > 1
    items: list[str] = []
    for a in accounts:
        prefix = f"[{a.name}] " if several else ""
        items += [prefix + alert for alert in a.alerts]
    for a in accounts:
        prefix = f"[{a.name}] " if several else ""
        if a.status == "ready" and a.report:
            # The first highlight is the KPI summary, not a to-do.
            items += [prefix + h for h in a.report.highlights[1:]]
        elif a.status == "pending":
            items.append(prefix + "Platform is still building yesterday's report. Ask again in about 20 minutes.")
        else:
            items.append(prefix + f"Could not read this account: {a.message}")
    items += not_connected
    if not accounts and not not_connected:
        items.append("No ad accounts are visible. Add a platform's credentials (see the README) and restart "
                     "Claude, or check ALLOWED_ACCOUNTS.")
    return items


async def build_daily_brief(
    provider: AdProvider,
    accounts: list[Account],
    day: date,
    thresholds: Thresholds,
    timezone: str = "UTC",
    not_connected: list[str] | None = None,
    now: datetime | None = None,
) -> DailyBrief:
    # One account at a time: platforms rate-limit, and the brief is not latency-critical.
    briefs = [await brief_account(provider, a, day, thresholds, timezone) for a in accounts]
    missing = list(not_connected or [])
    return DailyBrief(
        day=day,
        generated_at=now or datetime.now(UTC),
        accounts=briefs,
        not_connected=missing,
        todo=todo_list(briefs, missing),
    )
