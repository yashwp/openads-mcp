"""Meta Ads (Facebook, Instagram) adapter: reads only.

Accounts are the ad accounts the system user token can see. Account ids are the
numeric ad account id; "act_<id>" works too.

Meta has no single "conversions" number: insights return an actions list (leads,
registrations, installs, purchases, custom conversions...). Which of those count as a
result is the advertiser's choice, so results stay at zero until set_account_goal names
them (goal_required). Counts use Meta's default attribution (7-day click, 1-day view).

Keywords, search terms and placements do not exist on Meta: those reads are empty.
Changes stay with whoever manages the account (no writes).
"""

import asyncio
import json
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import NoReturn

import httpx

from openads.core.errors import InvalidRequestError, NotFoundError, ProviderNotAvailableError
from openads.core.models import (
    Account,
    AdvertisedProductPerformance,
    BiddingStrategy,
    Campaign,
    CampaignMetrics,
    CampaignState,
    CampaignType,
    ConversionOption,
    DailyCampaignMetrics,
    Keyword,
    Money,
    NegativeKeyword,
    PlacementPerformance,
    Provider,
    SearchTerm,
    Target,
    TargetingPerformance,
)
from openads.providers.base import AdProvider
from openads.providers.meta.client import MetaClient
from openads.providers.meta.settings import MetaSettings

CENT = Decimal("0.01")
#: Currencies Meta keeps budgets in without minor units.
ZERO_DECIMAL = {"JPY", "KRW", "CLP", "COP", "HUF", "ISK", "PYG", "TWD", "VND", "IDR"}
STATES = {"ACTIVE": CampaignState.ENABLED, "PAUSED": CampaignState.PAUSED,
          "ARCHIVED": CampaignState.ARCHIVED, "DELETED": CampaignState.ARCHIVED}
INSIGHT_FIELDS = "campaign_id,impressions,inline_link_clicks,spend,actions,action_values"
#: Readable names for common action types; anything else shows its raw type.
ACTION_NAMES = {
    "lead": "Leads (all)",
    "onsite_conversion.lead_grouped": "Leads on Facebook (instant forms)",
    "offsite_conversion.fb_pixel_lead": "Leads on website (pixel)",
    "offsite_conversion.fb_pixel_complete_registration": "Registrations on website (pixel)",
    "omni_complete_registration": "Registrations (all)",
    "app_custom_event.fb_mobile_complete_registration": "Registrations in app",
    "mobile_app_install": "App installs",
    "omni_app_install": "App installs (all)",
    "offsite_conversion.fb_pixel_purchase": "Purchases on website (pixel)",
    "omni_purchase": "Purchases (all)",
    "app_custom_event.fb_mobile_purchase": "Purchases in app",
    "link_click": "Link clicks",
    "landing_page_view": "Landing page views",
}
#: Engagement actions that are never a business result; hidden from the options.
NOT_RESULTS = {"post_engagement", "page_engagement", "post_reaction", "comment", "like", "video_view",
               "photo_view", "post", "onsite_conversion.post_save", "post_interaction_gross"}
OPTIONS_LOOKBACK_DAYS = 30


def _writes_off() -> NoReturn:
    raise ProviderNotAvailableError(
        "Changing Meta campaigns is not enabled. Reads and suggestions work; changes are made in Ads Manager "
        "by whoever manages the account."
    )


def _money(value, currency: str) -> Money:
    return Money(amount=Decimal(str(value or 0)).quantize(CENT), currency=currency)


def _budget(minor, currency: str) -> Money:
    """Meta budgets are in the currency's minor unit (cents), except zero-decimal currencies."""
    amount = Decimal(str(minor or 0))
    return Money(amount=(amount if currency in ZERO_DECIMAL else amount / 100).quantize(CENT), currency=currency)


def _sum_actions(items: list[dict] | None, chosen: set[str]) -> Decimal:
    return sum((Decimal(str(a.get("value", 0))) for a in items or [] if a.get("action_type") in chosen), Decimal(0))


def _int(value) -> int:
    return int(Decimal(str(value or 0)))


