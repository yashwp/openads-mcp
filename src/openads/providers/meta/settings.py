"""Meta Ads settings, read only from environment variables or the settings file.

Meta access for a business's own ad accounts uses a system user token: a Business
admin creates a system user, gives it the ad account (view performance), and
generates a token for the business's app with ads_read. No login step on the laptop.

| Setting               | What it is                                                              |
|-----------------------|-------------------------------------------------------------------------|
| META_ADS_ACCESS_TOKEN | The system user token (secret)                                          |
| META_ADS_APP_SECRET   | Optional. Needed when the app requires appsecret_proof on every call    |
| META_ADS_API_VERSION  | Graph API version, default v27.0. Each lasts about a year; see README   |
"""

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from openads import paths
from openads.core.errors import ConfigurationError

ENV_PREFIX = "META_ADS_"


class MetaSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, env_file=".env", env_file_encoding="utf-8", extra="ignore")

    access_token: SecretStr = Field(min_length=20)
    app_secret: SecretStr | None = None
    api_version: str = Field(default="v27.0", pattern=r"^v\d+\.\d+$")


class _Presence(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore")

    access_token: str | None = None


def is_configured() -> bool:
    return bool(_Presence(_env_file=paths.env_file()).access_token)


def load(cls: type[MetaSettings] = MetaSettings, **overrides) -> MetaSettings:
    overrides.setdefault("_env_file", paths.env_file())
    try:
        return cls(**overrides)
    except ValidationError as exc:
        problems = []
        for err in exc.errors(include_input=False, include_url=False):
            field = str(err["loc"][0]) if err["loc"] else "?"
            problems.append(f"  {ENV_PREFIX}{field.upper()}: {err['msg'].removeprefix('Value error, ')}")
        raise ConfigurationError("Meta Ads adapter cannot start. Fix these settings:\n" + "\n".join(problems)) from None
