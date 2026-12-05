"""Hard-coded sample data. Milestone 3 turns this into a proper MockProvider.

Kept realistic on purpose: two marketplaces, two currencies, one paused
campaign, so analytics in later milestones have something to find.
"""

from datetime import date
from decimal import Decimal

from openads.core.models import (
    Campaign,
    CampaignState,
    CampaignType,
    Money,
    Provider,
)


def mock_campaigns(account_id: str = "mock-us") -> list[Campaign]:
    """Return sample campaigns for one account."""
    currency = "GBP" if account_id.endswith("uk") else "USD"
    return [
        Campaign(
            id="cmp-1001",
            provider=Provider.MOCK,
            account_id=account_id,
            name="Toddler Coloring - Auto",
            type=CampaignType.SPONSORED_PRODUCTS,
            state=CampaignState.ENABLED,
            daily_budget=Money(amount=Decimal("10.00"), currency=currency),
            start_date=date(2026, 8, 1),
        ),
        Campaign(
            id="cmp-1002",
            provider=Provider.MOCK,
            account_id=account_id,
            name="Toddler Coloring - Exact Keywords",
            type=CampaignType.SPONSORED_PRODUCTS,
            state=CampaignState.ENABLED,
            daily_budget=Money(amount=Decimal("15.00"), currency=currency),
            start_date=date(2026, 8, 15),
        ),
        Campaign(
            id="cmp-1003",
            provider=Provider.MOCK,
            account_id=account_id,
            name="Halloween Coloring - Broad",
            type=CampaignType.SPONSORED_PRODUCTS,
            state=CampaignState.PAUSED,
            daily_budget=Money(amount=Decimal("8.00"), currency=currency),
            start_date=date(2026, 9, 1),
            end_date=date(2026, 11, 1),
        ),
        Campaign(
            id="cmp-2001",
            provider=Provider.MOCK,
            account_id=account_id,
            name="Septic Log Book - Brand",
            type=CampaignType.SPONSORED_BRANDS,
            state=CampaignState.ENABLED,
            daily_budget=Money(amount=Decimal("20.00"), currency=currency),
            start_date=date(2026, 10, 1),
        ),
    ]
