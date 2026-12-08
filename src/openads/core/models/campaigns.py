"""Campaign domain: campaigns, their delivery and bidding settings, and performance.

Every provider translates its own campaign shapes into these models.
Optional fields are None when a platform has no such concept.
"""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field

from openads.core.models.common import Money, Performance, Provider


class CampaignState(StrEnum):
    ENABLED = "enabled"
    PAUSED = "paused"
    ARCHIVED = "archived"


class CampaignType(StrEnum):
    SPONSORED_PRODUCTS = "sponsored_products"
    SPONSORED_BRANDS = "sponsored_brands"
    SPONSORED_DISPLAY = "sponsored_display"
    SEARCH = "search"
    SOCIAL = "social"
    DISPLAY = "display"
    VIDEO = "video"
    SHOPPING = "shopping"
    APP = "app"
    PERFORMANCE_MAX = "performance_max"
    DEMAND_GEN = "demand_gen"
    OTHER = "other"


class TargetingType(StrEnum):
    """Who picks what the ads match: the platform (auto) or the advertiser (manual)."""

    AUTO = "auto"
    MANUAL = "manual"


class BiddingStrategy(StrEnum):
    DOWN_ONLY = "down_only"  # platform may lower bids when a sale looks unlikely
    UP_AND_DOWN = "up_and_down"  # platform may raise or lower bids
    FIXED = "fixed"  # bids used exactly as set
    AUTOMATED = "automated"  # the platform sets every bid toward a goal (conversions, value, clicks)


class Placement(StrEnum):
    """Where on the store an ad was shown."""

    TOP_OF_SEARCH = "top_of_search"
    REST_OF_SEARCH = "rest_of_search"
    PRODUCT_PAGES = "product_pages"
    OTHER = "other"


class PlacementAdjustment(BaseModel):
    """Bid raised by this percentage when the ad can show in this placement. 25 means +25%."""

    placement: Placement
    percentage: int


class Campaign(BaseModel):
    """One advertising campaign, normalised across providers."""

    id: str
    provider: Provider
    account_id: str
    name: str
    type: CampaignType
    state: CampaignState
    daily_budget: Money
    #: None when the platform does not report it.
    start_date: date | None = None
    end_date: date | None = None
    targeting_type: TargetingType | None = None
    bidding_strategy: BiddingStrategy | None = None
    placement_adjustments: list[PlacementAdjustment] = Field(default_factory=list)
    #: Whether ads can actually show right now. A campaign can be enabled and still not
    #: deliver: out of budget, ended, payment problem.
    delivering: bool | None = None
    #: The platform's own delivery status, lower-cased, for the reason behind `delivering`.
    delivery_status: str | None = None


class CampaignMetrics(Performance):
    """Performance for one campaign over a date range. Ratios come from Performance."""

    campaign_id: str
    start_date: date
    end_date: date
    #: Kindle Unlimited pages read that the platform credits to these ads, and their estimated royalty.
    kenp_pages_read: int = 0
    kenp_royalties: Money | None = None


class DailyCampaignMetrics(Performance):
    """One campaign on one day. The basis for day-over-day comparison."""

    campaign_id: str
    date: date
    kenp_pages_read: int = 0
    kenp_royalties: Money | None = None


class PlacementPerformance(Performance):
    """One campaign in one placement over a date range."""

    campaign_id: str
    placement: Placement
    start_date: date
    end_date: date


class AdvertisedProductPerformance(Performance):
    """One advertised product (book) in one campaign over a date range. Links ad spend to a book."""

    campaign_id: str
    ad_group_id: str | None = None
    asin: str
    start_date: date
    end_date: date
