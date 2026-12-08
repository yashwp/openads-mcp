"""Amazon login from inside a chat, the same flow `openads-amazon-auth login` runs in a terminal.

    start()   -> consent URL. The user approves; Amazon sends the browser to the return URL.
    finish()  <- that URL. Its one-time code (valid 5 minutes, useless without the client
                 secret) is exchanged for a refresh token, which the caller saves.
"""

import secrets
import time
from urllib.parse import parse_qs, urlparse

import httpx

from openads.core.errors import OpenAdsError
from openads.core.models import Provider
from openads.providers.amazon.auth import authorization_url, exchange_code
from openads.providers.amazon.settings import ENV_PREFIX, AmazonLoginSettings, load
from openads.providers.base import ProviderLogin

#: A started login can be finished for this long.
LOGIN_TTL_SECONDS = 15 * 60


def parse_redirect(redirected_url: str, expected_state: str) -> str:
    """Pull the authorization code out of the URL Amazon redirected to. Rejects forged or failed redirects."""
    query = parse_qs(urlparse(redirected_url.strip()).query)
    if "error" in query:
        raise OpenAdsError(f"Amazon returned an error: {query['error'][0]}.")
    if query.get("state", [None])[0] != expected_state:
        raise OpenAdsError("State mismatch: this redirect did not come from the login just started. Try again.")
    code = query.get("code", [None])[0]
    if not code:
        raise OpenAdsError("No 'code' parameter in that URL. Paste the full address from the browser bar.")
    return code


class AmazonLogin(ProviderLogin):
    provider = Provider.AMAZON

    def __init__(self, http: httpx.AsyncClient | None = None, clock=time.monotonic) -> None:
        self._http = http
        self._clock = clock
        self._state: str | None = None
        self._started = 0.0

    after_approval = ("Amazon then sends the browser to the app's return page (it may look broken; that is "
                      "fine). Copy that page's full address and pass it to finish_connecting.")

    async def start(self) -> str:
        settings = load(AmazonLoginSettings)
        self._state = secrets.token_urlsafe(24)
        self._started = self._clock()
        return authorization_url(settings.client_id, settings.redirect_uri, self._state, settings.region)

    async def finish(self, redirected_url: str) -> dict[str, str]:
        if self._state is None or self._clock() - self._started > LOGIN_TTL_SECONDS:
            raise OpenAdsError("No Amazon login in progress, or it expired. Start the connection again.")
        code = parse_redirect(redirected_url, self._state)
        settings = load(AmazonLoginSettings)
        self._state = None  # one use only
        if self._http is not None:
            token = await exchange_code(self._http, settings.client_id, settings.client_secret, code,
                                        settings.redirect_uri, settings.region)
        else:
            async with httpx.AsyncClient(timeout=30) as http:
                token = await exchange_code(http, settings.client_id, settings.client_secret, code,
                                            settings.redirect_uri, settings.region)
        return {f"{ENV_PREFIX}REFRESH_TOKEN": token.get_secret_value()}
