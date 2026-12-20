"""Amazon Ads adapter, Sponsored Products.

Accounts are Amazon advertising profiles: one advertiser in one marketplace.
An account id is a profile id, or a country code such as US, UK, CA, AU when
that country has one profile. One refresh token covers every region; each
profile is routed to its region's API host.

Lists (campaigns, keywords, targets) are live calls. Performance comes from
Amazon's async reports, cached per day in the database (see reports.py).

Writes (bids, budgets, pause, negatives) go through the action layer: plan, guardrails, one-time token, audit.
Each write is read back from Amazon and compared before it is reported as done.
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from decimal import Decimal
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


#: (path, media type, key) for each v3 write endpoint.
WRITES = {
    "keywords": ("/sp/keywords", "application/vnd.spKeyword.v3+json", "keywords"),
    "targets": ("/sp/targets", "application/vnd.spTargetingClause.v3+json", "targetingClauses"),
    "campaigns": ("/sp/campaigns", "application/vnd.spCampaign.v3+json", "campaigns"),
    "negatives": ("/sp/negativeKeywords", "application/vnd.spNegativeKeyword.v3+json", "negativeKeywords"),
    "campaign_negatives": (
        "/sp/campaignNegativeKeywords", "application/vnd.spCampaignNegativeKeyword.v3+json", "campaignNegativeKeywords"),
}
#: A write is read back up to this many times, pausing a little longer each time, before it counts as not applied.
READ_BACK_TRIES = 4
READ_BACK_PAUSE = 1.0
NEGATIVE_ID_KEYS = ("campaignNegativeKeywordId", "negativeKeywordId", "keywordId")


class AmazonProvider(AdProvider):
    name = Provider.AMAZON

    def __init__(
        self,
        settings: AmazonSettings,
        store: ReportStore | None = None,
        http: httpx.AsyncClient | None = None,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.settings = settings
        self._http = http or httpx.AsyncClient(timeout=60)
        self.tokens = LwaTokenProvider(
            self._http, settings.client_id, settings.client_secret, settings.refresh_token, settings.region
        )
        self.client = AmazonAdsClient(self._http, settings.client_id, self.tokens)
        self.reports = ReportFetcher(self.client, store) if store else None
        self.today = today
        self._sleep = sleep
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

    # Writes ----------------------------------------------------------------
    # Review, guardrails and the audit log belong to the action layer. These only apply one change,
    # then read it back from Amazon so "done" means Amazon really has the new value.

    async def _write(self, account_id: str, method: str, what: str, items: list[dict]) -> list[dict]:
        """Send one v3 write. Returns Amazon's success entries; raises with Amazon's reason otherwise."""
        profile_id, region, _ = await self._account(account_id)
        path, media, key = WRITES[what]
        response = await self.client.request(method, path, region, profile_id, json={key: items},
                                             headers={"Content-Type": media, "Accept": media})
        result = response.json().get(key) or {}
        errors, success = result.get("error") or [], result.get("success") or []
        if errors or len(success) != len(items):
            raise ProviderRequestError(f"Amazon rejected the change: {self._reason(errors)}")
        return success

    @staticmethod
    def _reason(errors: list[dict]) -> str:
        for entry in errors:
            for err in entry.get("errors", []):
                value = err.get("errorValue") or {}
                detail = next((v.get("message") for v in value.values() if isinstance(v, dict) and v.get("message")), None)
                return (value.get("message") or detail or err.get("errorType") or "unknown error")[:300]
        return "no detail given"

    async def _read_back(self, what: str, wanted, fetch):
        """Read a change back until Amazon shows it, up to READ_BACK_TRIES times.

        Amazon's lists can lag a moment behind a write, so one stale read is not a failure. The write is never
        repeated: only the read is. If the value still differs, say so and send the user to the console.
        """
        for attempt in range(READ_BACK_TRIES):
            updated, got = await fetch()
            if got == wanted:
                return updated
            if attempt < READ_BACK_TRIES - 1:
                await self._sleep(READ_BACK_PAUSE * (attempt + 1))
        raise ProviderRequestError(
            f"Amazon accepted the change but the {what} still reads back as {got}, not {wanted}. "
            "It may still be applying: check it in the Amazon console before trying again.")

    async def _check_money(self, account_id: str, money: Money) -> None:
        if money.amount <= 0:
            raise InvalidRequestError("Amount must be greater than zero.")
        _, _, currency = await self._account(account_id)
        if money.currency != currency:
            raise InvalidRequestError(f"Amount currency {money.currency} does not match the account currency {currency}.")

    async def update_bid(self, account_id: str, keyword_id: str, bid: Money) -> Keyword:
        await self._check_money(account_id, bid)
        await self._one(account_id, "keywords", {"keywordIdFilter": {"include": [keyword_id]}}, f"Keyword '{keyword_id}'")
        await self._write(account_id, "PUT", "keywords", [{"keywordId": keyword_id, "bid": float(bid.amount)}])
        async def fetch():
            raw, pid, cur = await self._one(account_id, "keywords", {"keywordIdFilter": {"include": [keyword_id]}},
                                            f"Keyword '{keyword_id}'")
            k = mapping.keyword(raw, pid, cur, {})
            return k, k.bid.amount

        return await self._read_back("bid", bid.amount, fetch)

    async def update_target_bid(self, account_id: str, target_id: str, bid: Money) -> Target:
        await self._check_money(account_id, bid)
        flt = {"targetIdFilter": {"include": [target_id]}}
        await self._one(account_id, "targets", flt, f"Target '{target_id}'")
        await self._write(account_id, "PUT", "targets", [{"targetId": target_id, "bid": float(bid.amount)}])
        async def fetch():
            raw, pid, cur = await self._one(account_id, "targets", flt, f"Target '{target_id}'")
            t = mapping.target(raw, pid, cur, {})
            if t is None:
                raise NotFoundError(f"Target '{target_id}' not found in '{account_id}'.")
            return t, t.bid.amount

        return await self._read_back("bid", bid.amount, fetch)

    async def _one(self, account_id: str, what: str, flt: dict, label: str) -> tuple[dict, str, str]:
        raw, pid, cur = await self._list(account_id, what, {**LIVE_STATES, **flt})
        if not raw:
            raise NotFoundError(f"{label} not found in '{account_id}'.")
        return raw[0], pid, cur

    async def _campaign_one(self, account_id: str, campaign_id: str) -> Campaign:
        raw, pid, cur = await self._one(account_id, "campaigns", {**self._campaign_filter(campaign_id),
                                                                   "includeExtendedDataFields": True},
                                        f"Campaign '{campaign_id}'")
        return mapping.campaign(raw, pid, cur)

    async def pause_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        await self._campaign_one(account_id, campaign_id)
        await self._write(account_id, "PUT", "campaigns", [{"campaignId": campaign_id, "state": "PAUSED"}])
        async def fetch():
            c = await self._campaign_one(account_id, campaign_id)
            return c, c.state.value

        return await self._read_back("state", "paused", fetch)

    async def add_negative_keyword(
        self,
        account_id: str,
        campaign_id: str,
        text: str,
        match_type: NegativeMatchType,
        ad_group_id: str | None = None,
    ) -> NegativeKeyword:
        text = text.strip()
        if not text:
            raise InvalidRequestError("Negative keyword text is empty.")
        await self._campaign_one(account_id, campaign_id)
        item = {"campaignId": campaign_id, "keywordText": text, "matchType": match_type.value.upper(),
                "state": "ENABLED"}
        if ad_group_id:
            item["adGroupId"] = ad_group_id
        success = await self._write(account_id, "POST", "negatives" if ad_group_id else "campaign_negatives", [item])
        entry = success[0]
        created = next((str(entry[k]) for k in NEGATIVE_ID_KEYS if entry.get(k)), "unknown")
        profile_id, _, _ = await self._account(account_id)
        return NegativeKeyword(id=created, provider=Provider.AMAZON, account_id=profile_id, campaign_id=campaign_id,
                               ad_group_id=ad_group_id, text=text, match_type=match_type)

    async def update_campaign_budget(self, account_id: str, campaign_id: str, daily_budget: Money) -> Campaign:
        await self._check_money(account_id, daily_budget)
        await self._campaign_one(account_id, campaign_id)
        await self._write(account_id, "PUT", "campaigns", [
            {"campaignId": campaign_id, "budget": {"budgetType": "DAILY", "budget": float(daily_budget.amount)}}])
        async def fetch():
            c = await self._campaign_one(account_id, campaign_id)
            return c, c.daily_budget.amount

        return await self._read_back("daily budget", daily_budget.amount, fetch)
