"""What counts as a result for an ad account, and what a platform can count.

Book authors measure sales (orders and revenue, ACOS). Most other advertisers
measure conversions: sign-ups, leads, app installs. Which conversions count is
the advertiser's choice, asked once per account and stored.
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from openads.core.models.common import Provider

#: sales: orders with revenue, judged by ACOS. conversions: results without
#: (reliable) revenue, judged by cost per result (CPA).
Measure = Literal["sales", "conversions"]


class ConversionOption(BaseModel):
    """One thing a platform can count as a result, e.g. a Google conversion action or a Meta action type."""

    id: str
    name: str
    category: str | None = None
    #: Results recorded in the last 30 days, to show which options are actually in use.
    recent_count: Decimal | None = None
    #: Counted by default on this platform (e.g. a Google primary conversion action).
    default: bool = False


class AccountGoal(BaseModel):
    account_id: str
    provider: Provider
    measure: Measure
    #: ConversionOption ids that count as a result. Empty: the platform's defaults.
    results: list[str] = []
    #: What the advertiser calls a result, in their words: "sign-ups", "leads".
    label: str = Field(default="results", max_length=60)
    #: Cost per result the advertiser aims for, in account currency. None: no target.
    target_cpa: Decimal | None = Field(default=None, gt=0)
    updated_at: datetime | None = None
