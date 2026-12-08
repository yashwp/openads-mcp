"""Types shared by every domain: campaigns, keywords, search terms, reports.

Nothing in this package may mention a specific ad platform.
"""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field, PlainSerializer, computed_field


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


# Exact Decimal in Python; rounded to 4 places only when serialised to JSON for Claude.
Ratio = Annotated[Decimal, PlainSerializer(lambda v: round(v, 4), return_type=Decimal, when_used="json")]
OptionalRatio = Annotated[
    Decimal | None,
    PlainSerializer(lambda v: None if v is None else round(v, 4), return_type=Decimal | None, when_used="json"),
]


def _ratio(numerator: Decimal, denominator: Decimal) -> Decimal:
    """Safe division: 0 when the denominator is 0, so no metric ever raises."""
    return Decimal(0) if denominator == 0 else numerator / denominator


class Performance(BaseModel):
    """Raw counters plus derived ratios. Shared by campaign metrics and search terms.

    Derived metrics are computed from the counters, never stored, so they
    can never disagree with them.
    """

    impressions: int = 0
    clicks: int = 0
    spend: Money
    sales: Money
    orders: int = 0

    @computed_field
    @property
    def ctr(self) -> Ratio:
        """Click-through rate as a fraction. 0.0123 means 1.23%."""
        return _ratio(Decimal(self.clicks), Decimal(self.impressions))

    @computed_field
    @property
    def cpc(self) -> Ratio:
        """Cost per click in the spend currency."""
        return _ratio(self.spend.amount, Decimal(self.clicks))

    @computed_field
    @property
    def acos(self) -> OptionalRatio:
        """Advertising cost of sales: spend / sales. 0.25 means 25%.

        None when there was spend but no sales: ACOS is undefined (infinite),
        and reporting 0 would make pure waste look like the best performer.
        """
        if self.sales.amount == 0:
            return None if self.spend.amount > 0 else Decimal(0)
        return self.spend.amount / self.sales.amount

    @computed_field
    @property
    def cpa(self) -> OptionalRatio:
        """Cost per result: spend / orders (orders are conversions on conversion-goal accounts).

        None when there was spend but no results, for the same reason as acos.
        """
        if self.orders == 0:
            return None if self.spend.amount > 0 else Decimal(0)
        return self.spend.amount / self.orders

    @computed_field
    @property
    def roas(self) -> Ratio:
        """Return on ad spend: sales / spend."""
        return _ratio(self.sales.amount, self.spend.amount)

    @computed_field
    @property
    def conversion_rate(self) -> Ratio:
        """Orders per click."""
        return _ratio(Decimal(self.orders), Decimal(self.clicks))
