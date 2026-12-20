"""Provider-neutral domain models, one module per domain.

Layout:
    common.py        shared types (Provider, Money, Performance)
    accounts.py      Account
    campaigns.py     Campaign, CampaignMetrics, DailyCampaignMetrics, PlacementPerformance and enums
    targets.py       Target, TargetKind, TargetingPerformance
    sales.py         RoyaltyLine, OrderLine, PagesReadLine, SalesImport (publisher sales, not ads)
    goals.py         AccountGoal, ConversionOption, Measure (what counts as a result)
    changes.py       ChangeEvent, CampaignChanges, RecentChanges (what changed between daily snapshots)
    keywords.py      Keyword, MatchType, KeywordState
    search_terms.py  SearchTerm
    actions.py       Action union: UpdateBid, PauseCampaign, AddNegativeKeyword, UpdateBudget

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
    UpdateTargetBid,
)
from openads.core.models.accounts import Account
from openads.core.models.campaigns import (
    BiddingStrategy,
    Campaign,
    CampaignMetrics,
    CampaignState,
    CampaignType,
    AdvertisedProductPerformance,
    DailyCampaignMetrics,
    Placement,
    PlacementAdjustment,
    PlacementPerformance,
    TargetingType,
)
from openads.core.models.changes import CampaignChanges, ChangeEvent, RecentChanges
from openads.core.models.goals import AccountGoal, ConversionOption, Measure
from openads.core.models.common import Money, OptionalRatio, Performance, Provider, Ratio
from openads.core.models.keywords import Keyword, KeywordState, MatchType, NegativeKeyword, NegativeMatchType
from openads.core.models.sales import (
    BookFormat,
    OrderLine,
    PagesReadLine,
    RoyaltyLine,
    SalesImport,
    SalesImportResult,
)
from openads.core.models.search_terms import SearchTerm
from openads.core.models.targets import AUTO_KINDS, Target, TargetingPerformance, TargetKind, TargetState

__all__ = [
    "AccountGoal",
    "CampaignChanges",
    "ChangeEvent",
    "RecentChanges",
    "ConversionOption",
    "Measure",
    "Action",
    "ActionMode",
    "AddNegativeKeyword",
    "PauseCampaign",
    "UpdateBid",
    "UpdateBudget",
    "UpdateTargetBid",
    "AUTO_KINDS",
    "AdvertisedProductPerformance",
    "BookFormat",
    "OrderLine",
    "PagesReadLine",
    "RoyaltyLine",
    "SalesImport",
    "SalesImportResult",
    "Account",
    "BiddingStrategy",
    "DailyCampaignMetrics",
    "Placement",
    "PlacementAdjustment",
    "PlacementPerformance",
    "Target",
    "TargetKind",
    "TargetState",
    "TargetingPerformance",
    "TargetingType",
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
