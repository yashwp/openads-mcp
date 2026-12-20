"""Remote (http) mode: the secret check, the safety rules, and one in-process round trip.

No test opens a real port or touches the network: Starlette's TestClient calls
the app directly.
"""

from decimal import Decimal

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


# Remote writes: an explicit second switch, and tighter limits than on the local machine

def test_remote_writes_need_their_own_switch(tmp_path):
    s = _settings(tmp_path, mcp_transport="http", mcp_token=SecretStr(TOKEN), execution_enabled=True)
    with pytest.raises(ConfigurationError, match="MCP_ALLOW_REMOTE_WRITES"):
        http_run_options(s)


def test_remote_writes_start_when_both_switches_are_on(tmp_path):
    s = _settings(tmp_path, mcp_transport="http", mcp_token=SecretStr(TOKEN), execution_enabled=True,
                  mcp_allow_remote_writes=True)
    assert http_run_options(s)["transport"] == "http"


def test_the_remote_switch_alone_changes_nothing(tmp_path):
    s = _settings(tmp_path, mcp_transport="http", mcp_token=SecretStr(TOKEN), mcp_allow_remote_writes=True)
    assert http_run_options(s)["transport"] == "http"
    assert s.execution_enabled is False


def test_remote_guardrails_are_tighter_than_local_ones(tmp_path):
    from openads.actions import Guardrails

    local = Guardrails.from_settings(_settings(tmp_path))
    remote = Guardrails.from_settings(_settings(tmp_path, mcp_transport="http"))
    assert (local.max_bid_change, local.max_actions_per_day) == (Decimal("0.30"), 50)
    assert (remote.max_bid_change, remote.max_actions_per_day) == (Decimal("0.20"), 10)
    assert remote.max_budget_multiplier == Decimal("1.5")


def test_remote_limits_never_loosen_a_stricter_local_setting(tmp_path):
    from openads.actions import Guardrails

    g = Guardrails.from_settings(_settings(tmp_path, mcp_transport="http", max_bid_change=Decimal("0.10"),
                                           max_actions_per_day=3))
    assert (g.max_bid_change, g.max_actions_per_day) == (Decimal("0.10"), 3)


async def test_a_remote_server_with_writes_applies_the_tighter_limits(tmp_path):
    from fastmcp import Client

    from openads.core.models import ActionMode  # noqa: F401  (documents the mode the plan runs in)

    s = _settings(tmp_path, mcp_transport="http", mcp_token=SecretStr(TOKEN), execution_enabled=True,
                  mcp_allow_remote_writes=True)
    async with Client(create_server(s)) as client:
        assert "execute_plan" in {t.name for t in await client.list_tools()}
        # tgt-1101 is at 0.45: 0.55 is +22%, over the remote 20% limit; 0.50 is +11%.
        over = (await client.call_tool("plan_actions", {"actions": [
            {"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.55"}], "account_id": "mock-us"})).data
        ok = (await client.call_tool("plan_actions", {"actions": [
            {"type": "update_target_bid", "target_id": "tgt-1101", "new_bid": "0.50"}], "account_id": "mock-us"})).data
        assert over.actions[0].allowed is False and ok.actions[0].allowed is True
