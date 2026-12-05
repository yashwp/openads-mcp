"""Daily, weekly and executive reports: structured for Claude, Markdown on disk.

| Kind      | Reporting period    | Compared with          | Recommendations from |
|-----------|---------------------|------------------------|----------------------|
| daily     | as_of               | the day before         | trailing 7 days      |
| weekly    | 7 days to as_of     | the 7 days before      | the same 7 days      |
| executive | 30 days to as_of    | the 30 days before     | the same 30 days     |

Daily recommendations use 7 days because one day rarely has enough clicks
to judge anything.
"""

import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from openads.analytics.models import AnalysisResult, MetricChange, PeriodSummary
from openads.analytics.service import analyze
from openads.analytics.summary import compare, summarize
from openads.analytics.thresholds import Thresholds
from openads.core.models import Money
from openads.providers.base import AdProvider


class ReportKind(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"
    EXECUTIVE = "executive"


_PERIOD_DAYS = {ReportKind.DAILY: 1, ReportKind.WEEKLY: 7, ReportKind.EXECUTIVE: 30}
_ANALYSIS_DAYS = {ReportKind.DAILY: 7, ReportKind.WEEKLY: 7, ReportKind.EXECUTIVE: 30}


class Report(BaseModel):
    kind: ReportKind
    account_id: str
    currency: str
    generated_at: datetime  # UTC
    timezone: str  # how generated_at is shown in the file
    period_start: date
    period_end: date
    previous_start: date
    previous_end: date
    summary: PeriodSummary
    previous: PeriodSummary
    changes: list[MetricChange]
    analysis: AnalysisResult
    estimated_monthly_waste: Money
    highlights: list[str]
    file_path: str | None = None


def report_periods(kind: ReportKind, as_of: date) -> tuple[date, date, date, date, date]:
    """(period_start, period_end, previous_start, previous_end, analysis_start)."""
    n = _PERIOD_DAYS[kind]
    start = as_of - timedelta(days=n - 1)
    return start, as_of, start - timedelta(days=n), start - timedelta(days=1), as_of - timedelta(days=_ANALYSIS_DAYS[kind] - 1)


def _highlights(summary: PeriodSummary, changes: list[MetricChange], a: AnalysisResult, monthly_waste: Money) -> list[str]:
    by_name = {c.metric: c for c in changes}

    def delta(metric: str) -> str:
        ch = by_name[metric].change
        return "" if ch is None else f" ({ch:+.1%} vs previous period)"

    acos = "n/a" if summary.acos is None else f"{summary.acos:.1%}"
    lines = [
        f"Spent {_money(summary.spend)}{delta('spend')} for {_money(summary.sales)} in sales{delta('sales')} "
        f"and {summary.orders} orders. ACOS {acos} against a {a.target_acos:.0%} target.",
    ]
    if a.wasted_spend.items:
        lines.append(
            f"{_money(a.wasted_spend.total)} went to {len(a.wasted_spend.items)} search terms with no orders, "
            f"about {_money(monthly_waste)} a month at this rate."
        )
    if a.negatives:
        lines.append(f"{len(a.negatives)} negative keywords would block most of that waste.")
    if a.harvest:
        top = a.harvest[0]
        lines.append(f"Best keyword to add: '{top.query}' ({top.orders} orders, {_pct(top.acos)} ACOS).")
    if a.budget_changes:
        top = a.budget_changes[0]
        lines.append(f"'{top.campaign_name}' is profitable but budget-capped: raise {_money(top.current_budget)} to {_money(top.suggested_budget)}.")
    if a.bid_changes:
        ups = sum(1 for b in a.bid_changes if b.change > 0)
        lines.append(f"{len(a.bid_changes)} bid changes suggested: {ups} up, {len(a.bid_changes) - ups} down.")
    return lines


async def build_report(
    provider: AdProvider,
    account_id: str,
    kind: ReportKind,
    as_of: date,
    thresholds: Thresholds,
    timezone: str = "UTC",
    now: datetime | None = None,
) -> Report:
    start, end, prev_start, prev_end, analysis_start = report_periods(kind, as_of)
    analysis = await analyze(provider, account_id, analysis_start, end, thresholds)
    current_rows = await provider.get_campaign_metrics(account_id, start, end)
    previous_rows = await provider.get_campaign_metrics(account_id, prev_start, prev_end)

    currency = analysis.currency
    summary = summarize(current_rows, start, end, currency)
    previous = summarize(previous_rows, prev_start, prev_end, currency)
    changes = compare(summary, previous)
    analysis_days = (end - analysis_start).days + 1
    monthly_waste = Money(
        amount=(analysis.wasted_spend.total.amount * 30 / analysis_days).quantize(Decimal("0.01")),
        currency=currency,
    )

    return Report(
        kind=kind,
        account_id=account_id,
        currency=currency,
        generated_at=now or datetime.now(UTC),
        timezone=timezone,
        period_start=start,
        period_end=end,
        previous_start=prev_start,
        previous_end=prev_end,
        summary=summary,
        previous=previous,
        changes=changes,
        analysis=analysis,
        estimated_monthly_waste=monthly_waste,
        highlights=_highlights(summary, changes, analysis, monthly_waste),
    )


# Markdown --------------------------------------------------------------------

_SYMBOLS = {"USD": "$", "GBP": "£", "EUR": "€", "INR": "₹"}
_MONEY_METRICS = {"spend", "sales", "cpc"}
_RATIO_METRICS = {"acos", "ctr", "conversion_rate"}


def _money(m: Money) -> str:
    symbol = _SYMBOLS.get(m.currency)
    return f"{symbol}{m.amount:,.2f}" if symbol else f"{m.amount:,.2f} {m.currency}"


def _pct(v: Decimal | None, places: int = 1) -> str:
    return "n/a" if v is None else f"{v:.{places}%}"


def _metric_value(metric: str, value: Decimal | None, currency: str) -> str:
    if value is None:
        return "n/a"
    if metric in _MONEY_METRICS:
        return _money(Money(amount=value, currency=currency))
    if metric in _RATIO_METRICS:
        return _pct(value, 2 if metric == "ctr" else 1)
    if metric == "roas":
        return f"{value:.2f}x"
    return f"{value:,.0f}"


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    if not rows:
        return ["_None._", ""]
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in rows]
    return out + [""]


