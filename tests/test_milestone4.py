"""Milestone 4: secrets, Login with Amazon scaffold, loud startup failure, migrations.

No test talks to Amazon. httpx.MockTransport answers every HTTP call in-process.
"""

import asyncio
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from pydantic import SecretStr
from sqlalchemy import inspect, text

from openads.config import Settings, get_settings
from openads.core.errors import AuthenticationError, ConfigurationError, OpenAdsError
from openads.core.secrets import mask
from openads.data.db import init_db, make_engine
from openads.data.models import Base
from openads.envfile import set_env_value
from openads.providers.amazon.auth import LwaTokenProvider, authorization_url, exchange_code
from openads.providers.amazon.cli import parse_redirect
from openads.providers.amazon.client import AmazonAdsClient
from openads.providers.amazon.endpoints import HEADER_CLIENT_ID, HEADER_SCOPE, SCOPE, Region
from openads.providers.amazon.settings import AmazonLoginSettings, AmazonSettings, load
from openads.providers.registry import create_provider

SECRET_FRAGMENT = "SHOULD-NOT-LEAK"


def _token_response(access="Atza|access-1", expires_in=3600):
    return httpx.Response(200, json={"access_token": access, "token_type": "bearer", "expires_in": expires_in})


def _tokens(handler, clock=lambda: 0.0) -> tuple[LwaTokenProvider, httpx.AsyncClient]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tokens = LwaTokenProvider(
        http,
        "amzn1.application-oa2-client.test0000",
        SecretStr(f"secret-{SECRET_FRAGMENT}"),
        SecretStr(f"Atzr|refresh-{SECRET_FRAGMENT}"),
        Region.NA,
        clock=clock,
    )
    return tokens, http


# Settings and secrets ------------------------------------------------------


def test_missing_secrets_name_every_variable(no_env_file):
    with pytest.raises(ConfigurationError) as exc:
        load(AmazonSettings)
    message = str(exc.value)
    for var in ("AMAZON_ADS_CLIENT_ID", "AMAZON_ADS_CLIENT_SECRET", "AMAZON_ADS_REFRESH_TOKEN"):
        assert var in message


def test_empty_values_count_as_missing(no_env_file, monkeypatch):
    monkeypatch.setenv("AMAZON_ADS_CLIENT_ID", "")
    with pytest.raises(ConfigurationError, match="AMAZON_ADS_CLIENT_ID"):
        load(AmazonSettings)


def test_malformed_values_rejected_without_echoing_them(amazon_env, monkeypatch):
    monkeypatch.setenv("AMAZON_ADS_REFRESH_TOKEN", f"not-a-token-{SECRET_FRAGMENT}")
    monkeypatch.setenv("AMAZON_ADS_CLIENT_ID", f"swapped-{SECRET_FRAGMENT}")
    with pytest.raises(ConfigurationError) as exc:
        load(AmazonSettings)
    message = str(exc.value)
    assert "AMAZON_ADS_REFRESH_TOKEN" in message and "Atzr|" in message
    assert "AMAZON_ADS_CLIENT_ID" in message
    assert SECRET_FRAGMENT not in message
    assert exc.value.__cause__ is None and exc.value.__suppress_context__  # no chained pydantic error


def test_secrets_hidden_in_repr(amazon_env):
    settings = load(AmazonSettings)
    assert SECRET_FRAGMENT not in repr(settings)
    assert SECRET_FRAGMENT not in str(settings.model_dump())


def test_login_settings_require_https_redirect(amazon_env, monkeypatch):
    monkeypatch.setenv("AMAZON_ADS_REDIRECT_URI", "http://localhost:8000")
    with pytest.raises(ConfigurationError, match="AMAZON_ADS_REDIRECT_URI"):
        load(AmazonLoginSettings)


def test_mask():
    assert mask("Atzr|abcdefghijklmnop1234") == "****1234"
    assert mask("short") == "****"
    assert mask(SecretStr("Atzr|abcdefghijklmnop9999")) == "****9999"
    assert mask(None) == "<not set>"


