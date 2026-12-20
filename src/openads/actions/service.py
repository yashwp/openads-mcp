"""Plan, dry run, execute, audit. The workflow around every change to an ad account.

    plan(review)   check actions against live state and guardrails; store the plan; nothing logged
    plan(dry_run)  same, plus one "simulated" audit row per action; ad account untouched
    execute        needs the plan id and its one-time token; re-checks everything, applies, logs each change
"""

import hashlib
import hmac
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from pydantic import TypeAdapter
from sqlalchemy.orm import Session, sessionmaker

from openads.actions import executor
from openads.actions.guardrails import Guardrails
from openads.actions.models import ActionOutcome, ActionStatus, AuditEntry, ExecutionResult, Plan, PlannedAction
from openads.actions.planner import AccountState, build_plan
from openads.core.errors import InvalidRequestError, NotFoundError, OpenAdsError
from openads.core.models import Action, ActionMode, AddNegativeKeyword, UpdateBid, UpdateTargetBid
from openads.data.models import ActionPlanRow, AuditLogRow
from openads.data.repositories import ActionPlanRepository, AuditLogRepository
from openads.data.repositories.actions import as_utc
from openads.providers.base import AdProvider

_actions_adapter = TypeAdapter(list[Action])
MAX_ACTIONS_PER_PLAN = 50


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _target(action: Action) -> str:
    if isinstance(action, UpdateBid):
        return action.keyword_id
    if isinstance(action, UpdateTargetBid):
        return action.target_id
    return action.campaign_id


