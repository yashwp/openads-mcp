"""The daily brief: "what needs doing today?" across every connected account.

Per account: yesterday against the day before, the full daily report (wasted spend,
negatives, keywords to add, bid and budget changes), and alerts for campaigns whose
delivery dropped. One account still waiting on its platform's report, or failing,
never hides the others.

Book sales (royalties, orders) are added by the tool layer, which owns the database.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel

from openads.analytics.daily import DayComparison, build_day_comparison
from openads.analytics.reports import Report, ReportKind, _money, build_report
from openads.analytics.royalties import RoyaltyDashboard
from openads.analytics.thresholds import Thresholds
from openads.core.errors import OpenAdsError, ReportPendingError
from openads.core.models import (
    Account,
    AccountGoal,
    ConversionOption,
    Measure,
    Money,
    Provider,
    SalesImportResult,
)
from openads.providers.base import AdProvider

#: A campaign with at least this many impressions the day before counts as "was delivering".
MIN_IMPRESSIONS_FOR_ALERT = 100
#: Impressions falling by at least this fraction day over day raises an alert.
DROP_ALERT = 0.5
#: Cost per result rising by at least this fraction day over day raises an alert.
CPA_RISE_ALERT = Decimal("0.5")
#: Cost per result this far over the account's target raises an alert.
CPA_OVER_TARGET = Decimal("0.3")
#: How many conversion options to show when asking what counts as a result.
MAX_OPTIONS_SHOWN = 8


def account_yesterday(account: Account, now: datetime | None = None) -> date:
    """The last complete day in the account's own timezone.

    A US account is still on yesterday's afternoon when it is already tomorrow in India, so
    "yesterday" is decided per account, not once for the whole brief.
    """
    try:
        tz = ZoneInfo(account.timezone) if account.timezone else UTC
    except ZoneInfoNotFoundError:
        tz = UTC
    return (now or datetime.now(UTC)).astimezone(tz).date() - timedelta(days=1)


class AccountBrief(BaseModel):
    account_id: str
    #: The day this account's numbers are for (its own last complete day unless one was asked for).
    day: date | None = None
    name: str
    currency: str
    #: ready: numbers below are complete. pending: the platform is still building a report.
    #: error: something failed; message says what.
    status: Literal["ready", "pending", "error"]
    message: str | None = None
    #: sales: judged by ACOS. conversions: judged by cost per result (CPA).
    measure: Measure = "sales"
    #: What counts as a result, if the user has said. See set_account_goal.
    goal: AccountGoal | None = None
    #: True when the user has not yet said what counts as a result on a conversions account.
    needs_goal: bool = False
    #: True when results stay at zero until they do (Meta). False: platform defaults are counted meanwhile.
    goal_blocks_results: bool = False
    #: When needs_goal: what the platform can count, most used first. Ask the user to pick.
    goal_options: list[ConversionOption] = []
    #: One line: yesterday's spend and results against the day before.
    headline: str | None = None
    report: Report | None = None
    campaigns: DayComparison | None = None
    #: Delivery problems: campaigns that stopped or fell sharply day over day.
    alerts: list[str] = []


class DailyBrief(BaseModel):
    #: The latest day reported on. Each account names its own in accounts[].day.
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


def _label(goal: AccountGoal | None) -> str:
    return goal.label if goal else "conversions"


def conversion_lines(report: Report, goal: AccountGoal | None) -> tuple[str, list[str]]:
    """(headline, to-do items) for an account judged by cost per result, not ACOS.

    ACOS-based suggestions (keywords to add, bid and budget changes) are left out:
    they need revenue, which these accounts do not report reliably.
    """
    label, now, before = _label(goal), report.summary, report.previous
    cur = report.currency

    def cpa(p) -> str:
        return "n/a" if p.cpa is None else _money(Money(amount=p.cpa, currency=cur))

    headline = (f"Spent {_money(now.spend)} for {now.orders} {label} ({cpa(now)} each); "
                f"day before {_money(before.spend)} for {before.orders} ({cpa(before)} each).")
    items = []
    if now.orders == 0 and now.spend.amount > 0:
        items.append(f"Spent {_money(now.spend)} on {report.period_end} with no {label}.")
    elif now.cpa is not None and before.cpa and (now.cpa - before.cpa) / before.cpa >= CPA_RISE_ALERT:
        items.append(f"Cost per result rose {(now.cpa - before.cpa) / before.cpa:.0%} ({cpa(before)} to {cpa(now)}).")
    if goal and goal.target_cpa and now.cpa is not None and now.cpa > goal.target_cpa * (1 + CPA_OVER_TARGET):
        items.append(f"Cost per result {cpa(now)} is over the {_money(Money(amount=goal.target_cpa, currency=cur))} target.")
    a = report.analysis
    if a.wasted_spend.items:
        items.append(f"{_money(a.wasted_spend.total)} over the last 7 days went to {len(a.wasted_spend.items)} "
                     f"search terms with no {label}.")
    if a.negatives:
        items.append(f"{len(a.negatives)} negative keywords would block most of that.")
    return headline, items


async def brief_account(
    provider: AdProvider, account: Account, day: date, thresholds: Thresholds, timezone: str
) -> AccountBrief:
    base = {"account_id": account.id, "name": account.name, "currency": account.currency, "day": day}
    try:
        measure, required = await provider.goal_defaults(account.id)
        goal = await provider.get_goal(account.id)
        measure = goal.measure if goal else measure
        needs_goal = measure == "conversions" and goal is None
        options = []
        if needs_goal:
            options = sorted(await provider.get_conversion_options(account.id),
                             key=lambda o: o.recent_count or 0, reverse=True)[:MAX_OPTIONS_SHOWN]
        base |= {"measure": measure, "goal": goal, "needs_goal": needs_goal, "goal_options": options,
                 "goal_blocks_results": needs_goal and required}
        report = await build_report(provider, account.id, ReportKind.DAILY, day, thresholds, timezone)
        rows = await provider.get_daily_campaign_metrics(account.id, day - timedelta(days=1), day)
        campaigns = await provider.get_campaigns(account.id)
    except ReportPendingError as exc:
        return AccountBrief(**base, status="pending", message=str(exc))
    except OpenAdsError as exc:
        return AccountBrief(**base, status="error", message=str(exc))
    comparison = build_day_comparison(account.id, day, rows, campaigns, account.currency)
    if measure == "conversions":
        headline, items = conversion_lines(report, goal)
        report = report.model_copy(update={"highlights": [headline, *items]})
    return AccountBrief(**base, status="ready", report=report, campaigns=comparison,
                        alerts=delivery_alerts(comparison), headline=report.highlights[0])


def todo_list(accounts: list[AccountBrief], not_connected: list[str]) -> list[str]:
    """Alerts first (something is broken), then each account's recommendations, then setup gaps."""
    several = len(accounts) > 1
    items: list[str] = []
    # Accounts whose results stay at zero without an answer come first.
    for a in sorted(accounts, key=lambda x: not x.goal_blocks_results):
        prefix = f"[{a.name}] " if several else ""
        if a.needs_goal:
            seen = ", ".join(o.name for o in a.goal_options) or "none recorded yet"
            now = ("Results show 0 until then." if a.goal_blocks_results else
                   "Until then the platform's default conversions are counted: "
                   + (", ".join(o.name for o in a.goal_options if o.default) or "its primary ones") + ".")
            items.append(prefix + "Ask the user what counts as a result here (sign-ups, leads, installs...). "
                         f"Seen in this account: {seen}. Then call set_account_goal. {now}")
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
    day: date | None,
    thresholds: Thresholds,
    timezone: str = "UTC",
    not_connected: list[str] | None = None,
    now: datetime | None = None,
) -> DailyBrief:
    # One account at a time: platforms rate-limit, and the brief is not latency-critical.
    briefs = [await brief_account(provider, a, day or account_yesterday(a, now), thresholds, timezone)
              for a in accounts]
    missing = list(not_connected or [])
    return DailyBrief(
        day=max((b.day for b in briefs if b.day), default=day or account_yesterday(Account(
            id="", provider=Provider.MOCK, name="", currency="USD"), now)),
        generated_at=now or datetime.now(UTC),
        accounts=briefs,
        not_connected=missing,
        todo=todo_list(briefs, missing),
    )
