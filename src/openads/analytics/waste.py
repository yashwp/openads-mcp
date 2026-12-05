"""Wasted spend: money on search terms that had a fair chance and sold nothing."""

from openads.analytics.models import WastedSpend, WastedSpendItem
from openads.analytics.summary import sum_money
from openads.analytics.thresholds import Thresholds
from openads.core.models import SearchTerm


def find_wasted_spend(terms: list[SearchTerm], thresholds: Thresholds, currency: str) -> WastedSpend:
    """Terms with at least `waste_min_clicks` clicks, some spend, and zero orders. Biggest first.

    Terms below the click threshold are not judged: a few clicks without a
    sale is normal and says little.
    """
    items = [
        WastedSpendItem(
            campaign_id=t.campaign_id,
            ad_group_id=t.ad_group_id,
            keyword_id=t.keyword_id,
            query=t.query,
            impressions=t.impressions,
            clicks=t.clicks,
            spend=t.spend,
        )
        for t in terms
        if t.orders == 0 and t.spend.amount > 0 and t.clicks >= thresholds.waste_min_clicks
    ]
    items.sort(key=lambda i: i.spend.amount, reverse=True)
    return WastedSpend(total=sum_money((i.spend for i in items), currency), items=items)
