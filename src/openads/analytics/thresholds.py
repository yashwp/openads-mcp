"""Every number that decides whether something is a recommendation. One place to tune them."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class Thresholds(BaseModel):
    """Decision rules shared by every analysis.

    The bid and budget caps mirror the Phase 2 guardrails, so a
    recommendation is never something execution mode would refuse.
    """

    model_config = ConfigDict(frozen=True)

    #: ACOS the account aims for. Bids and budgets are steered toward it.
    target_acos: Decimal = Field(default=Decimal("0.40"), gt=0)

    #: A keyword needs this many clicks before its bid is judged.
    min_clicks_for_bid: int = 10

    #: A search term with this many clicks and no orders counts as wasted spend.
    waste_min_clicks: int = 8

    #: Orders a search term needs before it is worth its own keyword, or a campaign before it is scaled.
    min_orders: int = 2

    #: Largest bid change in one step, as a fraction. Guardrail from Phase 2 defaults.
    max_bid_change: Decimal = Decimal("0.30")

    #: Changes smaller than this are noise and are not suggested.
    min_bid_change: Decimal = Decimal("0.05")

    #: Lowest bid ever suggested, in account currency.
    min_bid: Decimal = Decimal("0.02")

    #: Share of the daily budget a campaign must spend before it counts as budget-limited.
    budget_utilization: Decimal = Decimal("0.80")

    #: Largest budget increase in one step, as a multiplier. Guardrail from Phase 2 defaults.
    max_budget_multiplier: Decimal = Decimal("2.0")
