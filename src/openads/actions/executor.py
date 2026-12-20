"""Apply one checked action through the provider. The only code in OpenAds that changes an ad account."""

from openads.actions.planner import AccountState
from openads.core.models import (
    Action,
    AddNegativeKeyword,
    Money,
    PauseCampaign,
    UpdateBid,
    UpdateBudget,
    UpdateTargetBid,
)
from openads.providers.base import AdProvider


async def apply(provider: AdProvider, account_id: str, action: Action, state: AccountState) -> str:
    """Run the change and return the value it now has, as the platform reports it."""
    match action:  # `match` picks the first case whose class fits, like a typed switch
        case UpdateBid():
            currency = state.keywords[action.keyword_id].bid.currency
            kw = await provider.update_bid(account_id, action.keyword_id, Money(amount=action.new_bid, currency=currency))
            return f"{kw.bid.amount} {kw.bid.currency}"
        case UpdateTargetBid():
            currency = state.targets[action.target_id].bid.currency
            tgt = await provider.update_target_bid(account_id, action.target_id, Money(amount=action.new_bid, currency=currency))
            return f"{tgt.bid.amount} {tgt.bid.currency}"
        case PauseCampaign():
            campaign = await provider.pause_campaign(account_id, action.campaign_id)
            return campaign.state.value
        case AddNegativeKeyword():
            neg = await provider.add_negative_keyword(
                account_id, action.campaign_id, action.text, action.match_type, ad_group_id=action.ad_group_id
            )
            return f"{neg.match_type}: {neg.text} ({neg.id})"
        case UpdateBudget():
            currency = state.campaigns[action.campaign_id].daily_budget.currency
            campaign = await provider.update_campaign_budget(
                account_id, action.campaign_id, Money(amount=action.new_daily_budget, currency=currency)
            )
            return f"{campaign.daily_budget.amount} {campaign.daily_budget.currency}"
    raise TypeError(f"Unknown action type {type(action).__name__}")  # pragma: no cover
