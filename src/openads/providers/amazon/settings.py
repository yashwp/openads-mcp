"""Amazon credentials, read only from environment variables or .env.

Rules (from the project's security policy):
- No hard-coded fallbacks. A missing secret stops the adapter from starting.
- Secrets are SecretStr: repr, logs and tracebacks show '**********'.
- Error messages name the variable, never its value.
"""

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from openads.core.errors import ConfigurationError
from openads.providers.amazon.endpoints import Region

ENV_PREFIX = "AMAZON_ADS_"


class AmazonCredentials(BaseSettings):
    """What every Amazon operation needs: the app identity from the LWA security profile."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    client_id: str = Field(min_length=1)
    client_secret: SecretStr = Field(min_length=1)
    region: Region = Region.NA

    @field_validator("client_id")
    @classmethod
    def _client_id_shape(cls, v: str) -> str:
        if not v.startswith("amzn1.application-oa2-client."):
            raise ValueError("must start with 'amzn1.application-oa2-client.' (copy it from the LWA security profile)")
        return v


class AmazonLoginSettings(AmazonCredentials):
    """Extra setting for the one-time consent flow that produces a refresh token."""

    redirect_uri: str = Field(min_length=1)

    @field_validator("redirect_uri")
    @classmethod
    def _https(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError("must be an https:// URL listed under Allowed Return URLs in the LWA security profile")
        return v


class AmazonSettings(AmazonCredentials):
    """Everything the running adapter needs."""

    refresh_token: SecretStr = Field(min_length=1)

    @field_validator("refresh_token")
    @classmethod
    def _refresh_token_shape(cls, v: SecretStr) -> SecretStr:
        if not v.get_secret_value().startswith("Atzr|"):
            raise ValueError("must start with 'Atzr|'. Run `openads-amazon-auth login` to get one")
        return v


def load[S: AmazonCredentials](cls: type[S], **overrides) -> S:
    """Build settings or raise ConfigurationError naming every bad variable.

    `raise ... from None` drops the pydantic error from the traceback on
    purpose: its text includes the rejected input, which may be a secret.
    """
    try:
        return cls(**overrides)
    except ValidationError as exc:
        problems = []
        for err in exc.errors(include_input=False, include_url=False):
            field = str(err["loc"][0]) if err["loc"] else "?"
            reason = err["msg"].removeprefix("Value error, ")
            problems.append(f"  {ENV_PREFIX}{field.upper()}: {reason}")
        raise ConfigurationError(
            "Amazon Ads adapter cannot start. Fix these settings in .env or the environment:\n"
            + "\n".join(problems)
        ) from None
