"""Bid optimisation per keyword, steering each toward the target ACOS.

Formula:
    with orders:    new_bid = bid * target_acos / actual_acos
    without orders: new_bid = bid * (1 - max_bid_change)
then clamped to +/- max_bid_change and rounded to the cent toward the
smaller change, so rounding can never push a bid past the guardrail.

Why it works: at a fixed conversion rate, ACOS moves roughly in proportion
to CPC, and CPC follows the bid. Scaling the bid by target/actual moves
ACOS toward target. The clamp keeps each step small enough to observe.
"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_UP, Decimal

from openads.analytics.models import BidAction, BidRecommendation
from openads.analytics.thresholds import Thresholds
from openads.core.models import Keyword, KeywordState, Money, SearchTerm

CENT = Decimal("0.01")


@dataclass
class _Totals:
    clicks: int = 0
    orders: int = 0
    spend: Decimal = Decimal(0)
    sales: Decimal = Decimal(0)


def suggested_bid(current: Decimal, acos: Decimal | None, orders: int, thresholds: Thresholds) -> Decimal:
    """The formula on its own, so it can be tested and reused by Phase 2."""
    if orders == 0 or acos is None or acos == 0:
        factor = 1 - thresholds.max_bid_change
    else:
        factor = thresholds.target_acos / acos
    factor = min(max(factor, 1 - thresholds.max_bid_change), 1 + thresholds.max_bid_change)
    rounding = ROUND_DOWN if factor > 1 else ROUND_UP
    return max((current * factor).quantize(CENT, rounding), thresholds.min_bid)


def suggest_bid_changes(
    terms: list[SearchTerm], keywords: list[Keyword], thresholds: Thresholds
) -> list[BidRecommendation]:
    totals: dict[str, _Totals] = defaultdict(_Totals)
    for t in terms:
        if t.keyword_id:
            agg = totals[t.keyword_id]
            agg.clicks += t.clicks
            agg.orders += t.orders
            agg.spend += t.spend.amount
            agg.sales += t.sales.amount

    results = []
    for kw in keywords:
        agg = totals.get(kw.id)
        if kw.state != KeywordState.ENABLED or agg is None or agg.clicks < thresholds.min_clicks_for_bid:
            continue
        acos = agg.spend / agg.sales if agg.sales else None
        current = kw.bid.amount
        new = suggested_bid(current, acos, agg.orders, thresholds)
        change = (new - current) / current
        if new == current or abs(change) < thresholds.min_bid_change:
            continue
        if agg.orders == 0:
            reason = f"{agg.clicks} clicks and no orders."
        else:
            reason = f"ACOS {acos:.1%} vs target {thresholds.target_acos:.0%} over {agg.clicks} clicks, {agg.orders} orders."
        if abs(change) >= thresholds.max_bid_change - CENT:
            reason += f" Capped at {thresholds.max_bid_change:.0%} per step."
        results.append(
            BidRecommendation(
                keyword_id=kw.id,
                keyword_text=kw.text,
                match_type=kw.match_type,
                campaign_id=kw.campaign_id,
                action=BidAction.INCREASE if new > current else BidAction.DECREASE,
                current_bid=kw.bid,
                suggested_bid=Money(amount=new, currency=kw.bid.currency),
                change=change,
                clicks=agg.clicks,
                orders=agg.orders,
                acos=acos,
                reason=reason,
            )
        )
    results.sort(key=lambda r: abs(r.change), reverse=True)
    return results
