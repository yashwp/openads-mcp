"""Amazon Ads adapter.

Every Amazon-specific detail (endpoints, profile ids, marketplaces, report
formats, Login with Amazon OAuth) lives in this package and nowhere else.

Construction validates credentials and wires the token provider and HTTP
client, so a misconfigured adapter fails at startup, not on Claude's first
question. Campaign methods are filled in once API access is approved.
"""

from datetime import date
from typing import NoReturn

import httpx

from openads.core.errors import ProviderNotAvailableError
from openads.core.models import (
    Campaign,
    CampaignMetrics,
    Keyword,
    Money,
    NegativeKeyword,
    NegativeMatchType,
    Provider,
    SearchTerm,
)
from openads.providers.amazon.auth import LwaTokenProvider
from openads.providers.amazon.client import AmazonAdsClient
from openads.providers.amazon.settings import AmazonSettings
from openads.providers.base import AdProvider


def _not_ready() -> NoReturn:
    raise ProviderNotAvailableError(
        "Amazon credentials are loaded, but campaign endpoints are a stub until Amazon Ads API "
        "access is approved. Set ADS_PROVIDER=mock to use sample data."
    )


class AmazonProvider(AdProvider):
    name = Provider.AMAZON

    def __init__(self, settings: AmazonSettings, http: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._http = http or httpx.AsyncClient(timeout=30)
        self.tokens = LwaTokenProvider(
            self._http,
            settings.client_id,
            settings.client_secret,
            settings.refresh_token,
            settings.region,
        )
        self.client = AmazonAdsClient(self._http, settings.client_id, self.tokens)

    async def get_campaigns(self, account_id: str) -> list[Campaign]:
        _not_ready()

    async def get_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        _not_ready()

    async def get_keywords(self, account_id: str, campaign_id: str | None = None) -> list[Keyword]:
        _not_ready()

    async def get_search_terms(
        self,
        account_id: str,
        start_date: date,
        end_date: date,
        campaign_id: str | None = None,
    ) -> list[SearchTerm]:
        _not_ready()

    async def get_campaign_metrics(
        self, account_id: str, start_date: date, end_date: date
    ) -> list[CampaignMetrics]:
        _not_ready()

    async def update_bid(self, account_id: str, keyword_id: str, bid: Money) -> Keyword:
        _not_ready()

    async def pause_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        _not_ready()

    async def get_negative_keywords(self, account_id: str, campaign_id: str | None = None) -> list[NegativeKeyword]:
        _not_ready()

    async def add_negative_keyword(
        self,
        account_id: str,
        campaign_id: str,
        text: str,
        match_type: NegativeMatchType,
        ad_group_id: str | None = None,
    ) -> NegativeKeyword:
        _not_ready()

    async def update_campaign_budget(self, account_id: str, campaign_id: str, daily_budget: Money) -> Campaign:
        _not_ready()
