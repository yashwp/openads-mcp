"""Runtime settings, loaded from environment variables and an optional .env file.

One place for configuration. Switching databases (SQLite, local Postgres,
Neon, RDS) or ad platforms is a setting change here, never a code change.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from openads.core.models import Provider


class Settings(BaseSettings):
    """Every field maps to an env var of the same name, upper-cased.

    `database_url` reads DATABASE_URL. Real environment variables win over .env.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./openads.db"

    #: Apply database migrations at startup. Turn off where migrations are a deploy step.
    auto_migrate: bool = True

    #: Which ad platform adapter to load. ADS_PROVIDER=mock|amazon.
    ads_provider: Provider = Provider.MOCK

    #: Account used when a tool call does not name one.
    default_account_id: str = "mock-us"

    #: ACOS the analytics aim for, as a fraction. 0.40 means 40%. Set it near
    #: your breakeven ACOS: royalty per sale divided by list price.
    target_acos: Decimal = Field(default=Decimal("0.40"), gt=0, le=5)

    #: Where report files are written.
    reports_dir: Path = Path("reports")

    #: Timezone for timestamps shown in reports. Data is stored in UTC.
    report_timezone: str = "Asia/Kolkata"

    @field_validator("report_timezone")
    @classmethod
    def _known_timezone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError:
            raise ValueError(f"unknown timezone '{v}', use an IANA name like Asia/Kolkata") from None
        return v


@lru_cache
def get_settings() -> Settings:
    """Build settings once per process and reuse them."""
    return Settings()