# Startup refuses without secrets -------------------------------------------


def test_registry_refuses_amazon_without_secrets(no_env_file, tmp_path):
    settings = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'x.db'}", ads_provider="amazon")
    with pytest.raises(ConfigurationError, match="AMAZON_ADS_CLIENT_ID"):
        create_provider(settings)


def test_server_main_exits_1_with_clear_message(no_env_file, tmp_path, monkeypatch, capsys):
    from openads.server import main

    monkeypatch.setenv("ADS_PROVIDER", "amazon")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'main.db'}")
    get_settings.cache_clear()
    try:
        with pytest.raises(SystemExit) as exc:
            main()
    finally:
        get_settings.cache_clear()
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert "failed to start" in captured.err and "AMAZON_ADS_REFRESH_TOKEN" in captured.err
    assert captured.out == ""  # stdout belongs to the MCP protocol


# Login with Amazon ---------------------------------------------------------


def test_authorization_url_has_required_params():
    url = authorization_url("amzn1.application-oa2-client.x", "https://example.com/cb", "st4te", Region.EU)
    parsed = urlparse(url)
    q = parse_qs(parsed.query)
    assert parsed.netloc == "eu.account.amazon.com"
    assert q["scope"] == [SCOPE] and q["response_type"] == ["code"]
    assert q["state"] == ["st4te"] and q["redirect_uri"] == ["https://example.com/cb"]


def test_parse_redirect():
    assert parse_redirect("https://example.com/cb?code=ANabc&scope=x&state=s1", "s1") == "ANabc"
    with pytest.raises(OpenAdsError, match="State mismatch"):
        parse_redirect("https://example.com/cb?code=ANabc&state=evil", "s1")
    with pytest.raises(OpenAdsError, match="access_denied"):
        parse_redirect("https://example.com/cb?error=access_denied&state=s1", "s1")


async def test_exchange_code_returns_secret_refresh_token():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"access_token": "Atza|a", "refresh_token": "Atzr|new", "expires_in": 3600})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        token = await exchange_code(http, "cid", SecretStr("sec"), "ANcode", "https://example.com/cb")
    assert isinstance(token, SecretStr) and token.get_secret_value() == "Atzr|new"
    assert seen["grant_type"] == ["authorization_code"] and seen["redirect_uri"] == ["https://example.com/cb"]


async def test_access_token_is_cached_until_near_expiry():
    calls, now = [], [0.0]

    def handler(request):
        calls.append(parse_qs(request.content.decode())["grant_type"][0])
        return _token_response(access=f"Atza|access-{len(calls)}")

    tokens, http = _tokens(handler, clock=lambda: now[0])
    assert await tokens.access_token() == "Atza|access-1"
    now[0] = 3000
    assert await tokens.access_token() == "Atza|access-1"  # still fresh
    now[0] = 3541  # inside the 60 s safety margin
    assert await tokens.access_token() == "Atza|access-2"
    assert calls == ["refresh_token", "refresh_token"]
    await http.aclose()


async def test_concurrent_callers_share_one_refresh():
    calls = []

    async def handler(request):
        calls.append(1)
        await asyncio.sleep(0.01)
        return _token_response()

    tokens, http = _tokens(handler)
    results = await asyncio.gather(*(tokens.access_token() for _ in range(10)))
    assert set(results) == {"Atza|access-1"} and len(calls) == 1
    await http.aclose()


