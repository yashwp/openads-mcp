"""Runtime settings, loaded from environment variables and an optional .env file.

One place for configuration. Switching databases (SQLite, local Postgres,
Neon, RDS) or ad platforms is a setting change here, never a code change.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from openads import paths
from openads.core.models import Provider
from openads.core.rates import parse_book_names, parse_break_even, parse_rates


class Settings(BaseSettings):
    """Every field maps to an env var of the same name, upper-cased.

    `database_url` reads DATABASE_URL. Real environment variables win over .env.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    #: Empty means a SQLite file in OPENADS_HOME (installed) or the current folder (developer).
    database_url: str = ""

    #: Apply database migrations at startup. Turn off where migrations are a deploy step.
    auto_migrate: bool = True

    #: Single-platform mode (developer default). Ignored when ADS_PROVIDERS is set.
    ads_provider: Provider = Provider.MOCK

    #: Several platforms at once: "auto" (every platform with credentials) or a list
    #: such as "amazon,google". Account ids then carry the platform: "amazon:US".
    ads_providers: str | None = None

    #: Only these accounts are visible, comma-separated ids, aliases or names
    #: (for example "amazon:US,google:123-456-7890"). Empty: every account the logins can see.
    allowed_accounts: str | None = None

    #: Account used when a tool call does not name one. Empty: the only account, if there is one.
    default_account_id: str | None = "mock-us"

    #: ACOS the analytics aim for, as a fraction. 0.40 means 40%. Set it near
    #: your breakeven ACOS: royalty per sale divided by list price.
    target_acos: Decimal = Field(default=Decimal("0.40"), gt=0, le=5)

    #: Where report files are written. Empty: a "reports" folder next to the database.
    reports_dir: Path | None = None

    #: Folder the sales import reads publisher report downloads from (KDP_*.xlsx).
    #: The MCP tool reads only from here, never from a path Claude passes in.
    sales_import_dir: Path = Path.home() / "Downloads"

    #: Book sales tools (KDP import, royalties, profit per book). Turn off for non-publishers.
    sales_enabled: bool = True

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

    #: Detail written to the terminal and to logs/openads.log: DEBUG, INFO or WARNING.
    openads_log_level: Literal["DEBUG", "INFO", "WARNING"] = "INFO"

    # Remote mode. Off by default: Claude Desktop and Claude Code start the server themselves over stdio.

    #: "stdio" (default) or "http". http serves a Claude custom connector, usually behind a tunnel.
    mcp_transport: Literal["stdio", "http"] = "stdio"

    #: Address the http server listens on. Keep 127.0.0.1: the tunnel runs on the same PC.
    mcp_host: str = "127.0.0.1"
    mcp_port: int = Field(default=8765, ge=1, le=65535)

    #: Secret every http request must carry (header Authorization: Bearer, header X-API-Key,
    #: or the first part of the URL path). Required for http, at least 32 characters.
    mcp_token: SecretStr | None = None

    # Daily report. Defaults are the advertiser's own numbers; override in .env.
    #: Dollars per one unit of each currency. KDP's own factors (Nov 24), so royalties match the Estimator.
    fx_to_usd: str = "USD=1,GBP=1.302,AUD=0.6634,CAD=0.6966"
    #: Rupees per dollar, for the net-profit line.
    usd_inr: Decimal = Decimal("92.6")
    #: Royalty goal for the month, in dollars.
    royalty_goal: Decimal = Decimal("1000")
    #: Break-even ACoS per book as fractions. A book is the start of the campaign name ("Tonsil-Auto-US" -> Tonsil);
    #: add -US or -UK to differ by market.
    book_break_even: str = (
        "BrokenArm-US=0.36,BrokenArm-UK=0.38,BrokenLeg-UK=0.38,Knee=0.40,Christmas-US=0.32,Tonsil-US=0.34,"
        "SixWeeks=0.39,OneHandAdult=0.40,SrCat=0.30,Retirement-UK=0.42")

    #: Campaign-name prefix -> the book's name on the dashboard. Also matches KDP titles that contain the name.
    dashboard_books: str = (
        "BrokenArm=Broken Arm,BrokenLeg=Broken Leg,Tonsil=Tonsil,Knee=Knee,Concussion=Concussion,Septic=Septic,"
        "Retirement=Retirement,SixWeeks=Her First Six Weeks,OneHandAdult=One-Handed,SrCat=Sr Cat,SrDog=Sr Dog")

    @field_validator("dashboard_books")
    @classmethod
    def _valid_book_names(cls, v: str) -> str:
        parse_book_names(v)
        return v

    @field_validator("fx_to_usd")
    @classmethod
    def _valid_rates(cls, v: str) -> str:
        rates = parse_rates(v)
        if "USD" not in rates:
            rates = {"USD": Decimal(1)} | rates
            return ",".join(f"{k}={n}" for k, n in rates.items())
        return v

    @field_validator("book_break_even")
    @classmethod
    def _valid_break_even(cls, v: str) -> str:
        parse_break_even(v)
        return v

    #: Allow changes (EXECUTION_ENABLED) over http. Off by default: remote access is read-only unless this is on.
    #: Remote changes use tighter limits than local ones; see the remote_* settings.
    mcp_allow_remote_writes: bool = False
    #: Limits for changes made over http. Never looser than the ordinary limits.
    remote_max_bid_change: Decimal = Field(default=Decimal("0.20"), gt=0, le=1)
    remote_max_budget_multiplier: Decimal = Field(default=Decimal("1.5"), ge=1, le=10)
    remote_max_actions_per_day: int = Field(default=10, ge=1, le=1000)

    #: Public hostname the tunnel serves, for example "ads.example.com". Requests for any other Host are refused.
    mcp_public_host: str | None = None

    @field_validator("ads_providers", "allowed_accounts", "default_account_id", "mcp_public_host")
    @classmethod
    def _blank_is_none(cls, v: str | None) -> str | None:
        return v.strip() if v and v.strip() else None

    @field_validator("ads_providers")
    @classmethod
    def _known_providers(cls, v: str | None) -> str | None:
        if v is None or v.lower() == "auto":
            return v and v.lower()
        names = [n.strip().lower() for n in v.split(",") if n.strip()]
        known = {p.value for p in Provider}
        if bad := [n for n in names if n not in known]:
            raise ValueError(f"unknown platform(s) {bad}; use 'auto' or a list from {sorted(known)}")
        return ",".join(dict.fromkeys(names))

    @model_validator(mode="after")
    def _default_locations(self) -> "Settings":
        # "mock-us" is the single-platform sample default; across several platforms there is no default account.
        if self.multi_provider and "default_account_id" not in self.model_fields_set:
            self.default_account_id = None
        base = paths.base_dir()
        if not self.database_url:
            self.database_url = f"sqlite:///{(base / 'openads.db').as_posix()}"
        if self.reports_dir is None:
            self.reports_dir = base / "reports"
        return self

    @property
    def multi_provider(self) -> bool:
        """True when ADS_PROVIDERS is set: several platforms, platform-prefixed account ids."""
        return self.ads_providers is not None

    @property
    def provider_list(self) -> list[Provider] | None:
        """The platforms named in ADS_PROVIDERS, or None for "auto"."""
        if self.ads_providers in (None, "auto"):
            return None
        return [Provider(n) for n in self.ads_providers.split(",")]

    @property
    def allowed_account_list(self) -> list[str]:
        return [a.strip() for a in (self.allowed_accounts or "").split(",") if a.strip()]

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
    """Build settings once per process and reuse them, from OPENADS_HOME/.env or ./.env."""
    return Settings(_env_file=paths.env_file())
