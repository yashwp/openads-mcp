"""Budget and scaling: profitable campaigns that run out of budget.

A campaign qualifies when it is enabled, has at least `min_orders` orders,
ACOS at or under target, and spends at least `budget_utilization` of its
daily budget on average. Suggested multiplier = target_acos / acos,
between 1x and `max_budget_multiplier`; rounded down to the cent.
"""

from decimal import ROUND_DOWN, Decimal

from openads.analytics.models import BudgetRecommendation
from openads.analytics.thresholds import Thresholds
from openads.core.models import Campaign, CampaignMetrics, CampaignState, Money

CENT = Decimal("0.01")
MIN_WORTHWHILE_MULTIPLIER = Decimal("1.10")


def suggest_budget_changes(
    campaigns: list[Campaign], metrics: list[CampaignMetrics], thresholds: Thresholds, days: int
) -> list[BudgetRecommendation]:
    by_campaign = {m.campaign_id: m for m in metrics}
    results = []
    for c in campaigns:
        m = by_campaign.get(c.id)
        budget = c.daily_budget.amount
        if c.state != CampaignState.ENABLED or m is None or budget <= 0 or days <= 0:
            continue
        if m.orders < thresholds.min_orders or m.acos is None or m.acos > thresholds.target_acos:
            continue
        utilization = m.spend.amount / (budget * days)
        if utilization < thresholds.budget_utilization:
            continue
        multiplier = min(max(thresholds.target_acos / m.acos, Decimal(1)), thresholds.max_budget_multiplier)
        if multiplier < MIN_WORTHWHILE_MULTIPLIER:
            continue
        new_budget = (budget * multiplier).quantize(CENT, ROUND_DOWN)
        results.append(
            BudgetRecommendation(
                campaign_id=c.id,
                campaign_name=c.name,
                current_budget=c.daily_budget,
                suggested_budget=Money(amount=new_budget, currency=c.daily_budget.currency),
                utilization=utilization,
                acos=m.acos,
                reason=(
                    f"Uses {utilization:.0%} of its daily budget at {m.acos:.1%} ACOS "
                    f"(target {thresholds.target_acos:.0%}) with {m.orders} orders: likely losing sales to the cap."
                ),
            )
        )
    results.sort(key=lambda r: r.utilization, reverse=True)
    return results
