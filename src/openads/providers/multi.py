"""Several ad platforms behind one AdProvider, so tools never change when a platform is added.

Account ids carry their platform: "amazon:1234567890", "google:123-456-7890".
Short forms still work when they are unambiguous:

| Asked for      | Resolves to                                                  |
|----------------|--------------------------------------------------------------|
| amazon:US      | the Amazon account with alias US                             |
| US             | the only account (any platform) with id or alias US          |
| (nothing)      | the only visible account; an error listing them if several   |

ALLOWED_ACCOUNTS hides every other account: it is absent from get_accounts and
asking for it by id answers "not found", exactly like an account that does not exist.

A platform with app credentials but no login yet is "pending": its accounts are
absent and asking for one says how to connect it.
"""

import asyncio
import time
from collections.abc import Callable
from datetime import date

from pydantic import BaseModel

from openads.core.errors import InvalidRequestError, NotFoundError, OpenAdsError, ProviderNotAvailableError
from openads.core.models import (
    Account,
    AccountGoal,
    ConversionOption,
    Measure,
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
from openads.providers.base import AdProvider

SEP = ":"
#: Account lists are re-read from the platforms after this many seconds.
ACCOUNTS_TTL_SECONDS = 600


def public_id(provider: Provider, raw_id: str) -> str:
    return f"{provider.value}{SEP}{raw_id}"


def split_id(account_id: str) -> tuple[Provider | None, str]:
    """("amazon:US") -> (Provider.AMAZON, "US"). No known prefix -> (None, account_id)."""
    head, sep, rest = account_id.partition(SEP)
    if sep and head.lower() in {p.value for p in Provider}:
        return Provider(head.lower()), rest
    return None, account_id


def _tag[T](items: T, account_id: str) -> T:
    """Rewrite account_id on returned models (or lists of them) to the platform-prefixed id."""
    if isinstance(items, list):
        return [_tag(i, account_id) for i in items]  # type: ignore[return-value]
    if isinstance(items, BaseModel) and "account_id" in type(items).model_fields:
        return items.model_copy(update={"account_id": account_id})
    return items


class MultiProvider(AdProvider):
    #: Not used for routing; provider_name() answers per account.
    name = Provider.MOCK

    def __init__(
        self,
        adapters: dict[Provider, AdProvider],
        pending: dict[Provider, str] | None = None,
        allowed: list[str] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.adapters = dict(adapters)
        #: Platform -> message saying how to connect it.
        self.pending = dict(pending or {})
        self._allowed = {a.strip().lower() for a in (allowed or []) if a.strip()}
        self._clock = clock
        #: Platform -> why its accounts could not be listed on the last try (bad token, no access).
        self.failures: dict[Provider, str] = {}
        self._accounts: list[tuple[Provider, Account]] | None = None
        self._loaded_at = 0.0

    def add(self, adapter: AdProvider) -> None:
        """Plug in a platform after its in-chat login."""
        self.adapters[adapter.name] = adapter
        self.pending.pop(adapter.name, None)
        self._accounts = None

    # Accounts --------------------------------------------------------------

    @staticmethod
    def _public(provider: Provider, a: Account) -> Account:
        aliases = [a.id, *a.aliases, *(public_id(provider, x) for x in a.aliases)]
        return a.model_copy(update={"id": public_id(provider, a.id), "provider": provider,
                                    "aliases": list(dict.fromkeys(aliases))})

    def _visible(self, public: Account) -> bool:
        if not self._allowed:
            return True
        keys = {public.id, public.name, *public.aliases}
        return any(k.lower() in self._allowed for k in keys)

    async def _all(self) -> list[tuple[Provider, Account]]:
        """(platform, public account) for every visible account, cached for a few minutes."""
        if self._accounts is None or self._clock() - self._loaded_at > ACCOUNTS_TTL_SECONDS:
            platforms = list(self.adapters)
            # One platform failing (expired token, no API access) must not hide the others.
            lists = await asyncio.gather(*(self.adapters[p].get_accounts() for p in platforms),
                                         return_exceptions=True)
            self.failures = {}
            found = []
            for p, result in zip(platforms, lists):
                if isinstance(result, OpenAdsError):
                    self.failures[p] = f"{p.value.title()}: {result}"
                elif isinstance(result, BaseException):
                    raise result
                else:
                    found += [(p, self._public(p, a)) for a in result]
            self._accounts = [(p, a) for p, a in found if self._visible(a)]
            # Retry a failing platform on the next call instead of caching the failure.
            self._loaded_at = float("-inf") if self.failures else self._clock()
        return self._accounts

    async def get_accounts(self) -> list[Account]:
        return [a for _, a in await self._all()]

    async def _resolve(self, account_id: str | None) -> tuple[Provider, Account]:
        visible = await self._all()
        if not account_id:
            if len(visible) == 1:
                return visible[0]
            if not visible:
                raise NotFoundError(self._nothing_connected())
            names = ", ".join(a.id for _, a in visible)
            raise InvalidRequestError(f"Several accounts; name one with account_id: {names}.")

        platform, rest = split_id(account_id)
        if platform is not None and platform not in self.adapters:
            if platform in self.pending:
                raise ProviderNotAvailableError(self.pending[platform])
            raise NotFoundError(f"No {platform.value} login is set up. Accounts: use get_accounts.")
        if platform is None and len(self.adapters) == 1:
            platform = next(iter(self.adapters))

        key = rest.lower() if platform else account_id.lower()
        matches = [
            (p, a) for p, a in visible
            if (platform is None or p == platform)
            and (a.id.lower() == account_id.lower() or key in (x.lower() for x in a.aliases))
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            names = ", ".join(a.id for _, a in matches)
            raise InvalidRequestError(f"'{account_id}' matches several accounts: {names}. Use the full id.")
        raise NotFoundError(f"Unknown account '{account_id}'. Use get_accounts to list them.")

    def problems(self) -> list[str]:
        """Platforms set up but unusable right now: not logged in, or failing. For the daily brief."""
        return [*self.pending.values(), *self.failures.values()]

    def _nothing_connected(self) -> str:
        if self.pending or self.failures:
            return " ".join(self.problems())
        return "No ad platform is set up. Add credentials for one (see the README) and restart Claude."

    async def _route(self, account_id: str | None) -> tuple[AdProvider, str, str]:
        """(adapter, the adapter's own account id, the public id)."""
        platform, account = await self._resolve(account_id)
        _, raw = split_id(account.id)
        return self.adapters[platform], raw, account.id

    async def provider_name(self, account_id: str) -> Provider:
        return (await self._resolve(account_id))[0]

    # Goals -----------------------------------------------------------------

    async def goal_defaults(self, account_id: str) -> tuple[Measure, bool]:
        a, raw, _ = await self._route(account_id)
        return await a.goal_defaults(raw)

    async def get_conversion_options(self, account_id: str) -> list[ConversionOption]:
        a, raw, _ = await self._route(account_id)
        return await a.get_conversion_options(raw)

    async def get_goal(self, account_id: str) -> AccountGoal | None:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_goal(raw), pub)

    async def set_goal(self, goal: AccountGoal) -> AccountGoal:
        a, raw, pub = await self._route(goal.account_id)
        stored = await a.set_goal(goal.model_copy(update={"account_id": raw, "provider": a.name}))
        return _tag(stored, pub)

    # Delegation ------------------------------------------------------------
    # Each call: find the platform, call it with its own id, label results with the public id.

    async def get_campaigns(self, account_id: str) -> list[Campaign]:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_campaigns(raw), pub)

    async def get_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_campaign(raw, campaign_id), pub)

    async def get_keywords(self, account_id: str, campaign_id: str | None = None) -> list[Keyword]:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_keywords(raw, campaign_id), pub)

    async def get_search_terms(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[SearchTerm]:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_search_terms(raw, start_date, end_date, campaign_id), pub)

    async def get_campaign_metrics(self, account_id: str, start_date: date, end_date: date) -> list[CampaignMetrics]:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_campaign_metrics(raw, start_date, end_date), pub)

    async def get_negative_keywords(self, account_id: str, campaign_id: str | None = None) -> list[NegativeKeyword]:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_negative_keywords(raw, campaign_id), pub)

    async def get_targets(self, account_id: str, campaign_id: str | None = None) -> list[Target]:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_targets(raw, campaign_id), pub)

    async def get_daily_campaign_metrics(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[DailyCampaignMetrics]:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_daily_campaign_metrics(raw, start_date, end_date, campaign_id), pub)

    async def get_targeting_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[TargetingPerformance]:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_targeting_performance(raw, start_date, end_date, campaign_id), pub)

    async def get_placement_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[PlacementPerformance]:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_placement_performance(raw, start_date, end_date, campaign_id), pub)

    async def get_advertised_product_performance(
        self, account_id: str, start_date: date, end_date: date, campaign_id: str | None = None
    ) -> list[AdvertisedProductPerformance]:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.get_advertised_product_performance(raw, start_date, end_date, campaign_id), pub)

    async def refresh_reports(self, account_id: str, start_date: date, end_date: date) -> list[str]:
        a, raw, _ = await self._route(account_id)
        return await a.refresh_reports(raw, start_date, end_date)

    async def update_bid(self, account_id: str, keyword_id: str, bid: Money) -> Keyword:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.update_bid(raw, keyword_id, bid), pub)

    async def update_target_bid(self, account_id: str, target_id: str, bid: Money) -> Target:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.update_target_bid(raw, target_id, bid), pub)

    async def pause_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.pause_campaign(raw, campaign_id), pub)

    async def add_negative_keyword(
        self,
        account_id: str,
        campaign_id: str,
        text: str,
        match_type: NegativeMatchType,
        ad_group_id: str | None = None,
    ) -> NegativeKeyword:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.add_negative_keyword(raw, campaign_id, text, match_type, ad_group_id), pub)

    async def update_campaign_budget(self, account_id: str, campaign_id: str, daily_budget: Money) -> Campaign:
        a, raw, pub = await self._route(account_id)
        return _tag(await a.update_campaign_budget(raw, campaign_id, daily_budget), pub)
