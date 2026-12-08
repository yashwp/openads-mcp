"""Installed (plugin) mode: OPENADS_HOME, several platforms at once, the allowlist,
in-chat login, and the daily brief. Nothing here talks to a real platform."""

import os
from pathlib import Path

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from openads import paths
from openads.analytics.brief import build_daily_brief, delivery_alerts
from openads.analytics.daily import CampaignDayChange, DayComparison
from openads.analytics.thresholds import Thresholds
from openads.config import Settings
from openads.core.errors import ConfigurationError, InvalidRequestError, NotFoundError, ProviderNotAvailableError
from openads.core.models import Money, Provider
from openads.providers import registry
from openads.providers.amazon.login import AmazonLogin
from openads.providers.mock import MockProvider
from openads.providers.mock.search_terms import WINDOW_END
from openads.providers.multi import MultiProvider, split_id
from openads.server import create_server
from tests.conftest import FAKE_AMAZON


class OtherMock(MockProvider):
    """A second platform with the same sample data, to exercise routing."""

    name = Provider.GOOGLE


def _settings(tmp_path: Path, **overrides) -> Settings:
    return Settings(_env_file=None, database_url=f"sqlite:///{(tmp_path / 'p.db').as_posix()}",
                    sales_import_dir=tmp_path / "no-downloads", **overrides)


# Paths and settings ------------------------------------------------------------


def test_developer_mode_uses_current_folder():
    assert paths.home() is None
    assert paths.env_file() == Path(".env")
    s = Settings(_env_file=None)
    assert s.database_url == "sqlite:///openads.db" and s.reports_dir == Path("reports")


def test_installed_mode_keeps_everything_in_openads_home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENADS_HOME", str(tmp_path / "home"))
    assert paths.env_file() == tmp_path / "home" / ".env"
    s = Settings(_env_file=None)
    assert s.database_url == f"sqlite:///{(tmp_path / 'home' / 'openads.db').as_posix()}"
    assert s.reports_dir == tmp_path / "home" / "reports"
    paths.ensure_home()
    assert (tmp_path / "home").is_dir()


def test_openads_home_expands_tilde(monkeypatch):
    monkeypatch.setenv("OPENADS_HOME", "~/.openads")
    assert paths.home() == Path.home() / ".openads"


def test_blank_and_placeholder_settings_count_as_unset(monkeypatch):
    monkeypatch.setenv("AMAZON_ADS_CLIENT_ID", "${user_config.amazon_client_id}")
    monkeypatch.setenv("AMAZON_ADS_CLIENT_SECRET", "")
    monkeypatch.setenv("ALLOWED_ACCOUNTS", "  ")
    monkeypatch.setenv("OPENADS_HOME", "${CLAUDE_PLUGIN_DATA}")
    monkeypatch.setenv("SOMEONE_ELSES_VAR", "")
    paths.drop_blank_settings(set(Settings.model_fields))
    for key in ("AMAZON_ADS_CLIENT_ID", "AMAZON_ADS_CLIENT_SECRET", "ALLOWED_ACCOUNTS", "OPENADS_HOME"):
        assert key not in os.environ
    assert os.environ["SOMEONE_ELSES_VAR"] == ""  # not ours, left alone


def test_multi_platform_mode_has_no_default_account_unless_set(monkeypatch):
    # A blank DEFAULT_ACCOUNT_ID (what the plugin sends) is dropped at startup, so the sample default must not leak in.
    assert Settings(_env_file=None).default_account_id == "mock-us"
    assert Settings(_env_file=None, ads_providers="auto").default_account_id is None
    assert Settings(_env_file=None, ads_providers="auto", default_account_id="amazon:US").default_account_id == "amazon:US"
    monkeypatch.setenv("ADS_PROVIDERS", "auto")
    monkeypatch.setenv("DEFAULT_ACCOUNT_ID", "")
    paths.drop_blank_settings(set(Settings.model_fields))
    assert Settings(_env_file=None).default_account_id is None


