"""Google Ads adapter: reads only.

Accounts are Google Ads customers the login can reach, directly or through a manager
(MCC). Manager accounts themselves are skipped: they have no campaigns. Account ids are
the 10-digit customer id; the dashed form (123-456-7890) works too.

A result is a conversion. By default Google counts the account's primary conversion
actions (metrics.conversions). If the user picked specific conversion actions with
set_account_goal, only those are counted. Conversions are fractional in Google
(data-driven attribution) and are rounded to whole results.

Google reports are synchronous, so nothing is cached: every call reads live.
Changes stay with whoever manages the account (no writes).
"""

import asyncio
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import NoReturn

import httpx

from openads.core.errors import InvalidRequestError, NotFoundError, ProviderNotAvailableError, ProviderRequestError
from openads.core.models import (
    Account,
    AdvertisedProductPerformance,
    Campaign,
    CampaignMetrics,
    CampaignState,
    CampaignType,
    ConversionOption,
    DailyCampaignMetrics,
    Keyword,
    Money,
    NegativeKeyword,
    NegativeMatchType,
    PlacementPerformance,
    Provider,
    SearchTerm,
    Target,
    TargetingPerformance,
)
from openads.providers.base import AdProvider
from openads.providers.google import mapping as m
from openads.providers.google.auth import GoogleTokenProvider
from openads.providers.google.client import GoogleAdsClient
from openads.providers.google.settings import GoogleSettings, customer_digits, dashed

CUSTOMER_FIELDS = "customer.id, customer.descriptive_name, customer.currency_code, customer.time_zone, customer.manager"
CLIENT_FIELDS = ("customer_client.id, customer_client.descriptive_name, customer_client.currency_code, "
                 "customer_client.time_zone, customer_client.manager, customer_client.status")
METRICS = "metrics.impressions, metrics.clicks, metrics.cost_micros, metrics.conversions, metrics.conversions_value"
#: Days of history used to show which conversion actions are in use.
OPTIONS_LOOKBACK_DAYS = 30


def _writes_off() -> NoReturn:
    raise ProviderNotAvailableError(
        "Changing Google Ads campaigns is not enabled. Reads and suggestions work; changes are made in "
        "Google Ads by whoever manages the account."
    )


def _range(start: date, end: date) -> str:
    if start > end:
        raise InvalidRequestError("start_date must be on or before end_date.")
    return f"segments.date BETWEEN '{start.isoformat()}' AND '{end.isoformat()}'"


def _quote(value: str) -> str:
    """Ids go into GAQL; accept digits only so nothing else can."""
    if not value.isdigit():
        raise InvalidRequestError(f"'{value}' is not a Google Ads id (digits only).")
    return value


class _Customer:
    def __init__(self, account: Account, login_customer_id: str | None) -> None:
        self.account = account
        self.login = login_customer_id


