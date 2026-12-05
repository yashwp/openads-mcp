"""What the analytics layer returns. Each recommendation carries the evidence behind it.

Recommendation shapes are deliberately close to the Phase 2 actions that
will apply them (bid change, negative keyword, budget change).
"""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel

from openads.core.models import MatchType, Money, OptionalRatio, Performance, Ratio


def normalize_query(text: str) -> str:
    """Case and whitespace-insensitive form for comparing queries with keywords."""
    return " ".join(text.lower().split())


class PeriodSummary(Performance):
    """Account totals for one date range."""

    start_date: date
    end_date: date


class MetricChange(BaseModel):
    """One KPI now versus the previous period. change is None when there is nothing to compare with."""

    metric: str
    current: OptionalRatio
    previous: OptionalRatio
    change: OptionalRatio


class WastedSpendItem(BaseModel):
    campaign_id: str
    ad_group_id: str
    keyword_id: str | None
    query: str
    impressions: int
    clicks: int
    spend: Money


class WastedSpend(BaseModel):
    """Spend on search terms that got enough clicks to judge and produced no orders."""

    total: Money
    items: list[WastedSpendItem]


class BidAction(StrEnum):
    INCREASE = "increase"
    DECREASE = "decrease"


class BidRecommendation(BaseModel):
    keyword_id: str
    keyword_text: str
    match_type: MatchType
    campaign_id: str
    action: BidAction
    current_bid: Money
    suggested_bid: Money
    change: Ratio  # signed fraction: 0.30 means +30%
    clicks: int
    orders: int
    acos: OptionalRatio
    reason: str


class HarvestCandidate(BaseModel):
    """A converting search term with no exact keyword yet: add it as one."""

    query: str
    source_campaign_id: str
    source_ad_group_id: str
    source_keyword_id: str | None
    clicks: int
    orders: int
    acos: OptionalRatio
    suggested_match_type: MatchType = MatchType.EXACT
    suggested_bid: Money
    reason: str


class NegativeKeywordCandidate(BaseModel):
    """A search term that keeps costing money without sales: block it in this campaign."""

    query: str
    campaign_id: str
    ad_group_id: str
    keyword_id: str | None
    match_type: str = "negative_exact"
    clicks: int
    spend: Money
    reason: str


class BudgetRecommendation(BaseModel):
    campaign_id: str
    campaign_name: str
    current_budget: Money
    suggested_budget: Money
    utilization: Ratio  # average daily spend / daily budget
    acos: OptionalRatio
    reason: str


class AnalysisResult(BaseModel):
    """Every analysis for one account and date range."""

    account_id: str
    currency: str
    start_date: date
    end_date: date
    target_acos: Ratio
    summary: PeriodSummary
    wasted_spend: WastedSpend
    bid_changes: list[BidRecommendation]
    harvest: list[HarvestCandidate]
    negatives: list[NegativeKeywordCandidate]
    budget_changes: list[BudgetRecommendation]
