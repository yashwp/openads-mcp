"""Amazon Ads adapter. Stub until API access is approved.

Every Amazon-specific detail (endpoints, profile ids, marketplaces, report
formats, Login with Amazon OAuth) lives in this package and nowhere else.
Milestone 4 adds settings and the OAuth refresh-token flow; the methods are
filled in once credentials exist.
"""

from datetime import date
from typing import NoReturn

from openads.core.errors import ProviderNotAvailableError
from openads.core.models import Campaign, Keyword, Money, Provider, SearchTerm
from openads.providers.base import AdProvider


def _not_ready() -> NoReturn:
    raise ProviderNotAvailableError(
        "The Amazon Ads adapter is a stub until Amazon Ads API access is approved. "
        "Set ADS_PROVIDER=mock to use sample data."
    )


class AmazonProvider(AdProvider):
    name = Provider.AMAZON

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

    async def update_bid(self, account_id: str, keyword_id: str, bid: Money) -> Keyword:
        _not_ready()

    async def pause_campaign(self, account_id: str, campaign_id: str) -> Campaign:
        _not_ready()
