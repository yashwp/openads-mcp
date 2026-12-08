"""Targeting domain: what ads are matched against besides keywords, and how each target performs.

Auto campaigns match through four groups (close match, loose match,
substitutes, complements). Manual campaigns can target products or
categories. Keywords stay in keywords.py; TargetingPerformance covers both.
"""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel

from openads.core.models.common import Money, Performance, Provider


class TargetKind(StrEnum):
    CLOSE_MATCH = "close_match"  # queries closely related to the product
    LOOSE_MATCH = "loose_match"  # queries loosely related
    SUBSTITUTES = "substitutes"  # shoppers viewing similar products
    COMPLEMENTS = "complements"  # shoppers viewing products that go with it
    PRODUCT = "product"  # one specific product
    PRODUCT_EXPANDED = "product_expanded"  # a product and ones like it
    CATEGORY = "category"
    OTHER = "other"


AUTO_KINDS = {TargetKind.CLOSE_MATCH, TargetKind.LOOSE_MATCH, TargetKind.SUBSTITUTES, TargetKind.COMPLEMENTS}


class TargetState(StrEnum):
    ENABLED = "enabled"
    PAUSED = "paused"
    ARCHIVED = "archived"


class Target(BaseModel):
    id: str
    provider: Provider
    account_id: str
    campaign_id: str
    ad_group_id: str
    kind: TargetKind
    #: Readable form, e.g. "close-match" or "asin=B0XXXXXXXX".
    expression: str
    state: TargetState
    bid: Money | None
    #: True when the target has no bid of its own and uses its ad group's default bid.
    bid_is_default: bool = False


class TargetingPerformance(Performance):
    """One keyword or target over a date range, with the bid it ran at."""

    campaign_id: str
    ad_group_id: str
    target_id: str
    #: "keyword" for keywords, otherwise the TargetKind value.
    kind: str
    #: Keyword text or target expression.
    text: str
    match_type: str | None = None
    bid: Money | None = None
    start_date: date
    end_date: date
