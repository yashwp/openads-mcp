"""Account totals and period-over-period change."""

from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from openads.analytics.models import MetricChange, PeriodSummary
from openads.core.models import Money, Performance


def sum_money(amounts: Iterable[Money], currency: str) -> Money:
    """Add Money values. Refuses to mix currencies instead of silently adding GBP to USD."""
    total = Decimal(0)
    for m in amounts:
        if m.currency != currency:
            raise ValueError(f"Cannot add {m.currency} to a {currency} total.")
        total += m.amount
    return Money(amount=total, currency=currency)


def summarize(rows: Iterable[Performance], start_date: date, end_date: date, currency: str) -> PeriodSummary:
    rows = list(rows)
    return PeriodSummary(
        start_date=start_date,
        end_date=end_date,
        impressions=sum(r.impressions for r in rows),
        clicks=sum(r.clicks for r in rows),
        orders=sum(r.orders for r in rows),
        spend=sum_money((r.spend for r in rows), currency),
        sales=sum_money((r.sales for r in rows), currency),
    )


def _change(current: Decimal | None, previous: Decimal | None) -> Decimal | None:
    """Relative change. None when either side is missing or the previous value is zero."""
    if current is None or previous is None or previous == 0:
        return None
    return (current - previous) / previous


def compare(current: PeriodSummary, previous: PeriodSummary) -> list[MetricChange]:
    """KPI deltas in the order a reader scans them: money first, then efficiency."""
    pairs = {
        "spend": (current.spend.amount, previous.spend.amount),
        "sales": (current.sales.amount, previous.sales.amount),
        "orders": (Decimal(current.orders), Decimal(previous.orders)),
        "acos": (current.acos, previous.acos),
        "roas": (current.roas, previous.roas),
        "clicks": (Decimal(current.clicks), Decimal(previous.clicks)),
        "impressions": (Decimal(current.impressions), Decimal(previous.impressions)),
        "ctr": (current.ctr, previous.ctr),
        "cpc": (current.cpc, previous.cpc),
        "conversion_rate": (current.conversion_rate, previous.conversion_rate),
    }
    return [
        MetricChange(metric=name, current=cur, previous=prev, change=_change(cur, prev))
        for name, (cur, prev) in pairs.items()
    ]