def _date_or_none(value: str | None) -> date | None:
    return datetime.fromisoformat(value.replace("+0000", "+00:00")).date() if value else None


class MetaProvider(AdProvider):
    name = Provider.META
    default_measure = "conversions"
    goal_required = True

    def __init__(
        self,
        settings: MetaSettings,
        goals=None,
        http: httpx.AsyncClient | None = None,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self.goals = goals
        self._http = http or httpx.AsyncClient(timeout=60)
        self.client = MetaClient(self._http, settings)
        self.today = today
        self._accounts: dict[str, Account] | None = None
        self._lock = asyncio.Lock()

    # Accounts --------------------------------------------------------------

    async def _load(self) -> dict[str, Account]:
        async with self._lock:
            if self._accounts is None:
                rows = await self.client.get_all("/me/adaccounts", {
                    "fields": "id,account_id,name,currency,timezone_name,account_status", "limit": 100})
                self._accounts = {
                    str(r["account_id"]): Account(
                        id=str(r["account_id"]), provider=Provider.META,
                        name=r.get("name") or f"Meta ad account {r['account_id']}",
                        currency=r.get("currency") or "USD", timezone=r.get("timezone_name"),
                        aliases=[f"act_{r['account_id']}"],
                    )
                    for r in rows if r.get("account_id") and r.get("account_status") != 101  # 101 = closed
                }
        return self._accounts

    async def _account(self, account_id: str) -> Account:
        accounts = await self._load()
        key = account_id.removeprefix("act_")
        if key in accounts:
            return accounts[key]
        raise NotFoundError(f"Unknown Meta ad account '{account_id}'. Use get_accounts to list them.")

    async def get_accounts(self) -> list[Account]:
        return sorted((await self._load()).values(), key=lambda a: a.name.lower())

    # Goals -----------------------------------------------------------------

    async def get_conversion_options(self, account_id: str) -> list[ConversionOption]:
        acct = await self._account(account_id)
        end = self.today() - timedelta(days=1)
        start = end - timedelta(days=OPTIONS_LOOKBACK_DAYS - 1)
        rows = await self.client.get_all(f"/act_{acct.id}/insights", {
            "level": "account", "fields": "actions",
            "time_range": json.dumps({"since": start.isoformat(), "until": end.isoformat()})})
        totals: dict[str, Decimal] = defaultdict(Decimal)
        for r in rows:
            for a in r.get("actions") or []:
                totals[a.get("action_type", "")] += Decimal(str(a.get("value", 0)))
        custom = {str(c["id"]): c.get("name") for c in await self.client.get_all(
            f"/act_{acct.id}/customconversions", {"fields": "id,name", "limit": 100})}
        options = []
        for action_type, total in totals.items():
            if not action_type or action_type in NOT_RESULTS:
                continue
            name = ACTION_NAMES.get(action_type)
            if name is None and action_type.startswith("offsite_conversion.custom."):
                name = custom.get(action_type.rsplit(".", 1)[-1])
            options.append(ConversionOption(id=action_type, name=name or action_type,
                                            category="custom conversion" if "custom" in action_type else None,
                                            recent_count=total))
        return sorted(options, key=lambda o: o.recent_count or 0, reverse=True)

    async def _chosen(self, acct: Account) -> set[str]:
        goal = await self.get_goal(acct.id)
        return set(goal.results) if goal else set()

    async def set_goal(self, goal):
        if not goal.results:
            raise InvalidRequestError("On Meta, name which results count: ids from list_conversion_options.")
        acct = await self._account(goal.account_id)
        return await super().set_goal(goal.model_copy(update={"account_id": acct.id}))

    # Entities --------------------------------------------------------------

    async def get_campaigns(self, account_id: str) -> list[Campaign]:
        acct = await self._account(account_id)
        rows = await self.client.get_all(f"/act_{acct.id}/campaigns", {
            "fields": "id,name,status,effective_status,objective,daily_budget,lifetime_budget,bid_strategy,"
                      "start_time,stop_time", "limit": 200})
        out = []
        for r in rows:
            effective = r.get("effective_status")
            bid = r.get("bid_strategy")
            out.append(Campaign(
                id=str(r["id"]), provider=Provider.META, account_id=acct.id, name=r.get("name", ""),
                type=CampaignType.SOCIAL, state=STATES.get(r.get("status"), CampaignState.PAUSED),
                daily_budget=_budget(r.get("daily_budget"), acct.currency),
                start_date=_date_or_none(r.get("start_time")), end_date=_date_or_none(r.get("stop_time")),
                bidding_strategy=None if bid is None else (
                    BiddingStrategy.FIXED if bid == "LOWEST_COST_WITH_BID_CAP" else BiddingStrategy.AUTOMATED),
                delivering=None if effective is None else effective == "ACTIVE",
                delivery_status=None if effective is None else effective.lower(),
            ))
        return sorted(out, key=lambda c: c.name.lower())

    async def get_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        for c in await self.get_campaigns(account_id):
            if c.id == campaign_id:
                return c
        raise NotFoundError(f"Campaign '{campaign_id}' not found.")

    # Performance -----------------------------------------------------------

    async def _insights(self, acct: Account, start: date, end: date, daily: bool) -> list[dict]:
        if start > end:
            raise InvalidRequestError("start_date must be on or before end_date.")
        return await self.client.get_all(f"/act_{acct.id}/insights", {
            "level": "campaign", "fields": INSIGHT_FIELDS, "limit": 500,
            "time_increment": 1 if daily else "all_days",
            "time_range": json.dumps({"since": start.isoformat(), "until": end.isoformat()})})

    @staticmethod
    def _counters(r: dict, chosen: set[str], currency: str) -> dict:
        return {
            "impressions": _int(r.get("impressions")),
            "clicks": _int(r.get("inline_link_clicks")),
            "spend": _money(r.get("spend"), currency),
            "orders": int(_sum_actions(r.get("actions"), chosen)),
            "sales": _money(_sum_actions(r.get("action_values"), chosen), currency),
        }

    async def get_campaign_metrics(self, account_id: str, start_date: date, end_date: date) -> list[CampaignMetrics]:
        acct = await self._account(account_id)
        chosen = await self._chosen(acct)
        by_id = {str(r.get("campaign_id")): r for r in await self._insights(acct, start_date, end_date, False)}
        return [
            CampaignMetrics(campaign_id=c.id, start_date=start_date, end_date=end_date,
                            **self._counters(by_id.get(c.id, {}), chosen, acct.currency))
            for c in await self.get_campaigns(account_id)
        ]

    async def get_daily_campaign_metrics(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[DailyCampaignMetrics]:
        acct = await self._account(account_id)
        chosen = await self._chosen(acct)
        out = [
            DailyCampaignMetrics(campaign_id=str(r.get("campaign_id")), date=date.fromisoformat(r["date_start"]),
                                 **self._counters(r, chosen, acct.currency))
            for r in await self._insights(acct, start_date, end_date, True)
            if not campaign_id or str(r.get("campaign_id")) == campaign_id
        ]
        return sorted(out, key=lambda x: (x.date, x.campaign_id))

    # Concepts Meta does not have ---------------------------------------------

    async def get_keywords(self, account_id: str, campaign_id: str | None = None) -> list[Keyword]:
        await self._account(account_id)
        return []

    async def get_negative_keywords(self, account_id: str, campaign_id: str | None = None) -> list[NegativeKeyword]:
        await self._account(account_id)
        return []

    async def get_search_terms(self, account_id, start_date, end_date, campaign_id=None) -> list[SearchTerm]:
        await self._account(account_id)
        return []

    async def get_targets(self, account_id: str, campaign_id: str | None = None) -> list[Target]:
        await self._account(account_id)
        return []

    async def get_targeting_performance(self, account_id, start_date, end_date, campaign_id=None) -> list[TargetingPerformance]:
        await self._account(account_id)
        return []

    async def get_placement_performance(self, account_id, start_date, end_date, campaign_id=None) -> list[PlacementPerformance]:
        await self._account(account_id)
        return []

    async def get_advertised_product_performance(self, account_id, start_date, end_date,
                                                 campaign_id=None) -> list[AdvertisedProductPerformance]:
        await self._account(account_id)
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
