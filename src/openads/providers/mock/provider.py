"""In-memory provider. Default until a real platform is configured, and the backbone of tests.

Writes change this instance's copy only. Nothing persists, nothing leaves the process.
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from openads.core.errors import InvalidRequestError, NotFoundError
from openads.core.models import (
    Account,
    AdvertisedProductPerformance,
    Campaign,
    CampaignMetrics,
    CampaignState,
    DailyCampaignMetrics,
    Placement,
    PlacementPerformance,
    Target,
    TargetingPerformance,
    Keyword,
    Money,
    NegativeKeyword,
    NegativeMatchType,
    Provider,
    SearchTerm,
)
from openads.providers.base import AdProvider
from openads.providers.mock.campaigns import build_campaigns
from openads.providers.mock.keywords import build_keywords
from openads.providers.mock.search_terms import build_search_terms, build_targeting_totals
from openads.providers.mock.targets import build_targets

#: Share of each campaign's traffic per placement. Deterministic split for sample data.
_PLACEMENT_SHARE = {
    Placement.TOP_OF_SEARCH: Decimal("0.5"),
    Placement.REST_OF_SEARCH: Decimal("0.3"),
    Placement.PRODUCT_PAGES: Decimal("0.2"),
}

#: Books the mock campaigns advertise.
MOCK_ASINS = ("B0MOCK0001", "B0MOCK0002")

#: Mock account id -> currency.
ACCOUNTS = {"mock-us": "USD", "mock-uk": "GBP"}


class MockProvider(AdProvider):
    name = Provider.MOCK

    def __init__(self) -> None:
        # Dicts keyed by id give O(1) lookups and make writes a simple replace.
        self._campaigns = {
            acct: {c.id: c for c in build_campaigns(acct, cur)} for acct, cur in ACCOUNTS.items()
        }
        self._keywords = {
            acct: {k.id: k for k in build_keywords(acct, cur)} for acct, cur in ACCOUNTS.items()
        }
        self._negatives: dict[str, list[NegativeKeyword]] = {acct: [] for acct in ACCOUNTS}
        self._targets = {acct: build_targets(acct, cur) for acct, cur in ACCOUNTS.items()}

    def _currency(self, account_id: str) -> str:
        if account_id not in ACCOUNTS:
            raise NotFoundError(f"Unknown account '{account_id}'. Mock accounts: {', '.join(ACCOUNTS)}.")
        return ACCOUNTS[account_id]

    # Read ----------------------------------------------------------------

    async def get_campaigns(self, account_id: str) -> list[Campaign]:
        self._currency(account_id)
        return list(self._campaigns[account_id].values())

    async def get_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        self._currency(account_id)
        try:
            return self._campaigns[account_id][campaign_id]
        except KeyError:
            raise NotFoundError(f"Campaign '{campaign_id}' not found in '{account_id}'.") from None

    async def get_keywords(self, account_id: str, campaign_id: str | None = None) -> list[Keyword]:
        self._currency(account_id)
        if campaign_id:
            await self.get_campaign(account_id, campaign_id)
        return [
            k for k in self._keywords[account_id].values() if not campaign_id or k.campaign_id == campaign_id
        ]

    async def get_search_terms(
        self,
        account_id: str,
        start_date: date,
        end_date: date,
        campaign_id: str | None = None,
    ) -> list[SearchTerm]:
        currency = self._currency(account_id)
        if start_date > end_date:
            raise InvalidRequestError("start_date must be on or before end_date.")
        if campaign_id:
            await self.get_campaign(account_id, campaign_id)
        return build_search_terms(account_id, currency, start_date, end_date, campaign_id)

    async def get_campaign_metrics(
        self, account_id: str, start_date: date, end_date: date
    ) -> list[CampaignMetrics]:
        """Campaign totals are the sum of their search terms, which keeps mock data self-consistent."""
        currency = self._currency(account_id)
        if start_date > end_date:
            raise InvalidRequestError("start_date must be on or before end_date.")
        terms = build_search_terms(account_id, currency, start_date, end_date)
        zero = Money(amount=Decimal(0), currency=currency)
        results = []
        for campaign_id in self._campaigns[account_id]:
            own = [t for t in terms if t.campaign_id == campaign_id]
            results.append(
                CampaignMetrics(
                    campaign_id=campaign_id,
                    start_date=start_date,
                    end_date=end_date,
                    impressions=sum(t.impressions for t in own),
                    clicks=sum(t.clicks for t in own),
                    orders=sum(t.orders for t in own),
                    spend=Money(amount=sum((t.spend.amount for t in own), zero.amount), currency=currency),
                    sales=Money(amount=sum((t.sales.amount for t in own), zero.amount), currency=currency),
                )
            )
        return results

    async def get_negative_keywords(self, account_id: str, campaign_id: str | None = None) -> list[NegativeKeyword]:
        self._currency(account_id)
        return [n for n in self._negatives[account_id] if not campaign_id or n.campaign_id == campaign_id]

    async def get_accounts(self) -> list[Account]:
        names = {"mock-us": "Mock author (US)", "mock-uk": "Mock author (UK)"}
        return [
            Account(id=acct, provider=Provider.MOCK, name=names[acct], country_code=acct[-2:].upper(), currency=cur)
            for acct, cur in ACCOUNTS.items()
        ]

    async def get_targets(self, account_id: str, campaign_id: str | None = None) -> list[Target]:
        self._currency(account_id)
        if campaign_id:
            await self.get_campaign(account_id, campaign_id)
        return [t for t in self._targets[account_id] if not campaign_id or t.campaign_id == campaign_id]

    def _check_range(self, account_id: str, start_date: date, end_date: date) -> str:
        currency = self._currency(account_id)
        if start_date > end_date:
            raise InvalidRequestError("start_date must be on or before end_date.")
        return currency

    async def get_daily_campaign_metrics(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[DailyCampaignMetrics]:
        self._check_range(account_id, start_date, end_date)
        rows = []
        day = start_date
        while day <= end_date:
            for m in await self.get_campaign_metrics(account_id, day, day):
                if m.impressions and (not campaign_id or m.campaign_id == campaign_id):
                    rows.append(DailyCampaignMetrics(
                        campaign_id=m.campaign_id, date=day, impressions=m.impressions, clicks=m.clicks,
                        orders=m.orders, spend=m.spend, sales=m.sales,
                    ))
            day += timedelta(days=1)
        return rows

    async def get_targeting_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[TargetingPerformance]:
        currency = self._check_range(account_id, start_date, end_date)
        keywords = self._keywords[account_id]
        targets = {t.id: t for t in self._targets[account_id]}
        rows = []
        for target_id, (cid, agid, imp, clk, orders, spend, sales) in build_targeting_totals(
            account_id, currency, start_date, end_date
        ).items():
            if campaign_id and cid != campaign_id:
                continue
            if target_id in keywords:
                kw = keywords[target_id]
                kind, text, match, bid = "keyword", kw.text, kw.match_type.value, kw.bid
            else:
                t = targets[target_id]
                kind, text, match, bid = t.kind.value, t.expression, None, t.bid
            rows.append(TargetingPerformance(
                campaign_id=cid, ad_group_id=agid, target_id=target_id, kind=kind, text=text, match_type=match,
                bid=bid, start_date=start_date, end_date=end_date, impressions=imp, clicks=clk, orders=orders,
                spend=Money(amount=spend, currency=currency), sales=Money(amount=sales, currency=currency),
            ))
        return rows

    async def get_placement_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[PlacementPerformance]:
        currency = self._check_range(account_id, start_date, end_date)
        cent = Decimal("0.01")
        rows = []
        for m in await self.get_campaign_metrics(account_id, start_date, end_date):
            if not m.impressions or (campaign_id and m.campaign_id != campaign_id):
                continue
            for placement, share in _PLACEMENT_SHARE.items():
                rows.append(PlacementPerformance(
                    campaign_id=m.campaign_id, placement=placement, start_date=start_date, end_date=end_date,
                    impressions=int(m.impressions * share), clicks=int(m.clicks * share),
                    orders=int(m.orders * share),
                    spend=Money(amount=(m.spend.amount * share).quantize(cent, ROUND_HALF_UP), currency=currency),
                    sales=Money(amount=(m.sales.amount * share).quantize(cent, ROUND_HALF_UP), currency=currency),
                ))
        return rows

    async def get_advertised_product_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[AdvertisedProductPerformance]:
        """Each mock campaign advertises one of two mock books, alternating."""
        self._check_range(account_id, start_date, end_date)
        order = sorted(self._campaigns[account_id])
        return [
            AdvertisedProductPerformance(
                campaign_id=m.campaign_id, asin=MOCK_ASINS[order.index(m.campaign_id) % len(MOCK_ASINS)],
                start_date=start_date, end_date=end_date, impressions=m.impressions, clicks=m.clicks,
                orders=m.orders, spend=m.spend, sales=m.sales,
            )
            for m in await self.get_campaign_metrics(account_id, start_date, end_date)
            if m.impressions and (not campaign_id or m.campaign_id == campaign_id)
        ]

    # Write ---------------------------------------------------------------

    async def update_bid(self, account_id: str, keyword_id: str, bid: Money) -> Keyword:
        currency = self._currency(account_id)
        keyword = self._keywords[account_id].get(keyword_id)
        if keyword is None:
            raise NotFoundError(f"Keyword '{keyword_id}' not found in '{account_id}'.")
        if bid.currency != currency:
            raise InvalidRequestError(f"Bid currency {bid.currency} does not match account currency {currency}.")
        if bid.amount <= 0:
            raise InvalidRequestError("Bid must be greater than zero.")
        # model_copy returns a new object: models are treated as immutable values.
        updated = keyword.model_copy(update={"bid": bid})
        self._keywords[account_id][keyword_id] = updated
        return updated

    async def update_target_bid(self, account_id: str, target_id: str, bid: Money) -> Target:
        currency = self._currency(account_id)
        targets = self._targets[account_id]
        index = next((i for i, t in enumerate(targets) if t.id == target_id), None)
        if index is None:
            raise NotFoundError(f"Target '{target_id}' not found in '{account_id}'.")
        if bid.currency != currency:
            raise InvalidRequestError(f"Bid currency {bid.currency} does not match account currency {currency}.")
        if bid.amount <= 0:
            raise InvalidRequestError("Bid must be greater than zero.")
        targets[index] = targets[index].model_copy(update={"bid": bid, "bid_is_default": False})
        return targets[index]

    async def pause_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        campaign = await self.get_campaign(account_id, campaign_id)
        if campaign.state == CampaignState.ARCHIVED:
            raise InvalidRequestError(f"Campaign '{campaign_id}' is archived and cannot be paused.")
        updated = campaign.model_copy(update={"state": CampaignState.PAUSED})
        self._campaigns[account_id][campaign_id] = updated
        return updated

    async def add_negative_keyword(
        self,
        account_id: str,
        campaign_id: str,
        text: str,
        match_type: NegativeMatchType,
        ad_group_id: str | None = None,
    ) -> NegativeKeyword:
        await self.get_campaign(account_id, campaign_id)
        if not text.strip():
            raise InvalidRequestError("Negative keyword text must not be empty.")
        negative = NegativeKeyword(
            id=f"neg-{len(self._negatives[account_id]) + 1:04d}",
            provider=Provider.MOCK,
            account_id=account_id,
            campaign_id=campaign_id,
            ad_group_id=ad_group_id,
            text=text.strip(),
            match_type=match_type,
        )
        self._negatives[account_id].append(negative)
        return negative

    async def update_campaign_budget(self, account_id: str, campaign_id: str, daily_budget: Money) -> Campaign:
        campaign = await self.get_campaign(account_id, campaign_id)
        if daily_budget.currency != campaign.daily_budget.currency:
            raise InvalidRequestError(
                f"Budget currency {daily_budget.currency} does not match account currency {campaign.daily_budget.currency}."
            )
        if daily_budget.amount <= 0:
            raise InvalidRequestError("Daily budget must be greater than zero.")
        updated = campaign.model_copy(update={"daily_budget": daily_budget})
        self._campaigns[account_id][campaign_id] = updated
        return updated