def test_ads_providers_setting():
    assert Settings(_env_file=None).multi_provider is False
    assert Settings(_env_file=None, ads_providers="AUTO").provider_list is None
    s = Settings(_env_file=None, ads_providers="amazon, mock,amazon")
    assert s.multi_provider and s.provider_list == [Provider.AMAZON, Provider.MOCK]
    with pytest.raises(ValueError, match="unknown platform"):
        Settings(_env_file=None, ads_providers="amazon,tiktok")


# Several platforms behind one provider --------------------------------------------


def _multi(**kw) -> MultiProvider:
    return MultiProvider({Provider.MOCK: MockProvider(), Provider.GOOGLE: OtherMock()}, **kw)


def test_split_id():
    assert split_id("amazon:US") == (Provider.AMAZON, "US")
    assert split_id("123-456") == (None, "123-456")
    assert split_id("act:1") == (None, "act:1")


async def test_accounts_carry_their_platform():
    accounts = await _multi().get_accounts()
    assert sorted(a.id for a in accounts) == ["google:mock-uk", "google:mock-us", "mock:mock-uk", "mock:mock-us"]
    us = next(a for a in accounts if a.id == "google:mock-us")
    assert "mock-us" in us.aliases


async def test_routing_by_full_id_and_results_are_relabelled():
    campaigns = await _multi().get_campaigns("google:mock-us")
    assert campaigns and {c.account_id for c in campaigns} == {"google:mock-us"}


async def test_short_id_must_be_unambiguous():
    with pytest.raises(InvalidRequestError, match="several accounts"):
        await _multi().get_campaigns("mock-us")
    with pytest.raises(NotFoundError):
        await _multi().get_campaigns("mock:nope")


async def test_no_account_named_needs_exactly_one_visible():
    with pytest.raises(InvalidRequestError, match="Several accounts"):
        await _multi().get_campaigns(None)
    only = _multi(allowed=["google:mock-uk"])
    assert (await only.get_campaigns(None))[0].account_id == "google:mock-uk"


async def test_allowlist_hides_everything_else():
    m = _multi(allowed=["mock:mock-us"])
    assert [a.id for a in await m.get_accounts()] == ["mock:mock-us"]
    with pytest.raises(NotFoundError):
        await m.get_campaigns("google:mock-us")
    # The short id now has one match, so it works.
    assert await m.get_campaigns("mock-us")


async def test_pending_platform_says_how_to_connect():
    m = MultiProvider({Provider.MOCK: MockProvider()}, pending={Provider.AMAZON: "Amazon: connect me."})
    with pytest.raises(ProviderNotAvailableError, match="connect me"):
        await m.get_campaigns("amazon:US")
    assert await m.provider_name("mock-us") == Provider.MOCK


# Choosing platforms at startup -------------------------------------------------------


def test_auto_with_nothing_set_up_starts_empty(tmp_path, no_env_file, session_factory):
    m = registry.create_providers(_settings(tmp_path, ads_providers="auto"), session_factory)
    assert m.adapters == {} and m.pending == {}


def test_auto_amazon_without_login_is_pending(tmp_path, amazon_env, monkeypatch, session_factory):
    monkeypatch.delenv("AMAZON_ADS_REFRESH_TOKEN")
    m = registry.create_providers(_settings(tmp_path, ads_providers="auto"), session_factory)
    assert m.adapters == {} and "connect_ad_platform" in m.pending[Provider.AMAZON]


def test_auto_amazon_with_login_is_ready(tmp_path, amazon_env, session_factory):
    m = registry.create_providers(_settings(tmp_path, ads_providers="auto"), session_factory)
    assert list(m.adapters) == [Provider.AMAZON]


