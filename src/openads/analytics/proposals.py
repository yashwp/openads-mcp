"""From the daily report's bid actions to checked plans that wait for the user's approval.

Nothing here changes an ad account. Each plan is made in review mode: it carries the one-time token that
execute_plan needs, and execute_plan only exists where execution is switched on. A change is left out of the
plan, and listed instead, when it breaks a guardrail or when the account has moved since the report was made.
"""

from collections import defaultdict
from decimal import Decimal

from pydantic import BaseModel

from openads.actions import ActionService, Plan
from openads.analytics.daily_report import ActionPoint
from openads.core.models import Action, ActionMode, UpdateBid, UpdateTargetBid


class Proposal(BaseModel):
    #: One plan per account, each with its confirmation token. Show every action to the user first.
    plans: list[Plan]
    #: Changes left out, each with the reason (guardrail, or the bid changed since the report).
    blocked: list[str]
    #: Book-page audits: nothing to apply, the user does them.
    audits: list[str]
    next_step: str


def to_actions(points: list[ActionPoint]) -> dict[str, list[Action]]:
    """Bid points as actions, grouped by account. Audits are not actions."""
    out: dict[str, list[Action]] = defaultdict(list)
    for p in points:
        if p.field != "bid" or p.target_id is None or p.new is None:
            continue
        if p.target_type == "keyword":
            out[p.account_id].append(UpdateBid(keyword_id=p.target_id, new_bid=Decimal(p.new), reason=p.reason))
        else:
            out[p.account_id].append(UpdateTargetBid(target_id=p.target_id, new_bid=Decimal(p.new), reason=p.reason))
    return dict(out)


def _bid_points(points: list[ActionPoint]) -> dict[str, list[ActionPoint]]:
    out: dict[str, list[ActionPoint]] = defaultdict(list)
    for p in points:
        if p.field == "bid" and p.target_id is not None and p.new is not None:
            out[p.account_id].append(p)
    return dict(out)


async def plan_points(service: ActionService, points: list[ActionPoint]) -> Proposal:
    actions, by_account = to_actions(points), _bid_points(points)
    audits = [f"{p.campaign}: {p.reason}" for p in points if p.field != "bid"]
    plans: list[Plan] = []
    blocked: list[str] = []
    for account_id, account_actions in actions.items():
        account_points = by_account[account_id]
        first = await service.plan(account_actions, account_id, ActionMode.REVIEW)
        keep: list[Action] = []
        for planned, point, action in zip(first.actions, account_points, account_actions, strict=True):
            label = f"{point.campaign}, {point.target}"
            if not planned.allowed:
                blocked.append(f"{label}: {'; '.join(planned.violations)}")
                continue
            current = Decimal(planned.before.split()[0]) if planned.before else None
            if current is not None and point.old is not None and current != Decimal(point.old):
                blocked.append(f"{label}: the bid is now {current}, the report had {point.old}. "
                               "It changed since the report; run the report again.")
                continue
            keep.append(action)
        if len(keep) == len(account_actions):
            plans.append(first)
        elif keep:
            plans.append(await service.plan(keep, account_id, ActionMode.REVIEW))
    if not plans:
        next_step = "Nothing to change today." if not blocked else "Nothing can be applied; see blocked."
    elif not service.execution_enabled:
        next_step = ("Show the user the changes. This server cannot apply them (execution is off): "
                     "they make them in the Amazon console.")
    else:
        next_step = ("Show the user every change in every plan, and what is blocked. Apply nothing until they say yes "
                     "in this conversation. Then call execute_plan for each approved plan with its plan_id and "
                     "confirmation_token before it expires.")
    return Proposal(plans=plans, blocked=blocked, audits=audits, next_step=next_step)
