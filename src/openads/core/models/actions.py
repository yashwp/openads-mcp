"""Changes that can be made to an ad account. Provider-neutral, validated before anything runs.

`Action` is a discriminated union: the `type` field says which shape it is,
so Claude sends a list like
    [{"type": "update_bid", "keyword_id": "kw-2001", "new_bid": "0.78"},
     {"type": "pause_campaign", "campaign_id": "cmp-1003"}]
and pydantic picks the right model for each item.
"""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from openads.core.models.keywords import NegativeMatchType


class ActionMode(StrEnum):
    REVIEW = "review"  # show what would change; nothing logged, nothing written
    DRY_RUN = "dry_run"  # simulate and write to the audit log; ad account untouched
    EXECUTE = "execute"  # apply to the ad account; every change audit-logged


class _ActionBase(BaseModel):
    reason: str | None = Field(default=None, max_length=500, description="Why, kept in the audit log.")


class UpdateBid(_ActionBase):
    type: Literal["update_bid"] = "update_bid"
    keyword_id: str
    new_bid: Decimal = Field(gt=0, description="New bid in the account currency.")


class UpdateTargetBid(_ActionBase):
    """Change the bid of an auto or product target (close match, loose match, substitutes, complements, ASIN).

    Auto campaigns have targets, not keywords. A target on its ad group's default bid gets its own bid.
    """

    type: Literal["update_target_bid"] = "update_target_bid"
    target_id: str
    new_bid: Decimal = Field(gt=0, description="New bid in the account currency.")


class PauseCampaign(_ActionBase):
    type: Literal["pause_campaign"] = "pause_campaign"
    campaign_id: str


class AddNegativeKeyword(_ActionBase):
    type: Literal["add_negative_keyword"] = "add_negative_keyword"
    campaign_id: str
    text: str = Field(min_length=1, max_length=80)
    match_type: NegativeMatchType = NegativeMatchType.NEGATIVE_EXACT
    ad_group_id: str | None = Field(default=None, description="Omit to block in the whole campaign.")


class UpdateBudget(_ActionBase):
    type: Literal["update_budget"] = "update_budget"
    campaign_id: str
    new_daily_budget: Decimal = Field(gt=0, description="New daily budget in the account currency.")


Action = Annotated[
    UpdateBid | UpdateTargetBid | PauseCampaign | AddNegativeKeyword | UpdateBudget, Field(discriminator="type")
]
