"""Runtime settings, loaded from environment variables and an optional .env file.

One place for configuration. Switching databases (SQLite, local Postgres,
Neon, RDS) is a DATABASE_URL change here, never a code change.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every field maps to an env var of the same name, upper-cased.

    `database_url` reads DATABASE_URL. Real environment variables win over .env.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./openads.db"


@lru_cache
def get_settings() -> Settings:
    """Build settings once per process and reuse them."""
    return Settings()
