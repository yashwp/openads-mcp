"""Provider-neutral domain models, one module per domain.

Layout:
    common.py     shared types (Provider, Money)
    campaigns.py  Campaign, CampaignMetrics and their enums
    (later)       ad_groups.py, keywords.py, search_terms.py, reports.py

Import from the package, not the module: `from openads.core.models import Campaign`.
Moving a class between modules then never breaks callers.
"""

from openads.core.models.campaigns import Campaign, CampaignMetrics, CampaignState, CampaignType
from openads.core.models.common import Money, Provider

__all__ = [
    "Campaign",
    "CampaignMetrics",
    "CampaignState",
    "CampaignType",
    "Money",
    "Provider",
]
