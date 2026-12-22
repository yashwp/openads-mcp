"""Month-to-date ad numbers for every account, gathered once for the tools that need them."""

from dataclasses import dataclass, field
from datetime import date

from openads.analytics.brief import account_yesterday
from openads.analytics.daily_report import BidInput, CampaignInput
from openads.core.errors import OpenAdsError, ReportPendingError
from openads.data.history import HistoryStore
from openads.mcp.accounts import resolve_accounts


@dataclass
class AdsData:
    campaigns: list[CampaignInput] = field(default_factory=list)
    #: Accounts whose platform is still building a report.
    pending: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    #: The earliest of the accounts' last days: every account's numbers cover at least this far.
    through: date | None = None
    #: Each readable account's own last complete day (decided in the account's timezone), by country code
    #: (the account id where the country is missing or shared by two accounts).
    through_by_account: dict[str, date] = field(default_factory=dict)


async def gather_ads(deps, account_id: str | None, month_start: date, with_bids: bool = True) -> AdsData:
    """Campaign performance from the 1st to each account's last complete day, with bids and last-change dates."""
    history = HistoryStore(deps.session_factory)
    data = AdsData()
    accounts = await resolve_accounts(deps, account_id)
    countries = [a.country_code for a in accounts if a.country_code]
    for account in accounts:
        end = account_yesterday(account)
        if end < month_start:
            continue
        try:
            metrics = await deps.provider.get_campaign_metrics(account.id, month_start, end)
            info = {c.id: c for c in await deps.provider.get_campaigns(account.id)}
            bids: dict[str, list[BidInput]] = {}
            if with_bids:
                for t in await deps.provider.get_targets(account.id):
                    if t.bid is not None and t.state.value == "enabled":
                        bids.setdefault(t.campaign_id, []).append(
                            BidInput(target_id=t.id, text=t.expression, kind=t.kind.value, bid=t.bid.amount))
                for k in await deps.provider.get_keywords(account.id):
                    if k.state.value == "enabled":
                        bids.setdefault(k.campaign_id, []).append(
                            BidInput(target_id=k.id, text=k.text, kind="keyword", bid=k.bid.amount))
        except ReportPendingError:
            data.pending.append(account.id)
            continue
        except OpenAdsError:
            data.failed.append(account.id)
            continue
        changes = history.last_changes(account.id)
        label = account.country_code if account.country_code and countries.count(account.country_code) == 1 else account.id
        data.through_by_account[label] = end
        for m in metrics:
            c = info.get(m.campaign_id)
            if c is None:
                continue
            ch = changes.get(c.id)
            data.campaigns.append(CampaignInput(
                account_id=account.id, campaign_id=c.id, name=c.name, country=account.country_code,
                currency=m.spend.currency, spend=m.spend.amount, sales=m.sales.amount, clicks=m.clicks,
                impressions=m.impressions, orders=m.orders, daily_budget=c.daily_budget.amount, state=c.state.value,
                bids=bids.get(c.id, []), last_bid_change=ch.last_bid_change if ch else None,
                last_budget_change=ch.last_budget_change if ch else None))
    # Earliest, not latest: a day only one account has finished would make the others look complete.
    data.through = min(data.through_by_account.values(), default=None)
    return data
