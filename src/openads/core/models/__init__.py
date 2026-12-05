"""Provider-neutral domain models, one module per domain.

Layout:
    common.py        shared types (Provider, Money, Performance)
    campaigns.py     Campaign, CampaignMetrics and their enums
    keywords.py      Keyword, MatchType, KeywordState
    search_terms.py  SearchTerm
    actions.py       Action union: UpdateBid, PauseCampaign, AddNegativeKeyword, UpdateBudget
    (later)          ad_groups.py, reports.py

Import from the package, not the module: `from openads.core.models import Campaign`.
Moving a class between modules then never breaks callers.
"""

from openads.core.models.actions import (
    Action,
    ActionMode,
    AddNegativeKeyword,
    PauseCampaign,
    UpdateBid,
    UpdateBudget,
)
from openads.core.models.campaigns import Campaign, CampaignMetrics, CampaignState, CampaignType
from openads.core.models.common import Money, OptionalRatio, Performance, Provider, Ratio
from openads.core.models.keywords import Keyword, KeywordState, MatchType, NegativeKeyword, NegativeMatchType
from openads.core.models.search_terms import SearchTerm

__all__ = [
    "Action",
    "ActionMode",
    "AddNegativeKeyword",
    "PauseCampaign",
    "UpdateBid",
    "UpdateBudget",
    "Campaign",
    "CampaignMetrics",
    "CampaignState",
    "CampaignType",
    "Keyword",
    "KeywordState",
    "MatchType",
    "NegativeKeyword",
    "NegativeMatchType",
    "Money",
    "OptionalRatio",
    "Performance",
    "Provider",
    "Ratio",
    "SearchTerm",
]
