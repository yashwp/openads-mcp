"""Google OAuth for an installed app: consent in the browser, code caught on 127.0.0.1, refresh tokens.

Google's recommended flow for desktop apps (copy-and-paste codes are no longer supported):
    1. start(): listen on 127.0.0.1:<free port>, return the consent URL (with PKCE, S256).
    2. The user approves; Google sends the browser to http://127.0.0.1:<port>/?code=...&state=...
       The listener answers "you can close this tab" and keeps the address.
    3. finish(): check state, exchange the code and PKCE verifier for a refresh token.
    4. Every hour: GoogleTokenProvider swaps the refresh token for an access token.

A Desktop-type client secret is not confidential by Google's own definition; PKCE and
the state check are what protect the login.
"""

import asyncio
import base64
import hashlib
import secrets
import time
from collections.abc import Callable
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from pydantic import SecretStr

from openads.core.errors import AuthenticationError, OpenAdsError
from openads.core.models import Provider
from openads.providers.base import ProviderLogin
from openads.providers.google.settings import ENV_PREFIX, GoogleCredentials, load

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/adwords"
EXPIRY_MARGIN_SECONDS = 60
#: How long finish() waits for the browser to come back.
LOGIN_WAIT_SECONDS = 300

_DONE_PAGE = (b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n"
              b"<html><body style='font-family:sans-serif'><h3>Google Ads is connected.</h3>"
              b"<p>You can close this tab and go back to Claude.</p></body></html>")


def _auth_error(response: httpx.Response, action: str) -> AuthenticationError:
    """Build an error from Google's error code only. Never echo the request: it holds secrets."""
    try:
        code = response.json().get("error", "unknown_error")
    except ValueError:
        code = "unreadable_response"
    hint = " The login expired or was revoked: connect Google again." if code == "invalid_grant" else ""
    return AuthenticationError(f"Google refused to {action} (HTTP {response.status_code}, {code}).{hint}")


def parse_callback(url: str, expected_state: str) -> str:
    query = parse_qs(urlparse(url.strip()).query)
    if "error" in query:
        raise OpenAdsError(f"Google returned an error: {query['error'][0]}.")
    if query.get("state", [None])[0] != expected_state:
        raise OpenAdsError("State mismatch: this redirect did not come from the login just started. Try again.")
    code = query.get("code", [None])[0]
    if not code:
        raise OpenAdsError("No 'code' in that address. Paste the full address from the browser bar.")
    return code


def pkce_pair() -> tuple[str, str]:
    """(verifier, S256 challenge)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


class GoogleLogin(ProviderLogin):
    provider = Provider.GOOGLE
    after_approval = ("After approving, the browser comes back to this computer and shows \"Google Ads is "
                      "connected\". Call finish_connecting right away with platform 'google' and no address: "
                      "it waits for the browser.")

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._http = http
        self._state: str | None = None
        self._verifier = ""
        self._redirect = ""
        self._server: asyncio.Server | None = None
        self._caught: asyncio.Future[str] | None = None

    async def _listen(self) -> int:
        self._caught = asyncio.get_running_loop().create_future()

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                line = (await asyncio.wait_for(reader.readline(), 10)).decode("latin-1")
                parts = line.split(" ")
                path = parts[1] if len(parts) >= 3 else "/"
                if "state=" in path and self._caught is not None and not self._caught.done():
                    self._caught.set_result(f"http://127.0.0.1{path}")
                writer.write(_DONE_PAGE)
                await writer.drain()
            except (TimeoutError, ConnectionError):
                pass
            finally:
                writer.close()

        self._server = await asyncio.start_server(handle, "127.0.0.1", 0)
        return self._server.sockets[0].getsockname()[1]

    async def start(self) -> str:
        creds = load(GoogleCredentials)
        await self.close()
        port = await self._listen()
        self._redirect = f"http://127.0.0.1:{port}"
        self._state = secrets.token_urlsafe(24)
        self._verifier, challenge = pkce_pair()
        query = urlencode({
            "client_id": creds.client_id, "redirect_uri": self._redirect, "response_type": "code",
            "scope": SCOPE, "state": self._state, "code_challenge": challenge,
            "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
        })
        return f"{AUTH_URL}?{query}"

    async def finish(self, redirected_url: str) -> dict[str, str]:
        if self._state is None:
            raise OpenAdsError("No Google login in progress. Start the connection again.")
        try:
            if redirected_url.strip():
                url = redirected_url
            else:
                assert self._caught is not None
                url = await asyncio.wait_for(asyncio.shield(self._caught), LOGIN_WAIT_SECONDS)
        except TimeoutError:
            raise OpenAdsError("Did not hear back from the browser. Start the connection again.") from None
        code = parse_callback(url, self._state)
        creds = load(GoogleCredentials)
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": self._redirect,
                "client_id": creds.client_id, "client_secret": creds.client_secret.get_secret_value(),
                "code_verifier": self._verifier}
        self._state = None  # one use only
        await self.close()
        http = self._http or httpx.AsyncClient(timeout=30)
        try:
            response = await http.post(TOKEN_URL, data=data)
        except httpx.HTTPError as exc:
            raise AuthenticationError(f"Could not reach Google ({type(exc).__name__}).") from None
        finally:
            if self._http is None:
                await http.aclose()
        if response.status_code != 200:
            raise _auth_error(response, "exchange the authorization code")
        token = response.json().get("refresh_token")
        if not token:
            raise AuthenticationError("Google returned no refresh token. Remove the app's access at "
                                      "myaccount.google.com/permissions and connect again.")
        return {f"{ENV_PREFIX}REFRESH_TOKEN": token}

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None


class GoogleTokenProvider:
    """Hands out a valid access token, refreshing it only when needed (one refresh at a time)."""

    def __init__(self, http: httpx.AsyncClient, client_id: str, client_secret: SecretStr,
                 refresh_token: SecretStr, clock: Callable[[], float] = time.monotonic) -> None:
        self._http, self._client_id, self._client_secret = http, client_id, client_secret
        self._refresh_token, self._clock = refresh_token, clock
        self._token: SecretStr | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def access_token(self) -> str:
        async with self._lock:
            if self._token is None or self._clock() >= self._expires_at - EXPIRY_MARGIN_SECONDS:
                try:
                    response = await self._http.post(TOKEN_URL, data={
                        "grant_type": "refresh_token",
                        "refresh_token": self._refresh_token.get_secret_value(),
                        "client_id": self._client_id,
                        "client_secret": self._client_secret.get_secret_value(),
                    })
                except httpx.HTTPError as exc:
                    raise AuthenticationError(f"Could not reach Google ({type(exc).__name__}).") from None
                if response.status_code != 200:
                    raise _auth_error(response, "refresh the access token")
                body = response.json()
                self._token = SecretStr(body["access_token"])
                self._expires_at = self._clock() + int(body.get("expires_in", 3600))
            return self._token.get_secret_value()
