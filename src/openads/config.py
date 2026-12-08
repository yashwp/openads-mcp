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

    #: Folder the sales import reads publisher report downloads from (KDP_*.xlsx).
    #: The MCP tool reads only from here, never from a path Claude passes in.
    sales_import_dir: Path = Path.home() / "Downloads"

    #: Timezone for timestamps shown in reports. Data is stored in UTC.
    report_timezone: str = "Asia/Kolkata"

    # Phase 2 actions and guardrails. Analytics recommendations obey the same caps.

    #: Registers the execute_plan tool. Off by default: without it nothing can change the ad account.
    execution_enabled: bool = False

    #: Largest bid change per action, as a fraction. 0.30 means 30%.
    max_bid_change: Decimal = Field(default=Decimal("0.30"), gt=0, le=1)

    #: Largest daily budget increase per action, as a multiplier.
    max_budget_multiplier: Decimal = Field(default=Decimal("2.0"), ge=1, le=10)

    #: Applied actions allowed per account per UTC day.
    max_actions_per_day: int = Field(default=50, ge=1, le=1000)

    #: Lowest bid and lowest daily budget an action may set, in account currency.
    min_bid: Decimal = Field(default=Decimal("0.02"), gt=0)
    min_daily_budget: Decimal = Field(default=Decimal("1.00"), gt=0)

    #: Minutes a reviewed plan stays executable.
    plan_ttl_minutes: int = Field(default=15, ge=1, le=1440)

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