def test_bad_amazon_app_settings_still_stop_startup(tmp_path, amazon_env, monkeypatch, session_factory):
    monkeypatch.setenv("AMAZON_ADS_CLIENT_ID", "wrong-shape")
    with pytest.raises(ConfigurationError, match="AMAZON_ADS_CLIENT_ID"):
        registry.create_providers(_settings(tmp_path, ads_providers="auto"), session_factory)


def test_named_platform_must_be_set_up_and_built(tmp_path, no_env_file, session_factory):
    with pytest.raises(ConfigurationError, match="names amazon"):
        registry.create_providers(_settings(tmp_path, ads_providers="amazon"), session_factory)
    with pytest.raises(ConfigurationError, match="names google"):
        registry.create_providers(_settings(tmp_path, ads_providers="google"), session_factory)


# Daily brief -----------------------------------------------------------------------


def _change(name, now, before):
    zero = Money(amount=0, currency="USD")
    return CampaignDayChange(
        campaign_id=name, name=name, delivering=True, impressions=now, previous_impressions=before,
        impressions_change=None if before == 0 else (now - before) / before, clicks=0, previous_clicks=0,
        spend=zero, previous_spend=zero, orders=0, previous_orders=0, sales=zero, previous_sales=zero,
    )


def test_delivery_alerts():
    day = DayComparison(account_id="a", day=WINDOW_END, previous_day=WINDOW_END, impressions=0,
                        previous_impressions=0, impressions_change=None,
                        campaigns=[_change("stopped", 0, 500), _change("halved", 200, 500),
                                   _change("steady", 480, 500), _change("tiny", 0, 20)])
    alerts = delivery_alerts(day)
    assert len(alerts) == 2 and "'stopped' got no impressions" in alerts[0] and "'halved'" in alerts[1]


async def test_brief_covers_every_account_and_survives_one_failing():
    class Broken(MockProvider):
        name = Provider.GOOGLE

        async def get_campaign_metrics(self, *a, **k):
            raise ProviderNotAvailableError("google is down")

    m = MultiProvider({Provider.MOCK: MockProvider(), Provider.GOOGLE: Broken()}, allowed=["mock:mock-us", "google:mock-us"])
    t = Thresholds(target_acos=0.4, max_bid_change=0.3, max_budget_multiplier=2, min_bid=0.02)
    brief = await build_daily_brief(m, await m.get_accounts(), WINDOW_END, t, not_connected=["Amazon: connect me."])
    status = {a.account_id: a.status for a in brief.accounts}
    assert status == {"mock:mock-us": "ready", "google:mock-us": "error"}
    ready = next(a for a in brief.accounts if a.status == "ready")
    assert ready.report and ready.campaigns and ready.campaigns.campaigns
    assert any("google is down" in item for item in brief.todo)
    assert brief.todo[-1] == "Amazon: connect me."


async def test_server_in_multi_mode(tmp_path, no_env_file):
    settings = _settings(tmp_path, ads_providers="mock", default_account_id="", sales_enabled=False)
    async with Client(create_server(settings)) as client:
        names = {t.name for t in await client.list_tools()}
        assert {"get_daily_brief", "connect_ad_platform", "finish_connecting"} <= names
        assert "get_royalty_dashboard" not in names  # sales tools off
        assert "today" in {p.name for p in await client.list_prompts()}
        brief = (await client.call_tool("get_daily_brief", {"account_id": "mock:mock-us",
                                                           "day": WINDOW_END.isoformat()})).data
        assert brief.accounts[0].status == "ready" and brief.royalties is None


# In-chat login ---------------------------------------------------------------------


