"""Shared-secret check for the http transport.

Claude's servers call the public URL from the internet, so every request must
carry the secret. Three ways to carry it, because Claude's connector form may
offer only one of them:

1. header ``Authorization: Bearer <token>``
2. header ``X-API-Key: <token>``
3. the first part of the URL path: ``https://host/<token>/mcp``

Anything else gets a bare 401 that says nothing about why. Comparisons are
constant-time. The token is never logged.
"""

import hmac
import json
import logging

from starlette.types import ASGIApp, Receive, Scope, Send

MIN_TOKEN_LENGTH = 32

log = logging.getLogger("openads.http")


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


class TokenAuth:
    """ASGI middleware: pass the request on only when it carries the token."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            await send({"type": "websocket.close", "code": 1008})
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        bearer = headers.get("authorization", "")
        if bearer[:7].lower() == "bearer " and _same(bearer[7:].strip(), self.token):
            await self.app(scope, receive, send)
            return
        if _same(headers.get("x-api-key", ""), self.token):
            await self.app(scope, receive, send)
            return

        # Token as the first path segment: strip it so the MCP route sees "/mcp".
        path: str = scope.get("path", "")
        first, sep, rest = path.lstrip("/").partition("/")
        if sep and _same(first, self.token):
            new_path = "/" + rest
            scope = dict(scope, path=new_path, raw_path=new_path.encode())
            await self.app(scope, receive, send)
            return

        # Method only: the path may hold a mistyped token.
        log.warning("rejected a request without a valid token (%s)", scope.get("method", "?"))
        body = json.dumps({"error": "unauthorized"}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
            }
        )
        await send({"type": "http.response.body", "body": body})
