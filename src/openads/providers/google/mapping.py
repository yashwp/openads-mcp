"""Google Ads JSON rows -> OpenAds models. Pure functions, no I/O.

REST rows use camelCase (metrics.costMicros) and leave out fields at their default,
so a campaign with no clicks has no metrics.clicks at all: every read has a default.
int64 values arrive as strings; conversions are fractional (data-driven attribution).
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from openads.core.models import (
    BiddingStrategy,
    CampaignState,
    CampaignType,
    KeywordState,
    MatchType,
    Money,
    NegativeMatchType,
)

MICROS = Decimal(1_000_000)
CENT = Decimal("0.01")

CHANNEL_TYPES = {
    "SEARCH": CampaignType.SEARCH,
    "DISPLAY": CampaignType.DISPLAY,
    "VIDEO": CampaignType.VIDEO,
    "SHOPPING": CampaignType.SHOPPING,
    "MULTI_CHANNEL": CampaignType.APP,
    "PERFORMANCE_MAX": CampaignType.PERFORMANCE_MAX,
    "DEMAND_GEN": CampaignType.DEMAND_GEN,
    "DISCOVERY": CampaignType.DEMAND_GEN,
}
STATES = {"ENABLED": CampaignState.ENABLED, "PAUSED": CampaignState.PAUSED, "REMOVED": CampaignState.ARCHIVED}
KEYWORD_STATES = {"ENABLED": KeywordState.ENABLED, "PAUSED": KeywordState.PAUSED, "REMOVED": KeywordState.ARCHIVED}
MATCH_TYPES = {"EXACT": MatchType.EXACT, "PHRASE": MatchType.PHRASE, "BROAD": MatchType.BROAD}
NEGATIVE_MATCH_TYPES = {
    "EXACT": NegativeMatchType.NEGATIVE_EXACT,
    "PHRASE": NegativeMatchType.NEGATIVE_PHRASE,
    "BROAD": NegativeMatchType.NEGATIVE_BROAD,
}
#: Primary statuses under which a campaign can show ads.
DELIVERING = {"ELIGIBLE", "LIMITED", "LEARNING"}


def get(row: dict, path: str, default=None):
    """get(row, "metrics.costMicros") with a default for anything missing."""
    node = row
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def micros(value, currency: str) -> Money:
    return Money(amount=(Decimal(str(value or 0)) / MICROS).quantize(CENT), currency=currency)


def count(value) -> int:
    """Whole number from an int64 string or a fractional conversion count (rounded half up)."""
    return int(Decimal(str(value or 0)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def bidding(strategy: str | None) -> BiddingStrategy | None:
    if strategy is None:
        return None
    if strategy == "MANUAL_CPC":
        return BiddingStrategy.FIXED
    if strategy == "ENHANCED_CPC":
        return BiddingStrategy.UP_AND_DOWN
    return BiddingStrategy.AUTOMATED


def counters(row: dict, currency: str) -> dict:
    """Performance counters from a row's metrics. orders = conversions, sales = conversion value."""
    return {
        "impressions": count(get(row, "metrics.impressions")),
        "clicks": count(get(row, "metrics.clicks")),
        "spend": micros(get(row, "metrics.costMicros"), currency),
        "orders": count(get(row, "metrics.conversions")),
        "sales": Money(amount=Decimal(str(get(row, "metrics.conversionsValue", 0))).quantize(CENT), currency=currency),
    }


def row_date(row: dict) -> date:
    return date.fromisoformat(get(row, "segments.date"))


def action_id(resource_name: str | None) -> str:
    """customers/123/conversionActions/456 -> 456."""
    return (resource_name or "").rsplit("/", 1)[-1]
