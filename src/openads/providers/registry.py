"""Picks the adapter named by the ADS_PROVIDER setting.

Adapters are imported lazily inside their factory, so a provider's SDK and
dependencies load only when that provider is selected. Third-party adapters
can plug in with register_provider() without editing this file.
"""

from collections.abc import Callable
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from openads.config import Settings
from openads.core.errors import InvalidRequestError, ProviderNotAvailableError
from openads.core.models import Provider, SalesImport
from openads.providers.base import AdProvider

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


_REGISTRY: dict[Provider, ProviderFactory] = {
    Provider.MOCK: _mock,
    Provider.AMAZON: _amazon,
}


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
