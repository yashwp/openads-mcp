"""Thin HTTP client for the Meta Graph API: token header, appsecret_proof, cursor paging, error mapping."""

import hashlib
import hmac

import httpx

from openads.core.errors import AuthenticationError, ProviderRequestError
from openads.providers.meta.settings import MetaSettings

GRAPH_URL = "https://graph.facebook.com"
#: Graph error codes meaning "slow down".
RATE_LIMIT_CODES = {4, 17, 32, 613, *range(80000, 80015)}
#: Graph error codes meaning "this token cannot do that".
PERMISSION_CODES = {10, 200, 294}
#: Most pages Meta is asked for in one listing; a guard against endless paging.
MAX_PAGES = 200


class MetaClient:
    def __init__(self, http: httpx.AsyncClient, settings: MetaSettings) -> None:
        self._http = http
        self._base = f"{GRAPH_URL}/{settings.api_version}"
        self._token = settings.access_token
        self._proof = (
            hmac.new(settings.app_secret.get_secret_value().encode(), self._token.get_secret_value().encode(),
                     hashlib.sha256).hexdigest()
            if settings.app_secret else None
        )

    async def _get(self, url: str, params: dict | None = None) -> dict:
        params = dict(params or {})
        if self._proof and "appsecret_proof=" not in url:
            params["appsecret_proof"] = self._proof
        headers = {"Authorization": f"Bearer {self._token.get_secret_value()}"}
        try:
            response = await self._http.get(url, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderRequestError(f"Could not reach the Meta API ({type(exc).__name__}).") from None
        if response.status_code == 200:
            return response.json()
        try:
            err = response.json().get("error", {})
        except ValueError:
            err = {}
        code, message = err.get("code"), err.get("message") or f"HTTP {response.status_code}"
        if code == 190 or response.status_code == 401:
            raise AuthenticationError(f"Meta rejected the access token: {message}. Generate a new system user "
                                      "token and update META_ADS_ACCESS_TOKEN.")
        if code in RATE_LIMIT_CODES:
            raise ProviderRequestError(f"Meta rate limit reached: {message}. Try again later.")
        if code in PERMISSION_CODES:
            raise ProviderRequestError(f"Meta denied access: {message}. The system user needs ads_read and the "
                                       "ad account assigned to it.")
        raise ProviderRequestError(f"Meta request failed (code {code}): {message}")

    async def get_all(self, path: str, params: dict | None = None) -> list[dict]:
        """Every item of a listing, following paging.next."""
        items: list[dict] = []
        body = await self._get(f"{self._base}{path}", params)
        for _ in range(MAX_PAGES):
            items.extend(body.get("data", []))
            nxt = body.get("paging", {}).get("next")
            if not nxt:
                return items
            body = await self._get(nxt)  # next already carries every parameter
        return items
