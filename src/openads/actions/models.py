"""What the action layer returns to Claude."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, computed_field

from openads.core.models import Action, ActionMode


class PlannedAction(BaseModel):
    """One action checked against the account's current state and the guardrails."""

    index: int
    action: Action
    description: str
    before: str | None
    after: str | None
    violations: list[str]

    @computed_field
    @property
    def allowed(self) -> bool:
        return not self.violations


class Plan(BaseModel):
    plan_id: str
    account_id: str
    mode: ActionMode
    created_at: datetime
    expires_at: datetime
    actions: list[PlannedAction]
    actions_applied_today: int
    max_actions_per_day: int
    execution_enabled: bool
    #: Present only when every action passed the guardrails. Single use, expires with the plan.
    confirmation_token: str | None
    next_step: str

    @computed_field
    @property
    def executable(self) -> bool:
        return all(a.allowed for a in self.actions)


class ActionStatus(StrEnum):
    SIMULATED = "simulated"  # dry run: logged, not applied
    APPLIED = "applied"
    REJECTED = "rejected"  # failed a guardrail at execution time
    FAILED = "failed"  # the ad platform refused or errored
    SKIPPED = "skipped"  # not attempted because an earlier action failed


class ActionOutcome(BaseModel):
    index: int
    description: str
    status: ActionStatus
    before: str | None
    after: str | None
    message: str | None = None


class ExecutionResult(BaseModel):
    plan_id: str
    account_id: str
    status: str  # executed, partial, rejected
    outcomes: list[ActionOutcome]
    #: True when the change history was refreshed right after, so the 3-day rule sees these changes.
    history_refreshed: bool = False
    #: One line for the dashboard timeline. None when nothing was applied.
    timeline_note: str | None = None


class AuditEntry(BaseModel):
    id: int
    created_at: datetime
    plan_id: str | None
    account_id: str
    provider: str
    mode: str
    action_type: str
    target_id: str
    before: str | None
    after: str | None
    status: str
    message: str | None
    reason: str | None
