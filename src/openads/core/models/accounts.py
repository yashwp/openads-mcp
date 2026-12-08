"""Accounts: one advertiser in one marketplace. Every tool takes an account id."""

from pydantic import BaseModel

from openads.core.models.common import Provider


class Account(BaseModel):
    id: str
    provider: Provider
    name: str
    country_code: str | None = None
    currency: str
    timezone: str | None = None
    #: Shorter ids that also select this account, e.g. the country code "US".
    aliases: list[str] = []
