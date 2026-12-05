"""Login with Amazon (LWA): consent URL, code exchange, and cached access tokens.

Flow:
    1. Once: user opens authorization_url(), approves, Amazon redirects with ?code=...
    2. Once: exchange_code() swaps the code (valid 5 minutes) for a long-lived refresh token.
    3. Every hour: LwaTokenProvider swaps the refresh token for a 1-hour access token.
"""

import asyncio
import time
from collections.abc import Callable
from urllib.parse import urlencode

import httpx
from pydantic import SecretStr

from openads.core.errors import AuthenticationError
from openads.providers.amazon.endpoints import AUTH_URLS, SCOPE, TOKEN_URLS, Region

#: Refresh this many seconds before expiry, so a token never dies mid-request.
EXPIRY_MARGIN_SECONDS = 60


def authorization_url(client_id: str, redirect_uri: str, state: str, region: Region = Region.NA) -> str:
    """Consent screen URL. `state` is a random value checked on return to block forged redirects."""
    query = urlencode(
        {
            "client_id": client_id,
            "scope": SCOPE,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "state": state,
        }
    )
    return f"{AUTH_URLS[region]}?{query}"


def _auth_error(response: httpx.Response, action: str) -> AuthenticationError:
    """Build an error from LWA's error code only. Never echo the request: it holds secrets."""
    try:
        code = response.json().get("error", "unknown_error")
    except ValueError:
        code = "unreadable_response"
    return AuthenticationError(
        f"Login with Amazon refused to {action} (HTTP {response.status_code}, {code}). "
        "If the refresh token was revoked or expired, run `openads-amazon-auth login`."
    )


async def exchange_code(
    http: httpx.AsyncClient,
    client_id: str,
    client_secret: SecretStr,
    code: str,
    redirect_uri: str,
    region: Region = Region.NA,
) -> SecretStr:
    """Swap a one-time authorization code for a refresh token."""
    response = await http.post(
        TOKEN_URLS[region],
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "client_secret": client_secret.get_secret_value(),
        },
    )
    if response.status_code != 200:
        raise _auth_error(response, "exchange the authorization code")
    token = response.json().get("refresh_token")
    if not token:
        raise AuthenticationError("Login with Amazon returned no refresh token.")
    return SecretStr(token)


class LwaTokenProvider:
    """Hands out a valid access token, refreshing it only when needed.

    An asyncio.Lock makes concurrent callers share one refresh instead of
    each hitting LWA at the same moment.
    """

    def __init__(
        self,
        http: httpx.AsyncClient,
        client_id: str,
        client_secret: SecretStr,
        refresh_token: SecretStr,
        region: Region = Region.NA,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._region = region
        self._clock = clock
        self._token: SecretStr | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def access_token(self) -> str:
        async with self._lock:
            if self._token is None or self._clock() >= self._expires_at - EXPIRY_MARGIN_SECONDS:
                await self._refresh()
            return self._token.get_secret_value()

    async def _refresh(self) -> None:
        try:
            response = await self._http.post(
                TOKEN_URLS[self._region],
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self._refresh_token.get_secret_value(),
                    "client_id": self._client_id,
                    "client_secret": self._client_secret.get_secret_value(),
                },
            )
        except httpx.HTTPError as exc:
            raise AuthenticationError(f"Could not reach Login with Amazon ({type(exc).__name__}).") from None
        if response.status_code != 200:
            raise _auth_error(response, "refresh the access token")
        body = response.json()
        self._token = SecretStr(body["access_token"])
        self._expires_at = self._clock() + int(body.get("expires_in", 3600))
