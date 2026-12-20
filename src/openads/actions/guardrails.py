"""Hard limits every action must pass, at review time and again right before execution."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from openads.config import Settings


class Guardrails(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_bid_change: Decimal = Decimal("0.30")
    max_budget_multiplier: Decimal = Decimal("2.0")
    max_actions_per_day: int = 50
    min_bid: Decimal = Decimal("0.02")
    min_daily_budget: Decimal = Decimal("1.00")
    plan_ttl_minutes: int = 15

    @classmethod
    def from_settings(cls, s: Settings) -> "Guardrails":
        # Changes made through the remote connector get tighter limits, and never looser than the local ones.
        remote = s.mcp_transport == "http"
        return cls(
            max_bid_change=min(s.max_bid_change, s.remote_max_bid_change) if remote else s.max_bid_change,
            max_budget_multiplier=(min(s.max_budget_multiplier, s.remote_max_budget_multiplier)
                                   if remote else s.max_budget_multiplier),
            max_actions_per_day=(min(s.max_actions_per_day, s.remote_max_actions_per_day)
                                 if remote else s.max_actions_per_day),
            min_bid=s.min_bid,
            min_daily_budget=s.min_daily_budget,
            plan_ttl_minutes=s.plan_ttl_minutes,
        )

    def check_bid(self, current: Decimal, new: Decimal) -> list[str]:
        problems = []
        if new < self.min_bid:
            problems.append(f"New bid {new} is below the minimum {self.min_bid}.")
        change = abs(new - current) / current
        if change > self.max_bid_change:
            problems.append(f"Bid change of {change:.1%} exceeds the {self.max_bid_change:.0%} limit per action.")
        return problems

    def check_budget(self, current: Decimal, new: Decimal) -> list[str]:
        problems = []
        if new < self.min_daily_budget:
            problems.append(f"New daily budget {new} is below the minimum {self.min_daily_budget}.")
        if new > current * self.max_budget_multiplier:
            problems.append(
                f"Budget increase to {new} exceeds {self.max_budget_multiplier}x the current {current}."
            )
        return problems