class ActionService:
    def __init__(
        self,
        provider: AdProvider,
        session_factory: sessionmaker[Session],
        guardrails: Guardrails,
        execution_enabled: bool,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.provider = provider
        self.session_factory = session_factory
        self.g = guardrails
        self.execution_enabled = execution_enabled
        self.now = now
        #: Platform of the account being planned or executed; stamped on plan and audit rows.
        self._platform = provider.name.value

    # Helpers ---------------------------------------------------------------

    async def _state(self, account_id: str, actions: list[Action]) -> AccountState:
        """Fetch only what the actions need, fresh from the platform."""
        campaigns = {c.id: c for c in await self.provider.get_campaigns(account_id)}
        keywords = {}
        if any(isinstance(a, UpdateBid) for a in actions):
            keywords = {k.id: k for k in await self.provider.get_keywords(account_id)}
        targets = {}
        if any(isinstance(a, UpdateTargetBid) for a in actions):
            targets = {t.id: t for t in await self.provider.get_targets(account_id)}
        negatives = []
        if any(isinstance(a, AddNegativeKeyword) for a in actions):
            negatives = await self.provider.get_negative_keywords(account_id)
        return AccountState(campaigns=campaigns, keywords=keywords, negatives=negatives, targets=targets)

    def _applied_today(self, account_id: str) -> int:
        midnight = self.now().replace(hour=0, minute=0, second=0, microsecond=0)
        with self.session_factory() as session:
            return AuditLogRepository(session).applied_since(account_id, midnight)

    def _audit_row(self, plan_id, account_id, mode, p: PlannedAction, status, message=None, after=None) -> AuditLogRow:
        return AuditLogRow(
            created_at=self.now(),
            plan_id=plan_id,
            provider=self._platform,
            account_id=account_id,
            mode=mode.value,
            action_type=p.action.type,
            target_id=_target(p.action),
            before=p.before,
            after=after if after is not None else p.after,
            status=status.value,
            message=message,
            reason=p.action.reason,
            details=p.action.model_dump(mode="json"),
        )

    def _log(self, *rows: AuditLogRow) -> None:
        """Commit audit rows immediately, so a crash later never loses the record of a change."""
        with self.session_factory() as session:
            repo = AuditLogRepository(session)
            for row in rows:
                repo.append(row)
            session.commit()

    # Plan ------------------------------------------------------------------

    async def plan(self, actions: list[Action], account_id: str, mode: ActionMode) -> Plan:
        if mode == ActionMode.EXECUTE:
            raise InvalidRequestError("Plans are made in review or dry_run mode. Execute with execute_plan.")
        if not actions:
            raise InvalidRequestError("No actions given.")
        if len(actions) > MAX_ACTIONS_PER_PLAN:
            raise InvalidRequestError(f"At most {MAX_ACTIONS_PER_PLAN} actions per plan.")

        state = await self._state(account_id, actions)
        self._platform = (await self.provider.provider_name(account_id)).value
        applied_today = self._applied_today(account_id)
        planned = build_plan(actions, state, self.g, applied_today)
        executable = all(p.allowed for p in planned)

        plan_id = str(uuid.uuid4())
        created = self.now()
        expires = created + timedelta(minutes=self.g.plan_ttl_minutes)
        # 32 random bytes, URL-safe text. Only its hash is stored.
        token = secrets.token_urlsafe(32) if executable else None

        with self.session_factory() as session:
            ActionPlanRepository(session).add(ActionPlanRow(
                id=plan_id,
                provider=self._platform,
                account_id=account_id,
                mode=mode.value,
                status="pending" if executable else "blocked",
                token_hash=_hash(token) if token else None,
                created_at=created,
                expires_at=expires,
                actions=_actions_adapter.dump_python(actions, mode="json"),
            ))
            session.commit()

        if mode == ActionMode.DRY_RUN:
            self._log(*(
                self._audit_row(plan_id, account_id, mode, p,
                                ActionStatus.SIMULATED if p.allowed else ActionStatus.REJECTED,
                                message="; ".join(p.violations) or None)
                for p in planned
            ))

        if not executable:
            next_step = "Fix or drop the actions with violations and plan again. This plan cannot be executed."
        elif not self.execution_enabled:
            next_step = ("All actions pass the guardrails. Execution is disabled on this server "
                         "(EXECUTION_ENABLED=false), so nothing can be applied.")
        else:
            next_step = (f"Show the user every action above and get their explicit approval. Then call "
                         f"execute_plan with this plan_id and confirmation_token before "
                         f"{expires:%H:%M} UTC. The token works once.")

        return Plan(
            plan_id=plan_id, account_id=account_id, mode=mode, created_at=created, expires_at=expires,
            actions=planned, actions_applied_today=applied_today,
            max_actions_per_day=self.g.max_actions_per_day, execution_enabled=self.execution_enabled,
            confirmation_token=token, next_step=next_step,
        )

    # Execute ---------------------------------------------------------------

    async def execute(self, plan_id: str, confirmation_token: str) -> ExecutionResult:
        if not self.execution_enabled:
            raise InvalidRequestError("Execution is disabled on this server.")

        with self.session_factory() as session:
            repo = ActionPlanRepository(session)
            row = repo.get(plan_id)
            if row is None:
                raise NotFoundError(f"Plan '{plan_id}' not found.")
            # compare_digest takes the same time whether the first or last character differs,
            # so response timing reveals nothing about the right token.
            if row.token_hash is None or not hmac.compare_digest(row.token_hash, _hash(confirmation_token)):
                raise InvalidRequestError("Confirmation token does not match this plan.")
            if row.provider != (await self.provider.provider_name(row.account_id)).value:
                raise InvalidRequestError("Plan was made for a different ad platform.")
            self._platform = row.provider
            if as_utc(row.expires_at) <= self.now():
                if row.status == "pending":
                    repo.set_status(plan_id, "expired")
                    session.commit()
                raise InvalidRequestError("Plan expired. Plan the actions again.")
            if not repo.claim(plan_id):
                raise InvalidRequestError(f"Plan already used or not executable (status: {row.status}).")
            session.commit()
            account_id = row.account_id
            actions = _actions_adapter.validate_python(row.actions)

        # Re-check against the account as it is now: bids or budgets may have moved since review.
        state = await self._state(account_id, actions)
        planned = build_plan(actions, state, self.g, self._applied_today(account_id))
        mode = ActionMode.EXECUTE

        if not all(p.allowed for p in planned):
            outcomes = []
            for p in planned:
                status = ActionStatus.REJECTED if p.violations else ActionStatus.SKIPPED
                msg = "; ".join(p.violations) or "Not applied: another action in the plan failed a guardrail."
                outcomes.append(ActionOutcome(index=p.index, description=p.description, status=status,
                                              before=p.before, after=p.after, message=msg))
                self._log(self._audit_row(plan_id, account_id, mode, p, status, message=msg))
            self._finish(plan_id, "rejected")
            return ExecutionResult(plan_id=plan_id, account_id=account_id, status="rejected", outcomes=outcomes)

        outcomes: list[ActionOutcome] = []
        failed = False
        for p in planned:
            if failed:
                msg = "Not attempted: an earlier action failed."
                self._log(self._audit_row(plan_id, account_id, mode, p, ActionStatus.SKIPPED, message=msg))
                outcomes.append(ActionOutcome(index=p.index, description=p.description,
                                              status=ActionStatus.SKIPPED, before=p.before, after=None, message=msg))
                continue
            try:
                after = await executor.apply(self.provider, account_id, p.action, state)
            except OpenAdsError as exc:
                failed = True
                self._log(self._audit_row(plan_id, account_id, mode, p, ActionStatus.FAILED, message=str(exc), after=""))
                outcomes.append(ActionOutcome(index=p.index, description=p.description,
                                              status=ActionStatus.FAILED, before=p.before, after=None, message=str(exc)))
                continue
            self._log(self._audit_row(plan_id, account_id, mode, p, ActionStatus.APPLIED, after=after))
            outcomes.append(ActionOutcome(index=p.index, description=p.description,
                                          status=ActionStatus.APPLIED, before=p.before, after=after))

        status = "partial" if failed else "executed"
        self._finish(plan_id, status)
        return ExecutionResult(plan_id=plan_id, account_id=account_id, status=status, outcomes=outcomes)

    def _finish(self, plan_id: str, status: str) -> None:
        with self.session_factory() as session:
            ActionPlanRepository(session).set_status(plan_id, status, executed_at=self.now())
            session.commit()

    # Audit -----------------------------------------------------------------

    def audit(self, account_id: str, limit: int = 50, plan_id: str | None = None) -> list[AuditEntry]:
        with self.session_factory() as session:
            rows = AuditLogRepository(session).recent(account_id, limit, plan_id)
            return [
                AuditEntry(
                    id=r.id, created_at=as_utc(r.created_at), plan_id=r.plan_id, account_id=r.account_id,
                    provider=r.provider, mode=r.mode, action_type=r.action_type, target_id=r.target_id,
                    before=r.before, after=r.after, status=r.status, message=r.message, reason=r.reason,
                )
                for r in rows
            ]
