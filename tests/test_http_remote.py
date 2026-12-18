"""Remote (http) mode: the secret check, the safety rules, and one in-process round trip.

No test opens a real port or touches the network: Starlette's TestClient calls
the app directly.
"""

import pytest
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from openads.config import Settings
from openads.core.errors import ConfigurationError
from openads.mcp.http_auth import TokenAuth
from openads.server import create_server, http_run_options

TOKEN = "t" * 40


def _app() -> Starlette:
    async def mcp(request):
        return PlainTextResponse(f"path={request.url.path}")

    return Starlette(routes=[Route("/mcp", mcp, methods=["GET", "POST"])], middleware=[Middleware(TokenAuth, token=TOKEN)])


def test_no_token_is_refused_without_a_reason():
    r = TestClient(_app()).get("/mcp")
    assert r.status_code == 401
    assert r.json() == {"error": "unauthorized"}


@pytest.mark.parametrize("headers", [{"Authorization": f"Bearer {TOKEN}"}, {"authorization": f"bearer {TOKEN}"}, {"X-API-Key": TOKEN}])
def test_token_in_a_header_is_accepted(headers):
    r = TestClient(_app()).get("/mcp", headers=headers)
    assert r.status_code == 200 and r.text == "path=/mcp"


def test_token_in_the_path_is_accepted_and_stripped():
    r = TestClient(_app()).get(f"/{TOKEN}/mcp")
    assert r.status_code == 200 and r.text == "path=/mcp"


@pytest.mark.parametrize(
    "headers,path",
    [
        ({"Authorization": "Bearer wrong"}, "/mcp"),
        ({"Authorization": TOKEN}, "/mcp"),  # no "Bearer" word
        ({"X-API-Key": TOKEN[:-1]}, "/mcp"),
        ({}, f"/{TOKEN[:-1]}x/mcp"),
        ({}, f"/mcp/{TOKEN}"),  # token must be the first segment
    ],
)
def test_wrong_or_misplaced_token_is_refused(headers, path):
    assert TestClient(_app()).get(path, headers=headers).status_code == 401


def _settings(tmp_path, **over) -> Settings:
    return Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 't.db'}", **over)


def test_http_needs_a_long_token(tmp_path):
    with pytest.raises(ConfigurationError, match="MCP_TOKEN"):
        http_run_options(_settings(tmp_path, mcp_transport="http"))
    with pytest.raises(ConfigurationError, match="MCP_TOKEN"):
        http_run_options(_settings(tmp_path, mcp_transport="http", mcp_token=SecretStr("short")))


def test_http_refuses_write_mode(tmp_path):
    s = _settings(tmp_path, mcp_transport="http", mcp_token=SecretStr(TOKEN), execution_enabled=True)
    with pytest.raises(ConfigurationError, match="EXECUTION_ENABLED"):
        http_run_options(s)


def test_http_options_listen_locally_and_allow_the_public_host(tmp_path):
    s = _settings(tmp_path, mcp_transport="http", mcp_token=SecretStr(TOKEN), mcp_public_host="ads.example.com")
    o = http_run_options(s)
    assert o["host"] == "127.0.0.1" and o["path"] == "/mcp"
    assert "ads.example.com" in o["allowed_hosts"]
    assert o["uvicorn_config"] == {"access_log": False}
    assert o["host_origin_protection"] is True
    assert TOKEN not in repr({k: v for k, v in o.items() if k != "middleware"})


def test_stdio_stays_the_default(tmp_path):
    assert _settings(tmp_path).mcp_transport == "stdio"


def test_real_server_answers_only_with_the_token(tmp_path):
    server = create_server(_settings(tmp_path))
    app = server.http_app(
        path="/mcp",
        middleware=[Middleware(TokenAuth, token=TOKEN)],
        allowed_hosts=["testserver"],
    )
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}},
    }
    accept = {"Accept": "application/json, text/event-stream"}
    with TestClient(app) as client:
        assert client.post("/mcp", json=init, headers=accept).status_code == 401
        ok = client.post("/mcp", json=init, headers={**accept, "Authorization": f"Bearer {TOKEN}"})
        assert ok.status_code == 200
        assert "OpenAds MCP" in ok.text
