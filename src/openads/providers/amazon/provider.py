"""Amazon Ads adapter, Sponsored Products.

Accounts are Amazon advertising profiles: one advertiser in one marketplace.
An account id is a profile id, or a country code such as US, UK, CA, AU when
that country has one profile. One refresh token covers every region; each
profile is routed to its region's API host.

Lists (campaigns, keywords, targets) are live calls. Performance comes from
Amazon's async reports, cached per day in the database (see reports.py).

Writes are not enabled for Amazon yet: Phase 2 actions run against mock only.
"""

import asyncio
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import NoReturn

import httpx

from openads.core.errors import (
    AuthenticationError,
    InvalidRequestError,
    NotFoundError,
    ProviderNotAvailableError,
    ProviderRequestError,
)
from openads.core.models import (
    Account,
    AdvertisedProductPerformance,
    Campaign,
    CampaignMetrics,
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
from openads.data.repositories.reports import ReportStore
from openads.providers.amazon import mapping
from openads.providers.amazon.auth import LwaTokenProvider
from openads.providers.amazon.client import AmazonAdsClient, AmazonProfile
from openads.providers.amazon.endpoints import Region
from openads.providers.amazon.reports import ReportFetcher
from openads.providers.amazon.settings import AmazonSettings
from openads.providers.base import AdProvider

#: (path, media type, response key) for each v3 list endpoint.
LISTS = {
    "campaigns": ("/sp/campaigns/list", "application/vnd.spCampaign.v3+json", "campaigns"),
    "ad_groups": ("/sp/adGroups/list", "application/vnd.spAdGroup.v3+json", "adGroups"),
    "keywords": ("/sp/keywords/list", "application/vnd.spKeyword.v3+json", "keywords"),
    "targets": ("/sp/targets/list", "application/vnd.spTargetingClause.v3+json", "targetingClauses"),
    "negatives": ("/sp/negativeKeywords/list", "application/vnd.spNegativeKeyword.v3+json", "negativeKeywords"),
    "campaign_negatives": (
        "/sp/campaignNegativeKeywords/list",
        "application/vnd.spCampaignNegativeKeyword.v3+json",
        "campaignNegativeKeywords",
    ),
}
LIVE_STATES = {"stateFilter": {"include": ["ENABLED", "PAUSED"]}}
COUNTRY_ALIASES = {"GB": "UK"}


def _writes_off() -> NoReturn:
    raise ProviderNotAvailableError(
        "Changing Amazon campaigns is not enabled in this version. Reads work; use plan_actions to review "
        "changes, then apply them in the Amazon Ads console."
    )


class AmazonProvider(AdProvider):
    name = Provider.AMAZON

    def __init__(
        self,
        settings: AmazonSettings,
        store: ReportStore | None = None,
        http: httpx.AsyncClient | None = None,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self.settings = settings
        self._http = http or httpx.AsyncClient(timeout=60)
        self.tokens = LwaTokenProvider(
            self._http, settings.client_id, settings.client_secret, settings.refresh_token, settings.region
        )
        self.client = AmazonAdsClient(self._http, settings.client_id, self.tokens)
        self.reports = ReportFetcher(self.client, store) if store else None
        self.today = today
        self._profiles: dict[str, tuple[AmazonProfile, Region]] | None = None
        self._lock = asyncio.Lock()

    # Accounts --------------------------------------------------------------

    async def _load_profiles(self) -> dict[str, tuple[AmazonProfile, Region]]:
        async with self._lock:  # one discovery even if several tools start at once
            if self._profiles is None:
                found: dict[str, tuple[AmazonProfile, Region]] = {}
                for region in Region:
                    try:
                        for p in await self.client.list_profiles(region):
                            found[p.profile_id] = (p, region)
                    except AuthenticationError:
                        raise
                    except ProviderRequestError:
                        continue  # a region the user has no profiles in can fail; others still work
                self._profiles = found
        return self._profiles

    async def _account(self, account_id: str) -> tuple[str, Region, str]:
        """Resolve a profile id or country code to (profile_id, region, currency)."""
        profiles = await self._load_profiles()
        if account_id in profiles:
            p, region = profiles[account_id]
            return p.profile_id, region, p.currency_code or "USD"
        code = account_id.strip().upper()
        code = COUNTRY_ALIASES.get(code, code)
        matches = [(p, r) for p, r in profiles.values() if (p.country_code or "").upper() == code]
        if len(matches) == 1:
            p, region = matches[0]
            return p.profile_id, region, p.currency_code or "USD"
        if len(matches) > 1:
            ids = ", ".join(p.profile_id for p, _ in matches)
            raise InvalidRequestError(f"Several profiles in {code}: {ids}. Use the profile id.")
        known = ", ".join(sorted({(p.country_code or "?") for p, _ in profiles.values()}))
        raise NotFoundError(f"Unknown account '{account_id}'. Use a profile id or one of: {known}.")

    async def get_accounts(self) -> list[Account]:
        profiles = await self._load_profiles()
        return [
            Account(
                id=p.profile_id,
                provider=Provider.AMAZON,
                name=f"{p.account_info.name or 'Amazon'} ({p.country_code})",
                country_code=p.country_code,
                currency=p.currency_code or "USD",
                timezone=p.timezone,
                aliases=[p.country_code] if p.country_code else [],
            )
            for p, _ in sorted(profiles.values(), key=lambda pr: (pr[1].value, pr[0].country_code or ""))
        ]

    async def _list(self, account_id: str, what: str, body: dict | None = None) -> tuple[list[dict], str, str]:
        profile_id, region, currency = await self._account(account_id)
        path, media, key = LISTS[what]
        return await self.client.list_all(region, profile_id, path, media, key, body), profile_id, currency

    @staticmethod
    def _campaign_filter(campaign_id: str | None) -> dict:
        return {"campaignIdFilter": {"include": [campaign_id]}} if campaign_id else {}

    # Entities --------------------------------------------------------------

    async def get_campaigns(self, account_id: str) -> list[Campaign]:
        raw, pid, cur = await self._list(account_id, "campaigns", {**LIVE_STATES, "includeExtendedDataFields": True})
        return [mapping.campaign(c, pid, cur) for c in raw]

    async def get_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        for c in await self.get_campaigns(account_id):
            if c.id == campaign_id:
                return c
        raise NotFoundError(f"Campaign '{campaign_id}' not found in '{account_id}'.")

    async def _default_bids(self, account_id: str, campaign_id: str | None) -> dict[str, Decimal]:
        raw, _, _ = await self._list(account_id, "ad_groups", self._campaign_filter(campaign_id))
        return {str(a["adGroupId"]): mapping.dec(a.get("defaultBid")) for a in raw}

    async def get_keywords(self, account_id: str, campaign_id: str | None = None) -> list[Keyword]:
        raw, pid, cur = await self._list(account_id, "keywords", {**LIVE_STATES, **self._campaign_filter(campaign_id)})
        bids = await self._default_bids(account_id, campaign_id) if any(k.get("bid") is None for k in raw) else {}
        return [mapping.keyword(k, pid, cur, bids) for k in raw]

    async def get_targets(self, account_id: str, campaign_id: str | None = None) -> list[Target]:
        raw, pid, cur = await self._list(account_id, "targets", {**LIVE_STATES, **self._campaign_filter(campaign_id)})
        bids = await self._default_bids(account_id, campaign_id) if any(t.get("bid") is None for t in raw) else {}
        return [t for t in (mapping.target(r, pid, cur, bids) for r in raw) if t]

    async def get_negative_keywords(self, account_id: str, campaign_id: str | None = None) -> list[NegativeKeyword]:
        body = self._campaign_filter(campaign_id)
        group_level, pid, _ = await self._list(account_id, "negatives", body)
        campaign_level, _, _ = await self._list(account_id, "campaign_negatives", body)
        found = [mapping.negative(n, pid, campaign_level=False) for n in group_level]
        found += [mapping.negative(n, pid, campaign_level=True) for n in campaign_level]
        return [n for n in found if n]

    # Reports ---------------------------------------------------------------

    async def _rows(self, account_id: str, kind: str, start: date, end: date) -> tuple[list[dict], str, str]:
        if self.reports is None:
            raise ProviderNotAvailableError("Amazon reports need a database; start the adapter through the server.")
        profile_id, region, currency = await self._account(account_id)
        rows = await self.reports.rows(region, profile_id, profile_id, kind, start, end, self.today())
        return rows, profile_id, currency

    async def get_campaign_metrics(self, account_id: str, start_date: date, end_date: date) -> list[CampaignMetrics]:
        rows, _, cur = await self._rows(account_id, "campaign_daily", start_date, end_date)
        ids = [c.id for c in await self.get_campaigns(account_id)]
        return mapping.campaign_metrics(rows, ids, cur, start_date, end_date)

    async def get_daily_campaign_metrics(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[DailyCampaignMetrics]:
        rows, _, cur = await self._rows(account_id, "campaign_daily", start_date, end_date)
        found = mapping.daily_campaign_metrics(rows, cur)
        return [m for m in found if not campaign_id or m.campaign_id == campaign_id]

    async def get_search_terms(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[SearchTerm]:
        rows, pid, cur = await self._rows(account_id, "search_terms_daily", start_date, end_date)
        found = mapping.search_terms(rows, pid, cur, start_date, end_date)
        return [t for t in found if not campaign_id or t.campaign_id == campaign_id]

    async def get_targeting_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[TargetingPerformance]:
        rows, _, cur = await self._rows(account_id, "targeting_daily", start_date, end_date)
        found = [t for t in mapping.targeting_performance(rows, cur, start_date, end_date)
                 if not campaign_id or t.campaign_id == campaign_id]
        if any(t.bid is None for t in found):
            # Amazon leaves keywordBid empty for targets on their ad group's default bid.
            # The live lists already resolve that default, so take the current bid from there.
            current = {t.id: t.bid for t in await self.get_targets(account_id, campaign_id)}
            current |= {k.id: k.bid for k in await self.get_keywords(account_id, campaign_id)}
            found = [t if t.bid is not None else t.model_copy(update={"bid": current.get(t.target_id)}) for t in found]
        return found

    async def get_placement_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[PlacementPerformance]:
        rows, _, cur = await self._rows(account_id, "placement_daily", start_date, end_date)
        found = mapping.placement_performance(rows, cur, start_date, end_date)
        return [p for p in found if not campaign_id or p.campaign_id == campaign_id]

    async def get_advertised_product_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[AdvertisedProductPerformance]:
        rows, _, cur = await self._rows(account_id, "advertised_product_daily", start_date, end_date)
        found = mapping.advertised_products(rows, cur, start_date, end_date)
        return [p for p in found if not campaign_id or p.campaign_id == campaign_id]

    async def refresh_reports(self, account_id: str, start_date: date, end_date: date) -> list[str]:
        """Start fresh jobs for every report kind over the range, replacing cached days when done."""
        if self.reports is None:
            raise ProviderNotAvailableError("Amazon reports need a database.")
        from openads.data.repositories.reports import days
        from openads.providers.amazon.reports import SPECS

        profile_id, region, _ = await self._account(account_id)
        self.reports.validate(start_date, end_date, self.today())
        started = []
        for kind in SPECS:
            for first, last in await self.reports.request_missing(
                region, profile_id, profile_id, kind, days(start_date, end_date), force=True
            ):
                started.append(f"{kind} {first} to {last}")
        return started

    # Writes ----------------------------------------------------------------

    async def update_bid(self, account_id: str, keyword_id: str, bid: Money) -> Keyword:
        _writes_off()

    async def pause_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        _writes_off()

    async def add_negative_keyword(
        self,
        account_id: str,
        campaign_id: str,
        text: str,
        match_type: NegativeMatchType,
        ad_group_id: str | None = None,
    ) -> NegativeKeyword:
        _writes_off()

    async def update_campaign_budget(self, account_id: str, campaign_id: str, daily_budget: Money) -> Campaign:
        _writes_off()
