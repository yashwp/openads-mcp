"""Thin HTTP client for the Amazon Ads API: auth headers, regional hosts, error mapping.

Campaign, keyword and report calls are added on top of request() once API
access is approved. list_profiles() exists now so credentials can be
checked end to end on day one.
"""

import httpx
from pydantic import BaseModel, ConfigDict, Field

from openads.core.errors import AuthenticationError, ProviderRequestError
from openads.providers.amazon.auth import LwaTokenProvider
from openads.providers.amazon.endpoints import (
    API_URLS,
    HEADER_CLIENT_ID,
    HEADER_SCOPE,
    PROFILES_PATH,
    Region,
)


class AccountInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str | None = None  # seller, vendor or agency
    name: str | None = None
    id: str | None = None


class AmazonProfile(BaseModel):
    """One advertising profile: an advertiser in one marketplace. Becomes an OpenAds account id."""

    # Amazon sends profileId as a number; OpenAds account ids are strings.
    model_config = ConfigDict(extra="ignore", populate_by_name=True, coerce_numbers_to_str=True)

    profile_id: str = Field(alias="profileId")
    country_code: str | None = Field(default=None, alias="countryCode")
    currency_code: str | None = Field(default=None, alias="currencyCode")
    timezone: str | None = None
    account_info: AccountInfo = Field(default_factory=AccountInfo, alias="accountInfo")


class AmazonAdsClient:
    def __init__(self, http: httpx.AsyncClient, client_id: str, tokens: LwaTokenProvider) -> None:
        self._http = http
        self._client_id = client_id
        self._tokens = tokens

    async def request(
        self,
        method: str,
        path: str,
        region: Region,
        profile_id: str | None = None,
        **kwargs,
    ) -> httpx.Response:
        """Send an authenticated request. Raises typed errors instead of returning failures."""
        headers = {
            HEADER_CLIENT_ID: self._client_id,
            "Authorization": f"Bearer {await self._tokens.access_token()}",
            **kwargs.pop("headers", {}),
        }
        if profile_id:
            headers[HEADER_SCOPE] = profile_id
        try:
            response = await self._http.request(method, API_URLS[region] + path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise ProviderRequestError(f"Could not reach Amazon Ads API ({type(exc).__name__}).") from None
        if response.status_code in (401, 403):
            raise AuthenticationError(
                f"Amazon Ads API refused access (HTTP {response.status_code}). "
                "Check that API access is approved for this app and the profile belongs to the authorised user."
            )
        if response.status_code >= 400:
            raise ProviderRequestError(f"Amazon Ads API error HTTP {response.status_code} on {method} {path}.")
        return response

    async def list_profiles(self, region: Region) -> list[AmazonProfile]:
        response = await self.request("GET", PROFILES_PATH, region)
        return [AmazonProfile.model_validate(p) for p in response.json()]