async def test_amazon_login_round_trip(amazon_env, monkeypatch):
    monkeypatch.setenv("AMAZON_ADS_REDIRECT_URI", "https://example.com/cb")

    def handler(request: httpx.Request) -> httpx.Response:
        assert b"grant_type=authorization_code" in request.content and b"code=ANcode" in request.content
        return httpx.Response(200, json={"refresh_token": "Atzr|fresh", "access_token": "Atza|x"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        login = AmazonLogin(http)
        with pytest.raises(Exception, match="No Amazon login in progress"):
            await login.finish("https://example.com/cb?code=ANcode&state=x")
        url = await login.start()
        state = httpx.URL(url).params["state"]
        with pytest.raises(Exception, match="State mismatch"):
            await login.finish("https://example.com/cb?code=ANcode&state=forged")
        values = await login.finish(f"https://example.com/cb?code=ANcode&state={state}")
        assert values == {"AMAZON_ADS_REFRESH_TOKEN": "Atzr|fresh"}
        with pytest.raises(Exception, match="No Amazon login in progress"):  # one use only
            await login.finish(f"https://example.com/cb?code=ANcode&state={state}")


async def test_connect_tool_saves_login_to_openads_home(tmp_path, no_env_file, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("OPENADS_HOME", str(home))

    class FakeLogin:
        provider = Provider.AMAZON

        after_approval = "Then paste the address."

        async def start(self) -> str:
            return "https://login.example/consent"

        async def finish(self, redirected_url: str) -> dict[str, str]:
            assert redirected_url == "https://example.com/cb?code=c&state=s"
            return {"AMAZON_ADS_REFRESH_TOKEN": "Atzr|from-chat"}

    class AmazonLike(MockProvider):
        name = Provider.AMAZON

    monkeypatch.setitem(registry._LOGINS, Provider.AMAZON, FakeLogin)
    monkeypatch.setattr(registry, "build_adapter", lambda p, s, sf: AmazonLike())
    monkeypatch.setenv("AMAZON_ADS_REFRESH_TOKEN", "placeholder")  # restored by monkeypatch afterwards

    settings = _settings(tmp_path, ads_providers="mock", sales_enabled=False)
    async with Client(create_server(settings)) as client:
        with pytest.raises(ToolError, match="connect_ad_platform first"):
            await client.call_tool("finish_connecting", {"platform": "amazon", "redirected_url": "x"})
        text = (await client.call_tool("connect_ad_platform", {"platform": "amazon"})).data
        assert "https://login.example/consent" in text
        accounts = (await client.call_tool("finish_connecting", {
            "platform": "amazon", "redirected_url": "https://example.com/cb?code=c&state=s"})).data
        assert {a["id"] if isinstance(a, dict) else a.id for a in accounts} == {"amazon:mock-us", "amazon:mock-uk"}

    saved = (home / ".env").read_text(encoding="utf-8")
    assert "AMAZON_ADS_REFRESH_TOKEN=Atzr|from-chat" in saved
    if os.name == "posix":
        assert (home / ".env").stat().st_mode & 0o077 == 0


async def test_one_platform_failing_does_not_hide_the_others():
    from openads.core.errors import AuthenticationError

    class Expired(MockProvider):
        name = Provider.META

        async def get_accounts(self):
            raise AuthenticationError("token expired")

    m = MultiProvider({Provider.MOCK: MockProvider(), Provider.META: Expired()})
    assert {a.id for a in await m.get_accounts()} == {"mock:mock-us", "mock:mock-uk"}
    assert m.problems() == ["Meta: token expired"]


def test_account_yesterday_uses_the_accounts_own_timezone():
    from datetime import UTC, datetime

    from openads.analytics.brief import account_yesterday
    from openads.core.models import Account

    # 03:30 UTC on 10 Dec is 09:00 in India, still the evening of 9 Dec in California.
    now = datetime(2026, 12, 10, 3, 30, tzinfo=UTC)

    def acct(tz):
        return Account(id="x", provider=Provider.MOCK, name="x", currency="USD", timezone=tz)

    assert account_yesterday(acct("Asia/Kolkata"), now).isoformat() == "2026-12-09"
    assert account_yesterday(acct("America/Los_Angeles"), now).isoformat() == "2026-12-08"
    assert account_yesterday(acct(None), now).isoformat() == "2026-12-09"
    assert account_yesterday(acct("Not/AZone"), now).isoformat() == "2026-12-09"
