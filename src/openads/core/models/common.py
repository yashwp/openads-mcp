"""Types shared by every domain: campaigns, keywords, search terms, reports.

Nothing in this package may mention a specific ad platform.
"""

from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field


class Provider(StrEnum):
    """Which ad platform an object came from. Core code never branches on this."""

    MOCK = "mock"
    AMAZON = "amazon"
    GOOGLE = "google"
    META = "meta"


class Money(BaseModel):
    """Amount plus currency. Never store money as a float."""

    amount: Decimal
    currency: str = Field(min_length=3, max_length=3, examples=["USD", "GBP"])
