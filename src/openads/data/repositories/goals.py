"""Account goals for one platform. Adapters read them to decide which conversions to count."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from openads.core.models import AccountGoal, Provider
from openads.data.models import AccountGoalRow
from openads.data.repositories.actions import as_utc


class GoalStore:
    def __init__(self, session_factory: sessionmaker[Session], provider: str) -> None:
        self._sf = session_factory
        self._provider = provider

    def get(self, account_id: str) -> AccountGoal | None:
        with self._sf() as session:
            row = session.scalar(select(AccountGoalRow).where(
                AccountGoalRow.provider == self._provider, AccountGoalRow.account_id == account_id))
            if row is None:
                return None
            return AccountGoal(account_id=row.account_id, provider=Provider(row.provider), measure=row.measure,
                               results=list(row.results), label=row.label, target_cpa=row.target_cpa,
                               updated_at=as_utc(row.updated_at))

    def set(self, goal: AccountGoal) -> AccountGoal:
        now = datetime.now(UTC)
        with self._sf() as session, session.begin():
            row = session.scalar(select(AccountGoalRow).where(
                AccountGoalRow.provider == self._provider, AccountGoalRow.account_id == goal.account_id))
            if row is None:
                row = AccountGoalRow(provider=self._provider, account_id=goal.account_id)
                session.add(row)
            row.measure, row.results, row.label = goal.measure, list(goal.results), goal.label
            row.target_cpa, row.updated_at = goal.target_cpa, now
        return goal.model_copy(update={"updated_at": now})
