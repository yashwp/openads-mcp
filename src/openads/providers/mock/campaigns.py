"""Sample campaigns. Same structure in every mock account, currency differs."""

from datetime import date
from decimal import Decimal

from openads.core.models import (
    BiddingStrategy,
    Campaign,
    CampaignState,
    CampaignType,
    Money,
    Placement,
    PlacementAdjustment,
    Provider,
    TargetingType,
)


def build_campaigns(account_id: str, currency: str) -> list[Campaign]:
    """One auto, one exact, one paused seasonal, one brand campaign."""

    def campaign(id, name, type, state, budget, start, end=None, targeting=TargetingType.MANUAL, top=0) -> Campaign:
        delivering = state == CampaignState.ENABLED
        return Campaign(
            targeting_type=targeting,
            bidding_strategy=BiddingStrategy.DOWN_ONLY,
            placement_adjustments=[PlacementAdjustment(placement=Placement.TOP_OF_SEARCH, percentage=top)] if top else [],
            delivering=delivering,
            delivery_status="delivering" if delivering else "paused",
            id=id,
            provider=Provider.MOCK,
            account_id=account_id,
            name=name,
            type=type,
            state=state,
            daily_budget=Money(amount=Decimal(budget), currency=currency),
            start_date=start,
            end_date=end,
        )

    sp, sb = CampaignType.SPONSORED_PRODUCTS, CampaignType.SPONSORED_BRANDS
    on, off = CampaignState.ENABLED, CampaignState.PAUSED
    return [
        campaign("cmp-1001", "Toddler Coloring - Auto", sp, on, "10.00", date(2026, 8, 1), targeting=TargetingType.AUTO),
        campaign("cmp-1002", "Toddler Coloring - Exact Keywords", sp, on, "5.00", date(2026, 8, 15), top=25),
        campaign("cmp-1003", "Halloween Coloring - Broad", sp, off, "8.00", date(2026, 9, 1), date(2026, 11, 1)),
        campaign("cmp-2001", "Septic Log Book - Brand", sb, on, "20.00", date(2026, 10, 1)),
    ]
