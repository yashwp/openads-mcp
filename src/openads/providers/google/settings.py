"""Google Ads credentials, read only from environment variables or the settings file.

Same rules as Amazon: a missing secret stops the adapter; secrets are SecretStr;
errors name the variable, never its value.

Google retired developer tokens on 2026-09-09: API access now comes from the
Google Cloud project that owns the OAuth client (Explorer access or higher reads
production accounts). A GOOGLE_ADS_DEVELOPER_TOKEN setting is ignored.

| Setting                         | What it is                                                    |
|---------------------------------|---------------------------------------------------------------|
| GOOGLE_ADS_CLIENT_ID / _SECRET  | OAuth client of type "Desktop app" in a Google Cloud project  |
| GOOGLE_ADS_LOGIN_CUSTOMER_ID    | Manager account id, when access goes through a manager        |
| GOOGLE_ADS_REFRESH_TOKEN        | Written by the in-chat login. Do not paste by hand            |
"""

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from openads import paths
from openads.core.errors import ConfigurationError

ENV_PREFIX = "GOOGLE_ADS_"


def customer_digits(v: str) -> str:
    """Google shows customer ids as 123-456-7890; the API wants 1234567890."""
    d = v.replace("-", "").strip()
    if not d.isdigit() or len(d) != 10:
        raise ValueError("must be a 10-digit customer id, like 123-456-7890")
    return d


def dashed(customer_id: str) -> str:
    d = customer_id.replace("-", "")
    return f"{d[:3]}-{d[3:6]}-{d[6:]}" if len(d) == 10 else customer_id


class GoogleCredentials(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, env_file=".env", env_file_encoding="utf-8", extra="ignore")

    client_id: str = Field(min_length=1)
    client_secret: SecretStr = Field(min_length=1)
    login_customer_id: str | None = None
    #: Google Ads API version in request paths. Each lasts about a year; see README.
    api_version: str = "v26"

    @field_validator("client_id")
    @classmethod
    def _client_id_shape(cls, v: str) -> str:
        if not v.endswith(".apps.googleusercontent.com"):
            raise ValueError("must end with '.apps.googleusercontent.com' (copy it from the OAuth client)")
        return v

    @field_validator("login_customer_id")
    @classmethod
    def _login_customer(cls, v: str | None) -> str | None:
        return customer_digits(v) if v else None


class GoogleSettings(GoogleCredentials):
    refresh_token: SecretStr = Field(min_length=1)


class _Presence(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore")

    client_id: str | None = None
    client_secret: str | None = None
    refresh_token: str | None = None


def presence() -> _Presence:
    return _Presence(_env_file=paths.env_file())


def is_configured() -> bool:
    p = presence()
    return bool(p.client_id or p.client_secret)


def load[S: GoogleCredentials](cls: type[S], **overrides) -> S:
    overrides.setdefault("_env_file", paths.env_file())
    try:
        return cls(**overrides)
    except ValidationError as exc:
        problems = []
        for err in exc.errors(include_input=False, include_url=False):
            field = str(err["loc"][0]) if err["loc"] else "?"
            problems.append(f"  {ENV_PREFIX}{field.upper()}: {err['msg'].removeprefix('Value error, ')}")
        raise ConfigurationError(
            "Google Ads adapter cannot start. Fix these settings:\n" + "\n".join(problems)
        ) from None