async def test_revoked_refresh_token_gives_actionable_error_without_secrets():
    tokens, http = _tokens(lambda r: httpx.Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(AuthenticationError) as exc:
        await tokens.access_token()
    assert "invalid_grant" in str(exc.value) and "openads-amazon-auth login" in str(exc.value)
    assert SECRET_FRAGMENT not in str(exc.value)
    await http.aclose()


# Ads API client ------------------------------------------------------------


async def test_list_profiles_sends_auth_headers_and_parses():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "auth/o2/token" in str(request.url):
            return _token_response()
        seen.append(request)
        return httpx.Response(200, json=[{
            "profileId": 1234567890, "countryCode": "UK", "currencyCode": "GBP",
            "timezone": "Europe/London", "accountInfo": {"type": "seller", "name": "Yash Books", "id": "A1"},
        }])

    tokens, http = _tokens(handler)
    profiles = await AmazonAdsClient(http, "amzn1.application-oa2-client.test0000", tokens).list_profiles(Region.EU)
    req = seen[0]
    assert req.url.host == "advertising-api-eu.amazon.com" and req.url.path == "/v2/profiles"
    assert req.headers[HEADER_CLIENT_ID] == "amzn1.application-oa2-client.test0000"
    assert req.headers["Authorization"] == "Bearer Atza|access-1"
    assert HEADER_SCOPE not in req.headers  # profiles call is not profile-scoped
    assert profiles[0].profile_id == "1234567890" and profiles[0].currency_code == "GBP"
    await http.aclose()


async def test_api_401_becomes_authentication_error():
    def handler(request):
        return _token_response() if "auth/o2/token" in str(request.url) else httpx.Response(401)

    tokens, http = _tokens(handler)
    with pytest.raises(AuthenticationError, match="401"):
        await AmazonAdsClient(http, "cid", tokens).list_profiles(Region.NA)
    await http.aclose()


# .env writer ---------------------------------------------------------------


def test_set_env_value_replaces_and_preserves(tmp_path):
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=sqlite:///x.db\n# AMAZON_ADS_REFRESH_TOKEN=\nAMAZON_ADS_REFRESH_TOKEN=Atzr|old\n")
    set_env_value(env, "AMAZON_ADS_REFRESH_TOKEN", "Atzr|new")
    lines = env.read_text().splitlines()
    assert lines == ["DATABASE_URL=sqlite:///x.db", "# AMAZON_ADS_REFRESH_TOKEN=", "AMAZON_ADS_REFRESH_TOKEN=Atzr|new"]
    set_env_value(env, "ADS_PROVIDER", "amazon")
    assert env.read_text().splitlines()[-1] == "ADS_PROVIDER=amazon"


def test_set_env_value_creates_file_and_rejects_newlines(tmp_path):
    env = tmp_path / ".env"
    set_env_value(env, "K", "v")
    assert env.read_text() == "K=v\n"
    with pytest.raises(ValueError):
        set_env_value(env, "K", "a\nINJECTED=1")


# Migrations ----------------------------------------------------------------


def test_migrations_match_models(tmp_path):
    """Fails when a model changes without a migration: run `uv run alembic revision --autogenerate`."""
    engine = make_engine(f"sqlite:///{tmp_path / 'mig.db'}")
    init_db(engine)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"render_as_batch": True}), Base.metadata)
    assert diff == []
    engine.dispose()


def test_legacy_create_all_database_is_adopted(tmp_path):
    """Databases built by Milestone 2 (create_all, no alembic_version) upgrade cleanly."""
    engine = make_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    # Only the table Milestone 2 had; later tables come from migrations.
    Base.metadata.create_all(engine, tables=[Base.metadata.tables["campaign_snapshots"]])
    init_db(engine)
    init_db(engine)  # idempotent
    with engine.connect() as conn:
        assert conn.execute(text("select version_num from alembic_version")).scalar() == "0006"
        assert {"campaign_snapshots", "action_plans", "audit_log", "report_requests", "report_rows",
                "sales_imports", "royalty_lines", "order_lines", "pages_read_lines", "account_goals", "target_snapshots", "change_events"} <= set(inspect(conn).get_table_names())
    engine.dispose()


def test_auto_migrate_off_creates_nothing(tmp_path):
    from openads.server import create_server

    url = f"sqlite:///{tmp_path / 'off.db'}"
    create_server(Settings(_env_file=None, database_url=url, auto_migrate=False))
    engine = make_engine(url)
    with engine.connect() as conn:
        assert inspect(conn).get_table_names() == []
    engine.dispose()
