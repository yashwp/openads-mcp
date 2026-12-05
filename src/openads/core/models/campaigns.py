"""Campaign domain: campaigns and their performance metrics.

Every provider translates its own campaign shapes into these models.
"""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel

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


class CampaignMetrics(Performance):
    """Performance for one campaign over a date range. Ratios come from Performance."""

    campaign_id: str
    start_date: date
    end_date: date
