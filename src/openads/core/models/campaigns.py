"""Campaign domain: campaigns and their performance metrics.

Every provider translates its own campaign shapes into these models.
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel

from openads.core.models.common import Money, Provider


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


class Campaign(BaseModel):
    """One advertising campaign, normalised across providers."""

    id: str
    provider: Provider
    account_id: str
    name: str
    type: CampaignType
    state: CampaignState
    daily_budget: Money
    start_date: date
    end_date: date | None = None


class CampaignMetrics(BaseModel):
    """Performance for one campaign over a date range. Derived metrics are computed, not stored."""

    campaign_id: str
    start_date: date
    end_date: date
    impressions: int = 0
    clicks: int = 0
    spend: Money
    sales: Money
    orders: int = 0

    @property
    def ctr(self) -> Decimal:
        """Click-through rate as a fraction. 0.0123 means 1.23%."""
        if self.impressions == 0:
            return Decimal(0)
        return Decimal(self.clicks) / Decimal(self.impressions)

    @property
    def cpc(self) -> Decimal:
        """Cost per click in the spend currency."""
        if self.clicks == 0:
            return Decimal(0)
        return self.spend.amount / Decimal(self.clicks)

    @property
    def acos(self) -> Decimal:
        """Advertising cost of sales: spend / sales. 0.25 means 25%."""
        if self.sales.amount == 0:
            return Decimal(0)
        return self.spend.amount / self.sales.amount

    @property
    def roas(self) -> Decimal:
        """Return on ad spend: sales / spend."""
        if self.spend.amount == 0:
            return Decimal(0)
        return self.sales.amount / self.spend.amount