def render_markdown(report: Report) -> str:
    a = report.analysis
    shown = report.generated_at.astimezone(ZoneInfo(report.timezone))
    executive = report.kind == ReportKind.EXECUTIVE
    limit = 3 if executive else None  # executive shows the top 3 of each list

    lines = [
        f"# {report.kind.value.title()} report: {report.account_id}",
        "",
        f"Period **{report.period_start} to {report.period_end}**, compared with {report.previous_start} to {report.previous_end}.  ",
        f"Recommendations use {a.start_date} to {a.end_date}. Target ACOS {a.target_acos:.0%}.  ",
        f"Generated {shown:%Y-%m-%d %H:%M} {report.timezone}.",
        "",
        "## Summary",
        "",
        *[f"- {h}" for h in report.highlights],
        "",
        "## KPIs",
        "",
        *_table(
            ["Metric", "This period", "Previous", "Change"],
            [
                [c.metric.replace("_", " "), _metric_value(c.metric, c.current, report.currency),
                 _metric_value(c.metric, c.previous, report.currency), "n/a" if c.change is None else f"{c.change:+.1%}"]
                for c in report.changes
            ],
        ),
    ]

    sections = [
        ("Wasted spend", ["Search term", "Campaign", "Clicks", "Spend"],
         [[i.query, i.campaign_id, str(i.clicks), _money(i.spend)] for i in a.wasted_spend.items]),
        ("Negative keywords to add", ["Search term", "Campaign", "Match", "Why"],
         [[n.query, n.campaign_id, n.match_type, n.reason] for n in a.negatives]),
        ("Keywords to harvest", ["Search term", "From campaign", "Orders", "ACOS", "Start bid"],
         [[h.query, h.source_campaign_id, str(h.orders), _pct(h.acos), _money(h.suggested_bid)] for h in a.harvest]),
        ("Bid changes", ["Keyword", "Match", "Current", "Suggested", "Change", "Why"],
         [[b.keyword_text, b.match_type, _money(b.current_bid), _money(b.suggested_bid), f"{b.change:+.0%}", b.reason] for b in a.bid_changes]),
        ("Budget and scaling", ["Campaign", "Current", "Suggested", "Budget used", "ACOS"],
         [[b.campaign_name, _money(b.current_budget), _money(b.suggested_budget), _pct(b.utilization, 0), _pct(b.acos)] for b in a.budget_changes]),
    ]
    lines += ["## Recommendations", ""]
    for title, headers, rows in sections:
        suffix = f" (top {limit} of {len(rows)})" if limit and len(rows) > limit else ""
        lines += [f"### {title}{suffix}", "", *_table(headers, rows[:limit] if limit else rows)]

    lines.append("_Recommendations only. Nothing was changed in the ad account._")
    return "\n".join(lines) + "\n"


_SAFE = re.compile(r"[^A-Za-z0-9_-]+")


def write_report(report: Report, reports_dir: Path) -> Path:
    """Write reports/<account>/<kind>_<period_end>.md, replacing a same-day report.

    The account id is sanitised before it becomes a folder name, so a
    crafted id cannot write outside reports_dir.
    """
    folder = reports_dir / (_SAFE.sub("_", report.account_id).strip("_") or "account")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{report.kind.value}_{report.period_end.isoformat()}.md"
    path.write_text(render_markdown(report), encoding="utf-8")
    return path
