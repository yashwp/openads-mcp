"""Keyword domain: the terms an advertiser bids on."""

from enum import StrEnum

from pydantic import BaseModel

from openads.core.models.common import Money, Provider


class MatchType(StrEnum):
    """How closely a shopper's query must match the keyword."""

    EXACT = "exact"
    PHRASE = "phrase"
    BROAD = "broad"


class KeywordState(StrEnum):
    ENABLED = "enabled"
    PAUSED = "paused"
    ARCHIVED = "archived"


class Keyword(BaseModel):
    """One bid-on keyword inside an ad group."""

    id: str
    provider: Provider
    account_id: str
    campaign_id: str
    ad_group_id: str
    text: str
    match_type: MatchType
    state: KeywordState
    bid: Money


class NegativeMatchType(StrEnum):
    """Negative keywords block matching queries instead of bidding on them."""

    NEGATIVE_EXACT = "negative_exact"
    NEGATIVE_PHRASE = "negative_phrase"
    NEGATIVE_BROAD = "negative_broad"  # Google: blocks queries containing all the words, any order


class NegativeKeyword(BaseModel):
    """A blocked query. ad_group_id None means it applies to the whole campaign."""

    id: str
    provider: Provider
    account_id: str
    campaign_id: str
    ad_group_id: str | None = None
    text: str
    match_type: NegativeMatchType
