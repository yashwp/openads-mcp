"""Day-over-day change per campaign: did yesterday's bid or targeting change move impressions?"""

from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel

from openads.core.models import Campaign, DailyCampaignMetrics, Money, OptionalRatio


def _pct(now: Decimal, before: Decimal) -> Decimal | None:
    return None if before == 0 else (now - before) / before


class CampaignDayChange(BaseModel):
    campaign_id: str
    name: str
    delivering: bool | None
    impressions: int
    previous_impressions: int
    impressions_change: OptionalRatio
    clicks: int
    previous_clicks: int
    spend: Money
    previous_spend: Money
    orders: int
    previous_orders: int
    sales: Money
    previous_sales: Money


class DayComparison(BaseModel):
    account_id: str
    day: date
    previous_day: date
    impressions: int
    previous_impressions: int
    impressions_change: OptionalRatio
    #: Biggest absolute movement in impressions first.
    campaigns: list[CampaignDayChange]


def build_day_comparison(
    account_id: str, day: date, rows: list[DailyCampaignMetrics], campaigns: list[Campaign], currency: str
) -> DayComparison:
    prev = day - timedelta(days=1)
    by_key = {(r.campaign_id, r.date): r for r in rows}
    names = {c.id: c for c in campaigns}
    zero = Money(amount=Decimal(0), currency=currency)
    changes = []
    for cid in sorted({r.campaign_id for r in rows if r.date in (day, prev)}):
        now, before = by_key.get((cid, day)), by_key.get((cid, prev))
        c = names.get(cid)
        changes.append(CampaignDayChange(
            campaign_id=cid,
            name=c.name if c else cid,
            delivering=c.delivering if c else None,
            impressions=now.impressions if now else 0,
            previous_impressions=before.impressions if before else 0,
            impressions_change=_pct(Decimal(now.impressions if now else 0), Decimal(before.impressions if before else 0)),
            clicks=now.clicks if now else 0,
            previous_clicks=before.clicks if before else 0,
            spend=now.spend if now else zero,
            previous_spend=before.spend if before else zero,
            orders=now.orders if now else 0,
            previous_orders=before.orders if before else 0,
            sales=now.sales if now else zero,
            previous_sales=before.sales if before else zero,
        ))
    changes.sort(key=lambda c: abs(c.impressions - c.previous_impressions), reverse=True)
    total, total_prev = sum(c.impressions for c in changes), sum(c.previous_impressions for c in changes)
    return DayComparison(
        account_id=account_id, day=day, previous_day=prev, impressions=total, previous_impressions=total_prev,
        impressions_change=_pct(Decimal(total), Decimal(total_prev)), campaigns=changes,
    )