class GoogleProvider(AdProvider):
    name = Provider.GOOGLE
    default_measure = "conversions"
    goal_required = False

    def __init__(
        self,
        settings: GoogleSettings,
        goals=None,
        http: httpx.AsyncClient | None = None,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self.settings = settings
        self.goals = goals
        self._http = http or httpx.AsyncClient(timeout=60)
        self.tokens = GoogleTokenProvider(self._http, settings.client_id, settings.client_secret,
                                          settings.refresh_token)
        self.client = GoogleAdsClient(self._http, self.tokens, settings.api_version)
        self.today = today
        self._customers: dict[str, _Customer] | None = None
        self._lock = asyncio.Lock()

    # Accounts --------------------------------------------------------------

    def _account(self, cid: str, name: str | None, currency: str | None, tz: str | None) -> Account:
        return Account(id=cid, provider=Provider.GOOGLE, name=name or f"Google Ads {dashed(cid)}",
                       currency=currency or "USD", timezone=tz, aliases=[dashed(cid)])

    async def _discover(self) -> dict[str, _Customer]:
        found: dict[str, _Customer] = {}
        managers: list[str] = []
        roots = ([self.settings.login_customer_id] if self.settings.login_customer_id
                 else await self.client.list_accessible_customers())
        for cid in roots:
            try:
                rows = await self.client.search(cid, f"SELECT {CUSTOMER_FIELDS} FROM customer",
                                                login_customer_id=self.settings.login_customer_id)
            except ProviderRequestError:
                continue  # cancelled or unreachable accounts are skipped, not fatal
            for r in rows:
                if m.get(r, "customer.manager", False):
                    managers.append(cid)
                else:
                    found[cid] = _Customer(self._account(cid, m.get(r, "customer.descriptiveName"),
                                                         m.get(r, "customer.currencyCode"),
                                                         m.get(r, "customer.timeZone")),
                                           self.settings.login_customer_id)
        for manager in managers:
            rows = await self.client.search(manager, f"SELECT {CLIENT_FIELDS} FROM customer_client "
                                                     "WHERE customer_client.manager = FALSE "
                                                     "AND customer_client.status = 'ENABLED'",
                                            login_customer_id=manager)
            for r in rows:
                cid = str(m.get(r, "customerClient.id", ""))
                if cid and cid not in found:
                    found[cid] = _Customer(self._account(cid, m.get(r, "customerClient.descriptiveName"),
                                                         m.get(r, "customerClient.currencyCode"),
                                                         m.get(r, "customerClient.timeZone")), manager)
        return found

    async def _load(self) -> dict[str, _Customer]:
        async with self._lock:
            if self._customers is None:
                self._customers = await self._discover()
        return self._customers

    async def _customer(self, account_id: str) -> _Customer:
        customers = await self._load()
        try:
            cid = customer_digits(account_id)
        except ValueError:
            cid = None
        if cid in customers:
            return customers[cid]
        raise NotFoundError(f"Unknown Google Ads account '{account_id}'. Use get_accounts to list them.")

    async def get_accounts(self) -> list[Account]:
        return sorted((c.account for c in (await self._load()).values()), key=lambda a: a.name.lower())

    async def _search(self, account_id: str, query: str) -> tuple[list[dict], _Customer]:
        c = await self._customer(account_id)
        return await self.client.search(c.account.id, query, login_customer_id=c.login), c

    # Goals -----------------------------------------------------------------

    async def get_conversion_options(self, account_id: str) -> list[ConversionOption]:
        actions, _ = await self._search(account_id, (
            "SELECT conversion_action.id, conversion_action.name, conversion_action.category, "
            "conversion_action.primary_for_goal FROM conversion_action "
            "WHERE conversion_action.status = 'ENABLED'"))
        end = self.today() - timedelta(days=1)
        recent = await self._results_by_action(account_id, end - timedelta(days=OPTIONS_LOOKBACK_DAYS - 1), end,
                                               metric="metrics.all_conversions")
        totals: dict[str, Decimal] = defaultdict(Decimal)
        for (_, aid, _), value in recent.items():
            totals[aid] += value
        return [
            ConversionOption(
                id=str(m.get(r, "conversionAction.id")),
                name=m.get(r, "conversionAction.name", ""),
                category=(m.get(r, "conversionAction.category") or "").lower().replace("_", " ") or None,
                recent_count=totals.get(str(m.get(r, "conversionAction.id")), Decimal(0)),
                default=bool(m.get(r, "conversionAction.primaryForGoal", False)),
            )
            for r in actions
        ]

    async def set_goal(self, goal):
        c = await self._customer(goal.account_id)
        return await super().set_goal(goal.model_copy(update={"account_id": c.account.id}))

    async def _results_by_action(self, account_id: str, start: date, end: date, daily: bool = False,
                                 metric: str = "metrics.conversions") -> dict[tuple[str, str, date | None], Decimal]:
        """{(campaign id, conversion action id, day or None): count}. Cost and clicks cannot share this query."""
        day = ", segments.date" if daily else ""
        rows, _ = await self._search(account_id, (
            f"SELECT campaign.id, segments.conversion_action{day}, {metric} FROM campaign "
            f"WHERE {_range(start, end)}"))
        field = "metrics." + "".join(w if i == 0 else w.title() for i, w in enumerate(metric.split(".")[1].split("_")))
        out: dict[tuple[str, str, date | None], Decimal] = defaultdict(Decimal)
        for r in rows:
            key = (str(m.get(r, "campaign.id")), m.action_id(m.get(r, "segments.conversionAction")),
                   m.row_date(r) if daily else None)
            out[key] += Decimal(str(m.get(r, field, 0)))
        return out

    async def _goal_results(self, account_id: str, start: date, end: date,
                            daily: bool) -> dict[tuple[str, date | None], int] | None:
        """Results per (campaign, day) counting only the user's chosen actions, or None for Google's default."""
        goal = await self.get_goal((await self._customer(account_id)).account.id)
        if goal is None or not goal.results:
            return None
        chosen = set(goal.results)
        per: dict[tuple[str, date | None], Decimal] = defaultdict(Decimal)
        for (cid, aid, day), value in (await self._results_by_action(account_id, start, end, daily)).items():
            if aid in chosen:
                per[(cid, day)] += value
        return {k: m.count(v) for k, v in per.items()}

    # Entities --------------------------------------------------------------

    async def get_campaigns(self, account_id: str) -> list[Campaign]:
        rows, c = await self._search(account_id, (
            "SELECT campaign.id, campaign.name, campaign.status, campaign.primary_status, "
            "campaign.advertising_channel_type, campaign.bidding_strategy_type, campaign_budget.amount_micros "
            "FROM campaign WHERE campaign.status != 'REMOVED'"))
        cur = c.account.currency
        out = []
        for r in rows:
            primary = m.get(r, "campaign.primaryStatus")
            out.append(Campaign(
                id=str(m.get(r, "campaign.id")), provider=Provider.GOOGLE, account_id=c.account.id,
                name=m.get(r, "campaign.name", ""),
                type=m.CHANNEL_TYPES.get(m.get(r, "campaign.advertisingChannelType"), CampaignType.OTHER),
                state=m.STATES.get(m.get(r, "campaign.status"), CampaignState.PAUSED),
                daily_budget=m.micros(m.get(r, "campaignBudget.amountMicros"), cur),
                bidding_strategy=m.bidding(m.get(r, "campaign.biddingStrategyType")),
                delivering=None if primary is None else primary in m.DELIVERING,
                delivery_status=None if primary is None else primary.lower(),
            ))
        return sorted(out, key=lambda x: x.name.lower())

    async def get_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        for c in await self.get_campaigns(account_id):
            if c.id == campaign_id:
                return c
        raise NotFoundError(f"Campaign '{campaign_id}' not found.")

    async def get_keywords(self, account_id: str, campaign_id: str | None = None) -> list[Keyword]:
        where = f" AND campaign.id = {_quote(campaign_id)}" if campaign_id else ""
        rows, c = await self._search(account_id, (
            "SELECT campaign.id, ad_group.id, ad_group_criterion.criterion_id, ad_group_criterion.keyword.text, "
            "ad_group_criterion.keyword.match_type, ad_group_criterion.cpc_bid_micros, ad_group_criterion.status "
            "FROM ad_group_criterion WHERE ad_group_criterion.type = 'KEYWORD' "
            f"AND ad_group_criterion.negative = FALSE AND ad_group_criterion.status != 'REMOVED'{where}"))
        return [
            Keyword(
                id=str(m.get(r, "adGroupCriterion.criterionId")), provider=Provider.GOOGLE, account_id=c.account.id,
                campaign_id=str(m.get(r, "campaign.id")), ad_group_id=str(m.get(r, "adGroup.id")),
                text=m.get(r, "adGroupCriterion.keyword.text", ""),
                match_type=m.MATCH_TYPES.get(m.get(r, "adGroupCriterion.keyword.matchType"), m.MatchType.BROAD),
                state=m.KEYWORD_STATES.get(m.get(r, "adGroupCriterion.status"), m.KeywordState.PAUSED),
                bid=m.micros(m.get(r, "adGroupCriterion.cpcBidMicros"), c.account.currency),
            )
            for r in rows
        ]

    async def get_negative_keywords(self, account_id: str, campaign_id: str | None = None) -> list[NegativeKeyword]:
        where = f" AND campaign.id = {_quote(campaign_id)}" if campaign_id else ""
        rows, c = await self._search(account_id, (
            "SELECT campaign.id, campaign_criterion.criterion_id, campaign_criterion.keyword.text, "
            "campaign_criterion.keyword.match_type FROM campaign_criterion "
            f"WHERE campaign_criterion.type = 'KEYWORD' AND campaign_criterion.negative = TRUE{where}"))
        return [
            NegativeKeyword(
                id=str(m.get(r, "campaignCriterion.criterionId")), provider=Provider.GOOGLE, account_id=c.account.id,
                campaign_id=str(m.get(r, "campaign.id")), text=m.get(r, "campaignCriterion.keyword.text", ""),
                match_type=m.NEGATIVE_MATCH_TYPES.get(m.get(r, "campaignCriterion.keyword.matchType"),
                                                      NegativeMatchType.NEGATIVE_BROAD),
            )
            for r in rows
        ]

    async def get_targets(self, account_id: str, campaign_id: str | None = None) -> list[Target]:
        await self._customer(account_id)
        return []  # audiences and placements are not modelled yet

    # Performance -----------------------------------------------------------

    async def _metric_rows(self, account_id: str, start: date, end: date, daily: bool) -> tuple[list[dict], _Customer]:
        day = ", segments.date" if daily else ""
        return await self._search(account_id, (
            f"SELECT campaign.id{day}, {METRICS} FROM campaign "
            f"WHERE {_range(start, end)} AND campaign.status != 'REMOVED'"))

    async def get_campaign_metrics(self, account_id: str, start_date: date, end_date: date) -> list[CampaignMetrics]:
        rows, c = await self._metric_rows(account_id, start_date, end_date, daily=False)
        goal = await self._goal_results(account_id, start_date, end_date, daily=False)
        by_id = {str(m.get(r, "campaign.id")): r for r in rows}
        out = []
        for camp in await self.get_campaigns(account_id):  # every campaign, zeros included
            counters = m.counters(by_id.get(camp.id, {}), c.account.currency)
            if goal is not None:
                counters["orders"] = goal.get((camp.id, None), 0)
            out.append(CampaignMetrics(campaign_id=camp.id, start_date=start_date, end_date=end_date, **counters))
        return out

    async def get_daily_campaign_metrics(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[DailyCampaignMetrics]:
        rows, c = await self._metric_rows(account_id, start_date, end_date, daily=True)
        goal = await self._goal_results(account_id, start_date, end_date, daily=True)
        out = []
        for r in rows:
            cid = str(m.get(r, "campaign.id"))
            if campaign_id and cid != campaign_id:
                continue
            counters = m.counters(r, c.account.currency)
            if goal is not None:
                counters["orders"] = goal.get((cid, m.row_date(r)), 0)
            out.append(DailyCampaignMetrics(campaign_id=cid, date=m.row_date(r), **counters))
        return sorted(out, key=lambda x: (x.date, x.campaign_id))

    async def get_search_terms(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[SearchTerm]:
        where = f" AND campaign.id = {_quote(campaign_id)}" if campaign_id else ""
        rows, c = await self._search(account_id, (
            f"SELECT search_term_view.search_term, campaign.id, ad_group.id, {METRICS} FROM search_term_view "
            f"WHERE {_range(start_date, end_date)}{where}"))
        return [
            SearchTerm(
                provider=Provider.GOOGLE, account_id=c.account.id, campaign_id=str(m.get(r, "campaign.id")),
                ad_group_id=str(m.get(r, "adGroup.id")), query=m.get(r, "searchTermView.searchTerm", ""),
                start_date=start_date, end_date=end_date, **m.counters(r, c.account.currency),
            )
            for r in rows
        ]

    async def get_targeting_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[TargetingPerformance]:
        where = f" AND campaign.id = {_quote(campaign_id)}" if campaign_id else ""
        rows, c = await self._search(account_id, (
            "SELECT campaign.id, ad_group.id, ad_group_criterion.criterion_id, ad_group_criterion.keyword.text, "
            f"ad_group_criterion.keyword.match_type, ad_group_criterion.cpc_bid_micros, {METRICS} "
            f"FROM keyword_view WHERE {_range(start_date, end_date)}{where}"))
        cur = c.account.currency
        return [
            TargetingPerformance(
                campaign_id=str(m.get(r, "campaign.id")), ad_group_id=str(m.get(r, "adGroup.id")),
                target_id=str(m.get(r, "adGroupCriterion.criterionId")), kind="keyword",
                text=m.get(r, "adGroupCriterion.keyword.text", ""),
                match_type=(m.get(r, "adGroupCriterion.keyword.matchType") or "").lower() or None,
                bid=m.micros(m.get(r, "adGroupCriterion.cpcBidMicros"), cur),
                start_date=start_date, end_date=end_date, **m.counters(r, cur),
            )
            for r in rows
        ]

    async def get_placement_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[PlacementPerformance]:
        await self._customer(account_id)
        return []  # Amazon-style placements do not exist on Google

    async def get_advertised_product_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[AdvertisedProductPerformance]:
        await self._customer(account_id)
        return []

    # Writes: off --------------------------------------------------------------

    async def update_bid(self, account_id: str, keyword_id: str, bid: Money) -> Keyword:
        _writes_off()

    async def pause_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        _writes_off()

    async def add_negative_keyword(self, account_id, campaign_id, text, match_type, ad_group_id=None) -> NegativeKeyword:
        _writes_off()

    async def update_campaign_budget(self, account_id: str, campaign_id: str, daily_budget: Money) -> Campaign:
        _writes_off()
