"""Turn requested actions into a checked plan. Pure: account state in, verdicts out."""

from dataclasses import dataclass, field

from openads.actions.guardrails import Guardrails
from openads.actions.models import PlannedAction
from openads.core.models import (
    Action,
    AddNegativeKeyword,
    Campaign,
    CampaignState,
    Keyword,
    NegativeKeyword,
    PauseCampaign,
    Target,
    UpdateBid,
    UpdateBudget,
    UpdateTargetBid,
)


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


@dataclass
class AccountState:
    """Snapshot of what the actions touch, fetched from the provider just before planning."""

    campaigns: dict[str, Campaign]
    keywords: dict[str, Keyword]
    negatives: list[NegativeKeyword] = field(default_factory=list)
    targets: dict[str, Target] = field(default_factory=dict)

    def negative_exists(self, campaign_id: str, text: str, match_type: str) -> bool:
        return any(
            n.campaign_id == campaign_id and _norm(n.text) == _norm(text) and n.match_type == match_type
            for n in self.negatives
        )


def _target(action: Action) -> str:
    if isinstance(action, UpdateBid):
        return action.keyword_id
    if isinstance(action, UpdateTargetBid):
        return action.target_id
    return action.campaign_id


def _plan_one(i: int, action: Action, state: AccountState, g: Guardrails) -> PlannedAction:
    def out(description, before=None, after=None, violations=None) -> PlannedAction:
        return PlannedAction(index=i, action=action, description=description, before=before,
                             after=after, violations=violations or [])

    if isinstance(action, UpdateBid):
        kw = state.keywords.get(action.keyword_id)
        if kw is None:
            return out(f"Change bid on keyword {action.keyword_id}", violations=[f"Keyword '{action.keyword_id}' not found."])
        cur, cy = kw.bid.amount, kw.bid.currency
        change = (action.new_bid - cur) / cur
        return out(
            f"Change bid on '{kw.text}' ({kw.match_type}) from {cur} to {action.new_bid} {cy} ({change:+.0%})",
            f"{cur} {cy}", f"{action.new_bid} {cy}", g.check_bid(cur, action.new_bid),
        )

    if isinstance(action, UpdateTargetBid):
        tgt = state.targets.get(action.target_id)
        if tgt is None or tgt.bid is None:
            problem = f"Target '{action.target_id}' not found." if tgt is None else "Target has no bid to change."
            return out(f"Change bid on target {action.target_id}", violations=[problem])
        cur, cy = tgt.bid.amount, tgt.bid.currency
        name = state.campaigns[tgt.campaign_id].name if tgt.campaign_id in state.campaigns else tgt.campaign_id
        change = (action.new_bid - cur) / cur
        return out(
            f"Change bid on target '{tgt.expression}' in '{name}' from {cur} to {action.new_bid} {cy} ({change:+.0%})",
            f"{cur} {cy}", f"{action.new_bid} {cy}", g.check_bid(cur, action.new_bid),
        )

    campaign = state.campaigns.get(action.campaign_id)
    if campaign is None:
        return out(f"{action.type} on campaign {action.campaign_id}", violations=[f"Campaign '{action.campaign_id}' not found."])

    if isinstance(action, PauseCampaign):
        problems = [] if campaign.state == CampaignState.ENABLED else [f"Campaign is already {campaign.state}."]
        return out(f"Pause campaign '{campaign.name}'", campaign.state.value, CampaignState.PAUSED.value, problems)

    if isinstance(action, AddNegativeKeyword):
        scope = f"ad group {action.ad_group_id} of " if action.ad_group_id else ""
        problems = []
        if state.negative_exists(campaign.id, action.text, action.match_type):
            problems.append(f"'{action.text}' is already a {action.match_type} negative in this campaign.")
        return out(
            f"Add {action.match_type.value.replace('_', ' ')} '{action.text}' to {scope}campaign '{campaign.name}'",
            None, f"{action.match_type}: {action.text}", problems,
        )

    if isinstance(action, UpdateBudget):
        cur, cy = campaign.daily_budget.amount, campaign.daily_budget.currency
        return out(
            f"Change daily budget of '{campaign.name}' from {cur} to {action.new_daily_budget} {cy}",
            f"{cur} {cy}", f"{action.new_daily_budget} {cy}", g.check_budget(cur, action.new_daily_budget),
        )

    raise TypeError(f"Unknown action type {type(action).__name__}")  # pragma: no cover


def build_plan(actions: list[Action], state: AccountState, g: Guardrails, applied_today: int) -> list[PlannedAction]:
    """Check each action, then plan-wide rules: one action per target, daily action budget."""
    planned = [_plan_one(i, a, state, g) for i, a in enumerate(actions)]

    seen: dict[tuple[str, str], int] = {}
    for p in planned:
        key = (p.action.type, _target(p.action) + (("|" + _norm(p.action.text)) if isinstance(p.action, AddNegativeKeyword) else ""))
        if key in seen:
            p.violations.append(f"Duplicate of action {seen[key]} in this plan.")
        else:
            seen[key] = p.index

    remaining = g.max_actions_per_day - applied_today
    if len(planned) > remaining:
        for p in planned[max(remaining, 0):]:
            p.violations.append(
                f"Over the daily limit: {applied_today} of {g.max_actions_per_day} actions already applied today."
            )
    return planned
