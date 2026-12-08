"""Thin HTTP client for the Google Ads API (REST): auth headers, GAQL search with paging, error mapping."""

import httpx

from openads.core.errors import AuthenticationError, ProviderRequestError
from openads.providers.google.auth import GoogleTokenProvider

BASE_URL = "https://googleads.googleapis.com"


def _failure_message(response: httpx.Response) -> str:
    """The most useful message in a Google error body, never the request."""
    try:
        error = response.json()
        error = error[0] if isinstance(error, list) else error
        error = error.get("error", {})
    except (ValueError, AttributeError, IndexError):
        return f"HTTP {response.status_code}"
    for detail in error.get("details", []):
        for e in detail.get("errors", []):
            if e.get("message"):
                code = next(iter(e.get("errorCode", {}).values()), "")
                return f"{e['message']} ({code})" if code else e["message"]
    return error.get("message") or error.get("status") or f"HTTP {response.status_code}"


class GoogleAdsClient:
    def __init__(self, http: httpx.AsyncClient, tokens: GoogleTokenProvider, api_version: str) -> None:
        self._http = http
        self._tokens = tokens
        self._base = f"{BASE_URL}/{api_version}"

    async def _request(self, method: str, path: str, login_customer_id: str | None = None, **kwargs) -> dict:
        headers = {"Authorization": f"Bearer {await self._tokens.access_token()}"}
        if login_customer_id:
            headers["login-customer-id"] = login_customer_id
        try:
            response = await self._http.request(method, f"{self._base}{path}", headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise ProviderRequestError(f"Could not reach the Google Ads API ({type(exc).__name__}).") from None
        if response.status_code == 200:
            return response.json()
        message = _failure_message(response)
        if response.status_code == 401:
            raise AuthenticationError(f"Google Ads rejected the login: {message}. Connect Google again.")
        if response.status_code == 403:
            raise ProviderRequestError(
                f"Google Ads denied access: {message}. Check that the Google Cloud project has Explorer "
                "access or higher, and that the connected Google login can see this account."
            )
        if response.status_code == 429:
            raise ProviderRequestError(f"Google Ads rate limit reached: {message}. Try again later.")
        raise ProviderRequestError(f"Google Ads request failed (HTTP {response.status_code}): {message}")

    async def list_accessible_customers(self) -> list[str]:
        """Customer ids the login can reach directly (not through a manager)."""
        body = await self._request("GET", "/customers:listAccessibleCustomers")
        return [name.split("/")[-1] for name in body.get("resourceNames", [])]

    async def search(self, customer_id: str, query: str, login_customer_id: str | None = None) -> list[dict]:
        """Run a GAQL query and return every row. Pages are fixed at 10,000 rows; extra pages are free."""
        rows: list[dict] = []
        body: dict = {"query": query}
        while True:
            page = await self._request("POST", f"/customers/{customer_id}/googleAds:search",
                                       login_customer_id=login_customer_id, json=body)
            rows.extend(page.get("results", []))
            token = page.get("nextPageToken")
            if not token:
                return rows
            body = {"query": query, "pageToken": token}
