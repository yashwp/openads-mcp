"""Picks the adapter named by ADS_PROVIDER, or every platform named by ADS_PROVIDERS.

Adapters are imported lazily inside their factory, so a provider's SDK and
dependencies load only when that provider is selected. Third-party adapters
can plug in with register_provider() without editing this file.
"""

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session, sessionmaker

from openads.config import Settings
from openads.core.errors import ConfigurationError, InvalidRequestError, ProviderNotAvailableError
from openads.core.models import Provider, SalesImport
from openads.providers.base import AdProvider, ProviderLogin

if TYPE_CHECKING:
    from openads.providers.multi import MultiProvider

#: Factories get the settings and the database session factory (for caches such as reports).
ProviderFactory = Callable[[Settings, sessionmaker[Session]], AdProvider]


def _mock(settings: Settings, session_factory: sessionmaker[Session]) -> AdProvider:
    from openads.providers.mock import MockProvider

    return MockProvider()


def _amazon(settings: Settings, session_factory: sessionmaker[Session]) -> AdProvider:
    from openads.data.repositories.reports import ReportStore
    from openads.providers.amazon import AmazonProvider
    from openads.providers.amazon.settings import AmazonSettings, load

    # load() raises ConfigurationError naming any missing secret: the server refuses to start.
    return AmazonProvider(load(AmazonSettings), store=ReportStore(session_factory, Provider.AMAZON.value))


def _google(settings: Settings, session_factory: sessionmaker[Session]) -> AdProvider:
    from openads.data.repositories.goals import GoalStore
    from openads.providers.google import GoogleProvider
    from openads.providers.google.settings import GoogleSettings, load

    return GoogleProvider(load(GoogleSettings), goals=GoalStore(session_factory, Provider.GOOGLE.value))


def _meta(settings: Settings, session_factory: sessionmaker[Session]) -> AdProvider:
    from openads.data.repositories.goals import GoalStore
    from openads.providers.meta import MetaProvider
    from openads.providers.meta.settings import MetaSettings, load

    return MetaProvider(load(MetaSettings), goals=GoalStore(session_factory, Provider.META.value))


_REGISTRY: dict[Provider, ProviderFactory] = {
    Provider.MOCK: _mock,
    Provider.AMAZON: _amazon,
    Provider.GOOGLE: _google,
    Provider.META: _meta,
}


class NotConnectedError(ConfigurationError):
    """App credentials are set but the user has not logged in yet. The server starts; a login tool finishes it."""


def _amazon_status() -> bool | None:
    """None: no Amazon settings at all. False: app set up, no login yet. True: ready.

    Bad client id or secret raises ConfigurationError: the server refuses to start.
    """
    from openads.providers.amazon.settings import AmazonCredentials, is_configured, load, presence

    if not is_configured():
        return None
    load(AmazonCredentials)
    return bool(presence().refresh_token)


def _amazon_login() -> ProviderLogin:
    from openads.providers.amazon.login import AmazonLogin

    return AmazonLogin()


def _google_status() -> bool | None:
    from openads.providers.google.settings import GoogleCredentials, is_configured, load, presence

    if not is_configured():
        return None
    load(GoogleCredentials)
    return bool(presence().refresh_token)


def _google_login() -> ProviderLogin:
    from openads.providers.google.auth import GoogleLogin

    return GoogleLogin()


def _meta_status() -> bool | None:
    """Meta uses a system user token from the settings: set up means ready, no login step."""
    from openads.providers.meta.settings import MetaSettings, is_configured, load

    if not is_configured():
        return None
    load(MetaSettings)
    return True


#: For "auto" and multi-platform mode: is a platform set up, and is it logged in?
_STATUS: dict[Provider, Callable[[], bool | None]] = {
    Provider.AMAZON: _amazon_status,
    Provider.GOOGLE: _google_status,
    Provider.META: _meta_status,
}

#: In-chat logins, per platform. Meta has none: its system user token is a setting.
_LOGINS: dict[Provider, Callable[[], ProviderLogin]] = {
    Provider.AMAZON: _amazon_login,
    Provider.GOOGLE: _google_login,
}

#: Platforms planned but not built, so a clear message beats "unknown".
PLANNED: dict[Provider, str] = {}


def login_for(provider: Provider) -> ProviderLogin:
    factory = _LOGINS.get(provider)
    if factory is None:
        raise ProviderNotAvailableError(f"No in-chat login for {provider.value} yet.")
    return factory()


def build_adapter(provider: Provider, settings: Settings, session_factory: sessionmaker[Session]) -> AdProvider:
    factory = _REGISTRY.get(provider)
    if factory is None:
        label = PLANNED.get(provider, provider.value)
        raise ProviderNotAvailableError(f"{label} support is planned but not built yet.")
    return factory(settings, session_factory)


def create_providers(settings: Settings, session_factory: sessionmaker[Session]) -> "MultiProvider":
    """Multi-platform mode (ADS_PROVIDERS set). Every listed or detected platform, behind one provider.

    "auto" takes each platform whose settings exist. A named platform with no settings,
    or a platform not built yet, stops startup with a message saying so.
    """
    from openads.providers.multi import MultiProvider

    wanted = settings.provider_list
    candidates = wanted if wanted is not None else list(_STATUS)
    adapters: dict[Provider, AdProvider] = {}
    pending: dict[Provider, str] = {}
    for p in candidates:
        status = _STATUS[p]() if p in _STATUS else True
        if status is None:
            if wanted is not None:
                raise ConfigurationError(f"ADS_PROVIDERS names {p.value}, but none of its settings are set.")
            continue
        if status is False:
            pending[p] = (
                f"{p.value.title()} is set up but not logged in. "
                f"Call connect_ad_platform with platform '{p.value}' to log in."
            )
            continue
        adapters[p] = build_adapter(p, settings, session_factory)
    return MultiProvider(adapters, pending, settings.allowed_account_list)


def register_provider(provider: Provider, factory: ProviderFactory) -> None:
    """Add or replace the factory for a provider."""
    _REGISTRY[provider] = factory


def create_provider(settings: Settings, session_factory: sessionmaker[Session] | None = None) -> AdProvider:
    """Build the configured adapter. Fails loudly for a provider with no adapter."""
    factory = _REGISTRY.get(settings.ads_provider)
    if factory is None:
        available = ", ".join(sorted(p.value for p in _REGISTRY))
        raise ProviderNotAvailableError(
            f"No adapter for provider '{settings.ads_provider.value}' yet. Available: {available}."
        )
    if session_factory is None:
        from openads.data.db import make_engine, make_session_factory

        session_factory = make_session_factory(make_engine(settings.database_url))
    if settings.multi_provider:
        return create_providers(settings, session_factory)
    return factory(settings, session_factory)


# Publisher sales reports ------------------------------------------------------
# Book sales are not ad data, but their file formats are platform-specific,
# so parsers live with their platform and are reached only through here.

#: Glob patterns for files a sales import picks up from the import folder.
SALES_FILE_PATTERNS = ("KDP_*.xlsx",)


def parse_sales_file(path: Path) -> SalesImport:
    """Detect the publisher report format of a file and parse it."""
    if path.suffix.lower() != ".xlsx":
        raise InvalidRequestError(f"'{path.name}' is not a supported sales report (expected a KDP .xlsx download).")
    from openads.providers.amazon.kdp import parse_kdp_file

    return parse_kdp_file(path)
