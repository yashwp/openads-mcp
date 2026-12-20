"""Change history domain: what changed in an ad account between two daily snapshots.

A change is seen on the day a snapshot first differs from the one before it. The
real edit happened some time between `previous_snapshot_on` and `detected_on`, so
`detected_on` is the safe date to count "days since last change" from.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel

#: bid: a keyword or target bid. budget: a campaign's daily budget.
#: campaign_state / target_state: enabled, paused or archived.
ChangeSubject = Literal["bid", "budget", "campaign_state", "target_state"]


class ChangeEvent(BaseModel):
    account_id: str
    campaign_id: str
    campaign_name: str
    subject: ChangeSubject
    #: The keyword or target that changed. None for campaign-level changes (budget, campaign state).
    target_id: str | None = None
    #: Keyword text or target expression, for example "retirement guest book" or "close-match".
    target_text: str | None = None
    #: Exact text of the amount or state, for example "0.70" or "enabled".
    old_value: str
    new_value: str
    currency: str | None = None
    detected_on: date
    previous_snapshot_on: date


class CampaignChanges(BaseModel):
    """The latest day each kind of change was seen on one campaign. None: never seen."""

    campaign_id: str
    campaign_name: str
    last_bid_change: date | None = None
    last_budget_change: date | None = None
    last_state_change: date | None = None


class RecentChanges(BaseModel):
    events: list[ChangeEvent]
    campaigns: list[CampaignChanges]
