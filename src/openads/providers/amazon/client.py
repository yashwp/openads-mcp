"""Thin HTTP client for the Amazon Ads API: auth headers, regional hosts, paging, reports, error mapping."""

import gzip
import json
import re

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
        allow: tuple[int, ...] = (),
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
        if response.status_code >= 400 and response.status_code not in allow:
            # Amazon's error body names the bad field; it never contains our credentials.
            raise ProviderRequestError(
                f"Amazon Ads API error HTTP {response.status_code} on {method} {path}: {response.text[:300]}"
            )
        return response

    async def list_profiles(self, region: Region) -> list[AmazonProfile]:
        response = await self.request("GET", PROFILES_PATH, region)
        return [AmazonProfile.model_validate(p) for p in response.json()]

    async def list_all(
        self, region: Region, profile_id: str, path: str, media: str, key: str, body: dict | None = None
    ) -> list[dict]:
        """POST a v3 list endpoint and follow nextToken until every page is read."""
        items: list[dict] = []
        token = None
        while True:
            payload = {"maxResults": 500, **(body or {})}
            if token:
                payload["nextToken"] = token
            response = await self.request(
                "POST", path, region, profile_id, json=payload, headers={"Content-Type": media, "Accept": media}
            )
            data = response.json()
            items += data.get(key, [])
            token = data.get("nextToken")
            if not token:
                return items

    async def create_report(self, region: Region, profile_id: str, body: dict) -> str:
        """Start an async report job. Returns its id, reusing Amazon's id if an identical job already runs."""
        media = "application/vnd.createasyncreportrequest.v3+json"
        response = await self.request(
            "POST", "/reporting/reports", region, profile_id, json=body,
            headers={"Content-Type": media, "Accept": media}, allow=(425,),
        )
        if response.status_code == 425:
            found = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", response.text)
            if not found:
                raise ProviderRequestError(f"Amazon reported a duplicate report without its id: {response.text[:300]}")
            return found.group(1)
        return response.json()["reportId"]

    async def get_report(self, region: Region, profile_id: str, report_id: str) -> dict:
        return (await self.request("GET", f"/reporting/reports/{report_id}", region, profile_id)).json()

    async def download_report(self, url: str) -> list[dict]:
        """Fetch a finished report. The URL is pre-signed: sending our auth headers to it would leak them."""
        try:
            response = await self._http.get(url)
        except httpx.HTTPError as exc:
            raise ProviderRequestError(f"Could not download Amazon report ({type(exc).__name__}).") from None
        if response.status_code >= 400:
            raise ProviderRequestError(f"Amazon report download failed with HTTP {response.status_code}.")
        return json.loads(gzip.decompress(response.content))
